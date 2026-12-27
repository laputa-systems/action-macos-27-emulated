#include <dlfcn.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#include <sys/types.h>

typedef int kern_return_t;
typedef unsigned int mach_port_t;

#define COMPAT_VPROC_ERR_TRY_PER_USER 1099
#define COMPAT_BOOTSTRAP_SUCCESS 0
#define COMPAT_BOOTSTRAP_NOT_PRIVILEGED 1100
#define COMPAT_BOOTSTRAP_UNKNOWN_SERVICE 1102
#define COMPAT_BOOTSTRAP_PRIVILEGED_SERVER (1ULL << 3)

typedef struct {
    unsigned int val[8];
} compat_audit_token_t;

typedef kern_return_t (*compat_vproc_look_up2_fn)(mach_port_t, char *, mach_port_t *,
                                                  compat_audit_token_t *, pid_t, unsigned char *,
                                                  uint64_t);
typedef kern_return_t (*compat_look_up3_fn)(mach_port_t, const char *, mach_port_t *, pid_t,
                                            const unsigned char *, uint64_t);

extern mach_port_t mach_task_self_;
extern kern_return_t mach_port_deallocate(mach_port_t task, mach_port_t name);

static compat_vproc_look_up2_fn compat_mig_look_up2(void) {
    static compat_vproc_look_up2_fn fn;
    if (fn == NULL) {
        fn = (compat_vproc_look_up2_fn)dlsym(RTLD_NEXT, "vproc_mig_look_up2");
        if (fn == NULL)
            fn = (compat_vproc_look_up2_fn)dlsym(RTLD_DEFAULT, "vproc_mig_look_up2");
    }
    return fn;
}

/* In Darling's non-root runtime the system launchd answers a lookup from an
   anonymous non-root process with VPROC_ERR_TRY_PER_USER, and the per-user
   launchd it spawns inherits DARLING_NONROOT=1 and starts as a second system
   launchd instead of checking in on com.apple.launchd.peruser.<uid>. liblaunch's
   retry through that per-user port then waits in mach_msg forever. Report the
   service as unknown, as Darwin does when a lookup cannot reach a bootstrap
   service, instead of blocking. */
static kern_return_t compat_look_up3(mach_port_t bp, const char *service_name, mach_port_t *sp,
                                     pid_t target_pid, const unsigned char *instance_id,
                                     uint64_t flags) {
    compat_vproc_look_up2_fn mig = compat_mig_look_up2();
    if (mig == NULL) {
        compat_look_up3_fn real = (compat_look_up3_fn)dlsym(RTLD_NEXT, "bootstrap_look_up3");
        if (real == NULL)
            return COMPAT_BOOTSTRAP_UNKNOWN_SERVICE;
        return real(bp, service_name, sp, target_pid, instance_id, flags);
    }
    compat_audit_token_t server = { { 0 } };
    unsigned char uuid[16];
    memset(uuid, 0, sizeof(uuid));
    if (instance_id != NULL)
        memcpy(uuid, instance_id, sizeof(uuid));
    kern_return_t kr = mig(bp, (char *)service_name, sp, &server, target_pid, uuid, flags);
    if (kr == COMPAT_VPROC_ERR_TRY_PER_USER) {
        if (sp != NULL)
            *sp = 0;
        return COMPAT_BOOTSTRAP_UNKNOWN_SERVICE;
    }
    if (kr == COMPAT_BOOTSTRAP_SUCCESS && (flags & COMPAT_BOOTSTRAP_PRIVILEGED_SERVER) != 0 &&
        server.val[1] != 0) {
        if (sp != NULL && *sp != 0)
            mach_port_deallocate(mach_task_self_, *sp);
        if (sp != NULL)
            *sp = 0;
        return COMPAT_BOOTSTRAP_NOT_PRIVILEGED;
    }
    return kr;
}

kern_return_t bootstrap_look_up3(mach_port_t bp, const char *service_name, mach_port_t *sp,
                                 pid_t target_pid, const unsigned char *instance_id,
                                 uint64_t flags) {
    return compat_look_up3(bp, service_name, sp, target_pid, instance_id, flags);
}

kern_return_t bootstrap_look_up2(mach_port_t bp, const char *service_name, mach_port_t *sp,
                                 pid_t target_pid, uint64_t flags) {
    return compat_look_up3(bp, service_name, sp, target_pid, NULL, flags);
}

kern_return_t bootstrap_look_up(mach_port_t bp, const char *service_name, mach_port_t *sp) {
    return compat_look_up3(bp, service_name, sp, 0, NULL, 0);
}
