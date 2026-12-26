#include <mach/mach.h>
#include <servers/bootstrap.h>
#include <stdio.h>
#include <string.h>

int main(void) {
    mach_port_t bp = MACH_PORT_NULL;
    kern_return_t kr = task_get_bootstrap_port(mach_task_self(), &bp);
    printf("bootstrap_port_kr=%d\n", (int)kr);
    mach_port_t port = MACH_PORT_NULL;
    kr = bootstrap_look_up(bp, "com.apple.system.logger", &port);
    printf("lookup_system_logger=%d\n", (int)kr);
    if (kr == KERN_SUCCESS) {
        printf("lookup_port_valid=%d\n", port != MACH_PORT_NULL ? 1 : 0);
        mach_port_deallocate(mach_task_self(), port);
    }
    port = MACH_PORT_NULL;
    kr = bootstrap_look_up(bp, "com.apple.f0.nonexistent.service", &port);
    printf("lookup_nonexistent_nonzero=%d\n", kr != KERN_SUCCESS ? 1 : 0);
    return 0;
}
