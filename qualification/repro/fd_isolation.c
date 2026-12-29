/* Guest probe: the descriptor namespace a Darwin program sees.
 *
 * Darling's own descriptors (the darlingserver RPC socket of each thread, the
 * process lifetime watch, the path-resolution prefix, the mount table, ...)
 * must not be part of the program's descriptor space: they must not appear in
 * /dev/fd or /proc/self/fd, must not be reachable by number, and must not be
 * returned by allocation or duplication. This probe measures the space the
 * way a program does:
 *
 *   startup       - the numeric entries of /dev/fd and /proc/self/fd, and
 *                   whether they are dense from 0
 *   guess <n>     - fcntl(F_GETFD), dup(), fstat(), stat("/dev/fd/n"),
 *                   open("/dev/fd/n") and readlink("/dev/fd/n") on descriptor
 *                   numbers a program guesses from outside (numbers Darling
 *                   once placed internal descriptors at, the OPEN_MAX
 *                   boundary, and the top of the range)
 *   close-guess   - close() on the same guesses, in a forked child so that a
 *                   runtime that lets the program close an internal descriptor
 *                   does not take the probe down with it
 *   dupfd         - F_DUPFD / F_DUPFD_CLOEXEC with low minima and at or above
 *                   the program's OPEN_MAX (10240)
 *   spawn         - POSIX_SPAWN_CLOEXEC_DEFAULT: the child's /dev/fd is the
 *                   program's own descriptors only; the xsh pattern (a
 *                   non-close-on-exec socket must not be visible in the
 *                   spawned /bin/sh's /dev/fd); file actions with an
 *                   internal-range descriptor must fail with EBADF
 *   close-loop    - closing every number up to getdtablesize() must not close
 *                   Darling's descriptors (a pthread and a spawn still work
 *                   in the child afterwards)
 *   threads       - a thread per round, as oxish-client's connects: the
 *                   descriptor count before and after is equal
 *
 * Prints PASS/FAIL lines; exit status is the number of failures (capped).
 * Runs inside the guest (zig cc -target aarch64-macos.27.0) and natively on
 * macOS 27 for the oracle numbers.
 */
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <pthread.h>
#include <signal.h>
#include <spawn.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>

#ifndef POSIX_SPAWN_CLOEXEC_DEFAULT
#define POSIX_SPAWN_CLOEXEC_DEFAULT 0x4000
#endif

/* Darwin's OPEN_MAX: the numbers 0..10239 are a program's descriptors; from
 * here on Darling keeps its own. */
#define OPEN_MAX_GUEST 10240
#define INTERNAL_BASE 10240

extern char **environ;

static int failures;

static void check(bool ok, const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    char detail[1024];
    vsnprintf(detail, sizeof detail, fmt, ap);
    va_end(ap);
    printf("%s: %s\n", ok ? "PASS" : "FAIL", detail);
    if (!ok) failures++;
}

static int name_number(const char *name) {
    if (name[0] < '0' || name[0] > '9') return -1;
    char *end = NULL;
    long value = strtol(name, &end, 10);
    if (end == name || *end != '\0' || value < 0 || value > 200000) return -1;
    return (int)value;
}

static int compare_int(const void *left, const void *right) {
    int a = *(const int *)left, b = *(const int *)right;
    return (a > b) - (a < b);
}

/* Numeric entries of an fd listing directory, sorted; excludes the descriptor
 * used to read the directory itself. Returns -1 when the directory cannot be
 * opened (errno is left set). */
static int list_fds(const char *dir, int *numbers, int max_count) {
    DIR *d = opendir(dir);
    if (d == NULL) return -1;
    int own = dirfd(d);
    int count = 0;
    struct dirent *e;
    while ((e = readdir(d)) != NULL) {
        int value = name_number(e->d_name);
        if (value < 0 || value == own) continue;
        if (count < max_count) numbers[count] = value;
        count++;
    }
    closedir(d);
    if (count > max_count) count = max_count;
    qsort(numbers, (size_t)count, sizeof(int), compare_int);
    return count;
}

static void format_numbers(const int *numbers, int count, char *out, size_t cap) {
    size_t used = 0;
    out[0] = '\0';
    for (int i = 0; i < count; i++) {
        int n = snprintf(out + used, cap - used, "%s%d", i == 0 ? "" : ",", numbers[i]);
        if (n < 0 || (size_t)n >= cap - used) break;
        used += (size_t)n;
    }
    if (used == 0) snprintf(out, cap, "-");
}

/* Dense from 0: the first entry is 0 and every next entry is +1. */
static bool dense_from_zero(const int *numbers, int count) {
    for (int i = 0; i < count; i++) {
        if (numbers[i] != i) return false;
    }
    return true;
}

static void print_listing(const char *label, const char *dir) {
    int numbers[512];
    int count = list_fds(dir, numbers, 512);
    char text[4096];
    if (count < 0) {
        printf("listing %s %s errno=%d\n", label, dir, errno);
        return;
    }
    format_numbers(numbers, count, text, sizeof text);
    printf("listing %s %s=%s\n", label, dir, text);
}

/* Reads a /proc file into buf (NUL-terminated); returns length or -1. */
static ssize_t read_proc_file(const char *path, char *buf, size_t cap) {
    int fd = open(path, O_RDONLY);
    if (fd < 0) return -1;
    ssize_t used = 0;
    while (used < (ssize_t)cap - 1) {
        ssize_t n = read(fd, buf + used, cap - 1 - used);
        if (n <= 0) break;
        used += n;
    }
    close(fd);
    buf[used] = '\0';
    return used;
}

static void scan_pending_call(pid_t pid, unsigned long long sp);

