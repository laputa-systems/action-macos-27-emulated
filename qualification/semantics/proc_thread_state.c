/* Differential semantics: proc_pidinfo thread run state (PROC_PIDTHREADINFO) and
 * process status (PROC_PIDTBSDINFO) for a busy, sleeping and stopped child.
 *
 * Run natively on macOS 27.3 (oracle) and inside Darling (guest); outputs must match.
 * Gate for the proc_info fix (laputa-systems/darling-xnu 34c71909), which fills
 * pth_run_state from the thread's state.
 */
#include <errno.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <sys/proc_info.h>
#include <sys/wait.h>
#include <unistd.h>
#include <libproc.h>

static const char *run_state_name(int s) {
    switch (s) {
    case TH_STATE_RUNNING: return "RUNNING";
    case TH_STATE_STOPPED: return "STOPPED";
    case TH_STATE_WAITING: return "WAITING";
    case TH_STATE_UNINTERRUPTIBLE: return "UNINTERRUPTIBLE";
    case TH_STATE_HALTED: return "HALTED";
    default: return "other";
    }
}

static const char *pstatus_name(int s) {
    /* pbi_status values from <sys/proc.h>: SIDL 1, SRUN 2, SSLEEP 3, SSTOP 4, SZOMB 5 */
    switch (s) {
    case 1: return "SIDL";
    case 2: return "SRUN";
    case 3: return "SSLEEP";
    case 4: return "SSTOP";
    case 5: return "SZOMB";
    default: return "other";
    }
}

static int thread_state(int pid) {
    uint64_t threads[64];
    int bytes = proc_pidinfo(pid, PROC_PIDLISTTHREADS, 0, threads, sizeof threads);
    if (bytes <= 0) {
        return -1;
    }
    int count = bytes / (int)sizeof(uint64_t);
    int state = -1;
    for (int i = 0; i < count; i++) {
        struct proc_threadinfo ti;
        memset(&ti, 0, sizeof ti);
        int r = proc_pidinfo(pid, PROC_PIDTHREADINFO, threads[i], &ti, sizeof ti);
        if (r != (int)sizeof ti) {
            return -2;
        }
        /* report the main thread's state (first handle) */
        if (i == 0) {
            state = ti.pth_run_state;
        }
    }
    return state;
}

static int proc_status(int pid) {
    struct proc_bsdinfo bi;
    memset(&bi, 0, sizeof bi);
    int r = proc_pidinfo(pid, PROC_PIDTBSDINFO, 0, &bi, sizeof bi);
    if (r != (int)sizeof bi) {
        return -1;
    }
    return bi.pbi_status;
}

static pid_t spawn_child(void) {
    pid_t pid = fork();
    if (pid == 0) {
        for (;;) {
            sleep(30);
        }
    }
    return pid;
}

int main(void) {
    int st = 0;

    /* sleeping child: blocked in sleep() */
    pid_t a = spawn_child();
    usleep(150000);
    int rs = -1;
    for (int i = 0; i < 50 && rs != TH_STATE_WAITING; i++) {
        rs = thread_state(a);
        if (rs != TH_STATE_WAITING) {
            usleep(10000);
        }
    }
    printf("sleeping: thread=%s proc=%s\n", run_state_name(rs), pstatus_name(proc_status(a)));

    /* stopped child */
    kill(a, SIGSTOP);
    waitpid(a, &st, WUNTRACED);
    printf("stopped: wifstopped=%d sig=%d thread=%s proc=%s\n", WIFSTOPPED(st) ? 1 : 0,
           WSTOPSIG(st), run_state_name(thread_state(a)), pstatus_name(proc_status(a)));
    kill(a, SIGCONT);
    waitpid(a, &st, WUNTRACED | WCONTINUED);
    rs = -1;
    for (int i = 0; i < 50 && rs != TH_STATE_WAITING; i++) {
        rs = thread_state(a);
        usleep(10000);
    }
    printf("resumed: thread=%s proc=%s\n", run_state_name(rs), pstatus_name(proc_status(a)));
    kill(a, SIGTERM);
    waitpid(a, &st, 0);

    /* busy child: spinning in user code */
    pid_t b = fork();
    if (b == 0) {
        volatile unsigned long x = 0;
        for (;;) {
            x++;
        }
    }
    usleep(100000);
    int saw_running = 0;
    for (int i = 0; i < 200 && !saw_running; i++) {
        if (thread_state(b) == TH_STATE_RUNNING) {
            saw_running = 1;
        }
    }
    printf("busy: saw_running=%d proc=%s\n", saw_running, pstatus_name(proc_status(b)));
    kill(b, SIGKILL);
    waitpid(b, &st, 0);
    fflush(stdout);
    return 0;
}
