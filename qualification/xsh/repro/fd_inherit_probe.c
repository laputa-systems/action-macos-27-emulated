/* Guest probe: descriptors a POSIX_SPAWN_CLOEXEC_DEFAULT posix_spawn child
 * inherits, and the descriptors a freshly exec'd Darling child itself holds,
 * mirroring xsh::modules::unix::tests::
 * macos_*_spawn_closes_unlisted_descriptors.
 *
 * The xsh test holds one INET socket without FD_CLOEXEC at some descriptor
 * number `raw` and asserts that the spawned /bin/sh finds /dev/fd/raw absent
 * (Darwin's spawn contract closes every descriptor unless it is 0..2 or
 * explicitly inherited under POSIX_SPAWN_CLOEXEC_DEFAULT). The rotating
 * failures exit 7 from that script: the child's /dev/fd lists `raw`.
 *
 * Usage:
 *   fd_inherit_probe                 parent mode (default)
 *   fd_inherit_probe list            child mode: print this process's own
 *                                    /dev/fd numbers (0..65535) and exit
 *   fd_inherit_probe helper XSH PROG [ARGS...]
 *                                    parent mode that spawns the xsh binary XSH
 *                                    in its spawn-helper form (argv0
 *                                    XSH-SPAWN-HELPER:3:1::ERRFD:) with the
 *                                    target PROG/ARGS, emulating xsh's own
 *                                    spawn path, with a socket for each tested
 *                                    descriptor number
 *
 * Parent mode prints:
 *   parent-devfd=<all numeric /dev/fd entries>
 *   child-devfd=<a freshly spawned copy of this probe's /dev/fd listing>
 *   raw=<fd> parent-has=<0|1> child-has=<0|1> child-exit=<status>
 *   ... for a fixed set of descriptor placements (F_DUPFD targets): 3..40,
 *   64, 128, 999..1005, 16380..16386 (the numbers Darling places internal
 *   descriptors at).
 *
 * Runs inside the guest (zig cc via toolchain/zigcc, -target aarch64-macos.27.0).
 */
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>

#ifndef POSIX_SPAWN_CLOEXEC_DEFAULT
#define POSIX_SPAWN_CLOEXEC_DEFAULT 0x4000
#endif

extern char **environ;

#define MAX_FDS 4096

static int name_number(const char *name) {
    char *end = NULL;
    if (name[0] < '0' || name[0] > '9') return -1;
    long value = strtol(name, &end, 10);
    if (end == name || *end != '\0' || value < 0 || value > 65535) return -1;
    return (int)value;
}

static int compare_numbers(const void *left, const void *right) {
    int a = *(const int *)left;
    int b = *(const int *)right;
    return (a > b) - (a < b);
}

static int list_dev_fd(int *numbers, int max_count) {
    DIR *directory = opendir("/dev/fd");
    if (directory == NULL) return -1;
    int count = 0;
    struct dirent *entry;
    while ((entry = readdir(directory)) != NULL) {
        int value = name_number(entry->d_name);
        if (value < 0) continue;
        if (count < max_count) numbers[count] = value;
        count += 1;
    }
    closedir(directory);
    if (count > max_count) count = max_count;
    qsort(numbers, (size_t)count, sizeof(int), compare_numbers);
    return count;
}

static int contains(const int *numbers, int count, int value) {
    for (int i = 0; i < count; i++) {
        if (numbers[i] == value) return 1;
    }
    return 0;
}

static void format_numbers(const int *numbers, int count, char *out, size_t cap) {
    size_t used = 0;
    out[0] = '\0';
    for (int i = 0; i < count; i++) {
        int written = snprintf(out + used, cap - used, "%s%d", i == 0 ? "" : ",", numbers[i]);
        if (written < 0 || (size_t)written >= cap - used) break;
        used += (size_t)written;
    }
    if (used == 0) snprintf(out, cap, "-");
}

/* Spawns argv[0..] with POSIX_SPAWN_CLOEXEC_DEFAULT, stdout+stderr to a pipe;
 * optionally inherits `inherit_fd` (added with posix_spawn_file_actions_addinherit_np). */
