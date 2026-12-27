#include <errno.h>
#include <stdio.h>
#include <pwd.h>
#include <time.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

typedef unsigned int mach_port_t;
typedef int kern_return_t;
typedef int pid_t;
extern mach_port_t mach_task_self_;
extern kern_return_t task_get_special_port(mach_port_t task, int which, mach_port_t *port);
extern kern_return_t bootstrap_look_up2(mach_port_t bp, const char *service_name, mach_port_t *sp,
                                        pid_t target_pid, unsigned long long flags);
extern kern_return_t bootstrap_look_up(mach_port_t bp, const char *service_name, mach_port_t *sp);
extern int notify_register_check(const char *name, int *out_token);
extern mach_port_t bootstrap_port;

static void say(const char *s) {
    ssize_t r = write(2, s, strlen(s));
    (void)r;
}

int main(int argc, char **argv) {
    const char *what = argc > 1 ? argv[1] : "bootstrap";
    char buf[256];
    snprintf(buf, sizeof(buf), "start what=%s uid=%d\n", what, (int)getuid());
    say(buf);
    if (strcmp(what, "bootstrap") == 0) {
        mach_port_t bp = 0;
        kern_return_t kr = task_get_special_port(mach_task_self_, 4, &bp);
        snprintf(buf, sizeof(buf), "task_get_special_port kr=%d bp=%u\n", kr, bp);
        say(buf);
        mach_port_t sp = 0;
        say("calling bootstrap_look_up2(notification_center)\n");
        kr = bootstrap_look_up2(bp, "com.apple.system.notification_center", &sp, 0, 0);
        snprintf(buf, sizeof(buf), "look_up2 kr=%d sp=%u\n", kr, sp);
        say(buf);
    } else if (strcmp(what, "global") == 0) {
        snprintf(buf, sizeof(buf), "bootstrap_port global=%u\n", bootstrap_port);
        say(buf);
        mach_port_t sp = 0;
        say("calling bootstrap_look_up(bootstrap_port, notification_center)\n");
        kern_return_t kr = bootstrap_look_up(bootstrap_port, "com.apple.system.notification_center", &sp);
        snprintf(buf, sizeof(buf), "look_up kr=%d sp=%u\n", kr, sp);
        say(buf);
    } else if (strcmp(what, "notify") == 0) {
        int token = -1;
        say("calling notify_register_check\n");
        int status = notify_register_check("com.apple.system.timezone", &token);
        snprintf(buf, sizeof(buf), "notify_register_check status=%d token=%d\n", status, token);
        say(buf);
    } else if (strcmp(what, "getpwuid") == 0) {
        say("calling getpwuid\n");
        struct passwd *pw = getpwuid(getuid());
        snprintf(buf, sizeof(buf), "getpwuid=%s uid=%d\n", pw ? pw->pw_name : "(null)", pw ? (int)pw->pw_uid : -1);
        say(buf);
    } else if (strcmp(what, "gmtime") == 0) {
        time_t t = 1798340447;
        say("calling gmtime\n");
        struct tm *g = gmtime(&t);
        snprintf(buf, sizeof(buf), "gmtime ok year=%d hour=%d\n", g ? g->tm_year : -999, g ? g->tm_hour : -999);
        say(buf);
    }
    say("done\n");
    return 0;
}
