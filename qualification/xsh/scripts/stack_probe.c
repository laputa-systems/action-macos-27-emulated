#include <stdio.h>
#include <sys/resource.h>

/* Keep the frame out of main so the inherited limit is visible even on a fault. */
static __attribute__((noinline)) int touch_stack(void) {
    volatile unsigned char frame[512 * 1024];
    int pages = 0;
    for (size_t offset = 0; offset < sizeof frame; offset += 4096) {
        frame[offset] = 1;
        pages += frame[offset];
    }
    return pages;
}

int main(void) {
    struct rlimit limit;
    if (getrlimit(RLIMIT_STACK, &limit) != 0)
        return 2;
    printf("stack soft=%llu hard=%llu\n", (unsigned long long)limit.rlim_cur,
           (unsigned long long)limit.rlim_max);
    fflush(stdout);
    int pages = touch_stack();
    printf("touched=%d\n", pages);
    return pages == 128 ? 0 : 1;
}
