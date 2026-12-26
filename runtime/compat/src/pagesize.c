#include <dlfcn.h>
#include <errno.h>
#include <signal.h>
#include <stdint.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <unistd.h>

#define GUEST_PAGE 16384UL
#define GUEST_PAGE_MASK (~(GUEST_PAGE - 1UL))
#define HOST_PAGE 4096UL
#define TRACK_MAX 16384

typedef void *(*mmap_fn)(void *, size_t, int, int, int, off_t);
typedef int (*mprotect_fn)(void *, size_t, int);
typedef int (*munmap_fn)(void *, size_t);

int pthread_atfork(void (*prepare)(void), void (*parent)(void), void (*child)(void));

static mmap_fn real_mmap_fn;
static mprotect_fn real_mprotect_fn;
static munmap_fn real_munmap_fn;

static mmap_fn get_real_mmap(void) {
    mmap_fn fn = __atomic_load_n(&real_mmap_fn, __ATOMIC_ACQUIRE);
    if (fn == NULL) {
        fn = (mmap_fn)dlsym(RTLD_NEXT, "mmap");
        if (fn != NULL)
            __atomic_store_n(&real_mmap_fn, fn, __ATOMIC_RELEASE);
    }
    return fn;
}

static mprotect_fn get_real_mprotect(void) {
    mprotect_fn fn = __atomic_load_n(&real_mprotect_fn, __ATOMIC_ACQUIRE);
    if (fn == NULL) {
        fn = (mprotect_fn)dlsym(RTLD_NEXT, "mprotect");
        if (fn != NULL)
            __atomic_store_n(&real_mprotect_fn, fn, __ATOMIC_RELEASE);
    }
    return fn;
}

static munmap_fn get_real_munmap(void) {
    munmap_fn fn = __atomic_load_n(&real_munmap_fn, __ATOMIC_ACQUIRE);
    if (fn == NULL) {
        fn = (munmap_fn)dlsym(RTLD_NEXT, "munmap");
        if (fn != NULL)
            __atomic_store_n(&real_munmap_fn, fn, __ATOMIC_RELEASE);
    }
    return fn;
}

/* Ranges mapped through the compat layer carry 16 KiB guest page semantics. Mappings
   owned by the runtime itself keep the runtime's own behaviour, so mprotect/munmap
   pass through unchanged for addresses outside this table. */
struct guest_range {
    uintptr_t lo;
    uintptr_t hi;
};

static struct guest_range tracked[TRACK_MAX];
static size_t tracked_count;
static int tracked_lock_word;
static int tracked_fork_epoch;
static pid_t tracked_fork_owner_pid;

static void spin_yield(void) {
#if defined(__aarch64__)
    __asm__ volatile("yield" ::: "memory");
#endif
}

/* A fork child inherits a locked table but never runs the child handler in this runtime,
   so it adopts the lock: the holder was its own parent image, which no longer exists. */
static int fork_child_pending(int epoch) {
    return (epoch & 1) != 0 && getpid() != __atomic_load_n(&tracked_fork_owner_pid, __ATOMIC_RELAXED);
}

static void tracked_lock(void) {
    int epoch = __atomic_load_n(&tracked_fork_epoch, __ATOMIC_ACQUIRE);
    if (fork_child_pending(epoch)) {
        __atomic_store_n(&tracked_fork_epoch, epoch + 1, __ATOMIC_RELEASE);
        __atomic_store_n(&tracked_lock_word, 1, __ATOMIC_RELEASE);
        return;
    }
    int expected = 0;
    if (__atomic_compare_exchange_n(&tracked_lock_word, &expected, 1, 0, __ATOMIC_ACQUIRE, __ATOMIC_RELAXED))
        return;
    for (;;) {
        epoch = __atomic_load_n(&tracked_fork_epoch, __ATOMIC_ACQUIRE);
        if (fork_child_pending(epoch)) {
            __atomic_store_n(&tracked_fork_epoch, epoch + 1, __ATOMIC_RELEASE);
            __atomic_store_n(&tracked_lock_word, 1, __ATOMIC_RELEASE);
            return;
        }
        expected = 0;
        if (__atomic_compare_exchange_n(&tracked_lock_word, &expected, 1, 0, __ATOMIC_ACQUIRE, __ATOMIC_RELAXED))
            return;
        spin_yield();
    }
}

static void tracked_unlock(void) { __atomic_store_n(&tracked_lock_word, 0, __ATOMIC_RELEASE); }