static void dump_child_state(const char *tag, pid_t pid) {
    char path[128], buf[512];
    snprintf(path, sizeof path, "/proc/%d/stat", (int)pid);
    if (read_proc_file(path, buf, sizeof buf) > 0) {
        printf("%s pid=%d stat=%s\n", tag, (int)pid, buf);
    } else {
        printf("%s pid=%d stat errno=%d\n", tag, (int)pid, errno);
    }
    snprintf(path, sizeof path, "/proc/%d/wchan", (int)pid);
    if (read_proc_file(path, buf, sizeof buf) > 0) printf("%s pid=%d wchan=%s\n", tag, (int)pid, buf);
    snprintf(path, sizeof path, "/proc/%d/syscall", (int)pid);
    unsigned long long sp = 0, args6[6] = {0};
    if (read_proc_file(path, buf, sizeof buf) > 0) {
        printf("%s pid=%d syscall=%s\n", tag, (int)pid, buf);
        /* fields: nr a0..a5 sp pc */
        char *save2 = NULL, *tok = strtok_r(buf, " ", &save2);
        for (int f = 0; tok != NULL; f++) {
            unsigned long long v = strtoull(tok, NULL, 0);
            if (f >= 1 && f <= 6) args6[f - 1] = v;
            if (f == 7) { sp = v; break; }
            tok = strtok_r(NULL, " ", &save2);
        }
    }
    if (args6[0] != 0 && args6[1] != 0 && sp != 0) {
        char mem_path[64];
        snprintf(mem_path, sizeof mem_path, "/proc/%d/mem", (int)pid);
        int mem = open(mem_path, O_RDONLY);
        if (mem >= 0) {
            unsigned long long hdr[8] = {0};
            ssize_t n = pread(mem, hdr, sizeof hdr, (off_t)args6[1]);
            if (n == (ssize_t)sizeof hdr) {
                printf("%s pid=%d msghdr name=0x%llx namelen=%llu iov=0x%llx iovlen=%llu control=0x%llx controllen=%llu\n",
                       tag, (int)pid, hdr[0], hdr[1], hdr[2], hdr[3], hdr[4], hdr[5]);
                if (hdr[2] != 0 && hdr[3] >= 1) {
                    unsigned long long iov[2] = {0};
                    if (pread(mem, iov, sizeof iov, (off_t)hdr[2]) == (ssize_t)sizeof iov) {
                        printf("%s pid=%d recv-iov base=0x%llx len=%llu\n", tag, (int)pid, iov[0], iov[1]);
                        unsigned char rb[64] = {0};
                        ssize_t rn = pread(mem, rb, sizeof rb, (off_t)iov[0]);
                        if (rn > 0) {
                            uint32_t *rw = (uint32_t *)rb;
                            printf("%s pid=%d recv-buf words=%08x %08x %08x %08x %08x %08x %08x %08x n=%zd\n",
                                   tag, (int)pid, rw[0], rw[1], rw[2], rw[3], rw[4], rw[5], rw[6], rw[7], rn);
                        }
                    }
                }
            }
            close(mem);
        }
    }
    if (sp != 0) scan_pending_call(pid, sp);
    snprintf(path, sizeof path, "/proc/%d/exe", (int)pid);
    ssize_t len = readlink(path, buf, sizeof buf - 1);
    if (len > 0) { buf[len] = '\0'; printf("%s pid=%d exe=%s\n", tag, (int)pid, buf); }
    snprintf(path, sizeof path, "/proc/%d/cmdline", (int)pid);
    if (read_proc_file(path, buf, sizeof buf) > 0) {
        for (size_t i = 0; i < strlen(buf); i++) if (buf[i] == '\0') buf[i] = ' ';
        printf("%s pid=%d cmdline=%s\n", tag, (int)pid, buf);
    }
    snprintf(path, sizeof path, "/proc/%d/task", (int)pid);
    DIR *td = opendir(path);
    if (td != NULL) {
        struct dirent *te;
        while ((te = readdir(td)) != NULL) {
            if (te->d_name[0] < '0' || te->d_name[0] > '9') continue;
            char tpath[128], tbuf[256] = "";
            snprintf(tpath, sizeof tpath, "/proc/%d/task/%s/syscall", (int)pid, te->d_name);
            if (read_proc_file(tpath, tbuf, sizeof tbuf) > 0) {
                char *nl = strchr(tbuf, '\n'); if (nl) *nl = '\0';
            }
            printf("%s pid=%d task=%s syscall=%.80s\n", tag, (int)pid, te->d_name, tbuf);
        }
        closedir(td);
    }
    snprintf(path, sizeof path, "/proc/%d/environ", (int)pid);
    {
        int efd = open(path, O_RDONLY);
        if (efd >= 0) {
            char eb[4096];
            ssize_t en = read(efd, eb, sizeof eb - 1);
            close(efd);
            if (en > 0) {
                eb[en] = '\0';
                printf("%s pid=%d env:", tag, (int)pid);
                for (ssize_t off = 0; off < en; ) {
                    const char *entry = eb + off;
                    size_t l = strlen(entry);
                    off += (ssize_t)l + 1;
                    if (l == 0) continue;
                    if (strncmp(entry, "DYLD_", 5) == 0 || strncmp(entry, "__mldr", 6) == 0 || strncmp(entry, "DARLING", 7) == 0) {
                        printf(" %s", entry);
                    }
                }
                printf("\n");
            }
        }
    }
    snprintf(path, sizeof path, "/proc/%d/maps", (int)pid);
    {
        int mfd = open(path, O_RDONLY);
        if (mfd >= 0) {
            static char mb[65536];
            ssize_t total = 0, mn;
            while (total < (ssize_t)sizeof mb - 1 && (mn = read(mfd, mb + total, sizeof mb - 1 - total)) > 0) total += mn;
            close(mfd);
            mb[total] = '\0';
            int shown = 0;
            for (ssize_t off = 0; off < total && shown < 40; ) {
                char *line = mb + off;
                char *nl = strchr(line, '\n');
                if (nl == NULL) break;
                *nl = '\0';
                off += (nl - line) + 1;
                char *sl = strchr(line, '/');
                if (sl == NULL) continue;
                if (strstr(line, ".compat/") != NULL || strstr(line, "libdyld") != NULL ||
                    strstr(line, "libsystem_kernel") != NULL || strstr(line, "/bin/bash") != NULL ||
                    strstr(line, "libSystem") != NULL) {
                    printf("%s pid=%d map=%s\n", tag, (int)pid, sl);
                    shown++;
                }
            }
        }
    }
}

