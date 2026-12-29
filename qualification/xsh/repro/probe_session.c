/* Deterministic guest reproducer/probe: session membership, zombie visibility and
 * thread states through libproc, mirroring what the xsht isolated-file supervisor
 * does on macOS (`xsh::process::session_members` = proc_listpids(PROC_ALL_PIDS) +
 * getsid(pid) == session) and what its `stop_descendants` loop requires: every
 * killed session member must leave the listing within GRACE (2 s).
 *
 * Frozen cases:
 *   xsh.suite.crate.xsht.v1::integration::cli::isolated_files::
 *     each_ended_test_fails_by_name_and_the_rest_still_report
 *   xsh.suite.crate.xsht.v1::integration::cli::isolated_files::
 *     ordinary_selections_report_the_same_with_and_without_isolation
 * (xsht supervisor: "timed out stopping isolated file descendants").
 *
 * On macOS an orphan is reparented to launchd, which reaps it at once, so a
 * SIGKILLed descendant disappears from the session listing in milliseconds.
 * On Darling today (nonroot mode, launchd is PR_SET_CHILD_SUBREAPER) the orphan
 * stays a zombie until launchd's 5 s orphan_reap_timer fires; proc_listpids keeps
 * listing it and getsid() still reports the supervisor's session, so xsht's
 * stop_descendants() (GRACE = 2 s) gives up.
 *
 * Assertion (exit code): every round's SIGKILLed orphan must vanish from the
 * session listing within 2000 ms. Prints the observed latency per round.
 *
 * Runs inside the guest (zig cc -target aarch64-macos.27.0).
 */
#include <errno.h>
#include <fcntl.h>
#include <libproc.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/proc.h>
#include <sys/proc_info.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#define GRACE_MS 2000
#define ROUNDS 3

static long long now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (long long)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}

static void sleep_ms(int ms) {
    struct timespec ts;
    ts.tv_sec = ms / 1000;
    ts.tv_nsec = (long)(ms % 1000) * 1000000L;
    nanosleep(&ts, NULL);
}

/* `/proc/<pid>/stat` state letter, or '?' when unreadable. */
static char proc_state(pid_t pid, pid_t *ppid) {
    char path[64];
    char buf[1024];
    snprintf(path, sizeof path, "/proc/%d/stat", (int)pid);
    int fd = open(path, O_RDONLY);
    if (fd < 0) return '?';
    ssize_t n = read(fd, buf, sizeof buf - 1);
    close(fd);
    if (n <= 0) return '?';
    buf[n] = 0;
    char *end = strrchr(buf, ')');
    if (!end || end[1] != ' ' || end[2] == 0) return '?';
    char state = end[2];
    if (ppid) {
        char *p = end + 4; /* skip ") " + state + " " */
        *ppid = (pid_t)strtol(p, NULL, 10);
    }
    return state;
}

static const char *bsd_state_name(int status) {
    switch (status) {
        case SIDL: return "SIDL";
        case SRUN: return "SRUN";
        case SSLEEP: return "SSLEEP";
        case SSTOP: return "SSTOP";
        case SZOMB: return "SZOMB";
        default: return "?";
    }
}

static int list_all_pids(pid_t *pids, int cap) {
    int bytes = proc_listpids(PROC_ALL_PIDS, 0, NULL, 0);
    if (bytes <= 0) return -1;
    int cap_bytes = (int)sizeof(pid_t) * cap;
    if (cap_bytes > bytes) bytes = cap_bytes;
    int got = proc_listpids(PROC_ALL_PIDS, 0, pids, cap_bytes);
    if (got < 0) return -1;
    int n = got / (int)sizeof(pid_t);
    /* drop the zero padding and pid 0 (kernel_task) the way xsht's macos_list_pids does */
    int out = 0;
    for (int i = 0; i < n; i++) {
        if (pids[i] > 0) pids[out++] = pids[i];
    }
    return out;
}

