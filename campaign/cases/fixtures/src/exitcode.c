#include <stdlib.h>

int main(int argc, char **argv) {
    if (argc < 2)
        return 0;
    return (int)(strtol(argv[1], NULL, 10) & 0xff);
}