static void dump_dserver_log_tail(const char *tag) {
    const char *home = getenv("HOME");
    const char *prefix = getenv("DARLING_PREFIX");
    char path[1024];
    int fd = -1;
    const char *candidates[5];
    char p_prefix[512], p_home[512];
    snprintf(p_prefix, sizeof p_prefix, "/Volumes/SystemRoot%s/private/var/log/dserver.log", prefix != NULL ? prefix : "");
    snprintf(p_home, sizeof p_home, "%s/.darling/private/var/log/dserver.log", home != NULL ? home : "");
    candidates[0] = "/private/var/log/dserver.log";
    candidates[1] = p_prefix;
    candidates[2] = "/Volumes/SystemRoot/tmp/f4-repro/.home/.darling/private/var/log/dserver.log";
    candidates[3] = p_home;
    candidates[4] = NULL;
    for (int i = 0; candidates[i] != NULL; i++) {
        fd = open(candidates[i], O_RDONLY);
        if (fd >= 0) { snprintf(path, sizeof path, "%s", candidates[i]); break; }
    }
    if (fd < 0) {
        printf("%s dserver.log not found (HOME=%s DARLING_PREFIX=%s)\n", tag,
               home != NULL ? home : "-", prefix != NULL ? prefix : "-");
        return;
    }
    printf("%s dserver.log path=%s\n", tag, path);
    off_t size = lseek(fd, 0, SEEK_END);
    off_t start = size > 6000 ? size - 6000 : 0;
    lseek(fd, start, SEEK_SET);
    char buf[6001];
    ssize_t n = read(fd, buf, 6000);
    close(fd);
    if (n < 0) n = 0;
    buf[n] = '\0';
    printf("%s dserver.log size=%lld tail(%zd):\n%s\n", tag, (long long)size, n, buf);
}

/* Scans a stuck child's stack for the darlingserver RPC call header it is waiting on:
 * dserver_rpc_callhdr_t = { number, pid, tid, architecture }, arm64 = 4. */
static void scan_pending_call(pid_t pid, unsigned long long sp) {
    if (sp == 0) return;
    char mem_path[64];
    snprintf(mem_path, sizeof mem_path, "/proc/%d/mem", (int)pid);
    int mem = open(mem_path, O_RDONLY);
    if (mem < 0) {
        printf("spawn_capture: timeout mem open errno=%d\n", errno);
        return;
    }
    unsigned long long start = (sp & ~0xfffull);
    unsigned long long from = start > 0x10000ull ? start - 0x10000ull : 0;
    unsigned long long to = start + 0x10000ull;
    unsigned char page[4096];
    int found = 0;
    (void)to;
    for (unsigned long long addr = from; addr < to + 0x10000ull && found < 8; addr += sizeof page) {
        ssize_t n = pread(mem, page, sizeof page, (off_t)addr);
        if (n < (ssize_t)sizeof(uint32_t)) continue;
        for (ssize_t off = 0; off + 16 <= n; off += 4) {
            uint32_t w[4];
            memcpy(w, page + off, 16);
            if (w[0] >= 1 && w[0] <= 512 &&
                (int32_t)w[1] == (int32_t)pid && (int32_t)w[2] == (int32_t)pid && w[3] == 4) {
                uint32_t body[8] = {0};
                ssize_t bn = pread(mem, body, sizeof body, (off_t)(addr + (unsigned long long)off + 16));
                printf("spawn_capture: timeout call-candidate addr=0x%llx number=%u body=%08x %08x %08x %08x %08x %08x %08x %08x n=%zd\n",
                       addr + (unsigned long long)off, w[0],
                       body[0], body[1], body[2], body[3], body[4], body[5], body[6], body[7], bn);
                if (w[0] == 42 && bn >= 16) {
                    /* mach_msg_overwrite: msg, option, send_size, rcv_size, rcv_name */
                    unsigned long long msg = ((unsigned long long)body[1] << 32) | body[0];
                    uint32_t mh[14] = {0};
                    ssize_t mn = pread(mem, mh, sizeof mh, (off_t)msg);
                    if (mn > 0) {
                        printf("spawn_capture: timeout mach-msg ptr=0x%llx bits=%08x size=%u remote=%08x local=%08x voucher=%08x id=%08x body=%08x %08x %08x %08x %08x %08x\n",
                               msg, mh[0], mh[1], mh[2], mh[3], mh[4], (uint32_t)mh[5],
                               mh[6], mh[7], mh[8], mh[9], mh[10], mh[11]);
                    } else {
                        printf("spawn_capture: timeout mach-msg ptr=0x%llx unreadable errno=%d\n", msg, errno);
                    }
                }
                found++;
            }
        }
    }
    close(mem);
    if (found == 0) printf("spawn_capture: timeout no call-candidate found (sp=0x%llx range=0x%llx..0x%llx)\n", sp, from, to);
}

/* Lists the visible host processes with their state and current syscall, to
 * see whether the guest daemons (launchd, darlingserver) are alive and where
 * they are blocked. Run once. */
