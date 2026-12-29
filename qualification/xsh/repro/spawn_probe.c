/* Deterministic guest probe: posix_spawn latency and parent-side waits.
 *
 * On macOS XNU, posix_spawn returns once the new image is activated. In
 * Darling the parent additionally waits in fork() for the child's
 * darlingserver check-in (an unbounded read of a per-fork sync pipe) and then
 * in wait_for_exec_checkin() for the new image's exec check-in (a polling
 * loop bounded at 10 s). Neither wait observes a cancellation request, so an
 * XSH test that times out while one of its run.capture spawns is in flight
 * cannot unwind within xsht's 6 s cancellation grace when the wait is longer
 * than that; xsht then reports
 *   native test thread remains running after 6s of cancellation
 * and halts the run.
 *
 * This probe spawns the verification xsht binary with posix_spawn in rounds
 * (optionally concurrently from several threads) and reports each spawn's
 * wall time. Exit 0 when every spawn returned within SLOW_CEILING_MS; 1 when
 * any spawn took longer (a stall that can break cancellation).
 *
 * Runs inside the guest (zig cc -target aarch64-macos.27.0).
 * usage: spawn_probe <program> <rounds> [threads] [ceiling-ms]
 */
#include <errno.h>
#include <pthread.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <time.h>
#include <sys/types.h>
#include <unistd.h>

extern char **environ;

static long long now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (long long)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}

static const char *g_program;
static int g_rounds;
static int g_threads;
static long long g_ceiling_ms;
static pthread_mutex_t g_output = PTHREAD_MUTEX_INITIALIZER;
static int g_slow;
static long long g_max_ms;

struct worker_arg { int index; };

static void *worker(void *arg) {
    const struct worker_arg *w = arg;
    char *const argv[] = {(char *)g_program, "--version", NULL};
    for (int round = 0; round < g_rounds; round++) {
        pid_t pid = 0;
        long long started = now_ms();
        int rc = posix_spawn(&pid, g_program, NULL, NULL, argv, environ);
        long long elapsed = now_ms() - started;
        int status = 0;
        if (rc == 0) {
            while (waitpid(pid, &status, 0) < 0 && errno == EINTR) {}
        }
        pthread_mutex_lock(&g_output);
        if (elapsed > g_max_ms) g_max_ms = elapsed;
        if (rc != 0 || elapsed > g_ceiling_ms) g_slow++;
        if (rc != 0 || elapsed > g_ceiling_ms || elapsed > 1000) {
            printf("spawn t%d round %d pid %d rc %d elapsed_ms %lld status 0x%x\n",
                   w->index, round, (int)pid, rc, elapsed, status);
            fflush(stdout);
        }
        pthread_mutex_unlock(&g_output);
    }
    return NULL;
}

int main(int argc, char **argv) {
    if (argc < 3) {
        printf("usage: spawn_probe <program> <rounds> [threads] [ceiling-ms]\n");
        return 64;
    }
    g_program = argv[1];
    g_rounds = atoi(argv[2]);
    g_threads = argc > 3 ? atoi(argv[3]) : 1;
    g_ceiling_ms = argc > 4 ? atoll(argv[4]) : 3000;
    if (g_threads < 1) g_threads = 1;
    printf("spawn_probe program=%s rounds=%d threads=%d ceiling_ms=%lld\n",
           g_program, g_rounds, g_threads, g_ceiling_ms);
    fflush(stdout);
    pthread_t threads[32];
    struct worker_arg args[32];
    if (g_threads > 32) g_threads = 32;
    long long started = now_ms();
    for (int i = 0; i < g_threads; i++) {
        args[i].index = i;
        if (pthread_create(&threads[i], NULL, worker, &args[i]) != 0) {
            printf("pthread_create failed errno=%d\n", errno);
            return 2;
        }
    }
    for (int i = 0; i < g_threads; i++) pthread_join(threads[i], NULL);
    long long total = now_ms() - started;
    printf("spawn_probe done: spawns=%d slow=%d max_ms=%lld total_ms=%lld\n",
           g_threads * g_rounds, g_slow, g_max_ms, total);
    return g_slow == 0 ? 0 : 1;
}
