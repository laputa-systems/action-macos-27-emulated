#include <dlfcn.h>
#include <errno.h>
#include <signal.h>
#include <stdint.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

#define GUEST_PAGE 16384UL
#define GUEST_PAGE_MASK (~(GUEST_PAGE - 1UL))
#define HOST_PAGE 4096UL

typedef void *(*mmap_fn)(void *, size_t, int, int, int, off_t);
typedef int (*mprotect_fn)(void *, size_t, int);
typedef int (*munmap_fn)(void *, size_t);
typedef int (*sigaction_fn)(int, const struct sigaction *, struct sigaction *);

static mmap_fn get_real_mmap(void) { return (mmap_fn)dlsym(RTLD_NEXT, "mmap"); }
static munmap_fn get_real_munmap(void) { return (munmap_fn)dlsym(RTLD_NEXT, "munmap"); }
static mprotect_fn get_real_mprotect(void) { return (mprotect_fn)dlsym(RTLD_NEXT, "mprotect"); }

static size_t round_up_guest(size_t len) { return (len + GUEST_PAGE - 1UL) & GUEST_PAGE_MASK; }

/* Darwin arm64 reports protection violations as SIGBUS; the Linux host reports SIGSEGV
   (SEGV_ACCERR). Keep unmapped accesses (SEGV_MAPERR) as SIGSEGV. */
static struct sigaction previous_segv;
static int segv_installed;

static void compat_segv_handler(int signo, siginfo_t *info, void *context) {
    (void)signo;
    (void)context;
    if (info != NULL && info->si_code == SEGV_ACCERR) {
        signal(SIGBUS, SIG_DFL);
        raise(SIGBUS);
        return;
    }
    if (segv_installed && (previous_segv.sa_flags & SA_SIGINFO) != 0 && previous_segv.sa_sigaction != NULL) {
        previous_segv.sa_sigaction(SIGSEGV, info, context);
        return;
    }
    if (segv_installed && previous_segv.sa_handler != NULL && previous_segv.sa_handler != SIG_DFL &&
        previous_segv.sa_handler != SIG_IGN) {
        previous_segv.sa_handler(SIGSEGV);
        return;
    }
    signal(SIGSEGV, SIG_DFL);
    raise(SIGSEGV);
}

__attribute__((constructor)) static void compat_pagesize_init(void) {
    struct sigaction sa;
    memset(&sa, 0, sizeof(sa));
    sa.sa_sigaction = compat_segv_handler;
    sa.sa_flags = SA_SIGINFO;
    sigemptyset(&sa.sa_mask);
    struct sigaction old;
    memset(&old, 0, sizeof(old));
    if (sigaction(SIGSEGV, &sa, &old) == 0) {
        previous_segv = old;
        segv_installed = 1;
    }
}

/* Emulate the zero-filled tail of the last 16 KiB guest page for file mappings. Linux
   faults on the 4 KiB sub-pages beyond EOF that share the guest page with file data; Darwin
   zero-fills them until the next (beyond-EOF) page, which still faults. */
static void apply_file_tail(void *base, size_t plen, int prot, int flags, int fd, off_t offset) {
    if (fd < 0)
        return;
    struct stat st;
    if (fstat(fd, &st) != 0 || !S_ISREG(st.st_mode))
        return;
    off_t fsize = st.st_size;
    if (fsize <= offset)
        return;
    off_t avail = fsize - offset;
    if (avail >= (off_t)plen)
        return;
    off_t page_start = ((avail - 1) / (off_t)GUEST_PAGE) * (off_t)GUEST_PAGE;
    off_t page_end = page_start + (off_t)GUEST_PAGE;
    if (page_end > (off_t)plen)
        page_end = (off_t)plen;
    off_t anon_start = ((avail + (off_t)HOST_PAGE - 1) / (off_t)HOST_PAGE) * (off_t)HOST_PAGE;
    if (anon_start < page_start)
        anon_start = page_start;
    if (anon_start >= page_end)
        return;
    size_t anon_len = (size_t)(page_end - anon_start);
    mmap_fn real = get_real_mmap();
    if (real == NULL)
        return;
    (void)real((char *)base + anon_start, anon_len, prot, MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED, -1, 0);
    (void)flags;
}