static void dump_processes(const char *tag) {
    static int done = 0;
    if (done) return;
    done = 1;
    DIR *pd = opendir("/proc");
    if (pd == NULL) { printf("%s proc dir errno=%d\n", tag, errno); return; }
    struct dirent *de;
    int shown = 0;
    while ((de = readdir(pd)) != NULL && shown < 40) {
        int ok = 1;
        for (const char *c = de->d_name; *c; c++) if (*c < '0' || *c > '9') ok = 0;
        if (!ok) continue;
        char path[128], buf[512];
        snprintf(path, sizeof path, "/proc/%s/exe", de->d_name);
        ssize_t el = readlink(path, buf, sizeof buf - 1);
        if (el <= 0) continue;
        buf[el] = '\0';
        char statbuf[256] = "", sysbuf[256] = "";
        snprintf(path, sizeof path, "/proc/%s/stat", de->d_name);
        if (read_proc_file(path, statbuf, sizeof statbuf) > 0) {
            /* comm is in parentheses; state is the first field after it */
            char *rp = strrchr(statbuf, ')');
            if (rp != NULL && rp[1] == ' ') { char *q = rp + 2; char *sp = strchr(q, ' '); if (sp) *sp = '\0'; }
        }
        snprintf(path, sizeof path, "/proc/%s/syscall", de->d_name);
        if (read_proc_file(path, sysbuf, sizeof sysbuf) > 0) {
            char *nl = strchr(sysbuf, '\n'); if (nl) *nl = '\0';
        }
        char cmdbuf[256] = "";
        snprintf(path, sizeof path, "/proc/%s/cmdline", de->d_name);
        if (read_proc_file(path, cmdbuf, sizeof cmdbuf) > 0) {
            for (size_t i = 0; i < strlen(cmdbuf); i++) if (cmdbuf[i] == '\0') cmdbuf[i] = ' ';
        }
        printf("%s proc pid=%s exe=%s state=%.4s syscall=%.70s cmd=%.80s\n", tag, de->d_name, buf, statbuf, sysbuf, cmdbuf);
        shown++;
    }
    closedir(pd);
}

static void report_bin_sh(void) {
    int fd = open("/bin/sh", O_RDONLY);
    if (fd < 0) {
        printf("bin-sh: open errno=%d\n", errno);
        return;
    }
    unsigned char head[16] = {0};
    ssize_t n = read(fd, head, sizeof head);
    struct stat st;
    int sr = fstat(fd, &st);
    close(fd);
    printf("bin-sh: magic=%02x%02x%02x%02x bytes=%zd mode=%o size=%lld\n",
           head[0], head[1], head[2], head[3], n,
           sr == 0 ? (unsigned)(st.st_mode & 07777) : 0,
           sr == 0 ? (long long)st.st_size : -1LL);
}

static int child_list_mode(void) {
    int numbers[512];
    int count = list_fds("/dev/fd", numbers, 512);
    char text[4096];
    format_numbers(numbers, count < 0 ? 0 : count, text, sizeof text);
    printf("child-devfd=%s dense=%d\n", count < 0 ? "error" : text,
           count >= 0 && dense_from_zero(numbers, count));
    return 0;
}

/* Spawns argv[0] with POSIX_SPAWN_CLOEXEC_DEFAULT, stdout to a pipe; optional
 * extra file actions are prepared by the caller. Returns the child's exit
 * status (or -1000 - rc for a posix_spawn error) and captures the output. */
static int spawn_capture(const char *path, char *const argv[],
                         char *out, size_t cap, int *spawn_err) {
    int pipe_fds[2];
    if (pipe(pipe_fds) != 0) return -1;
    posix_spawn_file_actions_t actions;
    posix_spawnattr_t attributes;
    posix_spawn_file_actions_init(&actions);
    posix_spawnattr_init(&attributes);
    posix_spawn_file_actions_adddup2(&actions, pipe_fds[1], 1);
    posix_spawn_file_actions_addinherit_np(&actions, 0);
    posix_spawn_file_actions_addinherit_np(&actions, 2);
    posix_spawn_file_actions_addclose(&actions, pipe_fds[0]);
    posix_spawn_file_actions_addclose(&actions, pipe_fds[1]);
    posix_spawnattr_setflags(&attributes, POSIX_SPAWN_CLOEXEC_DEFAULT);
    pid_t pid = 0;
    int rc = posix_spawn(&pid, path, &actions, &attributes, argv, environ);
    printf("spawn_capture: path=%s pid=%d rc=%d\n", path, (int) pid, rc);
    posix_spawn_file_actions_destroy(&actions);
    posix_spawnattr_destroy(&attributes);
    close(pipe_fds[1]);
    if (spawn_err != NULL) *spawn_err = rc;
    if (rc == 0) {
        printf("spawn_capture: reading pid=%d\n", (int) pid);
    }
    if (rc != 0) {
        close(pipe_fds[0]);
        if (out != NULL && cap > 0) out[0] = '\0';
        return -1000 - rc;
    }
    size_t used = 0;
    bool timed_out = false;
    bool reaped = false;
    int reaped_status = 0;
    for (;;) {
        struct pollfd pfd;
        pfd.fd = pipe_fds[0];
        pfd.events = POLLIN;
        pfd.revents = 0;
        int wait_ms = 15000;
        int pr = poll(&pfd, 1, wait_ms);
        if (pr == 0 || (pr < 0 && errno != EINTR)) {
            if (pr == 0) {
                timed_out = true;
                int wn_status = 0;
                pid_t wr = waitpid(pid, &wn_status, WNOHANG);
                printf("spawn_capture: timeout pid=%d waitpid_wnohang=%d status=0x%x\n",
                       (int) pid, (int) wr, wn_status);
                if (wr == pid) { reaped = true; reaped_status = wn_status; }
                dump_dserver_log_tail("spawn_capture: timeout");
                dump_processes("spawn_capture: timeout");
                dump_child_state("spawn_capture: timeout", pid);
                int alive = (kill(pid, 0) == 0);
                printf("spawn_capture: timeout pid=%d alive=%d\n", (int) pid, alive);
                char fd_dir[64];
                snprintf(fd_dir, sizeof fd_dir, "/proc/%d/fd", (int) pid);
                DIR *cd = opendir(fd_dir);
                if (cd != NULL) {
                    struct dirent *ce;
                    while ((ce = readdir(cd)) != NULL) {
                        if (ce->d_name[0] == '.') continue;
                        char link_path[128], target[256];
                        snprintf(link_path, sizeof link_path, "/proc/%d/fd/%s", (int) pid, ce->d_name);
                        ssize_t tl = readlink(link_path, target, sizeof target - 1);
                        if (tl > 0) target[tl] = '\0';
                        printf("spawn_capture: timeout child-fd %s -> %s\n", ce->d_name, tl > 0 ? target : "?");
                    }
                    closedir(cd);
                }
                kill(pid, SIGKILL);
            }
            break;
        }
        if (pr < 0) continue;
        char chunk[1024];
        ssize_t got = read(pipe_fds[0], chunk, sizeof chunk);
        if (got <= 0) break;
        size_t room = cap - 1 - used;
        if (room > 0) {
            size_t take = (size_t)got < room ? (size_t)got : room;
            memcpy(out + used, chunk, take);
            used += take;
        }
    }
    close(pipe_fds[0]);
    printf("spawn_capture: eof pid=%d bytes=%zu%s\n", (int) pid, used, timed_out ? " (timeout)" : "");
    if (out != NULL && cap > 0) out[used] = '\0';
    int status = reaped_status;
    if (!reaped && waitpid(pid, &status, 0) < 0) return -1;
    if (timed_out) return -2;
    return WIFEXITED(status) ? WEXITSTATUS(status) : -(WTERMSIG(status) + 100);
}

