#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void print_hex(const char *s) {
    for (const unsigned char *p = (const unsigned char *)s; *p; p++)
        printf("%02x", *p);
}

int main(int argc, char **argv) {
    for (int i = 1; i < argc; i++) {
        printf("argv%d.len=%zu\n", i, strlen(argv[i]));
        printf("argv%d.hex=", i);
        print_hex(argv[i]);
        printf("\n");
    }
    const char *names[] = {
        "F0_ALPHA", "F0_BETA", "F0_EMPTY", "F0_ABSENT",
        "GITHUB_TOKEN", "ACTIONS_RUNTIME_TOKEN", "SSH_AUTH_SOCK", NULL
    };
    for (int i = 0; names[i]; i++) {
        const char *v = getenv(names[i]);
        if (!v) {
            printf("env.%s=absent\n", names[i]);
            continue;
        }
        printf("env.%s.len=%zu\n", names[i], strlen(v));
        printf("env.%s.hex=", names[i]);
        print_hex(v);
        printf("\n");
    }
    return 0;
}
