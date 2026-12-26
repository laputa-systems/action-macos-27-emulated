#include <stdio.h>
#include <string.h>

int main(int argc, char **argv) {
    printf("hello.darwin.arm64\n");
    printf("argc=%d\n", argc - 1);
    for (int i = 1; i < argc; i++) {
        printf("arg%d.len=%zu\n", i, strlen(argv[i]));
        printf("arg%d=%s\n", i, argv[i]);
    }
    return 0;
}
