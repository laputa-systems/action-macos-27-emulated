/* Deterministic reproducer: waitid()/wait4() exit-status reporting.
 *
 * Frozen XSH case: xsh.suite.rust.xshi_parity.v1::
 *   xshi_parity::scenarios::exit_code_wraps_modulo_256
 *
 * The test runs `exit 300` and ptytest reads the child's exit status from
 * waitid(P_PID, ..., WEXITED | WNOHANG | WNOWAIT) si_status. XNU keeps the full
 * exit status for waitid(): si_status is 300, while wait4()/waitpid() carry
 * the low 16 bits of W_EXITCODE(status, 0) (WEXITSTATUS 44). Linux masks the
 * exit code to 8 bits at exit_group(2), so Darling reported si_status 44 too.
 *
 * Runs inside the guest (zig cc -target aarch64-macos.27.0) and natively on macOS
 * as the oracle. Each case also checks that a WNOWAIT peek does not consume the
 * event and that the following wait4/waitpid status matches XNU.
 */
#include <errno.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

static int failures;
static int cases;

static void check(const char *label, int got, int want) {
    cases++;
    if (got != want) {
        failures++;
        printf("FAIL %s: got %d want %d\n", label, got, want);
    } else {
        printf("PASS %s=%d\n", label, got);
    }
    fflush(stdout);
}

static pid_t fork_exit(int status) {
    pid_t pid = fork();
    if (pid == 0) {
        _exit(status);
    }
    return pid;
}

static pid_t fork_paused(void) {
    pid_t pid = fork();
    if (pid == 0) {
        for (;;) {
            pause();
        }
    }
    return pid;
}

static void check_exit_status(int exit_arg, const char *name) {
    char label[96];
    int status = (int)((unsigned int)exit_arg & 0x00ffffffu); /* XNU waitid reports the low 24 bits */

    /* waitid peek: WNOWAIT leaves the child reportable */
    pid_t pid = fork_exit(status);
    if (pid < 0) {
        perror("fork");
        _exit(2);
    }
    siginfo_t si;
    memset(&si, 0, sizeof si);
    int r = waitid(P_PID, (id_t)pid, &si, WEXITED | WNOWAIT);
    snprintf(label, sizeof label, "exit(%s).waitid.code", name);
    check(label, r == 0 ? si.si_code : -1, CLD_EXITED);
    snprintf(label, sizeof label, "exit(%s).waitid.status", name);
    check(label, si.si_status, status);

    /* a second peek must still see the unreaped child */
    memset(&si, 0, sizeof si);
    r = waitid(P_PID, (id_t)pid, &si, WEXITED | WNOWAIT | WNOHANG);
    snprintf(label, sizeof label, "exit(%s).peek2.pid", name);
    check(label, (r == 0 && si.si_pid == pid) ? 1 : 0, 1);
    snprintf(label, sizeof label, "exit(%s).peek2.status", name);
    check(label, si.si_status, status);

    /* consuming waitid reports the same status */
    memset(&si, 0, sizeof si);
    r = waitid(P_PID, (id_t)pid, &si, WEXITED);
    snprintf(label, sizeof label, "exit(%s).consume.status", name);
    check(label, r == 0 ? si.si_status : -999, status);

    /* wait4/waitpid carry the 16-bit W_EXITCODE(exit_arg, 0) word */
    pid = fork_exit(exit_arg);
    if (pid < 0) {
        perror("fork");
        _exit(2);
    }
    int st = 0;
    pid_t w = waitpid(pid, &st, 0);
    snprintf(label, sizeof label, "exit(%s).wait4.raw", name);
    check(label, w == pid ? (st & 0xffff) : -1, (exit_arg & 0xff) << 8);
    snprintf(label, sizeof label, "exit(%s).wait4.exited", name);
    check(label, WIFEXITED(st) ? 1 : 0, 1);
    snprintf(label, sizeof label, "exit(%s).wait4.code", name);
    check(label, WEXITSTATUS(st), exit_arg & 0xff);
}

static void check_signaled(void) {
    pid_t pid = fork_paused();
    kill(pid, SIGTERM);
    siginfo_t si;
    memset(&si, 0, sizeof si);
    int r = waitid(P_PID, (id_t)pid, &si, WEXITED | WNOWAIT);
    check("killed.waitid.code", r == 0 ? si.si_code : -1, CLD_KILLED);
    check("killed.waitid.status", si.si_status, SIGTERM);
    int st = 0;
    pid_t w = waitpid(pid, &st, 0);
    check("killed.wait4.raw", w == pid ? (st & 0xffff) : -1, (SIGTERM & 0x7f));
    check("killed.wait4.signaled", WIFSIGNALED(st) ? 1 : 0, 1);
    check("killed.wait4.sig", WTERMSIG(st), SIGTERM);
}

static void check_stop_continue(void) {
    pid_t pid = fork_paused();
    kill(pid, SIGSTOP);

    siginfo_t si;
    memset(&si, 0, sizeof si);
    int r = waitid(P_PID, (id_t)pid, &si, WSTOPPED | WNOWAIT);
    check("stop.waitid.code", r == 0 ? si.si_code : -1, CLD_STOPPED);
    check("stop.waitid.status", si.si_status, SIGSTOP);
    int st = 0;
    pid_t w = waitpid(pid, &st, WUNTRACED);
    check("stop.wait4.raw", w == pid ? (st & 0xffff) : -1, (SIGSTOP << 8) | 0x7f);
    check("stop.wait4.stopped", WIFSTOPPED(st) ? 1 : 0, 1);
    check("stop.wait4.sig", WSTOPSIG(st), SIGSTOP);

    kill(pid, SIGCONT);
    memset(&si, 0, sizeof si);
    r = waitid(P_PID, (id_t)pid, &si, WCONTINUED | WNOWAIT);
    check("continue.waitid.code", r == 0 ? si.si_code : -1, CLD_CONTINUED);
    check("continue.waitid.status", si.si_status, SIGCONT);
    w = waitpid(pid, &st, WCONTINUED);
    check("continue.wait4.raw", w == pid ? (st & 0xffff) : -1, (0x13 << 8) | 0x7f);
    check("continue.wait4.continued", WIFCONTINUED(st) ? 1 : 0, 1);

    kill(pid, SIGKILL);
    waitpid(pid, &st, 0);
}

int main(void) {
    check_exit_status(0, "0");
    check_exit_status(7, "7");
    check_exit_status(255, "255");
    check_exit_status(256, "256");
    check_exit_status(300, "300");
    check_exit_status(0x12345, "0x12345");
    check_exit_status(0x12345678, "0x12345678");
    check_exit_status(-1, "-1");
    check_signaled();
    check_stop_continue();
    printf("done: %d cases, %d failures\n", cases, failures);
    return failures ? 1 : 0;
}
