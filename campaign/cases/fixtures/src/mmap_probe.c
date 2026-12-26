#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

int main(void) {
    umask(0);
    int fd = open("mmap.bin", O_CREAT | O_TRUNC | O_RDWR, 0644);
    if (fd < 0)
        return 1;
    char block[32768];
    memset(block, 'A', sizeof(block));
    if (write(fd, block, sizeof(block)) != (ssize_t)sizeof(block))
        return 1;
    void *p = mmap(NULL, 32768, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    printf("shared_mmap_ok=%d\n", p != MAP_FAILED ? 1 : 0);
    if (p == MAP_FAILED)
        return 1;
    printf("initial_byte=%c\n", ((char *)p)[0]);
    ((char *)p)[0] = 'B';
    ((char *)p)[32767] = 'C';
    printf("msync=%d\n", msync(p, 32768, MS_SYNC));
    printf("munmap=%d\n", munmap(p, 32768));
    char r = 0;
    pread(fd, &r, 1, 0);
    printf("shared_byte0=%c\n", r);
    pread(fd, &r, 1, 32767);
    printf("shared_byte_last=%c\n", r);
    void *q = mmap(NULL, 32768, PROT_READ | PROT_WRITE, MAP_PRIVATE, fd, 0);
    printf("private_mmap_ok=%d\n", q != MAP_FAILED ? 1 : 0);
    if (q != MAP_FAILED) {
        ((char *)q)[1] = 'Z';
        munmap(q, 32768);
    }
    pread(fd, &r, 1, 1);
    printf("private_unchanged=%d\n", r == 'A' ? 1 : 0);
    void *a = mmap(NULL, 32768, PROT_READ | PROT_WRITE, MAP_ANON | MAP_PRIVATE, -1, 0);
    printf("anon_mmap_ok=%d\n", a != MAP_FAILED ? 1 : 0);
    if (a != MAP_FAILED) {
        ((char *)a)[0] = 'Q';
        printf("anon_byte=%c\n", ((char *)a)[0]);
        printf("mprotect_ro=%d\n", mprotect(a, 32768, PROT_READ));
        printf("mprotect_rw=%d\n", mprotect(a, 32768, PROT_READ | PROT_WRITE));
        printf("munmap_anon=%d\n", munmap(a, 32768));
    }
    close(fd);
    unlink("mmap.bin");
    return 0;
}