void *mmap(void *addr, size_t len, int prot, int flags, int fd, off_t offset) {
    mmap_fn real = get_real_mmap();
    if (real == NULL) {
        errno = ENOSYS;
        return MAP_FAILED;
    }
    if (len == 0) {
        errno = EINVAL;
        return MAP_FAILED;
    }
    int fixed = (flags & MAP_FIXED) != 0;
    if (fixed) {
        if (((uintptr_t)addr & (GUEST_PAGE - 1UL)) != 0) {
            errno = EINVAL;
            return MAP_FAILED;
        }
        if (fd >= 0 && (((uint64_t)offset) & (GUEST_PAGE - 1UL)) != 0) {
            errno = EINVAL;
            return MAP_FAILED;
        }
        size_t plen = round_up_guest(len);
        void *r = real(addr, plen, prot, flags, fd, offset);
        if (r == MAP_FAILED)
            return MAP_FAILED;
        apply_file_tail(r, plen, prot, flags, fd, offset);
        return r;
    }
    if (fd >= 0 && (((uint64_t)offset) & (GUEST_PAGE - 1UL)) != 0) {
        errno = EINVAL;
        return MAP_FAILED;
    }
    size_t plen = round_up_guest(len);
    munmap_fn real_unmap = get_real_munmap();
    if (real_unmap == NULL) {
        errno = ENOSYS;
        return MAP_FAILED;
    }
    void *hint = NULL;
    if (addr != NULL)
        hint = (void *)((uintptr_t)addr & GUEST_PAGE_MASK);
    if (hint != NULL) {
        void *r = real(hint, plen, prot, flags & ~MAP_FIXED, fd, offset);
        if (r != MAP_FAILED) {
            if (r == hint) {
                apply_file_tail(r, plen, prot, flags, fd, offset);
                return r;
            }
            real_unmap(r, plen);
        }
    }
    void *reserve = real(NULL, plen + GUEST_PAGE, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (reserve == MAP_FAILED)
        return MAP_FAILED;
    uintptr_t aligned = ((uintptr_t)reserve + GUEST_PAGE - 1UL) & GUEST_PAGE_MASK;
    size_t prefix = aligned - (uintptr_t)reserve;
    size_t suffix = ((uintptr_t)reserve + plen + GUEST_PAGE) - (aligned + plen);
    if (prefix)
        real_unmap((void *)(uintptr_t)reserve, prefix);
    if (suffix)
        real_unmap((void *)(aligned + plen), suffix);
    if (fd < 0) {
        void *r = real((void *)aligned, plen, prot, flags | MAP_FIXED, fd, offset);
        if (r == MAP_FAILED)
            return MAP_FAILED;
        apply_file_tail(r, plen, prot, flags, fd, offset);
        return r;
    }
    void *r = real((void *)aligned, plen, prot, flags | MAP_FIXED, fd, offset);
    if (r == MAP_FAILED) {
        real_unmap((void *)aligned, plen);
        return MAP_FAILED;
    }
    apply_file_tail(r, plen, prot, flags, fd, offset);
    return r;
}

int mprotect(void *addr, size_t len, int prot) {
    mprotect_fn real = get_real_mprotect();
    if (real == NULL) {
        errno = ENOSYS;
        return -1;
    }
    if (((uintptr_t)addr & (GUEST_PAGE - 1UL)) != 0) {
        errno = EINVAL;
        return -1;
    }
    if (len == 0) {
        errno = EINVAL;
        return -1;
    }
    return real(addr, round_up_guest(len), prot);
}

int munmap(void *addr, size_t len) {
    munmap_fn real = get_real_munmap();
    if (real == NULL) {
        errno = ENOSYS;
        return -1;
    }
    if (((uintptr_t)addr & (GUEST_PAGE - 1UL)) != 0) {
        errno = EINVAL;
        return -1;
    }
    if (len == 0) {
        errno = EINVAL;
        return -1;
    }
    return real(addr, round_up_guest(len));
}
