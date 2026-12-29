/* Guest probe: descriptors a POSIX_SPAWN_CLOEXEC_DEFAULT posix_spawn child
 * inherits, mirroring xsh::modules::unix::tests::
 * macos_*_spawn_closes_unlisted_descriptors.
 *
 * The xsh test holds one INET socket without FD_CLOEXEC and asserts that the
 * spawned /bin/sh finds `test -e /dev/fd/<fd>` false (the Darwin spawn contract
 * closes every descriptor unless it is 0..2 or added with
 * posix_spawn_file_actions_addinherit_np under POSIX_SPAWN_CLOEXEC_DEFAULT).
 * The rotating failures exit 7 from that script: the parent's descriptor
 * number exists in the child's /dev/fd.
 *
 * This probe prints the parent's /dev/fd listing, then creates a series of
 * sockets without FD_CLOEXEC (keeping each open, so the socket descriptors run
 * over consecutive numbers), and for each socket spawns /bin/sh with
 * POSIX_SPAWN_CLOEXEC_DEFAULT and records:
 *   - the child's `test -e /dev/fd/<fd>` result,
 *   - every entry the child's /dev/fd lists,
 *   - the parent's own /dev/fd listing.
 *
 * Runs inside the guest (zig cc -target aarch64-macos.27.0).
 */
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <unistd.h>

#ifndef POSIX_SPAWN_CLOEXEC_DEFAULT
#define POSIX_SPAWN_CLOEXEC_DEFAULT 0x4000
#endif

extern char **environ;

static int name_number(const char *name) {
    char *end = NULL;
    long value = strtol(name, &end, 10);
    if (end == name || value < 0 || value > 100000) return -1;
    return (int)value;
}

static int compare_numbers(const void *left, const void *right) {
    int a = *(const int *)left;
    int b = *(const int *)right;
    return (a > b) - (a < b);
}

/* Comma-separated numeric /dev/fd entries, sorted, up to max_count. */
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

/* Runs `script` in /bin/sh with POSIX_SPAWN_CLOEXEC_DEFAULT and returns the
 * child's stdout in `out` (NUL-terminated) and its exit status, or -1. */
static int spawn_child(const char *script, char *out, size_t cap, int *status_out) {
    int pipe_fds[2];
    if (pipe(pipe_fds) != 0) return -1;
    posix_spawn_file_actions_t actions;
    posix_spawnattr_t attributes;
    if (posix_spawn_file_actions_init(&actions) != 0) return -1;
    if (posix_spawnattr_init(&attributes) != 0) return -1;
    posix_spawn_file_actions_adddup2(&actions, pipe_fds[1], 1);
    posix_spawn_file_actions_adddup2(&actions, pipe_fds[1], 2);
    posix_spawn_file_actions_addclose(&actions, pipe_fds[0]);
    posix_spawn_file_actions_addclose(&actions, pipe_fds[1]);
    posix_spawnattr_setflags(&attributes, POSIX_SPAWN_CLOEXEC_DEFAULT);
    char *argv[] = {"sh", "-c", (char *)script, "sh", NULL};
    pid_t pid = 0;
    int rc = posix_spawn(&pid, "/bin/sh", &actions, &attributes, argv, environ);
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
        char chunk[512];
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

int main(void) {
    int numbers[256];
    char listing[1024];
    char line[4096];

    int count = list_dev_fd(numbers, 256);
    format_numbers(numbers, count < 0 ? 0 : count, listing, sizeof listing);
    printf("parent-devfd=%s\n", count < 0 ? "error" : listing);
    printf("parent-pid=%d\n", (int)getpid());

    int sockets[12];
    int made = 0;
    for (int round = 0; round < 12; round++) {
        int fd = socket(AF_INET, SOCK_STREAM, 0);
        if (fd < 0) {
            printf("socket round=%d error=%d (%s)\n", round, errno, strerror(errno));
            break;
        }
        fcntl(fd, F_SETFD, 0);
        sockets[made++] = fd;
        char script[512];
        snprintf(script, sizeof script,
                 "if test -e /dev/fd/%d; then echo child-probe=PRESENT; else echo child-probe=absent; fi\n"
                 "printf 'child-devfd='; for n in 0 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30; do "
                 "if test -e /dev/fd/$n; then printf '%%s,' $n; fi; done; printf '\\n'\n",
                 fd);
        char out[2048];
        int status = 0;
        spawn_child(script, out, sizeof out, &status);
        for (char *cursor = out; *cursor != '\0'; cursor++) {
            if (*cursor == '\n') *cursor = ';';
        }
        char path[64];
        snprintf(path, sizeof path, "/dev/fd/%d", fd);
        int parent_present = access(path, F_OK) == 0;
        printf("round=%d socket-fd=%d parent-devfd-has=%d child-status=%d child=%s\n",
               round, fd, parent_present, status, out);
    }
    int after_count = list_dev_fd(numbers, 256);
    format_numbers(numbers, after_count < 0 ? 0 : after_count, listing, sizeof listing);
    printf("parent-devfd-after=%s\n", after_count < 0 ? "error" : listing);
    for (int i = 0; i < made; i++) close(sockets[i]);
    snprintf(line, sizeof line, "closed=%d\n", made);
    fputs(line, stdout);
    return 0;
}
