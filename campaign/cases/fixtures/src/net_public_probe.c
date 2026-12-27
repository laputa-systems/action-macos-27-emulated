#include <CommonCrypto/CommonDigest.h>
#include <arpa/inet.h>
#include <netdb.h>
#include <netinet/in.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <unistd.h>

#define PUBLIC_HOST "github.com"
#define DOWNLOAD_URL \
    "https://github.com/laputa-systems/xsh/releases/download/release-cbfcff1791a41ceecc43db100081303af6355549/xsh-release-cbfcff1791a41ceecc43db100081303af6355549-aarch64-apple-darwin"
#define DOWNLOAD_BYTES 23699056L
#define DOWNLOAD_SHA256 "0db586ffe6fbbbacc0f62fecd6e3d9581bf3a9fc08887db243a33e68f972595b"

static int dns_case(void) {
    struct addrinfo hints;
    memset(&hints, 0, sizeof(hints));
    hints.ai_family = AF_UNSPEC;
    hints.ai_socktype = SOCK_STREAM;
    struct addrinfo *res = NULL;
    int rc = getaddrinfo(PUBLIC_HOST, "443", &hints, &res);
    printf("dns_rc=%d\n", rc);
    int has_v4 = 0, has_v6 = 0, count = 0;
    if (rc == 0) {
        for (struct addrinfo *ai = res; ai != NULL; ai = ai->ai_next) {
            count++;
            if (ai->ai_family == AF_INET)
                has_v4 = 1;
            if (ai->ai_family == AF_INET6)
                has_v6 = 1;
        }
        freeaddrinfo(res);
    }
    printf("dns_has_ipv4=%d\n", has_v4);
    printf("dns_has_ipv6=%d\n", has_v6);
    printf("dns_resolved=%d\n", count > 0 ? 1 : 0);

    struct addrinfo nhints;
    memset(&nhints, 0, sizeof(nhints));
    nhints.ai_family = AF_UNSPEC;
    nhints.ai_flags = AI_NUMERICHOST;
    struct addrinfo *nres = NULL;
    int nrc = getaddrinfo(PUBLIC_HOST, "443", &nhints, &nres);
    printf("numeric_hostname_rejected=%d\n", nrc != 0 ? 1 : 0);
    if (nrc == 0)
        freeaddrinfo(nres);
    memset(&nhints, 0, sizeof(nhints));
    nhints.ai_family = AF_INET;
    nhints.ai_flags = AI_NUMERICHOST;
    nres = NULL;
    nrc = getaddrinfo("140.82.121.4", "443", &nhints, &nres);
    printf("numeric_address_ok=%d\n", nrc == 0 ? 1 : 0);
    if (nrc == 0)
        freeaddrinfo(nres);
    return 0;
}

static void run_curl_capture(const char *args, int *exit_code, char *out, size_t out_len) {
    char command[1024];
    snprintf(command, sizeof(command), "/usr/bin/curl -sS %s 2>/dev/null", args);
    FILE *pipe = popen(command, "r");
    out[0] = '\0';
    *exit_code = -1;
    if (pipe == NULL)
        return;
    size_t got = fread(out, 1, out_len - 1, pipe);
    out[got] = '\0';
    int status = pclose(pipe);
    if (status != -1 && WIFEXITED(status))
        *exit_code = WEXITSTATUS(status);
    for (size_t i = 0; i < got; i++) {
        if (out[i] == '\n' || out[i] == '\r')
            out[i] = ' ';
    }
    while (got > 0 && out[got - 1] == ' ')
        out[--got] = '\0';
}

static int https_case(void) {
    int rc = -1;
    char out[256];
    run_curl_capture("-o /dev/null -w '%{http_code} %{ssl_verify_result}' --max-time 25 https://github.com/", &rc, out, sizeof(out));
    int status = 0, verify = -1;
    sscanf(out, "%d %d", &status, &verify);
    printf("https_curl_exit=%d\n", rc);
    printf("https_status=%d\n", status);
    printf("https_ssl_verify_result=%d\n", verify);
    printf("https_ok=%d\n", (rc == 0 && status == 200 && verify == 0) ? 1 : 0);
    return 0;
}

static int badcert_case(void) {
    int rc = -1;
    char out[256];
    run_curl_capture("-o /dev/null -w '%{http_code} %{ssl_verify_result}' --max-time 25 https://wrong.host.badssl.com/", &rc, out, sizeof(out));
    int status = 0, verify = -1;
    sscanf(out, "%d %d", &status, &verify);
    printf("badcert_curl_exit=%d\n", rc);
    printf("badcert_ssl_verify_result=%d\n", verify);
    printf("badcert_rejected=%d\n", rc == 60 ? 1 : 0);
    return 0;
}

static int download_case(void) {
    int rc = -1;
    char out[256];
    run_curl_capture("-L -o dl.bin --max-time 50 -w '%{http_code}' " DOWNLOAD_URL, &rc, out, sizeof(out));
    printf("download_curl_exit=%d\n", rc);
    printf("download_http_status=%s\n", out[0] ? out : "none");
    FILE *f = fopen("dl.bin", "rb");
    if (f == NULL) {
        printf("download_present=0\n");
        return 0;
    }
    CC_SHA256_CTX ctx;
    CC_SHA256_Init(&ctx);
    unsigned char buf[65536];
    size_t n;
    long total = 0;
    while ((n = fread(buf, 1, sizeof(buf), f)) > 0) {
        CC_SHA256_Update(&ctx, buf, (CC_LONG)n);
        total += (long)n;
    }
    fclose(f);
    unsigned char digest[CC_SHA256_DIGEST_LENGTH];
    CC_SHA256_Final(digest, &ctx);
    char hex[65];
    for (int i = 0; i < CC_SHA256_DIGEST_LENGTH; i++)
        snprintf(hex + i * 2, 3, "%02x", digest[i]);
    printf("download_present=1\n");
    printf("download_bytes=%ld\n", total);
    printf("download_sha256=%s\n", hex);
    printf("download_ok=%d\n", (rc == 0 && total == DOWNLOAD_BYTES && strcmp(hex, DOWNLOAD_SHA256) == 0) ? 1 : 0);
    return 0;
}

int main(int argc, char **argv) {
    setvbuf(stdout, NULL, _IONBF, 0);
    if (argc != 2)
        return 2;
    if (strcmp(argv[1], "dns") == 0)
        return dns_case();
    if (strcmp(argv[1], "https") == 0)
        return https_case();
    if (strcmp(argv[1], "badcert") == 0)
        return badcert_case();
    if (strcmp(argv[1], "download") == 0)
        return download_case();
    return 2;
}