static int spawn_capture(const char *path, char *const argv[], int inherit_fd, char *out, size_t cap, int *status_out) {
    int pipe_fds[2];
    if (pipe(pipe_fds) != 0) return -1;
    posix_spawn_file_actions_t actions;
    posix_spawnattr_t attributes;
    if (posix_spawn_file_actions_init(&actions) != 0) return -1;
    if (posix_spawnattr_init(&attributes) != 0) return -1;
    posix_spawn_file_actions_adddup2(&actions, pipe_fds[1], 1);
    posix_spawn_file_actions_adddup2(&actions, pipe_fds[1], 2);
    if (inherit_fd >= 0) {
        posix_spawn_file_actions_addinherit_np(&actions, inherit_fd);
    }
    posix_spawn_file_actions_addclose(&actions, pipe_fds[0]);
    posix_spawn_file_actions_addclose(&actions, pipe_fds[1]);
    posix_spawnattr_setflags(&attributes, POSIX_SPAWN_CLOEXEC_DEFAULT);
    pid_t pid = 0;
    int rc = posix_spawn(&pid, path, &actions, &attributes, argv, environ);
    posix_spawn_file_actions_destroy(&actions);
    posix_spawnattr_destroy(&attributes);
    close(pipe_fds[1]);
    if (rc != 0) {
        close(pipe_fds[0]);
        snprintf(out, cap, "posix_spawn error %d", rc);
        *status_out = -rc;
        return 0;
    }
    size_t used = 0;
    for (;;) {
        char chunk[1024];
        ssize_t got = read(pipe_fds[0], chunk, sizeof chunk);
        if (got <= 0) break;
        size_t room = cap - 1 - used;
        if (room > 0) {
            size_t take = (size_t)got < room ? (size_t)got : room;
            memcpy(out + used, chunk, take);
            used += take;
        }
    }
    out[used] = '\0';
    close(pipe_fds[0]);
    int status = 0;
    if (waitpid(pid, &status, 0) < 0) {
        *status_out = -1;
        return 0;
    }
    *status_out = WIFEXITED(status) ? WEXITSTATUS(status) : -(WTERMSIG(status) + 100);
    return 0;
}

static char *read_self_executable(void) {
    static char path[4096];
    ssize_t len = readlink("/proc/self/exe", path, sizeof path - 1);
    if (len > 0) {
        path[len] = '\0';
        /* /proc/self/exe reads "/Volumes/SystemRoot/tmp/...#0x..." or similar prefix; strip provenance. */
        char *cut = strchr(path, '#');
        if (cut != NULL) *cut = '\0';
        return path;
    }
    return NULL;
}

static int child_list_mode(void) {
    int numbers[MAX_FDS];
    int count = list_dev_fd(numbers, MAX_FDS);
    char listing[8192];
    format_numbers(numbers, count < 0 ? 0 : count, listing, sizeof listing);
    printf("child-list=%s\n", count < 0 ? "error" : listing);
    printf("child-list-open0=%d open1=%d open2=%d\n",
           fcntl(0, F_GETFD) >= 0, fcntl(1, F_GETFD) >= 0, fcntl(2, F_GETFD) >= 0);
    return 0;
}

static int run_helper_mode(const char *xsh_path, int argc, char **argv) {
    (void)argc;
    (void)argv;
    int targets[] = {3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 16, 32, 64,
                     999, 1000, 1001, 1002, 1003, 1004,
                     16382, 16383, 16384};
    int parent_numbers[MAX_FDS];
    int parent_count = list_dev_fd(parent_numbers, MAX_FDS);
    char listing[8192];
    format_numbers(parent_numbers, parent_count < 0 ? 0 : parent_count, listing, sizeof listing);
    printf("helper-parent-devfd=%s\n", parent_count < 0 ? "error" : listing);
    printf("helper-xsh=%s\n", xsh_path);

    /* What /dev/fd does the /bin/sh child of the xsh helper hold? */
    {
        int error_pipe[2];
        if (pipe(error_pipe) == 0) {
            int error_read = fcntl(error_pipe[0], F_DUPFD, 200);
            int error_write = fcntl(error_pipe[1], F_DUPFD, 201);
            close(error_pipe[0]);
            close(error_pipe[1]);
            char marker[128];
            snprintf(marker, sizeof marker, "XSH-SPAWN-HELPER:3:1::%d:", error_write);
            char *child_argv[] = {
                marker, "/bin/sh", "sh", "-c",
                "for d in /dev/fd/*; do printf '%s ' \"$d\"; done; echo",
                NULL,
            };
            char out[4096];
            int status = 0;
            spawn_capture(xsh_path, child_argv, error_write, out, sizeof out, &status);
            close(error_read);
            close(error_write);
            for (char *cursor = out; *cursor != '\0'; cursor++) {
                if (*cursor == '\n') *cursor = ';';
            }
            printf("helper-child-devfd exit=%d out=%s\n", status, out);
        }
    }

    for (size_t round = 0; round < sizeof targets / sizeof targets[0]; round++) {
        int socket_fd = socket(AF_INET, SOCK_STREAM, 0);
        if (socket_fd < 0) {
            printf("helper socket error errno=%d\n", errno);
            break;
        }
        fcntl(socket_fd, F_SETFD, 0);
        int raw = fcntl(socket_fd, F_DUPFD, targets[round]);
        if (raw < 0) {
            printf("helper dupfd target=%d error=%d\n", targets[round], errno);
            close(socket_fd);
            continue;
        }
        fcntl(raw, F_SETFD, 0);
        if (raw != socket_fd) close(socket_fd);
        int error_pipe[2];
        if (pipe(error_pipe) != 0) {
            printf("helper pipe error errno=%d\n", errno);
            close(raw);
            break;
        }
        int error_read = fcntl(error_pipe[0], F_DUPFD, 200);
        int error_write = fcntl(error_pipe[1], F_DUPFD, 201);
        close(error_pipe[0]);
        close(error_pipe[1]);
        char marker[128];
        char script[256];
        snprintf(marker, sizeof marker, "XSH-SPAWN-HELPER:3:1::%d:", error_write);
        snprintf(script, sizeof script,
                 "if test -e /dev/fd/%d; then exit 7; else exit 0; fi", raw);
        char *child_argv[] = { marker, "/bin/sh", "sh", "-c", script, NULL };
        char out[1024];
        int status = 0;
        spawn_capture(xsh_path, child_argv, error_write, out, sizeof out, &status);
        close(error_read);
        close(error_write);
        printf("helper raw=%d target=%d parent-has=%d child-exit=%d child=%s\n",
               raw, targets[round], contains(parent_numbers, parent_count, raw), status, out);
        close(raw);
    }
    return 0;
}

