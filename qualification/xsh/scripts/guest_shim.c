#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

/* Stages the guest environment for the frozen XSH suites:
   - absolutizes a relative injected compat library path before changing
     directory;
   - exposes the pinned source tree at the path Cargo bakes into the test
     executables (/tmp/f4-01/xsh-src) through the guest host root;
   - provides the macOS /usr/bin tools the runtime image lacks or only ships
     as the CommandLineTools launcher: /usr/bin/bg is the macOS 27.3 FreeBSD
     public-domain shell script, and when the runner staged the pinned Darwin
     Git distribution under /Volumes/SystemRoot/tmp/f4-01/tools/git, /usr/bin/git
     runs it and the system gitconfig selects the default branch the oracle's
     CommandLineTools gitconfig sets (init.defaultBranch=main). The PTY parity
     harness starts shells with PATH=/usr/bin:/bin:/usr/sbin:/sbin, so the
     staged tool tree cannot reach them through PATH. When the runner staged
     the pinned Darwin CPython tree under /Volumes/SystemRoot/tmp/f4-01/tools/python,
     /usr/bin/python3 runs it for crate.xsh's absolute-path spawn. Files are
     replaced by rename so a hard-linked prefix copy cannot change the installed
     image. */

static const char bg_script[] =
    "#!/bin/sh\n"
    "# $FreeBSD$\n"
    "# This file is in the public domain.\n"
    "builtin `echo ${0##*/} | tr \\[:upper:] \\[:lower:]` ${1+\"$@\"}\n";

static const char git_wrapper[] =
    "#!/bin/sh\n"
    "exec /Volumes/SystemRoot/tmp/f4-01/tools/git/bin/git \"$@\"\n";

static const char git_config[] = "[init]\n\tdefaultBranch = main\n";

static const char git_binary[] = "/Volumes/SystemRoot/tmp/f4-01/tools/git/bin/git";

static const char python_wrapper[] =
    "#!/bin/sh\n"
    "exec /Volumes/SystemRoot/tmp/f4-01/tools/python/bin/python3.15 \"$@\"\n";

static const char python_binary[] = "/Volumes/SystemRoot/tmp/f4-01/tools/python/bin/python3.15";

static void absolutize_compat(void) {
    char cwd[PATH_MAX];
    const char *inserted = getenv("DYLD_INSERT_LIBRARIES");
    if (inserted == NULL || strncmp(inserted, "./", 2) != 0) return;
    if (getcwd(cwd, sizeof cwd) == NULL) return;
    char path[PATH_MAX * 2];
    int written = snprintf(path, sizeof path, "%s/%s", cwd, inserted + 2);
    if (written <= 0 || (size_t)written >= sizeof path) return;
    setenv("DYLD_INSERT_LIBRARIES", path, 1);
    setenv("DYLD_FORCE_FLAT_NAMESPACE", "1", 1);
}

static void write_file(const char *path, const char *contents, mode_t mode) {
    char temporary[256];
    int length = snprintf(temporary, sizeof temporary, "%s.f401-tmp-%ld", path, (long)getpid());
    if (length < 0 || (size_t)length >= sizeof temporary) {
        fprintf(stderr, "f401_shim: cannot stage %s: path too long\n", path);
        return;
    }
    int fd = open(temporary, O_WRONLY | O_CREAT | O_TRUNC, mode);
    if (fd < 0) {
        fprintf(stderr, "f401_shim: cannot stage %s: %s\n", path, strerror(errno));
        return;
    }
    size_t size = 0;
    while (contents[size] != '\0')
        size++;
    size_t offset = 0;
    while (offset < size) {
        ssize_t written = write(fd, contents + offset, size - offset);
        if (written <= 0)
            break;
        offset += (size_t)written;
    }
    int saved = errno;
    close(fd);
    chmod(temporary, mode);
    if (offset != size) {
        unlink(temporary);
        fprintf(stderr, "f401_shim: cannot stage %s: %s\n", path, strerror(saved));
        return;
    }
    if (rename(temporary, path) != 0) {
        fprintf(stderr, "f401_shim: cannot stage %s: %s\n", path, strerror(errno));
        unlink(temporary);
    }
}

int main(int argc, char **argv) {
    if (argc < 2) return 64;
    absolutize_compat();
    mkdir("/tmp/f4-01", 0755);
    symlink("/Volumes/SystemRoot/tmp/f4-01/xsh-src", "/tmp/f4-01/xsh-src");
    write_file("/usr/bin/bg", bg_script, 0755);
    if (access(git_binary, X_OK) == 0) {
        write_file("/usr/bin/git", git_wrapper, 0755);
        if (access("/etc/gitconfig", F_OK) != 0)
            write_file("/etc/gitconfig", git_config, 0644);
    }
    if (access(python_binary, X_OK) == 0)
        write_file("/usr/bin/python3", python_wrapper, 0755);
    if (chdir("/tmp/f4-01/xsh-src") != 0) return 65;
    execv(argv[1], &argv[1]);
    return 127;
}
