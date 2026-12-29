/* Host-side sampler for the xsht cancellation reproducer (Linux runner).
 *
 * usage: host_sampler <output-file> [interval-ms] [max-seconds]
 *
 * Darling guest processes are Linux processes, so the host /proc shows the
 * guest process tree, per-thread states (R/S/D/T/Z), wchan, syscall numbers,
 * open descriptors and signal masks while a guest scenario runs. Each sample
 * lists every host process on one line and adds the thread, signal, syscall
 * and descriptor detail for processes of the Darling runtime and the staged
 * guest binaries. Writes until SIGTERM/SIGINT or max-seconds.
 */
#define _POSIX_C_SOURCE 200809L
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

static volatile sig_atomic_t stop_requested = 0;

static void on_signal(int sig) {
    (void)sig;
    stop_requested = 1;
}

static long long now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (long long)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}

static ssize_t read_raw(const char *path, char *buf, size_t cap) {
    int fd = open(path, O_RDONLY);
    if (fd < 0) return -1;
    ssize_t total = 0;
    while ((size_t)total + 1 < cap) {
        ssize_t n = read(fd, buf + total, cap - 1 - (size_t)total);
        if (n <= 0) break;
        total += n;
    }
    close(fd);
    buf[total] = 0;
    return total;
}

static void read_trimmed(const char *path, char *buf, size_t cap) {
    ssize_t n = read_raw(path, buf, cap);
    if (n < 0) {
        snprintf(buf, cap, "<%s>", strerror(errno));
        return;
    }
    while (n > 0 && (buf[n - 1] == '\n' || buf[n - 1] == '\r' || buf[n - 1] == ' ')) buf[--n] = 0;
    if (n == 0) snprintf(buf, cap, "-");
}

static void read_cmdline(pid_t pid, char *buf, size_t cap) {
    char path[64];
    snprintf(path, sizeof path, "/proc/%d/cmdline", (int)pid);
    ssize_t n = read_raw(path, buf, cap);
    if (n <= 0) {
        buf[0] = 0;
        return;
    }
    for (ssize_t i = 0; i < n - 1; i++) {
        if (buf[i] == 0) buf[i] = ' ';
    }
    buf[n] = 0;
    while (n > 0 && buf[n - 1] == ' ') buf[--n] = 0;
}

static int interesting(const char *comm, const char *args) {
    static const char *comms[] = {"mldr", "xsht", "xsh", "probe_session", "repro_shim", "darling", "darlingserver", "launchd", NULL};
    for (int i = 0; comms[i]; i++) {
        if (strcmp(comm, comms[i]) == 0) return 1;
    }
    static const char *markers[] = {"/opt/darling", "/Volumes/SystemRoot", "loader.py", "darlingserver", "xsht", "probe_session", "repro_shim", NULL};
    for (int i = 0; markers[i]; i++) {
        if (strstr(args, markers[i])) return 1;
    }
    return 0;
}

static void status_fields(pid_t pid, char *out, size_t cap) {
    char path[64], buf[8192];
    snprintf(path, sizeof path, "/proc/%d/status", (int)pid);
    ssize_t n = read_raw(path, buf, cap < sizeof buf ? cap : sizeof buf);
    if (n < 0) {
        snprintf(out, cap, "<%s>", strerror(errno));
        return;
    }
    out[0] = 0;
    size_t used = 0;
    char *save = NULL;
    for (char *line = strtok_r(buf, "\n", &save); line; line = strtok_r(NULL, "\n", &save)) {
        if (strncmp(line, "State:", 6) == 0 || strncmp(line, "Threads:", 8) == 0 ||
            strncmp(line, "SigPnd:", 7) == 0 || strncmp(line, "ShdPnd:", 7) == 0 ||
            strncmp(line, "SigBlk:", 7) == 0 || strncmp(line, "SigIgn:", 7) == 0 ||
            strncmp(line, "SigCgt:", 7) == 0 || strncmp(line, "SigQ:", 5) == 0) {
            int w = snprintf(out + used, cap > used ? cap - used : 0, "%s | ", line);
            if (w < 0 || (size_t)w >= cap - used) break;
            used += (size_t)w;
        }
    }
}

