/*
 * F4-19: POSIX_SPAWN_CLOEXEC_DEFAULT must close every descriptor a file
 * action does not name, even when the action list contains a chdir action.
 *
 * Darling's spawn emulation compared a descriptor with `psfaa_filedes` from
 * every action; PSFA_CHDIR has no descriptor field (libsyscall's
 * posix_spawn_file_actions_addchdir leaves the union slot with uninitialized
 * memory), and a stale value of -1 matched the loop's sentinel, skipping
 * FD_CLOEXEC on all descriptors. Any transient non-CLOEXEC descriptor open
 * in the parent at fork (another thread's RPC socket or a pipe) then
 * survived exec into the spawned program (the xsh spawn descriptor race).
 *
 * The parent keeps a non-CLOEXEC descriptor 9 not named by any action, a
 * descriptor 8 named by an INHERIT action and a chdir action to "/". It
 * spawns itself with POSIX_SPAWN_CLOEXEC_DEFAULT twice: once with the chdir
 * action's uninitialized filedes left alone and once with it set to -1 (the
 * value stale heap memory held in the field). The child reports its cwd,
 * fd 8 and fd 9. All checks pass on a correct runtime; with the old sweep
 * the -1 round leaks fd 9.
 *
 * Expected on a correct runtime: every check PASS, failures=0, rc=0.
 */
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <spawn.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

extern char **environ;
extern int posix_spawn_file_actions_addinherit_np(posix_spawn_file_actions_t *, int);
extern int posix_spawn_file_actions_addchdir_np(posix_spawn_file_actions_t *, const char *);

/* sys/spawn_internal.h: _posix_spawn_file_actions is { int alloc; int count;
   _psfa_action_t acts[]; }, and _psfa_action_t is { psfa_t type; union {
   int filedes; mach_port_name_t fileport; }; union { openargs / dup2args /
   chdirargs }; }. The chdir action stores only its path in the second union;
   the first union is left as the allocator returned it. */
typedef struct {
    int type;
    union {
        int filedes;
        unsigned int fileport;
    };
    union {
        struct {
            int oflag;
            unsigned short mode;
            char path[PATH_MAX];
        } openargs;
        struct {
            int newfiledes;
        } dup2args;
        struct {
            char path[PATH_MAX];
        } chdirargs;
    };
} spawn_action_t;

typedef struct {
    int alloc;
    int count;
    spawn_action_t acts[];
} spawn_actions_t;

#define PSFA_CHDIR 5
#define UNLISTED_FD 9
#define INHERITED_FD 8

static int failures;

static void check(bool ok, const char *format, ...) {
    va_list args;
    printf("%s", ok ? "PASS: " : "FAIL: ");
    va_start(args, format);
    vprintf(format, args);
    printf("\n");
    va_end(args);
    if (!ok) failures++;
}

