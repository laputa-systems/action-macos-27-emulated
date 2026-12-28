/* Deterministic reproducer: process-group stop/resume wait status (job control).
 *
 * Frozen cases: xsh.suite.rust.integration.v1::
 *   integration::runtime::pipeline_job_stops_and_resumes_two_stages (etc.)
 * and xsh.suite.rust.xshi_parity.v1 pipeline/job-control IDs.
 *
 * The frozen test spawns a two-stage pipeline job (its own process group), sends
 * SIGTSTP to -pgid, expects waitpid(WUNTRACED) to report WIFSTOPPED with SIGTSTP/SIGSTOP
 * for each stage, then SIGCONT the group and expects the stages to finish with exit 0.
 *
 * Runs inside the guest (zig cc -target aarch64-macos.27.0).
 * Expected on macOS: stopped=SIGTSTP for both, resume exit=0.
 */
#include <errno.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

static volatile sig_atomic_t got_cont = 0;

static void on_cont(int signo) {
    (void)signo;
    got_cont = 1;
}

static pid_t spawn_stage(const char *name) {
    (void)name;
    pid_t pid = fork();
    if (pid != 0)
        return pid;
    /* child: default SIGTSTP stops it; a SIGCONT handler makes it exit 0 once resumed */
    struct sigaction act;
    memset(&act, 0, sizeof act);
    act.sa_handler = on_cont;
    sigaction(SIGCONT, &act, NULL);
    for (int i = 0; i < 60; i++) {
        if (got_cont)
            _exit(0);
        usleep(50000);
    }
    _exit(0);
}

int main(void) {
    pid_t pids[2];
    for (int i = 0; i < 2; i++) {
        pids[i] = spawn_stage(i == 0 ? "a" : "b");
        if (pids[i] < 0) {
            perror("fork");
            return 2;
        }
        setpgid(pids[i], pids[0]); /* join stage a's group */
    }
    pid_t pgid = pids[0];
    usleep(100000);

    printf("pgid=%d pids=%d,%d\n", (int)pgid, (int)pids[0], (int)pids[1]);
    fflush(stdout);

    if (kill(-pgid, SIGTSTP) != 0) {
        printf("kill(-pgid, SIGTSTP) failed: errno=%d (%s)\n", errno, strerror(errno));
        return 3;
    }

    int stopped = 0;
    for (int i = 0; i < 2; i++) {
        int status = 0;
        pid_t w = waitpid(pids[i], &status, WUNTRACED);
        if (w < 0) {
            printf("waitpid(%d, WUNTRACED) errno=%d (%s)\n", (int)pids[i], errno, strerror(errno));
        } else if (WIFSTOPPED(status)) {
            printf("stage %d stopped by signal %d\n", (int)pids[i], WSTOPSIG(status));
            stopped++;
        } else if (WIFEXITED(status)) {
            printf("stage %d EXITED (%d) instead of stopping\n", (int)pids[i], WEXITSTATUS(status));
        } else if (WIFSIGNALED(status)) {
            printf("stage %d SIGNALED (%d) instead of stopping\n", (int)pids[i], WTERMSIG(status));
        } else {
            printf("stage %d unexpected status 0x%x\n", (int)pids[i], status);
        }
        fflush(stdout);
    }
    printf("stopped=%d of 2\n", stopped);

    kill(-pgid, SIGCONT);
    int resumed_ok = 0;
    for (int i = 0; i < 2; i++) {
        int status = 0;
        pid_t w = 0;
        for (int t = 0; t < 100 && w == 0; t++) {
            w = waitpid(pids[i], &status, WNOHANG);
            if (w == 0)
                usleep(20000);
        }
        if (w == 0) {
            /* still running after SIGCONT: ask it to finish */
            kill(pids[i], SIGTERM);
            w = waitpid(pids[i], &status, 0);
        } else if (w < 0 && errno == ECHILD) {
            printf("stage %d already reaped\n", (int)pids[i]);
            continue;
        }
        if (w > 0 && WIFEXITED(status) && WEXITSTATUS(status) == 0) {
            resumed_ok++;
        } else if (w > 0) {
            printf("stage %d resume status 0x%x\n", (int)pids[i], status);
        }
        fflush(stdout);
    }
    printf("resumed_and_finished=%d of 2\n", resumed_ok);
    return (stopped == 2) ? 0 : 1;
}