static void dump_detail(FILE *f, pid_t pid) {
    char path[96], comm[128], wchan[128], syscall_buf[256], buf[512];
    char status[2048];
    status_fields(pid, status, sizeof status);
    fprintf(f, "  D pid=%d %s\n", (int)pid, status);
    snprintf(path, sizeof path, "/proc/%d/wchan", (int)pid);
    read_trimmed(path, wchan, sizeof wchan);
    snprintf(path, sizeof path, "/proc/%d/syscall", (int)pid);
    read_trimmed(path, syscall_buf, sizeof syscall_buf);
    fprintf(f, "    S wchan=%s syscall=%s\n", wchan, syscall_buf);

    snprintf(path, sizeof path, "/proc/%d/task", (int)pid);
    DIR *tasks = opendir(path);
    if (tasks) {
        struct dirent *te;
        while ((te = readdir(tasks)) != NULL) {
            if (te->d_name[0] < '0' || te->d_name[0] > '9') continue;
            long tid = strtol(te->d_name, NULL, 10);
            snprintf(comm, sizeof comm, "-");
            snprintf(path, sizeof path, "/proc/%d/task/%ld/comm", (int)pid, tid);
            read_trimmed(path, comm, sizeof comm);
            snprintf(path, sizeof path, "/proc/%d/task/%ld/stat", (int)pid, tid);
            char statbuf[600];
            read_trimmed(path, statbuf, sizeof statbuf);
            char state = '?';
            char *rp = strrchr(statbuf, ')');
            if (rp && rp[1] == ' ' && rp[2]) state = rp[2];
            snprintf(path, sizeof path, "/proc/%d/task/%ld/wchan", (int)pid, tid);
            read_trimmed(path, wchan, sizeof wchan);
            snprintf(path, sizeof path, "/proc/%d/task/%ld/syscall", (int)pid, tid);
            read_trimmed(path, syscall_buf, sizeof syscall_buf);
            char extra[128] = "";
            char *rp2 = strrchr(statbuf, ')');
            if (rp2 && rp2[1] == ' ') {
                /* after ") " the stat fields are state ppid pgrp session ... */
                int field = 0;
                char *tok = strtok(rp2 + 2, " ");
                char ppid[16] = "?", pgrp[16] = "?", sess[16] = "?";
                while (tok) {
                    field++;
                    if (field == 2) snprintf(ppid, sizeof ppid, "%s", tok);
                    if (field == 3) snprintf(pgrp, sizeof pgrp, "%s", tok);
                    if (field == 4) snprintf(sess, sizeof sess, "%s", tok);
                    if (field >= 4) break;
                    tok = strtok(NULL, " ");
                }
                snprintf(extra, sizeof extra, " ppid=%s pgid=%s sid=%s", ppid, pgrp, sess);
            }
            (void)buf;
            fprintf(f, "    T tid=%ld comm=%s state=%c%s wchan=%s syscall=%s\n", tid, comm, state, extra, wchan, syscall_buf);
        }
        closedir(tasks);
    }

    snprintf(path, sizeof path, "/proc/%d/fd", (int)pid);
    DIR *fds = opendir(path);
    if (fds) {
        struct dirent *de;
        fprintf(f, "    F");
        while ((de = readdir(fds)) != NULL) {
            if (de->d_name[0] < '0' || de->d_name[0] > '9') continue;
            char linkpath[96], target[256];
            snprintf(linkpath, sizeof linkpath, "/proc/%d/fd/%s", (int)pid, de->d_name);
            ssize_t n = readlink(linkpath, target, sizeof target - 1);
            if (n < 0) snprintf(target, sizeof target, "<%s>", strerror(errno));
            else target[n] = 0;
            fprintf(f, " %s->%s", de->d_name, target);
        }
        fprintf(f, "\n");
        closedir(fds);
    }
}

