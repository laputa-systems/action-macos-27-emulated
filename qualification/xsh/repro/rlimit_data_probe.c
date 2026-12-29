/* Guest probe: RLIMIT_DATA vs mmap, the limit the xsh-fuzz sandbox sets on
 * its worker process (crates/xsh-fuzz/src/harness.rs exec_worker:
 * `limit(Resource::Data, 1 << 30)`, with the comment "Enforced on Linux only;
 * the parent's footprint sampling is the bound everywhere").
 *
 * macOS (XNU) enforces RLIMIT_DATA only on the brk() data segment; mmap() is
 * not limited by it. Linux enforces RLIMIT_DATA on private writable mappings
 * (mmap MAP_PRIVATE|MAP_ANONYMOUS) since 4.7. The xsh-fuzz sandbox child
 * therefore sees its allocation failure on Darling (a Linux host) although
 * the RSS sampling reports only ~70 MB.
 *
 * The probe sets RLIMIT_DATA = 1 GiB, reports /proc/self/status VmData, then
 * reserves private anonymous mappings in 16 MiB chunks without touching them
 * until mmap fails (or RESERVE_LIMIT is reached), printing the bytes it could
 * reserve and the failure errno. A Darwin-faithful emulation reserves the
 * whole RESERVE_LIMIT (4 GiB); Linux enforcement fails near 1 GiB.
 *
 * Runs inside the guest (zig via toolchain/zigcc, -target aarch64-macos.27.0).
 */
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <unistd.h>

#define CHUNK (16u << 20)
#define RESERVE_LIMIT (4ull << 30)

static unsigned long long vmdata_kib(void) {
    FILE *status = fopen("/proc/self/status", "r");
    if (status == NULL) return 0;
    char line[256];
    unsigned long long kib = 0;
    while (fgets(line, sizeof line, status) != NULL) {
        if (strncmp(line, "VmData:", 7) == 0) {
            sscanf(line + 7, "%llu", &kib);
            break;
        }
    }
    fclose(status);
    return kib;
}

int main(int argc, char **argv) {
    int set_limit = 1;
    if (argc > 1 && strcmp(argv[1], "nolimit") == 0) set_limit = 0;

    struct rlimit before;
    getrlimit(RLIMIT_DATA, &before);
    printf("rlimit_data_before cur=%llu max=%llu vmdata_kib=%llu\n",
           (unsigned long long)before.rlim_cur, (unsigned long long)before.rlim_max,
           vmdata_kib());

    if (set_limit) {
        struct rlimit wanted = { .rlim_cur = 1ull << 30, .rlim_max = 1ull << 30 };
        int rc = setrlimit(RLIMIT_DATA, &wanted);
        printf("setrlimit_data_1GiB rc=%d errno=%d\n", rc, errno);
    }
    struct rlimit after;
    getrlimit(RLIMIT_DATA, &after);
    printf("rlimit_data_after cur=%llu max=%llu vmdata_kib=%llu\n",
           (unsigned long long)after.rlim_cur, (unsigned long long)after.rlim_max,
           vmdata_kib());

    unsigned long long reserved = 0;
    unsigned long long chunks = 0;
    void *first = NULL;
    while (reserved < RESERVE_LIMIT) {
        void *mapping = mmap(NULL, CHUNK, PROT_READ | PROT_WRITE,
                             MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
        if (mapping == MAP_FAILED) {
            printf("mmap failed errno=%d (%s) after reserved=%llu chunks=%llu vmdata_kib=%llu\n",
                   errno, strerror(errno), reserved, chunks, vmdata_kib());
            break;
        }
        if (first == NULL) first = mapping;
        reserved += CHUNK;
        chunks += 1;
    }
    printf("reserved_bytes=%llu chunks=%llu vmdata_kib=%llu set_limit=%d\n",
           reserved, chunks, vmdata_kib(), set_limit);
    if (first != NULL) munmap(first, CHUNK);
    return reserved >= RESERVE_LIMIT ? 0 : 2;
}