static char *self_path(const char *argv0) {
    static char path[4096];
    /* Under Darling /proc/self/exe is the host mldr, not the guest binary:
     * argv[0] is the path the loader was given for this program. */
    if (argv0 != NULL && (argv0[0] == '/' || argv0[0] == '.')) {
        snprintf(path, sizeof path, "%s", argv0);
        if (access(path, X_OK) == 0) return path;
    }
    ssize_t len = readlink("/proc/self/exe", path, sizeof path - 1);
    if (len <= 0) return NULL;
    path[len] = '\0';
    char *cut = strchr(path, '#');
    if (cut != NULL) *cut = '\0';
    if (access(path, X_OK) != 0) return NULL;
    return path;
}

static const int guesses[] = {
    1000, 1001, 1002, 1003, 1023, 1024, 4096, 9999, 10239,
    10240, 10241, 10242, 12288, 16382, 16383, 16384, 20000, 32767,
};

static bool is_open_fd(int fd) {
    return fcntl(fd, F_GETFD) >= 0;
}

static void probe_lookup_guesses(void) {
    for (size_t i = 0; i < sizeof guesses / sizeof guesses[0]; i++) {
        int fd = guesses[i];
        errno = 0;
        int g = fcntl(fd, F_GETFD);
        int e1 = errno;
        errno = 0;
        int d = dup(fd);
        int e2 = errno;
        if (d >= 0) close(d);
        errno = 0;
        struct stat st;
        int s = fstat(fd, &st);
        int e4 = errno;
        char path[64];
        snprintf(path, sizeof path, "/dev/fd/%d", fd);
        errno = 0;
        int sp = stat(path, &st);
        int e5 = errno;
        errno = 0;
        int op = open(path, O_RDONLY);
        int e6 = errno;
        if (op >= 0) close(op);
        errno = 0;
        char link[256];
        ssize_t rl = readlink(path, link, sizeof link);
        int e7 = errno;
        char procpath[64];
        snprintf(procpath, sizeof procpath, "/proc/self/fd/%d", fd);
        errno = 0;
        int psp = stat(procpath, &st);
        int e8 = errno;
        bool ok = g == -1 && e1 == EBADF && d == -1 && e2 == EBADF &&
                  s == -1 && e4 == EBADF && sp == -1 && (e5 == ENOENT || e5 == EBADF) &&
                  op == -1 && (e6 == ENOENT || e6 == EBADF) &&
                  rl == -1 && (e7 == ENOENT || e7 == EBADF) &&
                  (psp == -1 && (e8 == ENOENT || e8 == EBADF));
        check(ok, "guess %d: F_GETFD=%d/%d dup=%d/%d fstat=%d/%d stat=%d/%d open=%d/%d readlink=%zd/%d procstat=%d/%d",
              fd, g, e1, d, e2, s, e4, sp, e5, op, e6, rl, e7, psp, e8);
    }
}

static void probe_close_guesses_in_child(void) {
    for (size_t i = 0; i < sizeof guesses / sizeof guesses[0]; i++) {
        int fd = guesses[i];
        pid_t pid = fork();
        if (pid < 0) {
            check(false, "close-guess fork failed errno=%d", errno);
            return;
        }
        if (pid == 0) {
            alarm(10);
            errno = 0;
            int r = close(fd);
            int e = errno;
            /* A close that reported success closed something the program does
             * not own. */
            _exit(r == -1 && e == EBADF ? 0 : 1);
        }
        int status = 0;
        if (waitpid(pid, &status, 0) < 0) {
            check(false, "close-guess waitpid failed errno=%d", errno);
            continue;
        }
        check(WIFEXITED(status) && WEXITSTATUS(status) == 0,
              "close-guess %d: %s (status %d)", fd,
              WIFEXITED(status) && WEXITSTATUS(status) == 0 ? "EBADF" : "not EBADF",
              WIFEXITED(status) ? WEXITSTATUS(status) : -(WTERMSIG(status)));
    }
}

/* poll() of the program's own descriptor space: an ignored slot (fd = -1) is
 * left alone (revents 0, not counted), and a guessed internal number is an
 * invalid descriptor (POLLNVAL, counted) as unreachable as it is for dup(). */
