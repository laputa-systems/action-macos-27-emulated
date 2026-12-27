#include <stdio.h>
#include <unistd.h>

int main(int argc, char **argv) {
    if (argc >= 3 && argv[1][0] == '-' && argv[1][1] == 'c' && argv[1][2] == '\0') {
        char *args[] = {"/bin/sh", "-c", argv[2], NULL};
        execv("/bin/sh", args);
    } else {
        char *args[] = {"/bin/sh", NULL};
        execv("/bin/sh", args);
    }
    perror("guest_shell: execv /bin/sh");
    return 127;
}