static void tracked_fork_prepare(void) {
    tracked_lock();
    __atomic_store_n(&tracked_fork_owner_pid, getpid(), __ATOMIC_RELAXED);
    __atomic_add_fetch(&tracked_fork_epoch, 1, __ATOMIC_RELEASE);
}

static void tracked_fork_parent(void) {
    __atomic_add_fetch(&tracked_fork_epoch, 1, __ATOMIC_RELEASE);
    tracked_unlock();
}

static void tracked_fork_child(void) {
    __atomic_add_fetch(&tracked_fork_epoch, 1, __ATOMIC_RELEASE);
    tracked_unlock();
}

static int tracked_contains(uintptr_t addr) {
    for (size_t i = 0; i < tracked_count; i++) {
        if (addr < tracked[i].lo)
            return 0;
        if (addr < tracked[i].hi)
            return 1;
    }
    return 0;
}

static int tracked_add(uintptr_t lo, uintptr_t hi) {
    if (lo >= hi)
        return 0;
    size_t first = 0;
    while (first < tracked_count && tracked[first].hi < lo)
        first++;
    uintptr_t merged_lo = lo;
    uintptr_t merged_hi = hi;
    size_t last = first;
    while (last < tracked_count && tracked[last].lo <= merged_hi) {
        if (tracked[last].lo < merged_lo)
            merged_lo = tracked[last].lo;
        if (tracked[last].hi > merged_hi)
            merged_hi = tracked[last].hi;
        last++;
    }
    size_t absorbed = last - first;
    if (tracked_count - absorbed + 1 > TRACK_MAX)
        return -1;
    memmove(&tracked[first + 1], &tracked[last], (tracked_count - last) * sizeof(tracked[0]));
    tracked[first].lo = merged_lo;
    tracked[first].hi = merged_hi;
    tracked_count = tracked_count - absorbed + 1;
    return 0;
}

static int tracked_remove(uintptr_t lo, uintptr_t hi) {
    if (lo >= hi)
        return 0;
    size_t splits = 0;
    for (size_t i = 0; i < tracked_count; i++) {
        if (tracked[i].hi <= lo || tracked[i].lo >= hi)
            continue;
        if (tracked[i].lo < lo && tracked[i].hi > hi)
            splits++;
    }
    if (tracked_count + splits > TRACK_MAX)
        return -1;
    size_t out = 0;
    for (size_t i = 0; i < tracked_count; i++) {
        uintptr_t a = tracked[i].lo;
        uintptr_t b = tracked[i].hi;
        if (b <= lo || a >= hi) {
            tracked[out++] = tracked[i];
            continue;
        }
        if (a < lo) {
            tracked[out].lo = a;
            tracked[out].hi = lo;
            out++;
        }
        if (b > hi) {
            tracked[out].lo = hi;
            tracked[out].hi = b;
            out++;
        }
    }
    tracked_count = out;
    return 0;
}

static size_t round_up_guest(size_t len) { return (len + GUEST_PAGE - 1UL) & GUEST_PAGE_MASK; }

/* Darwin arm64 reports protection violations as SIGBUS; the Linux host reports SIGSEGV
   (SEGV_ACCERR). Keep unmapped accesses (SEGV_MAPERR) as SIGSEGV. */
static struct sigaction previous_segv;
static int segv_installed;

