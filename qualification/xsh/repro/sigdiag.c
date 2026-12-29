/* Diagnostics for SIGPIPE becoming fatal while posix_spawn runs with
 * POSIX_SPAWN_SETSIGDEF for SIGPIPE. Reports the sigaction view of SIGPIPE and
 * the guest /proc/self/status signal masks (the host dispositions and pending
 * sets) from a watcher thread, and writes to a readerless pipe only after a
 * number of spawns completed (mode "latewrite") or not at all ("nowrite").
 * argv[1]: nowrite | latewrite | defpipe */
#include <errno.h>
#include <pthread.h>
#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>
#include <dlfcn.h>

extern char **environ;

static const char *mode = "nowrite";
static volatile int stop_spawn = 0;
static volatile int spawns_done = 0;
static volatile int watcher_stop = 0;
static volatile unsigned long probe_var = 0;
static int spipe[2] = { -1, -1 };

static const char *disposition(void) {
    struct sigaction sa;
    if (sigaction(SIGPIPE, NULL, &sa) != 0) return "error";
    if (sa.sa_handler == SIG_IGN) return "ignore";
    if (sa.sa_handler == SIG_DFL) return "default";
    return "handler";
}

static void **sig_handlers_ptr(void) {
    return (void **)dlsym(RTLD_DEFAULT, "sig_handlers");
}

static void read_status(char *out, size_t outlen) {
    FILE *f = fopen("/proc/self/status", "r");
    if (f == NULL) {
        snprintf(out, outlen, "open-failed(%s)", strerror(errno));
        return;
    }
    char line[512];
    char pnd[64] = "?", shd[64] = "?", blk[64] = "?", ign[64] = "?", cgt[64] = "?";
    while (fgets(line, sizeof line, f) != NULL) {
        char *dst = NULL;
        size_t n = 0;
        if (strncmp(line, "SigPnd:", 7) == 0) { dst = pnd; n = sizeof pnd; }
        else if (strncmp(line, "ShdPnd:", 7) == 0) { dst = shd; n = sizeof shd; }
        else if (strncmp(line, "SigBlk:", 7) == 0) { dst = blk; n = sizeof blk; }
        else if (strncmp(line, "SigIgn:", 7) == 0) { dst = ign; n = sizeof ign; }
        else if (strncmp(line, "SigCgt:", 7) == 0) { dst = cgt; n = sizeof cgt; }
        if (dst != NULL) {
            char *v = line + 7;
            while (*v == ' ' || *v == '\t') v++;
            size_t len = strlen(v);
            while (len > 0 && (v[len - 1] == '\n' || v[len - 1] == ' ')) len--;
            if (len >= n) len = n - 1;
            memcpy(dst, v, len);
            dst[len] = '\0';
        }
    }
    fclose(f);
    void **sigh = sig_handlers_ptr();
    snprintf(out, outlen, "disp=%s gh=%p Pnd=%s Shd=%s Blk=%s Ign=%s Cgt=%s", disposition(),
        sigh ? sigh[13] : NULL, pnd, shd, blk, ign, cgt);
}

static void report(const char *tag) {
    char buf[512];
    read_status(buf, sizeof buf);
    fprintf(stderr, "STATUS %s %s\n", tag, buf);
    fflush(stderr);
}

static void *watcher(void *unused) {
    (void)unused;
    char last[512] = "";
    char buf[512];
    int i = 0;
    while (!watcher_stop) {
        read_status(buf, sizeof buf);
        if (strcmp(buf, last) != 0) {
            fprintf(stderr, "WATCH i=%d spawns=%d %s\n", i, spawns_done, buf);
            fflush(stderr);
            strcpy(last, buf);
        }
        if (i % 2000 == 0) {
            fprintf(stderr, "WATCH-TICK i=%d spawns=%d %s\n", i, spawns_done, buf);
            fflush(stderr);
        }
        usleep(1000);
        i++;
    }
    return NULL;
}

static void *spawner(void *unused) {
    (void)unused;
    for (int i = 0; i < 400 && !stop_spawn; i++) {
        posix_spawnattr_t attr;
        sigset_t onlypipe;
        sigemptyset(&onlypipe);
        sigaddset(&onlypipe, SIGPIPE);
        posix_spawnattr_init(&attr);
        posix_spawnattr_setsigdefault(&attr, &onlypipe);
        posix_spawnattr_setflags(&attr, POSIX_SPAWN_SETSIGDEF);
        pid_t pid = 0;
        char *argv[] = { "sh", "-c", "exec 0<&-; exit 0", NULL };
        int rc = posix_spawn(&pid, "/bin/sh", NULL, &attr, argv, environ);
        posix_spawnattr_destroy(&attr);
        if (rc == 0 && pid > 0) {
            int status = 0;
            while (waitpid(pid, &status, 0) < 0 && errno == EINTR) {}
        } else if (spawns_done < 3) {
            fprintf(stderr, "SPAWN-ERROR i=%d rc=%d\n", i, rc);
            fflush(stderr);
        }
        spawns_done = i + 1;
    }
    return NULL;
}

