#include <stdio.h>

extern int probe_value(void);
extern int probe_add(int a, int b);
extern const char *probe_name(void);

int main(void) {
    printf("probe_value=%d\n", probe_value());
    printf("probe_add=%d\n", probe_add(20, 22));
    printf("probe_name=%s\n", probe_name());
    return 0;
}
