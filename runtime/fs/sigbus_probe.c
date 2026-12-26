#include <errno.h>
#include <fcntl.h>
#include <setjmp.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

static sigjmp_buf jump;
static volatile sig_atomic_t caught_signo;
static volatile sig_atomic_t caught_code;
static volatile sig_atomic_t caught_addr_match;
static volatile sig_atomic_t bus_called;
static volatile sig_atomic_t segv_called;
static volatile sig_atomic_t simple_signo;
static volatile uintptr_t expected_addr;

static void info_handler(int signo, siginfo_t *info, void *context) {
    (void)context;
    if (signo == SIGBUS)
        bus_called = 1;
    else
        segv_called = 1;
    caught_signo = signo;
    caught_code = info != NULL ? info->si_code : -1;
    caught_addr_match = info != NULL && (uintptr_t)info->si_addr == expected_addr ? 1 : 0;
    siglongjmp(jump, 1);
}

static void simple_handler(int signo) {
    simple_signo = signo;
    siglongjmp(jump, 1);
}

static void install_info_handlers(void) {
    struct sigaction sa;
    memset(&sa, 0, sizeof(sa));
    sa.sa_sigaction = info_handler;
    sa.sa_flags = SA_SIGINFO;
    sigemptyset(&sa.sa_mask);
    sigaction(SIGBUS, &sa, NULL);
    sigaction(SIGSEGV, &sa, NULL);
}

static void report_trial(const char *name, volatile unsigned char *probe, int is_write, int use_signal_api) {
    fflush(NULL);
    pid_t pid = fork();
    if (pid < 0) {
        printf("%s fork_failed\n", name);
        return;
    }
    if (pid == 0) {
        caught_signo = -1;
        caught_code = -100;
        caught_addr_match = -1;
        bus_called = 0;
        segv_called = 0;
        simple_signo = -1;
        if (use_signal_api)
            signal(SIGBUS, simple_handler);
        else
            install_info_handlers();
        if (sigsetjmp(jump, 1) == 0) {
            if (is_write)
                *probe = 0x55;
            else
                (void)*probe;
            printf("%s no_fault\n", name);
            _exit(0);
        }
        if (use_signal_api)
            printf("%s signo=%d\n", name, (int)simple_signo);
        else
            printf("%s signo=%d code=%d addr_match=%d bus_called=%d segv_called=%d\n", name, (int)caught_signo,
                   (int)caught_code, (int)caught_addr_match, (int)bus_called, (int)segv_called);
        _exit(0);
    }
    int status = 0;
    if (waitpid(pid, &status, 0) != pid) {
        printf("%s wait_failed\n", name);
        return;
    }
    if (WIFSIGNALED(status))
        printf("%s terminated_by_signal=%d\n", name, WTERMSIG(status));
    else if (WIFEXITED(status) && WEXITSTATUS(status) != 0)
        printf("%s child_exit=%d\n", name, WEXITSTATUS(status));
}

static void report_default(const char *name, volatile unsigned char *probe, int is_write) {
    fflush(NULL);
    pid_t pid = fork();
    if (pid < 0) {
        printf("%s fork_failed\n", name);
        return;
    }
    if (pid == 0) {
        if (is_write)
            *probe = 0x55;
        else
            (void)*probe;
        _exit(0);
    }
    int status = 0;
    if (waitpid(pid, &status, 0) != pid) {
        printf("%s wait_failed\n", name);
        return;
    }
    if (WIFSIGNALED(status))
        printf("%s termsig=%d\n", name, WTERMSIG(status));
    else
        printf("%s termsig=0\n", name);
}

