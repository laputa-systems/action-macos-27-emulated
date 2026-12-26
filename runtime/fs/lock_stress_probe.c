#include <errno.h>
#include <pthread.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <sys/wait.h>
#include <unistd.h>

#define MAP_ITERATIONS 120
#define FORK_ITERATIONS 60
#define FAILED_FORK_MAP_ITERATIONS 40

static volatile int map_failures;
static volatile int fork_failures;
static volatile int fork_children_failed;

static void *mapper(void *unused) {
    (void)unused;
    for (int i = 0; i < MAP_ITERATIONS; i++) {
        unsigned char *p = mmap(NULL, 16384, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
        if (p == MAP_FAILED) {
            map_failures++;
            continue;
        }
        p[0] = (unsigned char)i;
        if (mprotect(p, 16384, PROT_READ) != 0)
            map_failures++;
        if (munmap(p, 16384) != 0)
            map_failures++;
    }
    return NULL;
}

static void *failed_fork_mapper(void *unused) {
    (void)unused;
    for (int i = 0; i < FAILED_FORK_MAP_ITERATIONS; i++) {
        unsigned char *p = mmap(NULL, 16384, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
        if (p == MAP_FAILED) {
            map_failures++;
            continue;
        }
        p[0] = (unsigned char)i;
        if (mprotect(p, 16384, PROT_READ) != 0)
            map_failures++;
        if (munmap(p, 16384) != 0)
            map_failures++;
    }
    return NULL;
}

static void *forker(void *unused) {
    (void)unused;
    for (int i = 0; i < FORK_ITERATIONS; i++) {
        pid_t pid = fork();
        if (pid < 0) {
            fork_failures++;
            continue;
        }
        if (pid == 0) {
            unsigned char *q = mmap(NULL, 16384, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
            if (q == MAP_FAILED || mprotect(q, 16384, PROT_READ) != 0 || munmap(q, 16384) != 0)
                _exit(7);
            _exit(0);
        }
        int status = 0;
        if (waitpid(pid, &status, 0) != pid || !WIFEXITED(status) || WEXITSTATUS(status) != 0)
            fork_children_failed++;
    }
    return NULL;
}

static void failed_fork_case(void) {
    fflush(NULL);
    pid_t child = fork();
    if (child < 0) {
        printf("failed_fork fork_failed\n");
        return;
    }
    if (child == 0) {
        struct rlimit none = { 0, 0 };
        int limit_set = setrlimit(RLIMIT_NPROC, &none) == 0 ? 1 : 0;
        pthread_t worker;
        int worker_started = pthread_create(&worker, NULL, failed_fork_mapper, NULL) == 0 ? 1 : 0;
        errno = 0;
        pid_t failed = fork();
        int failed_errno = errno;
        if (failed == 0)
            _exit(0);
        if (failed > 0)
            waitpid(failed, NULL, 0);
        if (worker_started)
            pthread_join(worker, NULL);
        printf("failed_fork limit_set=%d failed=%d eagain=%d worker_started=%d worker_map_failures=%d\n", limit_set,
               failed < 0 ? 1 : 0, failed < 0 && failed_errno == EAGAIN ? 1 : 0, worker_started, (int)map_failures);
        unsigned char *p = mmap(NULL, 16384, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
        int map_ok = p != MAP_FAILED && mprotect(p, 16384, PROT_READ) == 0 && munmap(p, 16384) == 0 ? 1 : 0;
        printf("failed_fork_child_map_ok=%d\n", map_ok);
        _exit(0);
    }
    int status = 0;
    waitpid(child, &status, 0);
    if (WIFSIGNALED(status))
        printf("failed_fork terminated_by_signal=%d\n", WTERMSIG(status));
}

int main(void) {
    setvbuf(stdout, NULL, _IONBF, 0);
    pthread_t map_thread;
    pthread_t fork_thread;
    if (pthread_create(&map_thread, NULL, mapper, NULL) != 0)
        return 1;
    if (pthread_create(&fork_thread, NULL, forker, NULL) != 0)
        return 1;
    pthread_join(map_thread, NULL);
    pthread_join(fork_thread, NULL);
    printf("concurrent map_failures=%d fork_failures=%d fork_children_failed=%d\n", (int)map_failures,
           (int)fork_failures, (int)fork_children_failed);

    failed_fork_case();

    volatile unsigned char *ro = mmap(NULL, 16384, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    int prot_ok = ro != MAP_FAILED && mprotect((void *)ro, 16384, PROT_READ) == 0 ? 1 : 0;
    printf("post_failed_fork_prot_ok=%d\n", prot_ok);
    pid_t pid = fork();
    int child_termsig = 0;
    if (pid == 0) {
        ro[0] = 0x42;
        _exit(0);
    }
    if (pid > 0) {
        int status = 0;
        waitpid(pid, &status, 0);
        if (WIFSIGNALED(status))
            child_termsig = WTERMSIG(status);
    }
    printf("post_failed_fork_prot_termsig=%d\n", child_termsig);
    printf("lock_stress_done=1\n");
    return 0;
}
