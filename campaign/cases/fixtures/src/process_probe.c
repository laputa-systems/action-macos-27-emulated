#include <errno.h>
#include <fcntl.h>
#include <mach-o/dyld.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

extern char **environ;

static char *self_path(void) {
    uint32_t size = 4096;
    char *path = malloc(size);
    if (!path)
        return NULL;
    while (_NSGetExecutablePath(path, &size) != 0) {
        char *next = realloc(path, size);
        if (!next) {
            free(path);
            return NULL;
        }
        path = next;
    }
    return path;
}

int main(int argc, char **argv) {
    if (argc >= 2) {
        if (!strcmp(argv[1], "child_exec")) {
            printf("child-exec-stdout\n");
            fflush(stdout);
            return argc >= 3 ? (int)(strtol(argv[2], NULL, 10) & 0xff) : 0;
        }
        if (!strcmp(argv[1], "child_spawn")) {
            printf("child-spawn-stdout\n");
            fflush(stdout);
            return argc >= 3 ? (int)(strtol(argv[2], NULL, 10) & 0xff) : 0;
        }
        if (!strcmp(argv[1], "fd_child_inherit")) {
            int fd = argc >= 3 ? (int)strtol(argv[2], NULL, 10) : -1;
            char c = 0;
            ssize_t n = fd >= 0 ? read(fd, &c, 1) : -1;
            printf("inherited_read_n=%zd\n", n);
            printf("inherited_byte=%c\n", n == 1 ? c : '?');
            fflush(stdout);
            return 0;
        }
        if (!strcmp(argv[1], "fd_child_cloexec")) {
            int fd = argc >= 3 ? (int)strtol(argv[2], NULL, 10) : -1;
            errno = 0;
            int rc = fcntl(fd, F_GETFD);
            printf("cloexec_fcntl_rc=%d\n", rc);
            printf("cloexec_errno=%d\n", rc < 0 ? errno : 0);
            fflush(stdout);
            return 0;
        }
        return 2;
    }

    char *path = self_path();
    if (!path)
        return 1;

    int p[2];
    if (pipe(p) != 0)
        return 1;
    fflush(NULL);
    pid_t pid = fork();
    if (pid < 0)
        return 1;
    if (pid == 0) {
        close(p[0]);
        write(p[1], "child", 5);
        _exit(7);
    }
    close(p[1]);
    char buf[16] = {0};
    ssize_t n = read(p[0], buf, 15);
    close(p[0]);
    int st = 0;
    waitpid(pid, &st, 0);
    printf("pipe_n=%zd\n", n);
    printf("pipe_data=%s\n", buf);
    printf("fork_exited=%d\n", WIFEXITED(st) ? 1 : 0);
    printf("fork_exit_status=%d\n", WIFEXITED(st) ? WEXITSTATUS(st) : -1);

    fflush(NULL);
    pid = fork();
    if (pid == 0) {
        execl(path, path, "child_exec", "42", (char *)NULL);
        _exit(127);
    }
    st = 0;
    waitpid(pid, &st, 0);
    printf("exec_exited=%d\n", WIFEXITED(st) ? 1 : 0);
    printf("exec_exit_status=%d\n", WIFEXITED(st) ? WEXITSTATUS(st) : -1);

    char *spawn_argv[] = {path, "child_spawn", "9", NULL};
    fflush(NULL);
    pid_t spid = 0;
    int src = posix_spawn(&spid, path, NULL, NULL, spawn_argv, environ);
    st = 0;
    if (src == 0)
        waitpid(spid, &st, 0);
    printf("posix_spawn_rc=%d\n", src);
    printf("spawn_exited=%d\n", WIFEXITED(st) ? 1 : 0);
    printf("spawn_exit_status=%d\n", WIFEXITED(st) ? WEXITSTATUS(st) : -1);

    int ip[2];
    if (pipe(ip) != 0)
        return 1;
    if (dup2(ip[0], 10) < 0)
        return 1;
    close(ip[0]);
    write(ip[1], "H", 1);
    close(ip[1]);
    fflush(NULL);
    pid = fork();
    if (pid == 0) {
        execl(path, path, "fd_child_inherit", "10", (char *)NULL);
        _exit(127);
    }
    st = 0;
    waitpid(pid, &st, 0);
    printf("inherit_child_status=%d\n", WIFEXITED(st) ? WEXITSTATUS(st) : -1);
    close(10);

    int cp[2];
    if (pipe(cp) != 0)
        return 1;
    if (dup2(cp[0], 11) < 0)
        return 1;
    close(cp[0]);
    fcntl(11, F_SETFD, FD_CLOEXEC);
    close(cp[1]);
    fflush(NULL);
    pid = fork();
    if (pid == 0) {
        execl(path, path, "fd_child_cloexec", "11", (char *)NULL);
        _exit(127);
    }
    st = 0;
    waitpid(pid, &st, 0);
    printf("cloexec_child_status=%d\n", WIFEXITED(st) ? WEXITSTATUS(st) : -1);
    close(11);
    free(path);
    return 0;
}
