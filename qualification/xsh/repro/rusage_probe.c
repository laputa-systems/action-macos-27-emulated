/* Guest probe: proc_pid_rusage(RUSAGE_INFO_V2) ri_phys_footprint, the signal
 * the xsh-fuzz Sandbox samples (crates/xsh-fuzz/src/harness.rs `footprint`)
 * against a 256 MiB default memory limit while it waits for a generated
 * program. Prints the probe's own footprint and that of a sleeping child and a
 * child holding a large buffer, next to getrusage(RUSAGE_SELF) for scale.
 *
 * Runs inside the guest (zig cc -target aarch64-macos.27.0).
 */
#include <errno.h>
#include <libproc.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/wait.h>
#include <unistd.h>

static void footprint(const char *label, int pid) {
    struct rusage_info_v2 info;
    memset(&info, 0, sizeof info);
    errno = 0;
    int rc = proc_pid_rusage(pid, RUSAGE_INFO_V2, (rusage_info_t *)&info);
    printf("%s pid=%d rc=%d errno=%d resident=%llu footprint=%llu\n",
           label, pid, rc, errno,
           (unsigned long long)info.ri_resident_size,
           (unsigned long long)info.ri_phys_footprint);
    fflush(stdout);
}

int main(void) {
    struct rusage self_usage;
    memset(&self_usage, 0, sizeof self_usage);
    getrusage(RUSAGE_SELF, &self_usage);
    printf("getrusage-self ru_maxrss=%ld\n", (long)self_usage.ru_maxrss);
    footprint("self-before", (int)getpid());

    size_t bytes = 64u << 20;
    volatile unsigned char *held = malloc(bytes);
    if (held != NULL) {
        for (size_t i = 0; i < bytes; i += 4096) {
            held[i] = (unsigned char)(i / 4096);
        }
    }
    unsigned long touch = 0;
    if (held != NULL) {
        for (size_t i = 0; i < bytes; i += 4096) {
            touch += held[i];
        }
    }
    printf("self-touched-pages=%lu\n", (unsigned long)(bytes / 4096));
    printf("self-touch-sum=%lu\n", touch);
    footprint("self-after-64MiB", (int)getpid());

    pid_t sleeper = fork();
    if (sleeper == 0) {
        sleep(5);
        _exit(0);
    }
    usleep(200 * 1000);
    footprint("sleeper-child", (int)sleeper);
    kill(sleeper, SIGKILL);
    waitpid(sleeper, NULL, 0);

    pid_t holder = fork();
    if (holder == 0) {
        size_t big = 160u << 20;
        volatile unsigned char *buffer = malloc(big);
        if (buffer != NULL) {
            for (size_t i = 0; i < big; i += 4096) {
                buffer[i] = (unsigned char)(i / 4096);
            }
        }
        unsigned long sum = 0;
        if (buffer != NULL) {
            for (size_t i = 0; i < big; i += 4096) {
                sum += buffer[i];
            }
        }
        printf("holder-touch-sum=%lu\n", sum);
        fflush(stdout);
        sleep(5);
        _exit(0);
    }
    usleep(500 * 1000);
    footprint("holder-child-160MiB", (int)holder);
    kill(holder, SIGKILL);
    waitpid(holder, NULL, 0);

    footprint("nonexistent", 1234567);
    return 0;
}