static void probe_poll_internal(void) {
    struct pollfd fds[3];
    memset(fds, 0, sizeof fds);
    fds[0].fd = -1;
    fds[0].events = POLLIN;
    fds[0].revents = 0x7777;
    fds[1].fd = -1;
    fds[1].events = POLLOUT;
    errno = 0;
    int r = poll(fds, 2, 0);
    check(r == 0 && fds[0].revents == 0 && fds[1].revents == 0,
          "poll: ignored entries (fd=-1) revents=0x%x,0x%x count=%d (want 0,0,0)",
          (unsigned)fds[0].revents, (unsigned)fds[1].revents, r);

    const int guesses_internal[] = { 1000, 1002, 10240, 16382, 16383 };
    for (size_t i = 0; i < sizeof guesses_internal / sizeof guesses_internal[0]; i++) {
        int internal = guesses_internal[i];
        memset(fds, 0, sizeof fds);
        fds[0].fd = internal;
        fds[0].events = POLLIN;
        errno = 0;
        r = poll(fds, 1, 0);
        check(r == 1 && fds[0].fd == internal && (fds[0].revents & POLLNVAL) != 0,
              "poll: internal %d revents=0x%x count=%d (want POLLNVAL only)",
              internal, (unsigned)fds[0].revents, r);
    }

    int pipe_fds[2];
    if (pipe(pipe_fds) == 0) {
        memset(fds, 0, sizeof fds);
        fds[0].fd = pipe_fds[0];
        fds[0].events = POLLIN;
        fds[1].fd = -1;
        fds[1].events = POLLIN;
        errno = 0;
        r = poll(fds, 2, 0);
        check(r == 0 && fds[0].revents == 0 && fds[1].revents == 0,
              "poll: empty pipe with ignored entry count=%d revents=0x%x,0x%x",
              r, (unsigned)fds[0].revents, (unsigned)fds[1].revents);
        close(pipe_fds[0]);
        close(pipe_fds[1]);
    }
}

static void probe_dupfd(void) {
    int sock = socket(AF_INET, SOCK_STREAM, 0);
    if (sock < 0) {
        check(false, "F_DUPFD: socket failed errno=%d", errno);
        return;
    }
    int low = -1;
    for (int fd = 0; fd < 256; fd++) {
        if (!is_open_fd(fd)) { low = fd; break; }
    }
    errno = 0;
    int r = fcntl(sock, F_DUPFD, 0);
    check(r >= 0 && r < INTERNAL_BASE && r == low,
          "F_DUPFD(min=0)=%d errno=%d (lowest free %d)", r, errno, low);
    if (r >= 0) close(r);

    int minimums[] = {3, 100, 1000};
    for (size_t i = 0; i < sizeof minimums / sizeof minimums[0]; i++) {
        errno = 0;
        int x = fcntl(sock, F_DUPFD, minimums[i]);
        bool ok = x >= minimums[i] && x < INTERNAL_BASE;
        check(ok, "F_DUPFD(min=%d)=%d errno=%d", minimums[i], x, errno);
        if (x >= 0) close(x);
        errno = 0;
        int y = fcntl(sock, F_DUPFD_CLOEXEC, minimums[i]);
        ok = y >= minimums[i] && y < INTERNAL_BASE;
        check(ok, "F_DUPFD_CLOEXEC(min=%d)=%d errno=%d", minimums[i], y, errno);
        if (y >= 0) close(y);
    }

    int highs[] = {OPEN_MAX_GUEST, OPEN_MAX_GUEST + 1, 12288, 16382, 16383, 16384, 20000};
    for (size_t i = 0; i < sizeof highs / sizeof highs[0]; i++) {
        errno = 0;
        int x = fcntl(sock, F_DUPFD, highs[i]);
        check(x == -1 && errno == EINVAL, "F_DUPFD(min=%d)=%d errno=%d (want EINVAL)",
              highs[i], x, errno);
        if (x >= 0) close(x);
        errno = 0;
        int y = fcntl(sock, F_DUPFD_CLOEXEC, highs[i]);
        check(y == -1 && errno == EINVAL, "F_DUPFD_CLOEXEC(min=%d)=%d errno=%d (want EINVAL)",
              highs[i], y, errno);
        if (y >= 0) close(y);
    }

    /* Fill a run of descriptors through F_DUPFD from a low minimum: every
     * number returned must stay inside the program's space and increase
     * densely, never an internal descriptor. */
    int opened[256];
    int n = 0;
    bool dense = true;
    int expect = -1;
    for (int i = 0; i < 128; i++) {
        errno = 0;
        int x = fcntl(sock, F_DUPFD_CLOEXEC, 0);
        if (x < 0 || x >= INTERNAL_BASE) {
            check(false, "F_DUPFD fill #%d returned %d errno=%d", i, x, errno);
            if (x >= 0) close(x);
            break;
        }
        if (expect < 0) expect = x;
        if (x != expect) dense = false;
        expect++;
        opened[n++] = x;
    }
    check(dense && n == 128, "F_DUPFD fill: %d descriptors dense=%d", n, dense);
    for (int i = 0; i < n; i++) close(opened[i]);
    close(sock);
}

