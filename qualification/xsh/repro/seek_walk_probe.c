/* Guest probe: APFS-style SEEK_DATA/SEEK_HOLE range walk of a sparse file
 * whose size is not a multiple of 4096, mirroring xsh fs.data_ranges() in
 * src/modules/fs/prims.rs and the frozen stdlib test
 * tests/xsh/stdlib/fs_prims.xsh::test_copy_file_sparse_always_turns_zero_blocks_into_holes.
 *
 * The file has the test's shape: blocks 0..255 punched to holes, one written
 * 4096-byte block with "data" at offset 1048576, the rest a hole, and a size of
 * 2097156 bytes (the final 4-byte partial block is data on APFS). The walk
 * prints every (offset, length) extent it gets and stops after MAX_STEPS
 * iterations; a walk that never advances reports NO-PROGRESS and exits 2.
 *
 * On macOS the walk returns [{1048576, 4096}, {2097152, 4}]. Inside Darling the
 * compat library's lseek interposer must make SEEK_DATA and SEEK_HOLE agree on
 * that final partial block.
 *
 * Runs inside the guest (zig via toolchain/zigcc, -target aarch64-macos.27.0).
 */
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#ifndef SEEK_DATA
#define SEEK_DATA 4
#define SEEK_HOLE 3
#endif

#define FILE_SIZE 2097156ULL
#define MAX_STEPS 16

static int write_full(int fd, const void *buffer, size_t count, off_t at) {
    const unsigned char *cursor = buffer;
    while (count > 0) {
        ssize_t done = pwrite(fd, cursor, count, at);
        if (done < 0) {
            if (errno == EINTR) continue;
            return -1;
        }
        cursor += done;
        at += done;
        count -= (size_t)done;
    }
    return 0;
}

int main(void) {
    static char fallback[4096];
    const char *path = getenv("SEEK_WALK_PATH");
    if (path == NULL || path[0] == '\0') {
        const char *tmp = getenv("TMPDIR");
        if (tmp == NULL || tmp[0] == '\0') tmp = "/tmp";
        size_t len = strlen(tmp);
        while (len > 1 && tmp[len - 1] == '/') len--;
        snprintf(fallback, sizeof fallback, "%.*s/seek-walk-%d.bin", (int)len, tmp, (int)getpid());
        path = fallback;
    }
    int fd = open(path, O_RDWR | O_CREAT | O_TRUNC, 0600);
    if (fd < 0) {
        printf("open create failed errno=%d\n", errno);
        return 3;
    }
    /* xsh copy_stream(..., sparse: "always") writes only the block that holds
     * non-zero bytes and leaves every zero block a hole: one 4096-byte block
     * at offset 1048576 holding "data" followed by zeros, then the file length
     * is set to 2097156. */
    static unsigned char block[4096];
    memset(block, 0, sizeof block);
    memcpy(block, "data", 4);
    if (write_full(fd, block, sizeof block, 1048576) < 0) {
        printf("write data block failed errno=%d\n", errno);
        return 3;
    }
    /* copy_stream sets the length before it punches the collected holes. */
    if (ftruncate(fd, (off_t)FILE_SIZE) != 0) {
        printf("ftruncate errno=%d\n", errno);
        return 3;
    }
    /* Punch the two zero runs as xsh copy_stream's holes do (the written block
     * keeps its 4096 bytes). */
    struct { unsigned int flags; unsigned int reserved; long long offset; long long length; } hole;
    memset(&hole, 0, sizeof hole);
    hole.offset = 0;
    hole.length = 1048576;
    if (fcntl(fd, F_PUNCHHOLE, &hole) != 0 && errno != ENOTSUP && errno != EINVAL && errno != ENOTTY) {
        printf("punch hole1 errno=%d\n", errno);
        return 3;
    }
    memset(&hole, 0, sizeof hole);
    /* copy_stream collects the trailing zero blocks as one hole of length
     * 1044484 ending at 2097156 and punch_hole aligns both bounds to 4096:
     * offset 1052672, length 2097152 - 1052672. The 4-byte partial tail
     * block is left outside the punch, which is exactly the APFS state the
     * test asserts reports as data. */
    hole.offset = 1052672;
    hole.length = 1044480;
    if (fcntl(fd, F_PUNCHHOLE, &hole) != 0 && errno != ENOTSUP && errno != EINVAL && errno != ENOTTY) {
        printf("punch hole2 errno=%d\n", errno);
        return 3;
    }
    struct stat status;
    if (fstat(fd, &status) != 0) {
        printf("fstat errno=%d\n", errno);
        return 3;
    }
    printf("size=%lld blocks_512=%lld\n", (long long)status.st_size, (long long)status.st_blocks);

    int walk = open(path, O_RDONLY);
    if (walk < 0) {
        printf("open walk errno=%d\n", errno);
        return 3;
    }
    unsigned long long position = 0;
    unsigned long long size = (unsigned long long)status.st_size;
    int steps = 0;
    int progress_failure = 0;
    while (position < size && steps < MAX_STEPS) {
        errno = 0;
        off_t data = lseek(walk, (off_t)position, SEEK_DATA);
        int data_errno = errno;
        if (data < 0) {
            if (data_errno == ENXIO) {
                printf("step=%d position=%llu SEEK_DATA=ENXIO stop\n", steps, position);
                break;
            }
            if (data_errno == EINVAL || data_errno == ENOTSUP) {
                printf("step=%d position=%llu SEEK_DATA=EINVAL unsupported stop\n", steps, position);
                break;
            }
            printf("step=%d position=%llu SEEK_DATA error errno=%d\n", steps, position, data_errno);
            return 3;
        }
        errno = 0;
        off_t hole_start = lseek(walk, data, SEEK_HOLE);
        int hole_errno = errno;
        if (hole_start < 0) {
            printf("step=%d position=%llu data=%lld SEEK_HOLE error errno=%d\n",
                   steps, position, (long long)data, hole_errno);
            return 3;
        }
        unsigned long long end = (unsigned long long)hole_start;
        if (end > size) end = size;
        printf("step=%d position=%llu data=%lld hole=%lld length=%lld\n",
               steps, position, (long long)data, (long long)hole_start,
               (long long)(end - (unsigned long long)data));
        steps += 1;
        if ((unsigned long long)data >= size) {
            break;
        }
        if (end <= position) {
            printf("NO-PROGRESS step=%d position=%llu data=%lld hole=%lld\n",
                   steps, position, (long long)data, (long long)hole_start);
            progress_failure = 1;
            break;
        }
        position = end;
    }
    close(walk);
    close(fd);
    if (progress_failure) {
        return 2;
    }
    if (steps >= MAX_STEPS) {
        printf("STEP-LIMIT steps=%d position=%llu\n", steps, position);
        return 2;
    }
    printf("walk done: steps=%d position=%llu\n", steps, position);
    return 0;
}
