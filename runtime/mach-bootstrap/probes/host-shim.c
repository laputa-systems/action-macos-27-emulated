#include <mach/mach.h>
#include <mach/message.h>
#include <stdio.h>
#include <sys/types.h>
#include <unistd.h>

extern kern_return_t bootstrap_look_up2(mach_port_t bp, const char *service_name, mach_port_t *sp,
                                        pid_t target_pid, uint64_t flags);
extern kern_return_t bootstrap_look_up(mach_port_t bp, const char *service_name, mach_port_t *sp);
extern kern_return_t bootstrap_look_up3(mach_port_t bp, const char *service_name, mach_port_t *sp,
                                        pid_t target_pid, const unsigned char *instance_id,
                                        uint64_t flags);

static int fail = 1;

static kern_return_t my_look_up2(mach_port_t bp, const char *service_name, mach_port_t *sp,
                                 pid_t target_pid, uint64_t flags) {
    fprintf(stderr, "[shim] bootstrap_look_up2(%s, flags=0x%llx) -> 1102\n", service_name,
            (unsigned long long)flags);
    if (sp)
        *sp = MACH_PORT_NULL;
    return 1102;
}

static kern_return_t my_look_up(mach_port_t bp, const char *service_name, mach_port_t *sp) {
    fprintf(stderr, "[shim] bootstrap_look_up(%s) -> 1102\n", service_name);
    if (sp)
        *sp = MACH_PORT_NULL;
    return 1102;
}

static kern_return_t my_look_up3(mach_port_t bp, const char *service_name, mach_port_t *sp,
                                 pid_t target_pid, const unsigned char *instance_id, uint64_t flags) {
    fprintf(stderr, "[shim] bootstrap_look_up3(%s, flags=0x%llx) -> 1102\n", service_name,
            (unsigned long long)flags);
    if (sp)
        *sp = MACH_PORT_NULL;
    return 1102;
}

typedef struct {
    const void *replacement;
    const void *replacee;
} interpose_t;

__attribute__((used, section("__DATA,__interpose"))) static const interpose_t interposers[] = {
    { (const void *)my_look_up2, (const void *)bootstrap_look_up2 },
    { (const void *)my_look_up, (const void *)bootstrap_look_up },
    { (const void *)my_look_up3, (const void *)bootstrap_look_up3 },
};