int main(int argc, char **argv) {
    if (argc > 1) mode = argv[1];
    printf("sigdiag start mode=%s pid=%d\n", mode, (int)getpid());
    fflush(stdout);
    report("start");
    fprintf(stderr, "SYM sig_handlers=%p\n", (void *)sig_handlers_ptr());
    fflush(stderr);
    if (signal(SIGPIPE, SIG_IGN) == SIG_ERR) {
        perror("signal");
        return 80;
    }
    report("after-ign");
    if (pipe(spipe) != 0) {
        perror("pipe");
        return 81;
    }
    close(spipe[0]);

    pthread_t watch_thread;
    if (pthread_create(&watch_thread, NULL, watcher, NULL) != 0) {
        perror("pthread_create watcher");
        return 82;
    }

    if (strcmp(mode, "cow") == 0) {
        pid_t pid = fork();
        if (pid == 0) {
            usleep(50000);
            probe_var = 0x1234;
            void **sigh = sig_handlers_ptr();
            if (sigh) sigh[13] = NULL;
            usleep(150000);
            _exit(0);
        }
        unsigned long seen_var = 0;
        void **sigh = sig_handlers_ptr();
        void *seen_gh = sigh ? sigh[13] : NULL;
        for (int i = 0; i < 300; i++) {
            if (probe_var != seen_var) {
                seen_var = probe_var;
                fprintf(stderr, "COW-CHANGE i=%d probe_var=%lx\n", i, seen_var);
                fflush(stderr);
            }
            if (sigh) {
                void *gh = sigh[13];
                if (gh != seen_gh) {
                    seen_gh = gh;
                    fprintf(stderr, "COW-CHANGE i=%d sig_handlers13=%p disp=%s\n", i, gh, disposition());
                    fflush(stderr);
                }
            }
            usleep(1000);
        }
        int st = 0;
        waitpid(pid, &st, 0);
        printf("sigdiag cow survived probe_var=%lx gh=%p disp=%s\n", probe_var, sigh ? sigh[13] : NULL, disposition());
        fflush(stdout);
        return 0;
    }

    if (strcmp(mode, "directwatch") == 0) {
        posix_spawnattr_t attr;
        sigset_t onlypipe;
        sigemptyset(&onlypipe);
        sigaddset(&onlypipe, SIGPIPE);
        posix_spawnattr_init(&attr);
        posix_spawnattr_setsigdefault(&attr, &onlypipe);
        posix_spawnattr_setflags(&attr, POSIX_SPAWN_SETSIGDEF);
        pid_t pid = 0;
        char *argv[] = { "sh", "-c", "exec 0<&-; exit 0", NULL };
        fprintf(stderr, "SPAWN-BEGIN\n");
        fflush(stderr);
        int rc = posix_spawn(&pid, "/bin/sh", NULL, &attr, argv, environ);
        posix_spawnattr_destroy(&attr);
        fprintf(stderr, "SPAWN-RETURNED rc=%d pid=%d\n", rc, (int)pid);
        fflush(stderr);
        if (rc == 0 && pid > 0) {
            int st = 0;
            while (waitpid(pid, &st, 0) < 0 && errno == EINTR) {}
        }
        usleep(50000);
        watcher_stop = 1;
        printf("sigdiag directwatch survived rc=%d\n", rc);
        fflush(stdout);
        return 0;
    }

    if (strcmp(mode, "nowrite") == 0) {
        pthread_t spawn_thread;
        if (pthread_create(&spawn_thread, NULL, spawner, NULL) != 0) {
            perror("pthread_create spawner");
            return 83;
        }
        for (int t = 0; t < 10000 && spawns_done < 150; t++) {
            usleep(1000);
        }
        report("nowrite-end");
        stop_spawn = 1;
        watcher_stop = 1;
        printf("sigdiag nowrite survived spawns=%d\n", spawns_done);
        fflush(stdout);
        return 0;
    }

    pthread_t spawn_thread;
    if (pthread_create(&spawn_thread, NULL, spawner, NULL) != 0) {
        perror("pthread_create spawner");
        return 83;
    }

    if (strcmp(mode, "latewrite") == 0) {
        for (int t = 0; t < 10000 && spawns_done < 120; t++) {
            usleep(1000);
        }
        report("pre-write");
        fprintf(stderr, "LATEWRITE about to write spawns=%d\n", spawns_done);
        fflush(stderr);
        ssize_t n = write(spipe[1], "x", 1);
        int err = errno;
        fprintf(stderr, "LATEWRITE write returned n=%zd errno=%d\n", n, err);
        fflush(stderr);
        report("post-write");
        for (int i = 0; i < 200; i++) {
            write(spipe[1], "x", 1);
        }
        report("post-loop");
        stop_spawn = 1;
        watcher_stop = 1;
        printf("sigdiag latewrite survived spawns=%d\n", spawns_done);
        fflush(stdout);
        return 0;
    }

    int epipe = 0, other = 0, unexpected = 0;
    for (int i = 0; i < 4000; i++) {
        if (strcmp(disposition(), "ignore") != 0) {
            unexpected++;
            fprintf(stderr, "DISPOSITION-CHANGED i=%d disp=%s\n", i, disposition());
            fflush(stderr);
        }
        ssize_t n = write(spipe[1], "x", 1);
        if (n < 0 && errno == EPIPE) {
            epipe++;
        } else {
            other++;
        }
    }
    stop_spawn = 1;
    watcher_stop = 1;
    report("defpipe-end");
    printf("sigdiag defpipe epipe=%d other=%d unexpected=%d spawns=%d\n", epipe, other, unexpected, spawns_done);
    fflush(stdout);
    return 0;
}
