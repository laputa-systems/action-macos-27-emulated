#include <dlfcn.h>
#include <errno.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

typedef unsigned int mach_port_t;
typedef int kern_return_t;
typedef int pid_t;
typedef unsigned int uid_t;

extern mach_port_t mach_task_self_;
extern kern_return_t task_get_special_port(mach_port_t task, int which, mach_port_t *port);
extern kern_return_t bootstrap_look_up2(mach_port_t bp, const char *service_name, mach_port_t *sp,
                                        pid_t target_pid, unsigned long long flags);
extern kern_return_t bootstrap_check_in(mach_port_t bp, const char *service_name, mach_port_t *sp);
extern int notify_register_check(const char *name, int *out_token);
extern mach_port_t bootstrap_port;

static void say(const char *s) {
    ssize_t r = write(2, s, strlen(s));
    (void)r;
}

static volatile sig_atomic_t g_alarm = 0;
static void on_alarm(int sig) {
    (void)sig;
    g_alarm = 1;
    say("ALARM fired\n");
    _exit(77);
}

typedef kern_return_t (*lookup_per_user_fn)(mach_port_t, uid_t, mach_port_t *);
typedef kern_return_t (*mig_look_up2_fn)(mach_port_t, char *, mach_port_t *, int *, pid_t, unsigned char *, unsigned long long);

int main(int argc, char **argv) {
    const char *what = argc > 1 ? argv[1] : "peruser";
    char buf[256];
    signal(SIGALRM, on_alarm);
    alarm(6);
    mach_port_t tp = 0;
    kern_return_t kr = task_get_special_port(mach_task_self_, 4, &tp);
    snprintf(buf, sizeof(buf), "start what=%s uid=%d task_bp=%u(kr=%d) global_bp=%u\n", what, (int)getuid(), tp, kr, bootstrap_port);
    say(buf);
    if (strcmp(what, "peruser") == 0 || strcmp(what, "peruser_global") == 0) {
        mach_port_t bp = strcmp(what, "peruser") == 0 ? tp : bootstrap_port;
        lookup_per_user_fn fn = (lookup_per_user_fn)dlsym(RTLD_DEFAULT, "vproc_mig_lookup_per_user_context");
        snprintf(buf, sizeof(buf), "vproc_mig_lookup_per_user_context=%p\n", (void *)fn);
        say(buf);
        if (!fn) return 1;
        mach_port_t puc = 0;
        snprintf(buf, sizeof(buf), "calling lookup_per_user_context(bp=%u)\n", bp);
        say(buf);
        kr = fn(bp, 0, &puc);
        snprintf(buf, sizeof(buf), "lookup_per_user_context kr=%d puc=%u\n", kr, puc);
        say(buf);
        if (kr == 0 && puc != 0) {
            mach_port_t sp = 0;
            say("calling look_up2(puc)\n");
            kr = bootstrap_look_up2(puc, "com.apple.system.notification_center", &sp, 0, 0);
            snprintf(buf, sizeof(buf), "look_up2(puc) kr=%d sp=%u\n", kr, sp);
            say(buf);
        }
    } else if (strcmp(what, "mig") == 0) {
        lookup_per_user_fn fn = (lookup_per_user_fn)dlsym(RTLD_DEFAULT, "vproc_mig_lookup_per_user_context");
        mach_port_t puc = 0;
        kr = fn ? fn(tp, 0, &puc) : -999;
        snprintf(buf, sizeof(buf), "lookup_per_user_context kr=%d puc=%u\n", kr, puc);
        say(buf);
        mig_look_up2_fn lfn = (mig_look_up2_fn)dlsym(RTLD_DEFAULT, "vproc_mig_look_up2");
        snprintf(buf, sizeof(buf), "vproc_mig_look_up2=%p\n", (void *)lfn);
        say(buf);
        if (lfn && puc) {
            mach_port_t sp = 0;
            int au[8] = {0};
            unsigned char uuid[16] = {0};
            say("calling vproc_mig_look_up2(puc)\n");
            kr = lfn(puc, "com.apple.system.notification_center", &sp, au, 0, uuid, 0);
            snprintf(buf, sizeof(buf), "vproc_mig_look_up2(puc) kr=%d sp=%u\n", kr, sp);
            say(buf);
        }
    } else if (strcmp(what, "checkin") == 0) {
        mach_port_t sp = 0;
        say("calling bootstrap_check_in(global_bp, test.service)\n");
        kr = bootstrap_check_in(bootstrap_port, "test.service", &sp);
        snprintf(buf, sizeof(buf), "check_in(global) kr=%d sp=%u\n", kr, sp);
        say(buf);
    } else if (strcmp(what, "lookup_global") == 0) {
        mach_port_t sp = 0;
        say("calling bootstrap_look_up2(global_bp)\n");
        kr = bootstrap_look_up2(bootstrap_port, "com.apple.system.notification_center", &sp, 0, 0);
        snprintf(buf, sizeof(buf), "look_up2(global) kr=%d sp=%u\n", kr, sp);
        say(buf);
    } else if (strcmp(what, "lookup_task") == 0) {
        mach_port_t sp = 0;
        say("calling bootstrap_look_up2(task_bp)\n");
        kr = bootstrap_look_up2(tp, "com.apple.system.notification_center", &sp, 0, 0);
        snprintf(buf, sizeof(buf), "look_up2(task) kr=%d sp=%u\n", kr, sp);
        say(buf);
    } else if (strcmp(what, "task_port") == 0) {
        say("no lookup\n");
    }
    say("done\n");
    return 0;
}
