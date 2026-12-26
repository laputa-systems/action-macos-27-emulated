#include <mach/mach_time.h>
#include <stdint.h>
#include <stdio.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>

static long elapsed_ms(struct timespec a, struct timespec b) {
    return (b.tv_sec - a.tv_sec) * 1000L + (b.tv_nsec - a.tv_nsec) / 1000000L;
}

int main(void) {
    struct timespec t1, t2, res;
    int r1 = clock_gettime(CLOCK_MONOTONIC, &t1);
    struct timespec sl = {0, 20000000};
    int nr = nanosleep(&sl, NULL);
    int r2 = clock_gettime(CLOCK_MONOTONIC, &t2);
    long d = elapsed_ms(t1, t2);
    printf("monotonic_rc=%d\n", (r1 == 0 && r2 == 0) ? 1 : 0);
    printf("nanosleep_rc=%d\n", nr);
    printf("monotonic_advanced=%d\n", (d >= 10 && d < 5000) ? 1 : 0);
    printf("clock_getres_rc=%d\n", clock_getres(CLOCK_MONOTONIC, &res));
    printf("clock_getres_positive=%d\n", (res.tv_sec > 0 || res.tv_nsec > 0) ? 1 : 0);
    struct timeval tv;
    printf("gettimeofday_rc=%d\n", gettimeofday(&tv, NULL));
    printf("realtime_valid=%d\n", tv.tv_sec > 1700000000 ? 1 : 0);
    printf("time_positive=%d\n", time(NULL) > 1700000000 ? 1 : 0);
    struct timespec rt;
    printf("realtime_clock_rc=%d\n", clock_gettime(CLOCK_REALTIME, &rt));
    uint64_t m1 = mach_absolute_time();
    struct timespec sl2 = {0, 5000000};
    nanosleep(&sl2, NULL);
    uint64_t m2 = mach_absolute_time();
    printf("mach_monotonic=%d\n", m2 >= m1 ? 1 : 0);
    return 0;
}
