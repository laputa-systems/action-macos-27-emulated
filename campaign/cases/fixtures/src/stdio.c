#include <unistd.h>

int main(void) {
    unsigned char out[] = {0x00, 0x01, 0x02, 0x0a, 0x7f, 0x80, 0xff, 'O', 'U', 'T', '\n'};
    unsigned char err[] = {'E', 'R', 'R', ':', 0x00, 0xff, '\n'};
    if (write(1, out, sizeof(out)) < 0)
        return 1;
    if (write(2, err, sizeof(err)) < 0)
        return 1;
    return 0;
}
