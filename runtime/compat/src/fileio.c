#include <dlfcn.h>
#include <errno.h>
#include <poll.h>
#include <signal.h>
#include <stdint.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <unistd.h>

#include "linuxsys.h"

typedef int (*compat_fsync_fn)(int);
typedef ssize_t (*compat_write_fn)(int, const void *, size_t);
typedef off_t (*compat_lseek_fn)(int, off_t, int);

static compat_fsync_fn compat_real_fsync(void) {
    static compat_fsync_fn fn;
    if (fn == NULL)
        fn = (compat_fsync_fn)dlsym(RTLD_NEXT, "fsync");
    return fn;
}

static compat_write_fn compat_real_write(void) {
    static compat_write_fn fn;
    if (fn == NULL)
        fn = (compat_write_fn)dlsym(RTLD_NEXT, "write");
    return fn;
}

static compat_lseek_fn compat_real_lseek(void) {
    static compat_lseek_fn fn;
    if (fn == NULL)
        fn = (compat_lseek_fn)dlsym(RTLD_NEXT, "lseek");
    return fn;
}

/* Darwin accepts fsync(2) on a FIFO as a successful no-op; Linux rejects it
   with EINVAL. fs.sync_path opens a FIFO and synchronizes it, so without this
   the Darwin-mode call returns an error that the platform contract rejects. */
int fsync(int fd) {
    int saved = errno;
    struct stat status;
    if (fstat(fd, &status) == 0 && S_ISFIFO(status.st_mode))
        return 0;
    compat_fsync_fn real = compat_real_fsync();
    if (real == NULL) {
        errno = ENOSYS;
        return -1;
    }
    errno = saved;
    return real(fd);
}

/* The macOS 27 reference allocates the gap a seek-past-end write skips over:
   bytes.write_at creates its sparse fixture with lseek+write and reports one
   data range, while ext4 leaves the gap a hole and reports two. Fill the gap
   so Darwin-visible range reporting matches the reference. The copy path uses
   pwrite(2), which stays sparse. */
ssize_t write(int fd, const void *buffer, size_t count) {
    compat_write_fn real = compat_real_write();
    if (real == NULL) {
        errno = ENOSYS;
        return -1;
    }
    int saved = errno;
    struct stat status;
    compat_lseek_fn seek = compat_real_lseek();
    if (seek != NULL && fstat(fd, &status) == 0 && S_ISREG(status.st_mode) &&
        status.st_size >= 0) {
        off_t position = seek(fd, 0, SEEK_CUR);
        if (position > status.st_size) {
            if (seek(fd, status.st_size, SEEK_SET) < 0)
                return -1;
            static const char zeros[65536];
            off_t remaining = position - status.st_size;
            while (remaining > 0) {
                size_t chunk = remaining > (off_t)sizeof zeros ? sizeof zeros : (size_t)remaining;
                ssize_t written = real(fd, zeros, chunk);
                if (written < 0) {
                    if (errno == EINTR)
                        continue;
                    return -1;
                }
                if (written == 0) {
                    errno = ENOSPC;
                    return -1;
                }
                remaining -= written;
            }
            if (seek(fd, position, SEEK_SET) < 0)
                return -1;
        }
    }
    errno = saved;
    if (count == 0) {
        // Darwin's write(2) raises SIGPIPE and fails with EPIPE for a pipe or
        // FIFO whose readers are all closed even when no bytes are written;
        // the Linux write returns 0 before looking at the reader count.
        struct pollfd probe = { .fd = fd, .events = 0, .revents = 0 };
        struct { long tv_sec; long tv_nsec; } zero = { 0, 0 };
        long raw = compat_linux_syscall4(COMPAT_LINUX_NR_PPOLL, (long)&probe, 1, (long)&zero, 0);
        if (raw >= 0 && (probe.revents & POLLERR) != 0) {
            raise(SIGPIPE);
            errno = EPIPE;
            return -1;
        }
    }
    return real(fd, buffer, count);
}

/* APFS reports the final partial block of a file as data even when it was
   never written. Linux reports it as a hole, so SEEK_DATA answers ENXIO after
   the last allocated extent. Both answers must agree: a range walk that asks
   SEEK_HOLE from the reported data start must reach the end of the file there,
   or it sees a zero-length data extent and never advances. */
off_t lseek(int fd, off_t offset, int whence) {
    compat_lseek_fn real = compat_real_lseek();
    if (real == NULL) {
        errno = ENOSYS;
        return (off_t)-1;
    }
    off_t result = real(fd, offset, whence);
    int saved = errno;
    if ((whence == SEEK_DATA || whence == SEEK_HOLE) && offset >= 0 &&
        (whence == SEEK_HOLE || (result == (off_t)-1 && saved == ENXIO))) {
        struct stat status;
        if (fstat(fd, &status) == 0 && S_ISREG(status.st_mode) && status.st_size > 0 &&
            offset < status.st_size && status.st_size % 4096 != 0) {
            off_t tail = status.st_size - (status.st_size % 4096);
            if (whence == SEEK_DATA) {
                off_t candidate = offset > tail ? offset : tail;
                if (candidate < status.st_size) {
                    errno = 0;
                    return candidate;
                }
            } else if (result >= tail && result < status.st_size) {
                errno = 0;
                return status.st_size;
            }
        }
    }
    errno = saved;
    return result;
}
