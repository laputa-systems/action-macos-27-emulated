/* SIGPIPE disposition under concurrent spawn, as xsh does it:
 * signal(SIGPIPE, SIG_IGN), then one thread spawns children while the main
 * thread writes to a pipe with no reader. The write must return EPIPE; the
 * process must survive and SIGPIPE must stay ignored in sigaction.
 * argv[1] selects the spawner: plain (no attrs), def (POSIX_SPAWN_SETSIGDEF),
 * mask (POSIX_SPAWN_SETSIGMASK), both, or fork (plain fork+_exit). */
#include <errno.h>
#include <pthread.h>
#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

extern char **environ;

static volatile int stop_spin = 0;
static int spipe[2] = { -1, -1 };
static const char *spawn_mode = "both";

static const char *disposition(void) {
    struct sigaction sa;
    if (sigaction(SIGPIPE, NULL, &sa) != 0) return "error";
    if (sa.sa_handler == SIG_IGN) return "ignore";
    if (sa.sa_handler == SIG_DFL) return "default";
    return "handler";
}

static void *spawner(void *unused) {
    (void)unused;
    posix_spawnattr_t attr;
    sigset_t defaults, mask;
    sigemptyset(&defaults);
    for (int s = 1; s < 32; s++) {
        sigaddset(&defaults, s);
    }
    sigemptyset(&mask);
    for (int i = 0; i < 120 && !stop_spin; i++) {
        if (strcmp(spawn_mode, "fork") == 0 || strcmp(spawn_mode, "forkdef") == 0) {
            pid_t pid = fork();
            if (pid == 0) {
                if (strcmp(spawn_mode, "forkdef") == 0) {
                    struct sigaction dfl;
                    memset(&dfl, 0, sizeof(dfl));
                    dfl.sa_handler = SIG_DFL;
                    sigemptyset(&dfl.sa_mask);
                    sigaction(SIGPIPE, &dfl, NULL);
                    signal(SIGPIPE, SIG_DFL);
                }
                _exit(0);
            }
            if (pid > 0) {
                int status = 0;
                while (waitpid(pid, &status, 0) < 0 && errno == EINTR) {}
            }
            continue;
        }
        posix_spawnattr_init(&attr);
        short flags = 0;
        if (strcmp(spawn_mode, "def") == 0 || strcmp(spawn_mode, "both") == 0) {
            posix_spawnattr_setsigdefault(&attr, &defaults);
            flags |= POSIX_SPAWN_SETSIGDEF;
        }
        if (strcmp(spawn_mode, "defpipe") == 0) {
            sigset_t onlypipe;
            sigemptyset(&onlypipe);
            sigaddset(&onlypipe, SIGPIPE);
            posix_spawnattr_setsigdefault(&attr, &onlypipe);
            flags |= POSIX_SPAWN_SETSIGDEF;
        }
        if (strcmp(spawn_mode, "mask") == 0 || strcmp(spawn_mode, "both") == 0) {
            posix_spawnattr_setsigmask(&attr, &mask);
            flags |= POSIX_SPAWN_SETSIGMASK;
        }
        posix_spawnattr_setflags(&attr, flags);
        pid_t pid = 0;
        char *argv[] = { "sh", "-c", "exec 0<&-; exit 0", NULL };
        int rc = posix_spawn(&pid, "/bin/sh", NULL, strcmp(spawn_mode, "plain") == 0 ? NULL : &attr, argv, environ);
        posix_spawnattr_destroy(&attr);
        if (rc == 0 && pid > 0) {
            int status = 0;
            while (waitpid(pid, &status, 0) < 0 && errno == EINTR) {}
        }
    }
    return NULL;
}

int main(int argc, char **argv) {
    if (argc > 1) spawn_mode = argv[1];
    printf("sigspawn start mode=%s pid=%d disposition=%s\n", spawn_mode, (int)getpid(), disposition());
    fflush(stdout);
    if (signal(SIGPIPE, SIG_IGN) == SIG_ERR) {
        perror("signal");
        return 80;
    }
    printf("after signal(SIG_IGN): disposition=%s\n", disposition());
    fflush(stdout);
    if (pipe(spipe) != 0) {
        perror("pipe");
        return 81;
    }
    close(spipe[0]);
    pthread_t th;
    if (pthread_create(&th, NULL, spawner, NULL) != 0) {
        perror("pthread_create");
        return 82;
    }
    int epipe = 0, other = 0, unexpected_disposition = 0;
    const char *first_other = "";
    for (int i = 0; i < 6000; i++) {
        if (strcmp(disposition(), "ignore") != 0) {
            unexpected_disposition++;
        }
        ssize_t n = write(spipe[1], "x", 1);
        if (n < 0 && errno == EPIPE) {
            epipe++;
        } else {
            other++;
            if (first_other[0] == '\0') first_other = n < 0 ? strerror(errno) : "wrote";
        }
        if (i % 100 == 0) sched_yield();
    }
    stop_spin = 1;
    pthread_join(th, NULL);
    close(spipe[1]);
    printf("sigspawn done mode=%s epipe=%d other=%d unexpected_disposition=%d first_other=%s disposition=%s\n",
           spawn_mode, epipe, other, unexpected_disposition, first_other, disposition());
    fflush(stdout);
    return (other == 0 && unexpected_disposition == 0) ? 0 : 1;
}
