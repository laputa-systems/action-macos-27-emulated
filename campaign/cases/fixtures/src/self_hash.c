#include <CommonCrypto/CommonDigest.h>
#include <fcntl.h>
#include <mach-o/dyld.h>
#include <mach-o/loader.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

int main(void) {
    uint32_t size = 4096;
    char *path = malloc(size);
    if (!path)
        return 1;
    while (_NSGetExecutablePath(path, &size) != 0) {
        char *next = realloc(path, size);
        if (!next) {
            free(path);
            return 1;
        }
        path = next;
    }
    int fd = open(path, O_RDONLY);
    if (fd < 0) {
        perror("open");
        free(path);
        return 1;
    }
    CC_SHA256_CTX ctx;
    CC_SHA256_Init(&ctx);
    unsigned char buf[4096];
    unsigned char digest[CC_SHA256_DIGEST_LENGTH];
    size_t total = 0;
    ssize_t n;
    while ((n = read(fd, buf, sizeof(buf))) > 0) {
        CC_SHA256_Update(&ctx, buf, (CC_LONG)n);
        total += (size_t)n;
    }
    close(fd);
    CC_SHA256_Final(digest, &ctx);
    free(path);
    printf("size=%zu\n", total);
    printf("sha256=");
    for (int i = 0; i < CC_SHA256_DIGEST_LENGTH; i++)
        printf("%02x", digest[i]);
    printf("\n");
    return 0;
}