/* Exactly xsht's `session_members`: PROC_ALL_PIDS filtered by getsid(pid) == session. */
static int session_members(pid_t session, pid_t *out, int cap) {
    pid_t pids[4096];
    int n = list_all_pids(pids, 4096);
    if (n < 0) return -1;
    int count = 0;
    for (int i = 0; i < n && count < cap; i++) {
        pid_t sid = getsid(pids[i]);
        if (sid >= 0 && sid == session) out[count++] = pids[i];
    }
    return count;
}

static void report_pid(const char *tag, pid_t pid) {
    pid_t ppid = -1;
    char st = proc_state(pid, &ppid);
    struct proc_bsdinfo bi;
    memset(&bi, 0, sizeof bi);
    int saved_errno = 0;
    int rd = proc_pidinfo(pid, PROC_PIDTBSDINFO, 0, &bi, sizeof bi);
    saved_errno = errno;
    char comm[64] = "?";
    proc_name(pid, comm, sizeof comm);
    printf("  %s pid=%d comm=%s getsid=%d getpgid=%d proc_state=%c ppid=%d bsd_status=%s rd=%d/%zu errno=%d\n",
           tag, (int)pid, comm, (int)getsid(pid), (int)getpgid(pid), st, (int)ppid,
           rd == (int)sizeof bi ? bsd_state_name(bi.pbi_status) : "unreadable",
           rd, sizeof bi, saved_errno);
}

static void dump_session(const char *when, pid_t session) {
    pid_t members[1024];
    int n = session_members(session, members, 1024);
    printf("[%s] session %d members (%d):", when, (int)session, n);
    for (int i = 0; i < n; i++) printf(" %d", (int)members[i]);
    printf("\n");
    for (int i = 0; i < n; i++) report_pid("member", members[i]);
    fflush(stdout);
}

static void dump_threads(pid_t pid) {
    unsigned char buf[4096];
    int probe_bytes = proc_pidinfo(pid, PROC_PIDLISTTHREADS, 0, NULL, 0);
    int probe_errno = errno;
    int got = proc_pidinfo(pid, PROC_PIDLISTTHREADS, 0, buf, (int)sizeof buf);
    int saved_errno = errno;
    if (got <= 0) {
        printf("  threads pid=%d: unreadable (bytes=%d get_errno=%d probe=%d probe_errno=%d)\n",
               (int)pid, got, saved_errno, probe_bytes, probe_errno);
        return;
    }
    int n = got / 8;
    printf("  threads pid=%d count=%d probe_bytes=%d\n", (int)pid, n, probe_bytes);
    for (int i = 0; i < n; i++) {
        uint64_t tid;
        memcpy(&tid, buf + i * 8, 8);
        struct proc_threadinfo ti;
        memset(&ti, 0, sizeof ti);
        int rd = proc_pidinfo(pid, PROC_PIDTHREADINFO, (uint64_t)tid, &ti, sizeof ti);
        printf("    tid=%llu read=%d run_state=%d sleep_time=%llu name=%s\n",
               (unsigned long long)tid, rd, (int)ti.pth_run_state,
               (unsigned long long)ti.pth_sleep_time, ti.pth_name);
    }
    fflush(stdout);
}

static pid_t spawn_orphan_in_session(pid_t *mid_out) {
    /* This process is the session leader. Fork a middle process that forks a
     * long sleep and exits at once, so the sleep is orphaned (reparented to
     * launchd, the nonroot subreaper) while staying in our session. */
    int pipefd[2];
    if (pipe(pipefd) != 0) return -1;
    pid_t mid = fork();
    if (mid < 0) return -1;
    if (mid == 0) {
        close(pipefd[0]);
        pid_t sleeper = fork();
        if (sleeper == 0) {
            execl("/bin/sleep", "sleep", "60", (char *)NULL);
            _exit(127);
        }
        char b[32];
        int len = snprintf(b, sizeof b, "%d\n", (int)sleeper);
        ssize_t w = write(pipefd[1], b, len);
        (void)w;
        _exit(0);
    }
    close(pipefd[1]);
    char b[32];
    ssize_t r = read(pipefd[0], b, sizeof b - 1);
    close(pipefd[0]);
    waitpid(mid, NULL, 0);
    *mid_out = mid;
    if (r <= 0) return -1;
    b[r] = 0;
    return (pid_t)strtol(b, NULL, 10);
}

