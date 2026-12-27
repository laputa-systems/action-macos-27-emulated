#include <CoreFoundation/CoreFoundation.h>
#include <pwd.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

static void show_tm(const char *label, const struct tm *tm) {
    printf("%s=%04d-%02d-%02dT%02d:%02d:%02d wday=%d yday=%d zone=%s off=%ld isdst=%d\n", label,
           tm->tm_year + 1900, tm->tm_mon + 1, tm->tm_mday, tm->tm_hour, tm->tm_min, tm->tm_sec,
           tm->tm_wday, tm->tm_yday, tm->tm_zone ? tm->tm_zone : "(null)", (long)tm->tm_gmtoff,
           tm->tm_isdst);
}

static void show_pw(const char *label, struct passwd *pw) {
    if (pw == NULL) {
        printf("%s=(null)\n", label);
        return;
    }
    printf("%s=%s uid=%d gid=%d dir=%s shell=%s\n", label, pw->pw_name, (int)pw->pw_uid,
           (int)pw->pw_gid, pw->pw_dir ? pw->pw_dir : "(null)", pw->pw_shell ? pw->pw_shell : "(null)");
}

int main(void) {
    CFStringRef s = CFStringCreateWithCString(NULL, "hello", kCFStringEncodingUTF8);
    printf("cf_created=%d\n", s != NULL);
    fflush(stdout);
    if (s != NULL) {
        char buf[32];
        Boolean ok = CFStringGetCString(s, buf, sizeof(buf), kCFStringEncodingUTF8);
        printf("cf_len=%ld cf_ok=%d cf_str=%s\n", (long)CFStringGetLength(s), (int)ok, buf);
        fflush(stdout);
        CFRelease(s);
    }
    show_pw("pw_uid0", getpwuid(0));
    fflush(stdout);
    show_pw("pw_uid1000", getpwuid(1000));
    fflush(stdout);
    show_pw("pw_root", getpwnam("root"));
    fflush(stdout);
    show_pw("pw_missing", getpwnam("no-such-user-xyz"));
    fflush(stdout);
    show_pw("pw_uid4242", getpwuid(4242));
    fflush(stdout);
    struct passwd pwbuf;
    char buf[1024];
    struct passwd *res = NULL;
    int rc = getpwuid_r(1000, &pwbuf, buf, sizeof(buf), &res);
    printf("getpwuid_r rc=%d found=%d", rc, res != NULL);
    if (res != NULL)
        printf(" name=%s dir=%s shell=%s", res->pw_name, res->pw_dir, res->pw_shell);
    printf("\n");
    fflush(stdout);

    time_t t = 1798340447;
    struct tm *g = gmtime(&t);
    if (g != NULL)
        show_tm("gmtime", g);
    else
        printf("gmtime=(null)\n");
    fflush(stdout);
    struct tm ltb;
    struct tm *l = localtime_r(&t, &ltb);
    if (l != NULL)
        show_tm("localtime_r", l);
    else
        printf("localtime_r=(null)\n");
    fflush(stdout);
    struct tm tm;
    memset(&tm, 0, sizeof(tm));
    tm.tm_year = 126;
    tm.tm_mon = 11;
    tm.tm_mday = 27;
    tm.tm_hour = 3;
    tm.tm_min = 0;
    tm.tm_sec = 0;
    time_t e = timegm(&tm);
    printf("timegm=%ld\n", (long)e);
    fflush(stdout);
    struct tm gbt;
    struct tm *gr = gmtime_r(&t, &gbt);
    if (gr != NULL)
        show_tm("gmtime_r", gr);
    else
        printf("gmtime_r=(null)\n");
    fflush(stdout);
    printf("tz=%s\n", getenv("TZ") ? getenv("TZ") : "(unset)");
    fflush(stdout);
    return 0;
}