static void sample(FILE *f, int number) {
    fprintf(f, "=== t=%lld sample=%d\n", now_ms(), number);
    DIR *proc = opendir("/proc");
    if (!proc) {
        fprintf(f, "proc unreadable: %s\n", strerror(errno));
        fflush(f);
        return;
    }
    struct dirent *de;
    while ((de = readdir(proc)) != NULL) {
        if (de->d_name[0] < '0' || de->d_name[0] > '9') continue;
        pid_t pid = (pid_t)strtol(de->d_name, NULL, 10);
        char path[96];
        char statbuf[1024], comm[128], args[1024];
        snprintf(path, sizeof path, "/proc/%d/stat", (int)pid);
        read_trimmed(path, statbuf, sizeof statbuf);
        char state = '?';
        char ppid[16] = "?", pgid[16] = "?", sid[16] = "?", threads[16] = "?";
        char *rp = strrchr(statbuf, ')');
        if (rp && rp[1] == ' ') {
            state = rp[2];
            int field = 0;
            char *tok = strtok(rp + 4, " ");
            while (tok) {
                field++;
                if (field == 1) snprintf(ppid, sizeof ppid, "%s", tok);
                if (field == 2) snprintf(pgid, sizeof pgid, "%s", tok);
                if (field == 3) snprintf(sid, sizeof sid, "%s", tok);
                if (field == 17) snprintf(threads, sizeof threads, "%s", tok);
                if (field >= 17) break;
                tok = strtok(NULL, " ");
            }
        }
        snprintf(path, sizeof path, "/proc/%d/comm", (int)pid);
        read_trimmed(path, comm, sizeof comm);
        read_cmdline(pid, args, sizeof args);
        fprintf(f, "R pid=%d ppid=%s pgid=%s sid=%s state=%c threads=%s comm=%s args=%s\n",
                (int)pid, ppid, pgid, sid, state, threads, comm, args);
        if (interesting(comm, args)) dump_detail(f, pid);
    }
    closedir(proc);
    fflush(f);
}

int main(int argc, char **argv) {
    if (argc < 2) {
        fprintf(stderr, "usage: host_sampler <output-file> [interval-ms] [max-seconds]\n");
        return 64;
    }
    const char *out = argv[1];
    int interval_ms = argc > 2 ? atoi(argv[2]) : 500;
    int max_seconds = argc > 3 ? atoi(argv[3]) : 600;
    if (interval_ms < 50) interval_ms = 50;
    if (max_seconds < 1) max_seconds = 1;
    struct sigaction sa;
    memset(&sa, 0, sizeof sa);
    sa.sa_handler = on_signal;
    sigemptyset(&sa.sa_mask);
    sigaction(SIGTERM, &sa, NULL);
    sigaction(SIGINT, &sa, NULL);
    FILE *f = fopen(out, "a");
    if (!f) {
        fprintf(stderr, "cannot open %s: %s\n", out, strerror(errno));
        return 1;
    }
    fprintf(f, "# host_sampler pid=%d interval_ms=%d max_seconds=%d\n", (int)getpid(), interval_ms, max_seconds);
    fflush(f);
    long long start = now_ms();
    long long deadline = start + (long long)max_seconds * 1000;
    int number = 0;
    while (!stop_requested && now_ms() < deadline) {
        sample(f, number++);
        for (int waited = 0; waited < interval_ms && !stop_requested; waited += 25) {
            struct timespec ts = {0, 25 * 1000 * 1000L};
            nanosleep(&ts, NULL);
        }
    }
    fprintf(f, "=== end samples=%d elapsed_ms=%lld\n", number, now_ms() - start);
    fflush(f);
    fclose(f);
    return 0;
}
