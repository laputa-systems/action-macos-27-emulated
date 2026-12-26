#include <CommonCrypto/CommonDigest.h>
#include <stdint.h>
#include <stdio.h>
#include <unistd.h>

int main(void) {
    unsigned char buf[4096];
    unsigned char digest[CC_SHA256_DIGEST_LENGTH];
    CC_SHA256_CTX ctx;
    CC_SHA256_Init(&ctx);
    uint64_t fnv = 1469598103934665603ULL;
    size_t total = 0;
    for (;;) {
        ssize_t n = read(0, buf, sizeof(buf));
        if (n < 0) {
            perror("read");
            return 1;
        }
        if (n == 0)
            break;
        CC_SHA256_Update(&ctx, buf, (CC_LONG)n);
        for (ssize_t i = 0; i < n; i++) {
            fnv ^= buf[i];
            fnv *= 1099511628211ULL;
        }
        total += (size_t)n;
    }
    CC_SHA256_Final(digest, &ctx);
    printf("bytes=%zu\n", total);
    printf("fnv=%016llx\n", (unsigned long long)fnv);
    printf("sha256=");
    for (int i = 0; i < CC_SHA256_DIGEST_LENGTH; i++)
        printf("%02x", digest[i]);
    printf("\n");
    return 0;
}