static void compat_segv_handler(int signo, siginfo_t *info, void *context) {
    (void)signo;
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

static void compat_init(void) {
    __atomic_store_n(&real_mmap_fn, (mmap_fn)dlsym(RTLD_NEXT, "mmap"), __ATOMIC_RELEASE);
    __atomic_store_n(&real_mprotect_fn, (mprotect_fn)dlsym(RTLD_NEXT, "mprotect"), __ATOMIC_RELEASE);
    __atomic_store_n(&real_munmap_fn, (munmap_fn)dlsym(RTLD_NEXT, "munmap"), __ATOMIC_RELEASE);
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
    pthread_atfork(tracked_fork_prepare, tracked_fork_parent, tracked_fork_child);
}

__attribute__((constructor)) static void compat_pagesize_init(void) { compat_init(); }

/* Darwin zero-fills the tail of the last 16 KiB guest page that holds file data; Linux
   faults on the 4 KiB sub-pages beyond EOF that share that page. Overlay anonymous zero
   pages on those sub-pages; a whole 16 KiB guest page beyond the file still faults. */
static int apply_file_tail(void *base, size_t plen, int prot, int fd, off_t offset) {
    if (fd < 0)
        return 0;
    struct stat st;
    if (fstat(fd, &st) != 0 || !S_ISREG(st.st_mode))
        return 0;
    off_t fsize = st.st_size;
    if (fsize <= offset)
        return 0;
    off_t avail = fsize - offset;
    if ((uint64_t)avail >= (uint64_t)plen)
        return 0;
    off_t page_start = ((avail - 1) / (off_t)GUEST_PAGE) * (off_t)GUEST_PAGE;
    off_t page_end = page_start + (off_t)GUEST_PAGE;
    if (page_end > (off_t)plen)
        page_end = (off_t)plen;
    off_t anon_start = ((avail + (off_t)HOST_PAGE - 1) / (off_t)HOST_PAGE) * (off_t)HOST_PAGE;
    if (anon_start < page_start)
        anon_start = page_start;
    if (anon_start >= page_end)
        return 0;
    size_t anon_len = (size_t)(page_end - anon_start);
    mmap_fn real = get_real_mmap();
    if (real == NULL) {
        errno = ENOSYS;
        return -1;
    }
    void *r = real((char *)base + anon_start, anon_len, prot, MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED, -1, 0);
    if (r == MAP_FAILED)
        return -1;
    return 0;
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
    if (fixed && (((uintptr_t)addr & (GUEST_PAGE - 1UL)) != 0)) {
        errno = EINVAL;
        return MAP_FAILED;
    }
    if (fd >= 0 && (((uint64_t)offset) & (GUEST_PAGE - 1UL)) != 0) {
        errno = EINVAL;
        return MAP_FAILED;
    }
    size_t plen = round_up_guest(len);
    void *result = MAP_FAILED;
    if (fixed) {
        result = real(addr, plen, prot, flags, fd, offset);
        if (result == MAP_FAILED)
            return MAP_FAILED;
    } else {
        uintptr_t hint = (uintptr_t)addr & GUEST_PAGE_MASK;
        if (addr != NULL && hint != 0) {
            void *r = real((void *)hint, plen, prot, flags & ~MAP_FIXED, fd, offset);
            if (r == (void *)hint)
                result = r;
            else if (r != MAP_FAILED) {
                munmap_fn real_unmap = get_real_munmap();
                if (real_unmap != NULL)
                    real_unmap(r, plen);
            }
        }
        if (result == MAP_FAILED) {
            munmap_fn real_unmap = get_real_munmap();
            if (real_unmap == NULL) {
                errno = ENOSYS;
                return MAP_FAILED;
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
            result = real((void *)aligned, plen, prot, flags | MAP_FIXED, fd, offset);
            if (result == MAP_FAILED) {
                int saved = errno;
                real_unmap((void *)aligned, plen);
                errno = saved;
                return MAP_FAILED;
            }
        }
    }
    if (apply_file_tail(result, plen, prot, fd, offset) != 0) {
        int saved = errno;
        munmap_fn real_unmap = get_real_munmap();
        if (real_unmap != NULL)
            real_unmap(result, plen);
        errno = saved;
        return MAP_FAILED;
    }
    tracked_lock();
    int tracked_ok = tracked_add((uintptr_t)result, (uintptr_t)result + plen) == 0;
    tracked_unlock();
    if (!tracked_ok) {
        munmap_fn real_unmap = get_real_munmap();
        if (real_unmap != NULL)
            real_unmap(result, plen);
        errno = ENOMEM;
        return MAP_FAILED;
    }
    return result;
}

int mprotect(void *addr, size_t len, int prot) {
    mprotect_fn real = get_real_mprotect();
    if (real == NULL) {
        errno = ENOSYS;
        return -1;
    }
    uintptr_t a = (uintptr_t)addr;
    tracked_lock();
    int tracked_range = tracked_contains(a);
    tracked_unlock();
    if (!tracked_range)
        return real(addr, len, prot);
    if ((a & (GUEST_PAGE - 1UL)) != 0) {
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
    uintptr_t a = (uintptr_t)addr;
    tracked_lock();
    int tracked_range = tracked_contains(a);
    tracked_unlock();
    if (!tracked_range)
        return real(addr, len);
    if ((a & (GUEST_PAGE - 1UL)) != 0 || len == 0) {
        errno = EINVAL;
        return -1;
    }
    size_t plen = round_up_guest(len);
    int rc = real(addr, plen);
    if (rc == 0) {
        tracked_lock();
        tracked_remove(a, a + plen);
        tracked_unlock();
    }
    return rc;
}
