/* Deterministic reproducer: process-group stop/resume/continue wait status (job control).
 *
 * Frozen cases: xsh.suite.rust.integration.v1::
 *   integration::runtime::process::pipeline_job_stops_and_resumes_{two,three}_stages,
 *   pipeline_job_stop_of_one_stage_stops_its_running_peer,
 *   pipeline_job_reports_exit_while_another_stage_stays_stopped
 * and the xsh.suite.rust.xshi_parity.v1 pipeline/job-control IDs.
 *
 * Observed failure (run 52313030761, pinned runtime): after the job is resumed the next
 * wait still reports `Stopped { signal: SIGSTOP }` (17) instead of `Exited`.
 *
 * What the frozen test does (xsh ProcessGroup::spawn_pipeline_job + PipelineJob::wait):
 *   1. spawn two stages in one process group
 *   2. kill(-pgid, SIGTSTP); wait4(WUNTRACED) must report Stopped{SIGTSTP}
 *   3. the wait observes the stop and sends kill(-pgid, SIGSTOP) as a safeguard
 *   4. kill(-pgid, SIGCONT) resumes the job
 *   5. the next wait4(WUNTRACED|WCONTINUED) must report Exited (never another Stopped)
 *
 * This reproducer mirrors steps 1-5 and prints every wait event, so the re-stop after
 * SIGCONT is visible deterministically.
 *
 * Runs inside the guest (zig cc -target aarch64-macos.27.0).
 */
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

static void dump_pending(const char *who, pid_t pid) {
    char path[64];
    snprintf(path, sizeof path, "/proc/%d/status", (int)pid);
    int fd = open(path, O_RDONLY);
    if (fd < 0) {
        printf("%s: %s open errno=%d (%s)\n", who, path, errno, strerror(errno));
        fflush(stdout);
        return;
    }
    char buf[8192];
    ssize_t n = read(fd, buf, sizeof buf - 1);
    close(fd);
    if (n <= 0) {
        printf("%s: %s read rc=%zd\n", who, path, n);
        fflush(stdout);
        return;
    }
    buf[n] = 0;
    for (char *line = strtok(buf, "\n"); line; line = strtok(NULL, "\n")) {
        if (strncmp(line, "State:", 6) == 0 || strncmp(line, "SigPnd:", 7) == 0 ||
            strncmp(line, "ShdPnd:", 7) == 0) {
            printf("%s: %s %s\n", who, path, line);
        }
    }
    fflush(stdout);
}

static volatile sig_atomic_t got_cont = 0;

static void on_cont(int signo) {
    (void)signo;
    got_cont = 1;
}

static pid_t spawn_stage(void) {
    pid_t pid = fork();
    if (pid != 0)
        return pid;
    struct sigaction act;
    memset(&act, 0, sizeof act);
    act.sa_handler = on_cont;
    sigaction(SIGCONT, &act, NULL);
    for (int i = 0; i < 100; i++) {
        if (got_cont)
            _exit(0);
        usleep(20000);
    }
    _exit(4);
}

static void describe(const char *who, int status) {
    if (WIFEXITED(status))
        printf("%s: exited code=%d\n", who, WEXITSTATUS(status));
    else if (WIFSIGNALED(status))
        printf("%s: signaled sig=%d\n", who, WTERMSIG(status));
    else if (WIFSTOPPED(status))
        printf("%s: STOPPED sig=%d\n", who, WSTOPSIG(status));
    else if (WIFCONTINUED(status))
        printf("%s: continued\n", who);
    else
        printf("%s: other status=0x%x\n", who, status);
    fflush(stdout);
}

int main(void) {
    pid_t pids[2];
    for (int i = 0; i < 2; i++) {
        pids[i] = spawn_stage();
        if (pids[i] < 0) {
            perror("fork");
            return 2;
        }
        setpgid(pids[i], pids[0]);
    }
    pid_t pgid = pids[0];
    usleep(150000);
    printf("pgid=%d pids=%d,%d\n", (int)pgid, (int)pids[0], (int)pids[1]);

    printf("-- step 2: kill(-pgid, SIGTSTP)\n");
    if (kill(-pgid, SIGTSTP) != 0) {
        printf("kill failed errno=%d (%s)\n", errno, strerror(errno));
        return 3;
    }
    int stopped = 0;
    for (int i = 0; i < 2; i++) {
        int st = 0;
        pid_t w = waitpid(pids[i], &st, WUNTRACED);
        if (w < 0) {
            printf("waitpid(%d) errno=%d (%s)\n", (int)pids[i], errno, strerror(errno));
            continue;
        }
        if (WIFSTOPPED(st)) {
            printf("stop-wait stage %d: STOPPED sig=%d\n", (int)pids[i], WSTOPSIG(st));
            stopped++;
        } else {
            describe("stop-wait stage", st);
        }
        fflush(stdout);
    }
    printf("stopped=%d\n", stopped);

    printf("-- step 3: kill(-pgid, SIGSTOP) (xsh safeguard)\n");
    kill(-pgid, SIGSTOP);
    usleep(50000);
    for (int i = 0; i < 2; i++) {
        char who[32];
        snprintf(who, sizeof who, "after SIGSTOP stage %d", i);
        dump_pending(who, pids[i]);
    }

    printf("-- step 4: kill(-pgid, SIGCONT)\n");
    kill(-pgid, SIGCONT);

    printf("-- step 5: wait4(WUNTRACED|WCONTINUED) per stage\n");
    int repeated_stop = 0;
    int exited = 0;
    for (int i = 0; i < 2; i++) {
        for (int round = 0; round < 300; round++) {
            int st = 0;
            pid_t w = waitpid(pids[i], &st, WUNTRACED | WCONTINUED);
            if (w < 0) {
                if (errno == EINTR)
                    continue;
                printf("resume-wait(%d) errno=%d (%s)\n", (int)pids[i], errno, strerror(errno));
                break;
            }
            char who[48];
            snprintf(who, sizeof who, "resume-wait stage %d", (int)pids[i]);
            describe(who, st);
            if (WIFSTOPPED(st)) {
                repeated_stop++;
                /* if the stage is stopped again, resume it so the loop ends */
                kill(pids[i], SIGCONT);
                continue;
            }
            if (WIFEXITED(st) || WIFSIGNALED(st)) {
                if (WIFEXITED(st) && WEXITSTATUS(st) == 0)
                    exited++;
                break;
            }
        }
    }
    printf("resume: exited=%d repeated_stop=%d\n", exited, repeated_stop);
    if (repeated_stop > 0)
        return 1;
    return (exited == 2) ? 0 : 5;
}