static void probe_spawn(const char *self) {
    char *self_arg = (char *)self;
    if (self == NULL) {
        check(false, "spawn: self path unavailable (no /proc/self/exe)");
        return;
    }
    /* A fresh child sees the program's own descriptors, dense. */
    char out[4096];
    int spawn_err = 0;
    char mode_childlist[] = "childlist";
    char *argv[] = { self_arg, mode_childlist, NULL };
    int status = spawn_capture(self_arg, argv, out, sizeof out, &spawn_err);
    printf("spawn childlist: status=%d rc=%d out=%s", status, spawn_err, out);
    bool child_ok = status == 0 && strstr(out, "dense=1") != NULL &&
                    strstr(out, "1000") == NULL && strstr(out, "16382") == NULL &&
                    strstr(out, "16383") == NULL;
    check(child_ok, "spawn: fresh child /dev/fd is the program's own set (status %d)", status);

    /* The xsh test pattern: a non-close-on-exec socket must not be visible in
     * the spawned /bin/sh under POSIX_SPAWN_CLOEXEC_DEFAULT. */
    for (int round = 0; round < 5; round++) {
        int sock = socket(AF_INET, SOCK_STREAM, 0);
        if (sock < 0) { check(false, "spawn: socket errno=%d", errno); return; }
        fcntl(sock, F_SETFD, 0);
        char script[128];
        snprintf(script, sizeof script,
                 "if test -e /dev/fd/%d; then exit 7; else exit 0; fi", sock);
        char sh_name[] = "/bin/sh";
        char sh_dashc[] = "-c";
        char *sh_argv[] = { sh_name, sh_dashc, script, NULL };
        int sh_err = 0;
        int sh = spawn_capture("/bin/sh", sh_argv, out, sizeof out, &sh_err);
        check(sh == 0, "spawn round %d: /bin/sh sees /dev/fd/%d absent (exit %d rc=%d)",
              round, sock, sh, sh_err);
        close(sock);
    }

    /* File actions naming an internal-range descriptor must be rejected the
     * way macOS rejects numbers at or above OPEN_MAX. */
    int internal = INTERNAL_BASE;
    {
        posix_spawn_file_actions_t fa;
        posix_spawn_file_actions_init(&fa);
        errno = 0;
        int r = posix_spawn_file_actions_adddup2(&fa, internal, 1);
        check(r == EBADF, "spawn file action adddup2(%d, 1)=%d errno=%d (want EBADF)",
              internal, r, errno);
        posix_spawn_file_actions_destroy(&fa);
    }
    {
        posix_spawn_file_actions_t fa;
        posix_spawn_file_actions_init(&fa);
        errno = 0;
        int r = posix_spawn_file_actions_addclose(&fa, internal);
        check(r == EBADF, "spawn file action addclose(%d)=%d errno=%d (want EBADF)",
              internal, r, errno);
        posix_spawn_file_actions_destroy(&fa);
    }
    {
        posix_spawn_file_actions_t fa;
        posix_spawn_file_actions_init(&fa);
        errno = 0;
        int r = posix_spawn_file_actions_addinherit_np(&fa, internal);
        check(r == EBADF, "spawn file action addinherit(%d)=%d errno=%d (want EBADF)",
              internal, r, errno);
        posix_spawn_file_actions_destroy(&fa);
    }

    /* Valid file actions: inherit one socket, redirect stdout to a pipe,
     * close another descriptor; the child lists exactly those. */
    int keep = socket(AF_INET, SOCK_STREAM, 0);
    int close_me = socket(AF_INET, SOCK_STREAM, 0);
    int pipe_fds[2];
    if (keep < 0 || close_me < 0 || pipe(pipe_fds) != 0) {
        check(false, "spawn file actions setup failed errno=%d", errno);
        if (keep >= 0) close(keep);
        if (close_me >= 0) close(close_me);
        return;
    }
    posix_spawn_file_actions_t fa;
    posix_spawnattr_t at;
    posix_spawn_file_actions_init(&fa);
    posix_spawnattr_init(&at);
    int add_ok = 0;
    add_ok |= posix_spawn_file_actions_adddup2(&fa, pipe_fds[1], 1);
    add_ok |= posix_spawn_file_actions_addinherit_np(&fa, 0);
    add_ok |= posix_spawn_file_actions_addinherit_np(&fa, 2);
    add_ok |= posix_spawn_file_actions_addclose(&fa, pipe_fds[0]);
    add_ok |= posix_spawn_file_actions_addclose(&fa, pipe_fds[1]);
    add_ok |= posix_spawn_file_actions_addclose(&fa, close_me);
    add_ok |= posix_spawn_file_actions_addinherit_np(&fa, keep);
    posix_spawnattr_setflags(&at, POSIX_SPAWN_CLOEXEC_DEFAULT);
    pid_t pid = 0;
    errno = 0;
    int rc = posix_spawn(&pid, self_arg, &fa, &at, argv, environ);
    posix_spawn_file_actions_destroy(&fa);
    posix_spawnattr_destroy(&at);
    close(pipe_fds[1]);
    char got[2048];
    size_t used = 0;
    if (rc == 0) {
        for (;;) {
            ssize_t n = read(pipe_fds[0], got + used, sizeof got - 1 - used);
            if (n <= 0) break;
            used += (size_t)n;
            if (used >= sizeof got - 1) break;
        }
        got[used] = '\0';
        int st = 0;
        waitpid(pid, &st, 0);
        rc = WIFEXITED(st) ? WEXITSTATUS(st) : -(WTERMSIG(st) + 100);
    }
    close(pipe_fds[0]);
    printf("spawn file-actions: status=%d out=%s", rc, rc == 0 ? got : "\n");
    char needle[64];
    snprintf(needle, sizeof needle, "%d", keep);
    bool saw_keep = false, saw_closed = false;
    if (rc == 0) {
        const char *list = strstr(got, "child-devfd=");
        if (list != NULL) {
            char copy[2048];
            const char *nl = strchr(list, '\n');
            size_t len = nl ? (size_t)(nl - list) : strlen(list);
            if (len >= sizeof copy) len = sizeof copy - 1;
            memcpy(copy, list, len);
            copy[len] = '\0';
            char *save = NULL;
            for (char *tok = strtok_r(copy, "=,", &save); tok != NULL; tok = strtok_r(NULL, "=,", &save)) {
                int v = atoi(tok);
                if (v == keep) saw_keep = true;
                if (v == close_me || v == pipe_fds[0] || v == pipe_fds[1]) saw_closed = true;
            }
        }
    }
    check(add_ok == 0 && rc == 0 && saw_keep && !saw_closed,
          "spawn file actions: child keeps %d, closes the others (add=%d status=%d)",
          keep, add_ok, rc);
    close(keep);
    close(close_me);
}

/* The xsh flake: in a process with a dense descriptor table the lowest free
 * number is one Darling once placed an internal descriptor at (1000..1002);
 * the spawned /bin/sh then finds /dev/fd/<raw> through its own internal
 * descriptors. */
static void probe_spawn_high_raw(void) {
    int held[1200];
    int n = 0;
    for (;;) {
        int fd = dup(0);
        if (fd < 0) break;
        if (fd >= 1000) { close(fd); break; }
        held[n++] = fd;
    }
    int sock = socket(AF_INET, SOCK_STREAM, 0);
    printf("high-raw: held=%d sock=%d\n", n, sock);
    if (sock >= 1000) {
        fcntl(sock, F_SETFD, 0);
        char script[128];
        snprintf(script, sizeof script,
                 "if test -e /dev/fd/%d; then exit 7; else exit 0; fi", sock);
        char sh_name[] = "/bin/sh";
        char sh_dashc[] = "-c";
        char *sh_argv[] = { sh_name, sh_dashc, script, NULL };
        char out[256];
        int sh_err = 0;
        int st = spawn_capture(sh_name, sh_argv, out, sizeof out, &sh_err);
        check(st == 0, "high-raw: /bin/sh sees /dev/fd/%d absent (exit %d rc=%d)",
              sock, st, sh_err);
    } else {
        check(false, "high-raw: socket() did not land at 1000 (got %d)", sock);
    }
    if (sock >= 0) close(sock);
    for (int i = 0; i < n; i++) close(held[i]);
}

