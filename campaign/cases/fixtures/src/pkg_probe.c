#include <CommonCrypto/CommonDigest.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

struct tar_header {
    char name[100];
    char mode[8];
    char uid[8];
    char gid[8];
    char size[12];
    char mtime[12];
    char chksum[8];
    char typeflag;
    char linkname[100];
    char magic[6];
    char version[2];
    char uname[32];
    char gname[32];
    char devmajor[8];
    char devminor[8];
    char prefix[155];
    char pad[12];
};

static unsigned long fnv1a(const unsigned char *p, size_t n) {
    unsigned long h = 1469598103934665603UL;
    for (size_t i = 0; i < n; i++) {
        h ^= p[i];
        h *= 1099511628211UL;
    }
    return h;
}

static void write_tar_header(struct tar_header *h, const char *name, size_t size) {
    memset(h, 0, sizeof(*h));
    snprintf(h->name, sizeof(h->name), "%s", name);
    snprintf(h->mode, sizeof(h->mode), "%07o", 0644);
    snprintf(h->uid, sizeof(h->uid), "%07o", 0);
    snprintf(h->gid, sizeof(h->gid), "%07o", 0);
    snprintf(h->size, sizeof(h->size), "%011lo", (unsigned long)size);
    snprintf(h->mtime, sizeof(h->mtime), "%011o", 0);
    memset(h->chksum, ' ', sizeof(h->chksum));
    h->typeflag = '0';
    memcpy(h->magic, "ustar", 5);
    memcpy(h->version, "00", 2);
    unsigned sum = 0;
    const unsigned char *p = (const unsigned char *)h;
    for (size_t i = 0; i < sizeof(*h); i++)
        sum += p[i];
    snprintf(h->chksum, sizeof(h->chksum), "%06o", sum);
    h->chksum[6] = '\0';
    h->chksum[7] = ' ';
}

static int tar_case(void) {
    const unsigned char data1[] = "hello\n";
    const unsigned char data2[] = {0x00, 0x01, 0xff};
    int fd = open("out.tar", O_CREAT | O_TRUNC | O_RDWR, 0644);
    if (fd < 0)
        return 1;
    struct tar_header h;
    write_tar_header(&h, "a.txt", sizeof(data1) - 1);
    if (write(fd, &h, 512) != 512 || write(fd, data1, 6) != 6)
        return 1;
    char pad[512];
    memset(pad, 0, sizeof(pad));
    if (write(fd, pad, 512 - 6) != 512 - 6)
        return 1;
    write_tar_header(&h, "b.bin", sizeof(data2));
    if (write(fd, &h, 512) != 512 || write(fd, data2, 3) != 3)
        return 1;
    if (write(fd, pad, 512 - 3) != 512 - 3)
        return 1;
    if (write(fd, pad, sizeof(pad)) != (ssize_t)sizeof(pad))
        return 1;
    if (write(fd, pad, sizeof(pad)) != (ssize_t)sizeof(pad))
        return 1;
    close(fd);

    fd = open("out.tar", O_RDONLY);
    if (fd < 0)
        return 1;
    CC_SHA256_CTX ctx;
    CC_SHA256_Init(&ctx);
    unsigned char buf[4096];
    ssize_t n;
    size_t total = 0;
    while ((n = read(fd, buf, sizeof(buf))) > 0) {
        CC_SHA256_Update(&ctx, buf, (CC_LONG)n);
        total += (size_t)n;
    }
    unsigned char digest[CC_SHA256_DIGEST_LENGTH];
    CC_SHA256_Final(digest, &ctx);
    printf("tar_bytes=%zu\n", total);
    printf("tar_sha256=");
    for (int i = 0; i < CC_SHA256_DIGEST_LENGTH; i++)
        printf("%02x", digest[i]);
    printf("\n");
    close(fd);

    fd = open("out.tar", O_RDONLY);
    struct tar_header r1, r2;
    unsigned char d1[6], d2[3];
    if (read(fd, &r1, 512) != 512)
        return 1;
    if (read(fd, d1, 6) != 6)
        return 1;
    lseek(fd, 512 - 6, SEEK_CUR);
    if (read(fd, &r2, 512) != 512)
        return 1;
    if (read(fd, d2, 3) != 3)
        return 1;
    close(fd);
    printf("entry1_name=%.*s\n", 99, r1.name);
    printf("entry1_size=%o\n", 6);
    printf("entry1_fnv=%016lx\n", fnv1a(d1, 6));
    printf("entry2_name=%.*s\n", 99, r2.name);
    printf("entry2_fnv=%016lx\n", fnv1a(d2, 3));
    printf("roundtrip_ok=%d\n", (memcmp(r1.name, "a.txt", 5) == 0 &&
                                 memcmp(r2.name, "b.bin", 5) == 0 &&
                                 r1.typeflag == '0' && r2.typeflag == '0') ? 1 : 0);
    return 0;
}

static uint32_t le32(const unsigned char *p) {
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static int macho_case(const char *path) {
    int fd = open(path, O_RDONLY);
    if (fd < 0)
        return 1;
    unsigned char hdr[32];
    memset(hdr, 0, sizeof(hdr));
    ssize_t n = read(fd, hdr, sizeof(hdr));
    close(fd);
    printf("read_bytes=%zd\n", n);
    if (n >= 4)
        printf("magic=%08x\n", le32(hdr));
    if (n >= 16) {
        printf("cputype=%08x\n", le32(hdr + 4));
        printf("filetype=%u\n", le32(hdr + 12));
    }
    if (n >= 32) {
        printf("ncmds=%u\n", le32(hdr + 16));
        printf("sizeofcmds=%u\n", le32(hdr + 20));
    }
    int valid = n >= 32 && le32(hdr) == 0xfeedfacfU && le32(hdr + 4) == 0x0100000cU && le32(hdr + 12) == 2;
    printf("valid_macho=%d\n", valid ? 1 : 0);
    printf("elf_magic=%d\n", n >= 4 && memcmp(hdr, "\x7f""ELF", 4) == 0 ? 1 : 0);
    return 0;
}

int main(int argc, char **argv) {
    if (argc < 2)
        return 2;
    if (!strcmp(argv[1], "tar"))
        return tar_case();
    if (!strcmp(argv[1], "macho"))
        return macho_case(argc >= 3 ? argv[2] : "hello");
    return 2;
}
