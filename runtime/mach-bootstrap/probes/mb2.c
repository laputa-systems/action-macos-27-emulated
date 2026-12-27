#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

typedef unsigned int mach_port_t;
typedef int kern_return_t;
typedef int pid_t;
extern mach_port_t mach_task_self_;
extern kern_return_t task_get_special_port(mach_port_t task, int which, mach_port_t *port);
extern kern_return_t bootstrap_look_up2(mach_port_t bp, const char *service_name, mach_port_t *sp,
                                        pid_t target_pid, unsigned long long flags);
extern kern_return_t bootstrap_look_up(mach_port_t bp, const char *service_name, mach_port_t *sp);
extern kern_return_t bootstrap_get_root(mach_port_t bp, mach_port_t *root);
extern int notify_register_check(const char *name, int *out_token);
extern mach_port_t bootstrap_port;

static void say(const char *s) {
    ssize_t r = write(2, s, strlen(s));
    (void)r;
}

static const char *g_service = "com.apple.system.notification_center";

int main(int argc, char **argv) {
    const char *what = argc > 1 ? argv[1] : "port";
    if (argc > 2)
        g_service = argv[2];
    char buf[256];
    mach_port_t tp = 0;
    kern_return_t kr = task_get_special_port(mach_task_self_, 4, &tp);
    snprintf(buf, sizeof(buf), "start what=%s uid=%d euid=%d task_bp=%u(kr=%d) global_bp=%u\n", what,
             (int)getuid(), (int)geteuid(), tp, kr, bootstrap_port);
    say(buf);
    if (strcmp(what, "task") == 0) {
        mach_port_t sp = 0;
        say("look_up2(task_bp)\n");
        kr = bootstrap_look_up2(tp, g_service, &sp, 0, 0);
        snprintf(buf, sizeof(buf), "look_up2(task_bp) kr=%d sp=%u\n", kr, sp);
        say(buf);
    } else if (strcmp(what, "global") == 0) {
        mach_port_t sp = 0;
        say("look_up2(global_bp)\n");
        kr = bootstrap_look_up2(bootstrap_port, g_service, &sp, 0, 0);
        snprintf(buf, sizeof(buf), "look_up2(global_bp) kr=%d sp=%u\n", kr, sp);
        say(buf);
    } else if (strcmp(what, "root") == 0) {
        mach_port_t root = 0;
        kr = bootstrap_get_root(tp, &root);
        snprintf(buf, sizeof(buf), "get_root(task_bp) kr=%d root=%u\n", kr, root);
        say(buf);
        mach_port_t sp = 0;
        say("look_up2(root)\n");
        kr = bootstrap_look_up2(root, g_service, &sp, 0, 0);
        snprintf(buf, sizeof(buf), "look_up2(root) kr=%d sp=%u\n", kr, sp);
        say(buf);
    } else if (strcmp(what, "notify") == 0) {
        int token = -1;
        say("notify_register_check\n");
        int status = notify_register_check(g_service, &token);
        snprintf(buf, sizeof(buf), "notify_register_check status=%d token=%d\n", status, token);
        say(buf);
    } else if (strcmp(what, "priv") == 0) {
        mach_port_t sp = 0;
        say("look_up2(task_bp, BOOTSTRAP_PRIVILEGED_SERVER=0x1000)\n");
        kr = bootstrap_look_up2(tp, g_service, &sp, 0, 0x1000ULL);
        snprintf(buf, sizeof(buf), "look_up2(task_bp,priv) kr=%d sp=%u\n", kr, sp);
        say(buf);
    }
    say("done\n");
    return 0;
}