static void dump_all_procs(const char *when) {
    pid_t pids[4096];
    int n = list_all_pids(pids, 4096);
    printf("[%s] PROC_ALL_PIDS (%d):\n", when, n);
    for (int i = 0; i < n; i++) report_pid("proc", pids[i]);
    fflush(stdout);
}

static int run_rounds(void) {
    printf("after setsid: pid=%d sid=%d\n", (int)getpid(), (int)getsid(0));
    dump_session("empty", getpid());

    int failures = 0;
    for (int round = 0; round < ROUNDS; round++) {
        pid_t mid = -1;
        pid_t orphan = spawn_orphan_in_session(&mid);
        if (orphan <= 0) {
            printf("round %d: cannot spawn orphan\n", round);
            return 3;
        }
        sleep_ms(80);
        printf("round %d: orphan=%d mid=%d\n", round, (int)orphan, (int)mid);
        dump_session("before-kill", getpid());

        long long killed_at = now_ms();
        if (kill(orphan, SIGKILL) != 0) {
            printf("round %d: kill(%d) failed errno=%d (%s)\n", round, (int)orphan, errno, strerror(errno));
            return 3;
        }

        /* Wait for the killed orphan to leave xsht's session listing. */
        long long vanished_at = -1;
        long long seen_since_kill = 0;
        for (;;) {
            sleep_ms(25);
            long long elapsed = now_ms() - killed_at;
            pid_t members[1024];
            int n = session_members(getpid(), members, 1024);
            int present = 0;
            for (int i = 0; i < n; i++) {
                if (members[i] == orphan) present = 1;
            }
            if (!present) {
                vanished_at = elapsed;
                break;
            }
            if (elapsed - seen_since_kill >= 1000) {
                seen_since_kill = elapsed;
                dump_session("still-listed", getpid());
            }
            if (elapsed >= 6000) break;
        }
        if (vanished_at < 0) {
            printf("round %d: FAIL orphan %d still listed after %lld ms\n", round, (int)orphan, now_ms() - killed_at);
            failures++;
        } else {
            printf("round %d: orphan %d vanished from session listing after %lld ms (GRACE %d ms) %s\n",
                   round, (int)orphan, vanished_at, GRACE_MS, vanished_at <= GRACE_MS ? "ok" : "FAIL");
            if (vanished_at > GRACE_MS) failures++;
        }
        /* reap the killed orphan if launchd has not yet; the session must be empty again */
        sleep_ms(100);
        dump_session("after-kill", getpid());
        fflush(stdout);
    }

    int orphans_left = 0;
    for (;;) {
        pid_t p = waitpid(-1, NULL, WNOHANG);
        if (p <= 0) break;
        orphans_left++;
    }
    printf("probe_session done: failures=%d waited_orphans=%d\n", failures, orphans_left);
    return failures == 0 ? 0 : 1;
}

int main(void) {
    printf("probe_session start pid=%d ppid=%d pgid=%d sid=%d\n",
           (int)getpid(), (int)getppid(), (int)getpgid(0), (int)getsid(0));
    dump_all_procs("start");
    dump_threads(getpid());

    /* lead our own session, as xsht's file supervisor does with setsid() */
    if (setsid() < 0) {
        int saved = errno;
        /* A process group leader cannot call setsid(); fork one that can. */
        pid_t child = fork();
        if (child < 0) {
            printf("setsid failed errno=%d (%s) and fork failed errno=%d\n", saved, strerror(saved), errno);
            return 2;
        }
        if (child > 0) {
            int status = 0;
            if (waitpid(child, &status, 0) != child) return 2;
            if (WIFEXITED(status)) return WEXITSTATUS(status);
            printf("child ended by signal %d\n", WIFSIGNALED(status) ? WTERMSIG(status) : 0);
            return 2;
        }
        if (setsid() < 0) {
            printf("child setsid failed errno=%d (%s)\n", errno, strerror(errno));
            fflush(stdout);
            _exit(2);
        }
        int child_rc = run_rounds();
        fflush(stdout);
        _exit(child_rc);
    }
    return run_rounds();
}
