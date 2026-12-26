#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/sysctl.h>
#include <sys/wait.h>
#include <unistd.h>

static int child_write_faults(volatile unsigned char *p) {
    int fds[2];
    if (pipe(fds) != 0)
        return -1;
    pid_t pid = fork();
    if (pid < 0) {
        close(fds[0]);
        close(fds[1]);
        return -1;
    }
    if (pid == 0) {
        close(fds[0]);
        *p = 1;
        ssize_t n = write(fds[1], "w", 1);
        (void)n;
        _exit(0);
    }
    close(fds[1]);
    char c = 0;
    ssize_t n = read(fds[0], &c, 1);
    close(fds[0]);
    int status = 0;
    if (waitpid(pid, &status, 0) != pid)
        return -1;
    if (n == 1)
        return 0;
    if (WIFSIGNALED(status) && WTERMSIG(status) == SIGSEGV)
        return 1;
    if (WIFSIGNALED(status) && WTERMSIG(status) == SIGBUS)
        return 2;
    return -1;
}

static int child_read_byte(volatile unsigned char *p, int *value) {
    int fds[2];
    if (pipe(fds) != 0)
        return -1;
    pid_t pid = fork();
    if (pid < 0) {
        close(fds[0]);
        close(fds[1]);
        return -1;
    }
    if (pid == 0) {
        close(fds[0]);
        unsigned char v = *p;
        ssize_t n = write(fds[1], &v, 1);
        (void)n;
        _exit(0);
    }
    close(fds[1]);
    unsigned char v = 0;
    ssize_t n = read(fds[0], &v, 1);
    close(fds[0]);
    int status = 0;
    if (waitpid(pid, &status, 0) != pid)
        return -1;
    if (n == 1) {
        *value = v;
        return 0;
    }
    if (WIFSIGNALED(status))
        return WTERMSIG(status);
    return -1;
}

static int make_file(const char *path, size_t size, unsigned char fill) {
    int fd = open(path, O_CREAT | O_TRUNC | O_RDWR, 0600);
    if (fd < 0)
        return -1;
    unsigned char buf[4096];
    memset(buf, fill, sizeof(buf));
    size_t off = 0;
    while (off < size) {
        size_t chunk = size - off < sizeof(buf) ? size - off : sizeof(buf);
        if (write(fd, buf, chunk) != (ssize_t)chunk) {
            close(fd);
            return -1;
        }
        off += chunk;
    }
    return fd;
}

static int cmd_query(void) {
    printf("getpagesize_is_16384=%d\n", getpagesize() == 16384 ? 1 : 0);
    printf("sysconf_pagesize_is_16384=%d\n", sysconf(_SC_PAGESIZE) == 16384 ? 1 : 0);
    int hw = 0;
    size_t len = sizeof(hw);
    errno = 0;
    int rc = sysctlbyname("hw.pagesize", &hw, &len, NULL, 0);
    printf("sysctl_hw_pagesize=%d sysctl_rc=%d\n", hw, rc);
    return 0;
}

