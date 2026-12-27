#include <dlfcn.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

typedef unsigned int mach_port_t;
typedef int kern_return_t;
extern mach_port_t mach_task_self_;
extern kern_return_t task_get_special_port(mach_port_t task, int which, mach_port_t *port);
extern mach_port_t bootstrap_port;
extern void bootstrap_init(void);

static void say(const char *s) {
    ssize_t r = write(2, s, strlen(s));
    (void)r;
}

static void show_port(const char *label, mach_port_t *addr, void *ref) {
    char buf[512];
    Dl_info info;
    memset(&info, 0, sizeof(info));
    dladdr(ref, &info);
    snprintf(buf, sizeof(buf), "%s: addr=%p value=%u defined_in=%s(%s)\n", label, (void *)addr,
             addr ? *addr : 0, info.dli_fname ? info.dli_fname : "(null)",
             info.dli_sname ? info.dli_sname : "(null)");
    say(buf);
}

int main(void) {
    char buf[512];
    mach_port_t tp = 0;
    kern_return_t kr = task_get_special_port(mach_task_self_, 4, &tp);
    snprintf(buf, sizeof(buf), "uid=%d task_bp=%u(kr=%d)\n", (int)getuid(), tp, kr);
    say(buf);
    show_port("&bootstrap_port", &bootstrap_port, (void *)&bootstrap_port);

    void *ds = dlsym(RTLD_DEFAULT, "bootstrap_port");
    if (ds) {
        char buf2[300];
        Dl_info info;
        memset(&info, 0, sizeof(info));
        dladdr(ds, &info);
        snprintf(buf2, sizeof(buf2), "dlsym(RTLD_DEFAULT): addr=%p value=%u in=%s(%s)\n", ds,
                 *(mach_port_t *)ds, info.dli_fname ? info.dli_fname : "(null)",
                 info.dli_sname ? info.dli_sname : "(null)");
        say(buf2);
    } else {
        say("dlsym(RTLD_DEFAULT, bootstrap_port) = NULL\n");
    }

    const char *paths[] = {
        "/usr/lib/libSystem.B.dylib",
        "/usr/lib/system/liblaunch.dylib",
        "/usr/lib/system/libsystem_c.dylib",
        "/usr/lib/system/libsystem_notify.dylib",
        "/usr/lib/system/libsystem_info.dylib",
        "/usr/lib/libSystem.dylib",
    };
    for (size_t i = 0; i < sizeof(paths) / sizeof(paths[0]); i++) {
        void *h = dlopen(paths[i], RTLD_NOW | RTLD_LOCAL);
        if (!h) {
            snprintf(buf, sizeof(buf), "dlopen(%s) failed: %s\n", paths[i], dlerror());
            say(buf);
            continue;
        }
        mach_port_t *ptr = (mach_port_t *)dlsym(h, "bootstrap_port");
        snprintf(buf, sizeof(buf), "dlopen(%s)=%p bootstrap_port=%p", paths[i], h, (void *)ptr);
        say(buf);
        if (ptr) {
            snprintf(buf, sizeof(buf), " value=%u", *ptr);
            say(buf);
        }
        say("\n");
    }
    say("calling bootstrap_init()\n");
    bootstrap_init();
    snprintf(buf, sizeof(buf), "after bootstrap_init: bootstrap_port=%u task_bp_get:\n", bootstrap_port);
    say(buf);
    tp = 0;
    kr = task_get_special_port(mach_task_self_, 4, &tp);
    snprintf(buf, sizeof(buf), "task_bp=%u kr=%d\n", tp, kr);
    say(buf);
    say("done\n");
    return 0;
}