static unsigned char *map_protected(int prot) {
    unsigned char *p = mmap(NULL, 16384, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (p == MAP_FAILED)
        return NULL;
    p[0] = 0x11;
    if (prot != (PROT_READ | PROT_WRITE) && mprotect(p, 16384, prot) != 0)
        return NULL;
    return p;
}

int main(void) {
    setvbuf(stdout, NULL, _IONBF, 0);
    printf("consts SIGBUS=%d SIGSEGV=%d\n", SIGBUS, SIGSEGV);

    struct sigaction query;
    memset(&query, 0, sizeof(query));
    int initial_segv_default = sigaction(SIGSEGV, NULL, &query) == 0 && query.sa_handler == SIG_DFL ? 1 : 0;
    int initial_bus_default = sigaction(SIGBUS, NULL, &query) == 0 && query.sa_handler == SIG_DFL ? 1 : 0;
    printf("query_initial_default segv=%d bus=%d\n", initial_segv_default, initial_bus_default);

    if (sigaction(SIGBUS, NULL, NULL) != 0 || sigaction(SIGSEGV, NULL, NULL) != 0)
        return 1;
    printf("query_null_act_ok=1\n");

    unsigned char *ro = map_protected(PROT_READ);
    if (ro == NULL)
        return 1;
    expected_addr = (uintptr_t)ro + 17;
    report_trial("prot_read_write", ro + 17, 1, 0);
    expected_addr = (uintptr_t)ro + 33;
    report_trial("prot_read_write_signal_api", ro + 33, 1, 1);
    expected_addr = (uintptr_t)ro + 49;
    report_default("prot_read_write_default", ro + 49, 1);

    unsigned char *none = map_protected(PROT_NONE);
    if (none == NULL)
        return 1;
    expected_addr = (uintptr_t)none + 21;
    report_trial("prot_none_read", none + 21, 0, 0);

    int fd = open("sigbus_probe_tail.bin", O_CREAT | O_TRUNC | O_RDWR, 0600);
    if (fd < 0)
        return 1;
    unsigned char block[4096];
    memset(block, 0x41, sizeof(block));
    if (write(fd, block, sizeof(block)) != (ssize_t)sizeof(block))
        return 1;
    unsigned char *mapped = mmap(NULL, 32768, PROT_READ, MAP_PRIVATE, fd, 0);
    if (mapped == MAP_FAILED)
        return 1;
    expected_addr = (uintptr_t)mapped + 16384 + 5;
    report_trial("file_beyond_eof_read", mapped + 16384 + 5, 0, 0);
    expected_addr = (uintptr_t)mapped + 16384 + 7;
    report_default("file_beyond_eof_default", mapped + 16384 + 7, 0);
    munmap(mapped, 32768);
    close(fd);
    unlink("sigbus_probe_tail.bin");

    void *gap = mmap(NULL, 16384, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (gap == MAP_FAILED)
        return 1;
    munmap(gap, 16384);
    expected_addr = (uintptr_t)gap + 3;
    report_trial("unmapped_read", (volatile unsigned char *)gap + 3, 0, 0);
    expected_addr = (uintptr_t)gap + 5;
    report_trial("unmapped_write", (volatile unsigned char *)gap + 5, 1, 0);
    expected_addr = (uintptr_t)gap + 9;
    report_default("unmapped_default", (volatile unsigned char *)gap + 9, 0);

    struct sigaction install;
    struct sigaction previous;
    memset(&install, 0, sizeof(install));
    memset(&previous, 0, sizeof(previous));
    install.sa_sigaction = info_handler;
    install.sa_flags = SA_SIGINFO;
    sigemptyset(&install.sa_mask);
    int install_rc = sigaction(SIGBUS, &install, NULL);
    int query_rc = sigaction(SIGBUS, NULL, &previous);
    int query_roundtrip = install_rc == 0 && query_rc == 0 && previous.sa_sigaction == info_handler &&
                                  (previous.sa_flags & SA_SIGINFO) != 0
                              ? 1
                              : 0;
    printf("sigaction_roundtrip=%d\n", query_roundtrip);
    memset(&install, 0, sizeof(install));
    install.sa_handler = SIG_DFL;
    sigemptyset(&install.sa_mask);
    sigaction(SIGBUS, &install, NULL);
    sigaction(SIGBUS, NULL, &previous);
    printf("sigaction_restore_default=%d\n", previous.sa_handler == SIG_DFL ? 1 : 0);
    return 0;
}
