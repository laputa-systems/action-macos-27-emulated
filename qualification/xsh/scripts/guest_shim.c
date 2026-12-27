#include <sys/stat.h>
#include <unistd.h>

int main(int argc, char **argv) {
    if (argc < 3) return 64;
    mkdir("/tmp/f4-01", 0755);
    symlink("/Volumes/SystemRoot/tmp/f4-01/xsh-src", "/tmp/f4-01/xsh-src");
    if (chdir("/tmp/f4-01/xsh-src") != 0) return 65;
    execv(argv[1], &argv[1]);
    return 127;
}
