/* Guest-only check that the emulated RLIMIT_DATA never touches the host's.
 *
 * Read /proc/self/limits (the Linux host's RLIMIT_DATA of this process)
 * before and after the guest sets its Darwin RLIMIT_DATA; the host values
 * must not change. When the guest is started under an externally lowered host
 * RLIMIT_DATA (4 GiB, via the loader's ulimit), the guest sees it, cannot
 * raise above it, and the host limit stays as imposed.
 *
 * This program has no native oracle (macOS has no /proc); its markers are
 * asserted by the f4-semantics workflow.
 */
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <unistd.h>

#define GIB (1ULL << 30)

struct host_data_limit {
    int present;
    int soft_unlimited;
    int hard_unlimited;
    unsigned long long soft;
    unsigned long long hard;
};

static struct host_data_limit read_host_limit(void) {
    struct host_data_limit out;
    memset(&out, 0, sizeof out);
    FILE *f = fopen("/proc/self/limits", "r");
    if (f == NULL) return out;
    char line[512];
    while (fgets(line, sizeof line, f) != NULL) {
        char *label = strstr(line, "Max data size");
        if (label == NULL) continue;
        char soft[32] = {0}, hard[32] = {0};
        if (sscanf(label + strlen("Max data size"), "%31s %31s", soft, hard) == 2) {
            out.present = 1;
            out.soft_unlimited = strcmp(soft, "unlimited") == 0;
            out.hard_unlimited = strcmp(hard, "unlimited") == 0;
            out.soft = strtoull(soft, NULL, 10);
            out.hard = strtoull(hard, NULL, 10);
        }
        break;
    }
    fclose(f);
    return out;
}

static int same_host(const struct host_data_limit *a, const struct host_data_limit *b) {
    return a->present && b->present &&
           a->soft_unlimited == b->soft_unlimited && a->hard_unlimited == b->hard_unlimited &&
           a->soft == b->soft && a->hard == b->hard;
}

int main(void) {
    setvbuf(stdout, NULL, _IONBF, 0);
    struct host_data_limit before = read_host_limit();
    /* The external run starts under a lowered host limit (the environment
     * does not reach the guest command line, so the host limit itself says). */
    int external = before.present && !(before.soft_unlimited && before.hard_unlimited);
    printf("host_limit_present=%d\n", before.present);

    struct rlimit got = {0, 0};
    int rc = getrlimit(RLIMIT_DATA, &got);
    printf("guest_default_get_rc=%d\n", rc);

    if (external) {
        int seen = rc == 0 &&
                   got.rlim_cur == before.soft && got.rlim_max == before.hard &&
                   !before.soft_unlimited && !before.hard_unlimited;
        printf("external_guest_sees_host_limit=%d\n", seen);

        struct rlimit raise = {512ULL * GIB, 512ULL * GIB};
        errno = 0;
        rc = setrlimit(RLIMIT_DATA, &raise);
        printf("external_raise_rc=%d errno=%d\n", rc, rc == 0 ? 0 : errno);

        struct rlimit small = {1ULL * GIB, 1ULL * GIB};
        errno = 0;
        rc = setrlimit(RLIMIT_DATA, &small);
        printf("external_1g_rc=%d errno=%d\n", rc, rc == 0 ? 0 : errno);

        struct host_data_limit after = read_host_limit();
        int unchanged = same_host(&before, &after);
        printf("external_host_unchanged=%d\n", unchanged);
        printf("host_rlimit_unchanged=%d\n", unchanged);
        return 0;
    }

    int before_unlimited = before.present && before.soft_unlimited && before.hard_unlimited;
    printf("host_before_unlimited=%d\n", before_unlimited);

    struct rlimit set = {1ULL << 40, 1ULL << 40}; /* 1 TiB, above the arm64 VM map size */
    errno = 0;
    rc = setrlimit(RLIMIT_DATA, &set);
    printf("guest_set_1t_rc=%d errno=%d\n", rc, rc == 0 ? 0 : errno);

    struct host_data_limit after_set = read_host_limit();
    int after_set_unlimited = after_set.present && after_set.soft_unlimited && after_set.hard_unlimited;
    printf("host_after_set_unlimited=%d\n", after_set_unlimited);

    struct rlimit lower = {512ULL * GIB, 1ULL << 40};
    errno = 0;
    rc = setrlimit(RLIMIT_DATA, &lower);
    printf("guest_lower_512g_rc=%d errno=%d\n", rc, rc == 0 ? 0 : errno);

    struct host_data_limit after_lower = read_host_limit();
    int after_lower_unlimited = after_lower.present && after_lower.soft_unlimited && after_lower.hard_unlimited;
    printf("host_after_lower_unlimited=%d\n", after_lower_unlimited);

    rc = getrlimit(RLIMIT_DATA, &got);
    printf("guest_values_kept=%d\n",
           rc == 0 && got.rlim_cur == 512ULL * GIB && got.rlim_max == (1ULL << 40));

    int unchanged = same_host(&before, &after_set) && same_host(&before, &after_lower);
    printf("host_rlimit_unchanged=%d\n", unchanged);
    return 0;
}
