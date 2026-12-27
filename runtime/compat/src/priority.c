#include <errno.h>
#include <sys/resource.h>
#include <sys/types.h>
#include <unistd.h>

/* Darling exposes the Linux kernel's raw getpriority value (20 - nice) as the
   Darwin result, whose range is the negated priority (-20..20 with 0 the
   default). Its nice(3) also derives the increment from that raw value, so
   nice(3) from the default priority lands on the lowest priority. Use the raw
   Linux syscalls and present the Darwin range. */

#define COMPAT_LINUX_NR_SETPRIORITY 140
#define COMPAT_LINUX_NR_GETPRIORITY 141
#define COMPAT_LINUX_NICE_LIMIT_HIGH 19
#define COMPAT_LINUX_NICE_LIMIT_LOW (-20)

static long compat_raw_syscall3(long number, long first, long second, long third) {
    register long x8 __asm__("x8") = number;
    register long x0 __asm__("x0") = first;
    register long x1 __asm__("x1") = second;
    register long x2 __asm__("x2") = third;
    __asm__ volatile("svc #0"
                     : "+r"(x0)
                     : "r"(x8), "r"(x1), "r"(x2)
                     : "memory", "cc");
    return x0;
}

static int compat_priority_error(long result) {
    if (result < 0 && result > -4096) {
        errno = (int)(-result);
        return 1;
    }
    return 0;
}

int getpriority(int which, id_t who) {
    long result = compat_raw_syscall3(COMPAT_LINUX_NR_GETPRIORITY, which, (long)who, 0);
    if (compat_priority_error(result))
        return -1;
    return (int)(20 - result);
}

int setpriority(int which, id_t who, int priority) {
    long result = compat_raw_syscall3(COMPAT_LINUX_NR_SETPRIORITY, which, (long)who, priority);
    if (compat_priority_error(result))
        return -1;
    return 0;
}

int nice(int increment) {
    long current = compat_raw_syscall3(COMPAT_LINUX_NR_GETPRIORITY, PRIO_PROCESS, 0, 0);
    if (compat_priority_error(current))
        return -1;
    long priority = 20 - current + increment;
    if (priority > COMPAT_LINUX_NICE_LIMIT_HIGH)
        priority = COMPAT_LINUX_NICE_LIMIT_HIGH;
    if (priority < COMPAT_LINUX_NICE_LIMIT_LOW)
        priority = COMPAT_LINUX_NICE_LIMIT_LOW;
    long result = compat_raw_syscall3(COMPAT_LINUX_NR_SETPRIORITY, PRIO_PROCESS, 0, priority);
    if (compat_priority_error(result))
        return -1;
    long applied = compat_raw_syscall3(COMPAT_LINUX_NR_GETPRIORITY, PRIO_PROCESS, 0, 0);
    if (compat_priority_error(applied))
        return -1;
    return (int)(20 - applied);
}
