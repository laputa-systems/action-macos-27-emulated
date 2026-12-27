#include <dlfcn.h>
#include <errno.h>
#include <libproc.h>
#include <stdint.h>
#include <sys/proc_info.h>
#include <sys/types.h>
#include <unistd.h>

typedef int (*proc_pidinfo_fn)(int, int, uint64_t, void *, int);

/* Darwin returns EPERM for the full PROC_PIDTBSDINFO record of a process owned by another
   user while PROC_PIDT_SHORTBSDINFO remains readable; Darling's libproc answers both from
   the target's /proc entry without an ownership check. */
int proc_pidinfo(int pid, int flavor, uint64_t arg, void *buffer, int buffersize) {
    static proc_pidinfo_fn real_pidinfo;
    if (real_pidinfo == NULL) {
        real_pidinfo = (proc_pidinfo_fn)dlsym(RTLD_NEXT, "proc_pidinfo");
        if (real_pidinfo == NULL) {
            errno = ENOSYS;
            return 0;
        }
    }
    if (flavor == PROC_PIDTBSDINFO && geteuid() != 0) {
        struct proc_bsdshortinfo shortinfo;
        int size = real_pidinfo(pid, PROC_PIDT_SHORTBSDINFO, 0, &shortinfo, (int)sizeof(shortinfo));
        if (size == (int)sizeof(shortinfo) && shortinfo.pbsi_uid != geteuid()) {
            errno = EPERM;
            return 0;
        }
    }
    return real_pidinfo(pid, flavor, arg, buffer, buffersize);
}