static char *self_path(const char *argv0) {
    static char path[4096];
    if (argv0 != NULL && argv0[0] == '/') {
        snprintf(path, sizeof path, "%s", argv0);
        if (access(path, X_OK) == 0) return path;
    }
    char cwd[PATH_MAX];
    if (argv0 != NULL && getcwd(cwd, sizeof cwd) != NULL) {
        snprintf(path, sizeof path, "%s/%s", cwd, argv0);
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

static int child_mode(void) {
    char cwd[PATH_MAX];
    cwd[0] = '\0';
    bool cwd_ok = getcwd(cwd, sizeof cwd) != NULL && strcmp(cwd, "/") == 0;
    int fd8 = fcntl(INHERITED_FD, F_GETFD);
    int fd9 = fcntl(UNLISTED_FD, F_GETFD);
    printf("child cwd=%s fd%d=%s,fd%d=%s,cloexec%d=%d\n",
           cwd_ok ? "/" : (cwd[0] != '\0' ? cwd : "?"),
           INHERITED_FD, fd8 >= 0 ? "open" : "closed",
           UNLISTED_FD, fd9 >= 0 ? "open" : "closed",
           UNLISTED_FD, fd9 >= 0 ? ((fd9 & FD_CLOEXEC) ? 1 : 0) : -1);
    int bad = 0;
    if (!cwd_ok) bad++;
    if (fd8 < 0 || (fd8 & FD_CLOEXEC) != 0) bad++;
    if (fd9 >= 0) bad++;
    return bad != 0;
}

static void run_round(const char *self, int forced_filedes, const char *label) {
    int out_pipe[2];
    if (pipe(out_pipe) != 0) {
        check(false, "%s: pipe errno=%d", label, errno);
        return;
    }
    posix_spawn_file_actions_t actions;
    if (posix_spawn_file_actions_init(&actions) != 0) {
        check(false, "%s: actions init", label);
        close(out_pipe[0]);
        close(out_pipe[1]);
        return;
    }
    int err = 0;
    err |= posix_spawn_file_actions_adddup2(&actions, out_pipe[1], 1);
    err |= posix_spawn_file_actions_addinherit_np(&actions, 0);
    err |= posix_spawn_file_actions_addinherit_np(&actions, 2);
    err |= posix_spawn_file_actions_addinherit_np(&actions, INHERITED_FD);
    err |= posix_spawn_file_actions_addchdir_np(&actions, "/");
    err |= posix_spawn_file_actions_addclose(&actions, out_pipe[0]);
    err |= posix_spawn_file_actions_addclose(&actions, out_pipe[1]);

    spawn_actions_t *raw = (spawn_actions_t *)*(void **)&actions;
    int chdir_index = -1;
    for (int i = 0; i < raw->count; i++) {
        if (raw->acts[i].type == PSFA_CHDIR) chdir_index = i;
    }
    printf("%s: actions=%d chdir-action=%d stale-filedes=%d forced=%d\n",
           label, raw->count, chdir_index,
           chdir_index >= 0 ? raw->acts[chdir_index].filedes : 0, forced_filedes);
    if (forced_filedes != -2 && chdir_index >= 0) {
        raw->acts[chdir_index].filedes = forced_filedes;
    }

    posix_spawnattr_t attributes;
    posix_spawnattr_init(&attributes);
    posix_spawnattr_setflags(&attributes, POSIX_SPAWN_CLOEXEC_DEFAULT);
    pid_t pid = 0;
    char mode[] = "child";
    char *argv[] = { (char *)self, mode, NULL };
    int rc = err == 0 ? posix_spawn(&pid, self, &actions, &attributes, argv, environ) : err;
    posix_spawn_file_actions_destroy(&actions);
    posix_spawnattr_destroy(&attributes);
    close(out_pipe[1]);

    char out[1024];
    size_t used = 0;
    if (rc == 0) {
        for (;;) {
            ssize_t got = read(out_pipe[0], out + used, sizeof out - 1 - used);
            if (got < 0 && errno == EINTR) continue;
            if (got <= 0) break;
            used += (size_t)got;
            if (used >= sizeof out - 1) break;
        }
    }
    out[used] = '\0';
    close(out_pipe[0]);
    int status = 0;
    if (rc == 0) {
        while (waitpid(pid, &status, 0) < 0 && errno == EINTR) {
        }
    }
    int exit_status = rc == 0 && WIFEXITED(status) ? WEXITSTATUS(status) : -1;
    printf("%s: spawn rc=%d exit=%d out=%s", label, rc, exit_status, out);
    bool ok = rc == 0 && exit_status == 0 && strstr(out, "cwd=/ ") != NULL &&
              strstr(out, "fd8=open,fd9=closed,cloexec9=-1") != NULL;
    check(ok, "%s: CHDIR action %s still closes unlisted fd %d and keeps fd %d and cwd",
          label, forced_filedes == -2 ? "(untouched)" : "with stale filedes -1", UNLISTED_FD, INHERITED_FD);
}

int main(int argc, char **argv) {
    setvbuf(stdout, NULL, _IONBF, 0);
    if (argc >= 2 && strcmp(argv[1], "child") == 0) {
        return child_mode();
    }

    char *self = self_path(argv[0]);
    if (self == NULL) {
        check(false, "self path unavailable");
        printf("failures=%d\n", failures);
        return 1;
    }
    printf("self=%s\n", self);

    /* The unlisted descriptor: non-CLOEXEC (dup2 clears it), not named by an
       action. */
    int p[2];
    if (pipe(p) != 0) {
        check(false, "pipe errno=%d", errno);
        return 1;
    }
    if (dup2(p[1], UNLISTED_FD) != UNLISTED_FD) {
        check(false, "dup2(%d, %d) errno=%d", p[1], UNLISTED_FD, errno);
        return 1;
    }
    int fl = fcntl(UNLISTED_FD, F_GETFD);
    fcntl(UNLISTED_FD, F_SETFD, fl & ~FD_CLOEXEC);
    close(p[0]);
    close(p[1]);

    /* The descriptor named by the INHERIT action. */
    int fd = open("/dev/null", O_RDONLY);
    if (fd < 0 || dup2(fd, INHERITED_FD) != INHERITED_FD) {
        check(false, "inherited fd setup errno=%d", errno);
        return 1;
    }
    fl = fcntl(INHERITED_FD, F_GETFD);
    fcntl(INHERITED_FD, F_SETFD, fl & ~FD_CLOEXEC);
    close(fd);

    run_round(self, -2, "control");
    run_round(self, -1, "stale-minus-one");

    close(INHERITED_FD);
    close(UNLISTED_FD);
    printf("failures=%d\n", failures);
    return failures > 120 ? 120 : failures;
}
