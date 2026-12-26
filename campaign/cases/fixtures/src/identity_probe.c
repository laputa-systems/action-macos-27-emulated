#include <stdio.h>
#include <string.h>
#include <sys/sysctl.h>
#include <sys/utsname.h>
#include <unistd.h>

int main(void) {
    struct utsname u;
    memset(&u, 0, sizeof(u));
    int ur = uname(&u);
    printf("uname_rc=%d\n", ur);
    printf("sysname=%s\n", u.sysname);
    printf("release=%s\n", u.release);
    printf("machine=%s\n", u.machine);
    char buf[256];
    size_t len = sizeof(buf) - 1;
    memset(buf, 0, sizeof(buf));
    if (sysctlbyname("kern.ostype", buf, &len, NULL, 0) == 0)
        printf("kern.ostype=%s\n", buf);
    len = sizeof(buf) - 1;
    memset(buf, 0, sizeof(buf));
    if (sysctlbyname("kern.osproductversion", buf, &len, NULL, 0) == 0)
        printf("kern.osproductversion=%s\n", buf);
    len = sizeof(buf) - 1;
    memset(buf, 0, sizeof(buf));
    if (sysctlbyname("kern.osversion", buf, &len, NULL, 0) == 0)
        printf("kern.osversion=%s\n", buf);
    int pagesize = 0;
    len = sizeof(pagesize);
    if (sysctlbyname("hw.pagesize", &pagesize, &len, NULL, 0) == 0)
        printf("hw.pagesize=%d\n", pagesize);
    printf("getpagesize=%d\n", getpagesize());
    printf("sysconf_pagesize=%ld\n", sysconf(_SC_PAGESIZE));
    return 0;
}
