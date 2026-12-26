#include <stdio.h>
#include <string.h>
#include <sys/sysctl.h>
#include <sys/utsname.h>

static void print_sysctl(const char *name) {
    char buf[256];
    size_t len = sizeof(buf) - 1;
    memset(buf, 0, sizeof(buf));
    if (sysctlbyname(name, buf, &len, NULL, 0) == 0)
        printf("%s=%s\n", name, buf);
    else
        printf("%s=<error>\n", name);
}

int main(void) {
    struct utsname u;
    memset(&u, 0, sizeof(u));
    if (uname(&u) != 0) {
        perror("uname");
        return 1;
    }
    printf("uname_rc=0\n");
    printf("sysname=%s\n", u.sysname);
    printf("release=%s\n", u.release);
    printf("machine=%s\n", u.machine);
    print_sysctl("kern.ostype");
    print_sysctl("kern.osproductversion");
    print_sysctl("kern.osversion");
    return 0;
}