int main(int argc, char **argv) {
    if (argc >= 2 && strcmp(argv[1], "list") == 0) {
        return child_list_mode();
    }
    if (argc >= 3 && strcmp(argv[1], "helper") == 0) {
        return run_helper_mode(argv[2], argc, argv);
    }

    int numbers[MAX_FDS];
    int count = list_dev_fd(numbers, MAX_FDS);
    char listing[8192];
    format_numbers(numbers, count < 0 ? 0 : count, listing, sizeof listing);
    printf("parent-devfd=%s\n", count < 0 ? "error" : listing);
    printf("parent-pid=%d\n", (int)getpid());

    char *self = read_self_executable();
    if (self == NULL) {
        printf("self-executable=unavailable\n");
    } else {
        printf("self-executable=%s\n", self);
        /* A freshly exec'd Darling child (this probe in list mode), spawned
         * with POSIX_SPAWN_CLOEXEC_DEFAULT: its own /dev/fd listing. */
        char *child_argv[] = { self, "list", NULL };
        char out[4096];
        int status = 0;
        spawn_capture(self, child_argv, -1, out, sizeof out, &status);
        for (char *cursor = out; *cursor != '\0'; cursor++) {
            if (*cursor == '\n') *cursor = ';';
        }
        printf("fresh-child exit=%d out=%s\n", status, out);
    }

    int targets[] = {3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 16, 32, 64,
                     999, 1000, 1001, 1002, 1003, 1004,
                     16382, 16383, 16384};
    for (size_t round = 0; round < sizeof targets / sizeof targets[0]; round++) {
        int socket_fd = socket(AF_INET, SOCK_STREAM, 0);
        if (socket_fd < 0) {
            printf("socket error errno=%d\n", errno);
            break;
        }
        fcntl(socket_fd, F_SETFD, 0);
        int raw = fcntl(socket_fd, F_DUPFD, targets[round]);
        if (raw < 0) {
            printf("dupfd target=%d error=%d\n", targets[round], errno);
            close(socket_fd);
            continue;
        }
        fcntl(raw, F_SETFD, 0);
        if (raw != socket_fd) close(socket_fd);
        if (self != NULL) {
            char *child_argv[] = { self, "list", NULL };
            char out[4096];
            int status = 0;
            spawn_capture(self, child_argv, -1, out, sizeof out, &status);
            int child_has = 0;
            char needle[32];
            snprintf(needle, sizeof needle, "child-list=");
            char *listed = strstr(out, needle);
            if (listed != NULL) {
                listed += strlen(needle);
                char *end = strchr(listed, ';');
                if (end != NULL) *end = '\0';
                char *save = NULL;
                for (char *tok = strtok_r(listed, ",", &save); tok != NULL; tok = strtok_r(NULL, ",", &save)) {
                    if (atoi(tok) == raw) child_has = 1;
                }
            }
            printf("raw=%d target=%d parent-has=%d child-has=%d child-exit=%d\n",
                   raw, targets[round], contains(numbers, count, raw), child_has, status);
        }
        close(raw);
    }
    return 0;
}
