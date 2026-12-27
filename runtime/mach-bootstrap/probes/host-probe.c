#include <pwd.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

extern int notify_register_check(const char *name, int *out_token);
extern int notify_set_state(int token, unsigned long long state);
extern int notify_get_state(int token, unsigned long long *state);

int main(void) {
    printf("uid=%d\n", (int)getuid());
    fflush(stdout);
    int token = -1;
    int status = notify_register_check("com.apple.system.timezone", &token);
    printf("notify_register_check status=%d token=%d\n", status, token);
    fflush(stdout);
    if (status == 0) {
        int s2 = notify_set_state(token, 42);
        unsigned long long st = 0;
        int s3 = notify_get_state(token, &st);
        printf("notify_set_state=%d notify_get_state=%d state=%llu\n", s2, s3, st);
        fflush(stdout);
    }
    time_t t = 1798340447;
    struct tm *g = gmtime(&t);
    printf("gmtime=%s year=%d hour=%d\n", g ? "ok" : "null", g ? g->tm_year : -1, g ? g->tm_hour : -1);
    fflush(stdout);
    struct tm lt;
    struct tm *l = localtime_r(&t, &lt);
    printf("localtime_r=%s hour=%d\n", l ? "ok" : "null", l ? lt.tm_hour : -1);
    fflush(stdout);
    struct passwd *pw = getpwuid(getuid());
    printf("getpwuid=%s uid=%d dir=%s\n", pw ? pw->pw_name : "(null)", pw ? (int)pw->pw_uid : -1,
           pw ? pw->pw_dir : "(null)");
    fflush(stdout);
    struct passwd pwbuf;
    char buf[4096];
    struct passwd *res = NULL;
    int rc = getpwuid_r(getuid(), &pwbuf, buf, sizeof(buf), &res);
    printf("getpwuid_r rc=%d found=%d name=%s\n", rc, res != NULL, res ? res->pw_name : "(null)");
    fflush(stdout);
    printf("done\n");
    return 0;
}