static int cmd_mmap_alignment(void) {
    void *raw = mmap(NULL, 65536 + 16384, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (raw == MAP_FAILED) {
        printf("area_mmap_ok=0\n");
        return 0;
    }
    uintptr_t aligned = ((uintptr_t)raw + 16383) & ~(uintptr_t)16383;
    size_t prefix = aligned - (uintptr_t)raw;
    size_t suffix = ((uintptr_t)raw + 65536 + 16384) - (aligned + 65536);
    if (prefix)
        munmap(raw, prefix);
    if (suffix)
        munmap((void *)(aligned + 65536), suffix);
    void *area = (void *)aligned;
    printf("area_mmap_ok=1\n");
    void *hint = mmap((char *)area + 4096, 16384, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    printf("hint_returns_16k_aligned=%d\n", (hint != MAP_FAILED && ((uintptr_t)hint & 16383) == 0) ? 1 : 0);
    printf("hint_honored_exactly=%d\n", hint == (void *)((char *)area + 4096) ? 1 : 0);
    if (hint != MAP_FAILED)
        munmap(hint, 16384);
    errno = 0;
    void *fixed4k = mmap((char *)area + 4096, 16384, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED, -1, 0);
    int fixed4k_errno = errno;
    printf("mmap_fixed_4k_unaligned_succeeds=%d\n", fixed4k != MAP_FAILED ? 1 : 0);
    printf("mmap_fixed_4k_unaligned_einval=%d\n", (fixed4k == MAP_FAILED && fixed4k_errno == EINVAL) ? 1 : 0);
    if (fixed4k != MAP_FAILED)
        munmap(fixed4k, 16384);
    void *fixed16k = mmap(area, 16384, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED, -1, 0);
    printf("mmap_fixed_16k_aligned_succeeds=%d aligned=%d\n", fixed16k != MAP_FAILED ? 1 : 0, fixed16k == area ? 1 : 0);
    if (fixed16k != MAP_FAILED)
        munmap(fixed16k, 16384);
    return 0;
}

static int cmd_mprotect_boundaries(void) {
    void *page = mmap(NULL, 16384, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (page == MAP_FAILED) {
        printf("page_mmap_ok=0\n");
        return 0;
    }
    printf("page_mmap_ok=1\n");
    errno = 0;
    int r1 = mprotect((char *)page + 4096, 4096, PROT_READ);
    int e1 = errno;
    printf("mprotect_4k_unaligned_ok=%d\n", r1 == 0 ? 1 : 0);
    printf("mprotect_4k_unaligned_einval=%d\n", (r1 == -1 && e1 == EINVAL) ? 1 : 0);
    printf("mprotect_4k_second_half_write_faults=%d\n", child_write_faults((volatile unsigned char *)page + 4096));
    int r2 = mprotect(page, 16384, PROT_READ | PROT_WRITE);
    printf("mprotect_16k_aligned_rw_ok=%d\n", r2 == 0 ? 1 : 0);
    int r3 = mprotect(page, 16384, PROT_READ);
    printf("mprotect_16k_aligned_ro_ok=%d\n", r3 == 0 ? 1 : 0);
    printf("mprotect_whole_page_write_faults=%d\n", child_write_faults((volatile unsigned char *)page + 8192));
    errno = 0;
    int r4 = mprotect((char *)page + 12288, 4096, PROT_NONE);
    int e4 = errno;
    printf("mprotect_last4k_ok=%d\n", r4 == 0 ? 1 : 0);
    printf("mprotect_last4k_einval=%d\n", (r4 == -1 && e4 == EINVAL) ? 1 : 0);
    printf("mprotect_last4k_write_faults=%d\n", child_write_faults((volatile unsigned char *)page + 12288));
    munmap(page, 16384);
    return 0;
}

static int cmd_munmap_rounding(void) {
    void *b1 = mmap(NULL, 16384, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (b1 == MAP_FAILED) {
        printf("b1_mmap_ok=0\n");
        return 0;
    }
    printf("b1_mmap_ok=1\n");
    errno = 0;
    int u1 = munmap((char *)b1 + 4096, 4096);
    int e1 = errno;
    printf("munmap_4k_unaligned_ok=%d\n", u1 == 0 ? 1 : 0);
    printf("munmap_4k_unaligned_einval=%d\n", (u1 == -1 && e1 == EINVAL) ? 1 : 0);
    munmap(b1, 16384);
    void *b2 = mmap(NULL, 65536, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (b2 == MAP_FAILED) {
        printf("b2_mmap_ok=0\n");
        return 0;
    }
    printf("b2_mmap_ok=1\n");
    munmap(b2, 32768);
    errno = 0;
    int u2 = munmap((char *)b2 + 32768, 1);
    int e2 = errno;
    printf("munmap_len1_ok=%d\n", u2 == 0 ? 1 : 0);
    printf("munmap_len1_einval=%d\n", (u2 == -1 && e2 == EINVAL) ? 1 : 0);
    printf("munmap_len1_first4k_faults=%d\n", child_write_faults((volatile unsigned char *)b2 + 32768));
    printf("munmap_len1_second4k_faults=%d\n", child_write_faults((volatile unsigned char *)b2 + 32768 + 4096));
    printf("munmap_len1_next16k_faults=%d\n", child_write_faults((volatile unsigned char *)b2 + 32768 + 16384));
    return 0;
}

static int cmd_file_mmap_tail(void) {
    int fd_a = make_file("pagesize_tail_a.bin", 4096, 0x41);
    if (fd_a < 0) {
        printf("file_a_create_ok=0\n");
        return 0;
    }
    printf("file_a_create_ok=1\n");
    unsigned char *ma = mmap(NULL, 16384, PROT_READ, MAP_PRIVATE, fd_a, 0);
    if (ma == MAP_FAILED) {
        printf("file_a_mmap_ok=0\n");
    } else {
        printf("file_a_mmap_ok=1\n");
        printf("file_a_last_byte=%02x\n", (unsigned)ma[4095]);
        int v = -1;
        int r = child_read_byte(ma + 4096, &v);
        printf("file_a_tail4k_read=%d tail4k_value=%d\n", r, r == 0 ? v : -1);
        munmap(ma, 16384);
    }
    close(fd_a);
    unlink("pagesize_tail_a.bin");

    int fd_b = make_file("pagesize_tail_b.bin", 20480, 0x41);
    if (fd_b < 0) {
        printf("file_b_create_ok=0\n");
        return 0;
    }
    printf("file_b_create_ok=1\n");
    unsigned char *mb = mmap(NULL, 32768, PROT_READ, MAP_PRIVATE, fd_b, 0);
    if (mb == MAP_FAILED) {
        printf("file_b_mmap_ok=0\n");
    } else {
        printf("file_b_mmap_ok=1\n");
        printf("file_b_page1_last_byte=%02x\n", (unsigned)mb[16383]);
        printf("file_b_page2_first_byte=%02x\n", (unsigned)mb[16384]);
        int v = -1;
        int r = child_read_byte(mb + 20480, &v);
        printf("file_b_tail4k_read=%d tail4k_value=%d\n", r, r == 0 ? v : -1);
        munmap(mb, 32768);
    }
    close(fd_b);
    unlink("pagesize_tail_b.bin");

    int fd_c = make_file("pagesize_tail_c.bin", 16384, 0x41);
    if (fd_c < 0) {
        printf("file_c_create_ok=0\n");
        return 0;
    }
    printf("file_c_create_ok=1\n");
    unsigned char *mc = mmap(NULL, 32768, PROT_READ, MAP_PRIVATE, fd_c, 0);
    if (mc == MAP_FAILED) {
        printf("file_c_mmap_ok=0\n");
    } else {
        printf("file_c_mmap_ok=1\n");
        printf("file_c_page1_last_byte=%02x\n", (unsigned)mc[16383]);
        int v = -1;
        int r = child_read_byte(mc + 16384, &v);
        printf("file_c_boundary_read=%d\n", r);
        munmap(mc, 32768);
    }
    close(fd_c);
    unlink("pagesize_tail_c.bin");
    return 0;
}

int main(int argc, char **argv) {
    if (argc != 2) {
        fprintf(stderr, "usage: pagesize_probe query|mmap_alignment|mprotect_boundaries|munmap_rounding|file_mmap_tail\n");
        return 2;
    }
    setvbuf(stdout, NULL, _IONBF, 0);
    if (strcmp(argv[1], "query") == 0)
        return cmd_query();
    if (strcmp(argv[1], "mmap_alignment") == 0)
        return cmd_mmap_alignment();
    if (strcmp(argv[1], "mprotect_boundaries") == 0)
        return cmd_mprotect_boundaries();
    if (strcmp(argv[1], "munmap_rounding") == 0)
        return cmd_munmap_rounding();
    if (strcmp(argv[1], "file_mmap_tail") == 0)
        return cmd_file_mmap_tail();
    fprintf(stderr, "unknown mode: %s\n", argv[1]);
    return 2;
}