static void *thread_round(void *arg) {
    (void)arg;
    int s = socket(AF_INET, SOCK_STREAM, 0);
    if (s >= 0) {
        usleep(2000);
        close(s);
    }
    return NULL;
}

static void probe_threads(void) {
    int before[512], after[512];
    int n_before = list_fds("/dev/fd", before, 512);
    for (int round = 0; round < 8; round++) {
        pthread_t thread;
        if (pthread_create(&thread, NULL, thread_round, NULL) != 0) {
            check(false, "threads: pthread_create #%d failed", round);
            return;
        }
        pthread_join(thread, NULL);
    }
    int n_after = list_fds("/dev/fd", after, 512);
    check(n_before >= 0 && n_after == n_before,
          "threads: /dev/fd count before=%d after=%d", n_before, n_after);
}

static int close_loop_child(void) {
    alarm(20);
    int dt = getdtablesize();
    if (dt > 16384) dt = 16384;
    for (int fd = 3; fd < dt; fd++) close(fd);
    pthread_t thread;
    int pthread_ok = pthread_create(&thread, NULL, thread_round, NULL) == 0;
    if (pthread_ok) pthread_join(thread, NULL);
    char sh_name[] = "/bin/sh";
    char sh_dashc[] = "-c";
    char sh_exit[] = "exit 0";
    char *argv[] = { sh_name, sh_dashc, sh_exit, NULL };
    char out[128];
    int err = 0;
    int status = spawn_capture("/bin/sh", argv, out, sizeof out, &err);
    printf("close-loop-child: pthread=%d spawn=%d rc=%d\n", pthread_ok, status, err);
    fflush(stdout);
    return (pthread_ok && status == 0) ? 0 : 1;
}

static void probe_close_loop(void) {
    pid_t pid = fork();
    if (pid < 0) {
        check(false, "close-loop: fork failed errno=%d", errno);
        return;
    }
    if (pid == 0) _exit(close_loop_child());
    int status = 0;
    if (waitpid(pid, &status, 0) < 0) {
        check(false, "close-loop: waitpid failed errno=%d", errno);
        return;
    }
    check(WIFEXITED(status) && WEXITSTATUS(status) == 0,
          "close-loop: thread and spawn still work after closing 3..getdtablesize() (status %d)",
          WIFEXITED(status) ? WEXITSTATUS(status) : -(WTERMSIG(status)));
}

int main(int argc, char **argv) {
    setvbuf(stdout, NULL, _IONBF, 0);
    if (argc >= 2 && strcmp(argv[1], "childlist") == 0) {
        return child_list_mode();
    }

    struct rlimit rl;
    getrlimit(RLIMIT_NOFILE, &rl);
    printf("limits: rlimit_nofile_cur=%llu max=%llu getdtablesize=%d\n",
           (unsigned long long)rl.rlim_cur, (unsigned long long)rl.rlim_max, getdtablesize());

    int numbers[512];
    int count = list_fds("/dev/fd", numbers, 512);
    char text[4096];
    format_numbers(numbers, count < 0 ? 0 : count, text, sizeof text);
    printf("listing startup /dev/fd=%s\n", count < 0 ? "error" : text);
    for (int i = 0; i < count; i++) {
        char path[64];
        snprintf(path, sizeof path, "/dev/fd/%d", numbers[i]);
        char target[256];
        ssize_t len = readlink(path, target, sizeof target - 1);
        if (len < 0) {
            printf("startup-fd %d target error errno=%d\n", numbers[i], errno);
        } else {
            target[len] = '\0';
            printf("startup-fd %d -> %s\n", numbers[i], target);
        }
    }
    bool has_internal = false;
    for (int i = 0; i < count; i++) {
        if (numbers[i] >= INTERNAL_BASE) has_internal = true;
    }
    check(count >= 0 && dense_from_zero(numbers, count) && !has_internal,
          "startup /dev/fd is dense 0..%d and has no internal descriptor (%s)",
          count - 1, count < 0 ? "error" : (has_internal ? "internal present" : "dense"));
    printf("listing startup /proc/self/fd:\n");
    print_listing("startup", "/proc/self/fd");
    int proc_numbers[512];
    int proc_count = list_fds("/proc/self/fd", proc_numbers, 512);
    if (proc_count >= 0) {
        char proc_text[4096];
        format_numbers(proc_numbers, proc_count, proc_text, sizeof proc_text);
        check(proc_count == count && memcmp(proc_numbers, numbers, (size_t)count * sizeof(int)) == 0,
              "startup /proc/self/fd equals /dev/fd (proc %d vs dev %d)", proc_count, count);
    } else {
        printf("SKIP: /proc/self/fd not available (errno=%d)\n", errno);
    }

    probe_lookup_guesses();
    probe_close_guesses_in_child();
    probe_poll_internal();
    probe_dupfd();

    /* Listing still dense after the allocation probes (they close what they
     * opened). */
    int after_count = list_fds("/dev/fd", numbers, 512);
    check(after_count >= 0 && dense_from_zero(numbers, after_count),
          "after allocation probes /dev/fd is dense 0..%d", after_count - 1);

    report_bin_sh();
    char *self = self_path(argv[0]);
    printf("self=%s\n", self != NULL ? self : "(unresolved)");
    probe_spawn(self != NULL ? self : argv[0]);
    probe_spawn_high_raw();
    probe_threads();
    probe_close_loop();

    printf("failures=%d\n", failures);
    return failures > 120 ? 120 : failures;
}
