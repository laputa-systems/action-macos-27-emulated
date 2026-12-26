#include <inttypes.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

__attribute__((noinline)) long sum12(long a1, long a2, long a3, long a4, long a5, long a6,
                                     long a7, long a8, long a9, long a10, long a11, long a12) {
    return a1 + 2 * a2 + 3 * a3 + 4 * a4 + 5 * a5 + 6 * a6 + 7 * a7 + 8 * a8 +
           9 * a9 + 10 * a10 + 11 * a11 + 12 * a12;
}

__attribute__((noinline)) double dsum12(double d1, double d2, double d3, double d4, double d5,
                                        double d6, double d7, double d8, double d9, double d10,
                                        double d11, double d12) {
    return d1 + 2 * d2 + 3 * d3 + 4 * d4 + 5 * d5 + 6 * d6 + 7 * d7 + 8 * d8 +
           9 * d9 + 10 * d10 + 11 * d11 + 12 * d12;
}

struct triple {
    long a;
    double b;
    long c;
};

__attribute__((noinline)) struct triple make_triple(long a, double b, long c) {
    struct triple t = {a, b, c};
    return t;
}

__attribute__((noinline)) long sum_mixed(long a1, long a2, long a3, long a4, long a5, long a6,
                                         long a7, long a8, double d1, double d2, double d3,
                                         double d4, double d5, double d6, double d7, double d8,
                                         long a9, double d9, long a10) {
    return a1 + a2 + a3 + a4 + a5 + a6 + a7 + a8 + a9 + a10 +
           (long)(d1 + d2 + d3 + d4 + d5 + d6 + d7 + d8 + d9);
}

__attribute__((noinline)) long sum_var(int n, ...) {
    va_list ap;
    va_start(ap, n);
    long total = 0;
    for (int i = 0; i < n; i++)
        total += va_arg(ap, long) * (i + 1);
    va_end(ap);
    return total;
}

int main(void) {
    long s = sum12(1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12);
    printf("sum12=%ld\n", s);
    double ds = dsum12(1.5, 2.25, 3.125, 4.0625, 5.5, 6.75, 7.875, 8.125, 9.25, 10.375, 11.625, 12.75);
    printf("dsum12=%.4f\n", ds);
    struct triple t = make_triple(7, 3.5, 9);
    uint64_t bbits = 0;
    memcpy(&bbits, &t.b, 8);
    printf("triple=%ld:%016" PRIx64 ":%ld\n", t.a, bbits, t.c);
    long m = sum_mixed(1, 2, 3, 4, 5, 6, 7, 8, 0.5, 1.5, 2.5, 3.5, 4.5, 5.5, 6.5, 7.5, 9, 8.5, 10);
    printf("mixed=%ld\n", m);
    long v = sum_var(12, 1L, 2L, 3L, 4L, 5L, 6L, 7L, 8L, 9L, 10L, 11L, 12L);
    printf("varargs=%ld\n", v);
    return 0;
}
