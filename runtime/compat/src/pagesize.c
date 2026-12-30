#include <dlfcn.h>
#include <errno.h>
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <time.h>
#include <unistd.h>

#define GUEST_PAGE 16384UL
#define GUEST_PAGE_MASK (~(GUEST_PAGE - 1UL))
#define HOST_PAGE 4096UL
#define TRACK_MAX 16384
#define TRACK_LOCK_STALE_SPINS 4000000UL
#define TRACK_LOCK_STALE_NS 2000000000ULL

typedef void *(*mmap_fn)(void *, size_t, int, int, int, off_t);
typedef int (*mprotect_fn)(void *, size_t, int);
typedef int (*munmap_fn)(void *, size_t);
typedef int (*sigaction_fn)(int, const struct sigaction *, struct sigaction *);
typedef void (*sig_handler)(int);
typedef sig_handler (*signal_fn)(int, sig_handler);

int pthread_atfork(void (*prepare)(void), void (*parent)(void), void (*child)(void));

static mmap_fn real_mmap_fn;
static mprotect_fn real_mprotect_fn;
static munmap_fn real_munmap_fn;
static sigaction_fn real_sigaction_fn;
static signal_fn real_signal_fn;
static int compat_sigaction_install(int signo, const struct sigaction *act, struct sigaction *oact);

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

/* Every guest call to the public `mmap` is recorded here and gets 16 KiB guest page
   semantics on `mprotect`/`munmap`. Addresses outside this table were mapped before this
   layer loaded or through another interface, and pass through to the runtime unchanged. */
struct guest_range {
    uintptr_t lo;
    uintptr_t hi;
};

static struct guest_range tracked[TRACK_MAX];
static size_t tracked_count;
static uint64_t tracked_lock_word;
static pid_t tracked_process_pid;

static void spin_yield(void) {
#if defined(__aarch64__)
    __asm__ volatile("yield" ::: "memory");
#endif
}

static uint64_t tracked_self_token(void) {
    uintptr_t tid = (uintptr_t)pthread_self();
    if (tid == 0)
        tid = (uintptr_t)&tracked_lock_word;
    return (uint64_t)(tid << 1) | 1ULL;
}

/* The table lock is held across fork() by the prepare handler so the child's copy-on-write
   snapshot cannot catch a table update in progress. The child inherits whatever lock state
   the snapshot had, but its surviving thread can have a different pthread_self token than
   the parent's holder and this runtime does not run the child handler on every fork path,
   so an inherited lock cannot be recognised or released by token. It is recovered by
   process id instead: the first tracked call in a forked child takes the parent's lock
   word over with its own token. The child is single-threaded at fork, so the copied table
   is already a consistent snapshot and taking the lock there is safe. */
static int tracked_adopt_process(uint64_t token) {
    pid_t me = getpid();
    for (;;) {
        pid_t known = __atomic_load_n(&tracked_process_pid, __ATOMIC_ACQUIRE);
        if (known == me)
            return 0;
        if (known == 0) {
            pid_t expected = 0;
            if (__atomic_compare_exchange_n(&tracked_process_pid, &expected, me, 0, __ATOMIC_ACQ_REL,
                                            __ATOMIC_ACQUIRE))
                return 0;
            if (expected == me)
                return 0;
            continue;
        }
        pid_t expected = known;
        if (__atomic_compare_exchange_n(&tracked_process_pid, &expected, me, 0, __ATOMIC_ACQ_REL,
                                        __ATOMIC_ACQUIRE)) {
            /* The child is single-threaded at fork: its copied table is consistent and the
               inherited lock word cannot belong to any thread of this process. Take it. */
            __atomic_store_n(&tracked_lock_word, token, __ATOMIC_RELEASE);
            return 1;
        }
        if (expected == me)
            return 0;
        spin_yield();
    }
}

static uint64_t tracked_monotonic_ns(void) {
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0)
        return 0;
    return (uint64_t)ts.tv_sec * 1000000000ULL + (uint64_t)ts.tv_nsec;
}

/* The prepare handler holds the lock across the fork snapshot, and the fork prefork
   work runs before that snapshot, so a thread waiting while another thread forks must
   keep waiting: taking the lock there would let the child copy a table mid-update.
   A fork path that skipped its parent handler leaves the lock held with no owner
   left to release it, so after two seconds of waiting a thread steals the lock word.
   That bound is far above a fork's duration and never fires during a normal fork. */
static void tracked_lock(void) {
    uint64_t token = tracked_self_token();
    if (tracked_adopt_process(token))
        return;
    uint64_t cur = __atomic_load_n(&tracked_lock_word, __ATOMIC_ACQUIRE);
    unsigned long spins = 0;
    uint64_t waited_from = 0;
    for (;;) {
        if (cur == 0) {
            if (__atomic_compare_exchange_n(&tracked_lock_word, &cur, token, 0, __ATOMIC_ACQUIRE, __ATOMIC_RELAXED))
                return;
            continue;
        }
        if ((cur & ~1ULL) == (token & ~1ULL))
            return;
        if (spins < TRACK_LOCK_STALE_SPINS) {
            spins++;
            spin_yield();
            cur = __atomic_load_n(&tracked_lock_word, __ATOMIC_ACQUIRE);
            continue;
        }
        uint64_t now = tracked_monotonic_ns();
        if (now == 0) {
            spin_yield();
            cur = __atomic_load_n(&tracked_lock_word, __ATOMIC_ACQUIRE);
            continue;
        }
        if (waited_from == 0)
            waited_from = now;
        if (now - waited_from < TRACK_LOCK_STALE_NS) {
            spin_yield();
            cur = __atomic_load_n(&tracked_lock_word, __ATOMIC_ACQUIRE);
            continue;
        }
        if (__atomic_compare_exchange_n(&tracked_lock_word, &cur, token, 0, __ATOMIC_ACQUIRE, __ATOMIC_RELAXED))
            return;
        spins = 0;
        waited_from = 0;
    }
}

static void tracked_unlock(void) {
    uint64_t token = tracked_self_token();
    uint64_t expected = token;
    (void)__atomic_compare_exchange_n(&tracked_lock_word, &expected, 0, 0, __ATOMIC_RELEASE, __ATOMIC_RELAXED);
}

static void tracked_fork_prepare(void) {
    tracked_lock();
}

static void tracked_fork_parent(void) {
    tracked_unlock();
}

static void tracked_fork_child(void) {
    __atomic_store_n(&tracked_process_pid, getpid(), __ATOMIC_RELAXED);
    __atomic_store_n(&tracked_lock_word, 0, __ATOMIC_RELEASE);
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

static int tracked_range_mapped(uintptr_t lo) {
    char resident[GUEST_PAGE / HOST_PAGE];
    if (mincore((const void *)lo, GUEST_PAGE, resident) == 0)
        return 1;
    return errno != ENOMEM;
}

/* Ranges freed inside the runtime (for example pthread stacks that are deallocated without
   returning through the interposed munmap) leave stale entries. Drop the unmapped ends of
   tracked ranges so the table tracks live guest mappings; mincore answers ENOMEM for an
   address range with no mapping. */
static void tracked_reclaim(void) {
    size_t out = 0;
    for (size_t i = 0; i < tracked_count; i++) {
        uintptr_t lo = tracked[i].lo;
        uintptr_t hi = tracked[i].hi;
        if (!tracked_range_mapped(lo)) {
            do {
                lo += GUEST_PAGE;
            } while (lo < hi && !tracked_range_mapped(lo));
        }
        if (lo < hi && !tracked_range_mapped(hi - GUEST_PAGE)) {
            do {
                hi -= GUEST_PAGE;
            } while (hi > lo && !tracked_range_mapped(hi - GUEST_PAGE));
        }
        if (lo < hi) {
            tracked[out].lo = lo;
            tracked[out].hi = hi;
            out++;
        }
    }
    tracked_count = out;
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

/* Darwin 27.3 arm64 (measured on the darwin27.3-26C62 oracle host) reports every hardware
   protection violation and every file-mapping access beyond EOF as SIGBUS with si_code 1,
   and every unmapped-address fault as SIGSEGV with si_code 2. The Linux host instead
   reports SEGV_ACCERR (2) for protection violations, SEGV_MAPERR (1) for unmapped
   addresses, and BUS_ADRERR (2) for file-mapping accesses beyond EOF. */
#define DARWIN_FAULT_SIGBUS_CODE 1
#define DARWIN_FAULT_SIGSEGV_CODE 2

struct compat_disposition {
    uintptr_t handler;
    unsigned int flags;
    sigset_t mask;
};

static struct compat_disposition guest_segv;
static struct compat_disposition guest_bus;
#define COMPAT_IGNORED_ENV "DARLING_COMPAT_IGNORED_SIGNALS"
static uint64_t compat_ignored_mask;

static void compat_note_ignored(int signo, int ignored) {
    /* Darwin's exec resets SIGPIPE to its default disposition; carrying an
       ignored SIGPIPE across exec would make children see EPIPE where
       macOS terminates them with the signal. */
    if (signo <= 0 || signo >= 64 || signo == SIGKILL || signo == SIGSTOP || signo == SIGPIPE)
        return;
    uint64_t bit = 1ULL << (unsigned)signo;
    uint64_t old = __atomic_load_n(&compat_ignored_mask, __ATOMIC_RELAXED);
    uint64_t next = ignored ? (old | bit) : (old & ~bit);
    if (next == old)
        return;
    __atomic_store_n(&compat_ignored_mask, next, __ATOMIC_RELAXED);
}

unsigned long compat_ignored_signals(void) {
    return (unsigned long)__atomic_load_n(&compat_ignored_mask, __ATOMIC_RELAXED);
}

static void compat_restore_ignored_from_env(void) {
    const char *text = getenv(COMPAT_IGNORED_ENV);
    if (text == NULL || *text == '\0')
        return;
    uint64_t mask = strtoull(text, NULL, 16);
    for (int signo = 1; signo < 32; signo++) {
        if (signo == SIGPIPE || (mask & (1ULL << (unsigned)signo)) == 0)
            continue;
        struct sigaction action;
        memset(&action, 0, sizeof action);
        action.sa_handler = SIG_IGN;
        sigemptyset(&action.sa_mask);
        (void)compat_sigaction_install(signo, &action, NULL);
    }
    __atomic_store_n(&compat_ignored_mask, mask, __ATOMIC_RELAXED);
}

static struct compat_disposition *disposition_for(int signo) {
    return (signo == SIGBUS) ? &guest_bus : &guest_segv;
}

static void compat_segv_handler(int signo, siginfo_t *info, void *context);
static void compat_bus_handler(int signo, siginfo_t *info, void *context);

static void restore_real_default(int signo) {
    sigaction_fn real = __atomic_load_n(&real_sigaction_fn, __ATOMIC_ACQUIRE);
    if (real == NULL)
        return;
    struct sigaction dfl;
    memset(&dfl, 0, sizeof(dfl));
    dfl.sa_handler = SIG_DFL;
    sigemptyset(&dfl.sa_mask);
    (void)real(signo, &dfl, NULL);
}

/* Darwin with SIG_IGN on SIGBUS/SIGSEGV retries the faulting access indefinitely, so an
   ignored disposition returns to the fault rather than terminating. */
static void deliver_to_guest(int signo, siginfo_t *info, void *context) {
    struct compat_disposition *slot = disposition_for(signo);
    uintptr_t handler = __atomic_load_n(&slot->handler, __ATOMIC_ACQUIRE);
    unsigned int flags = __atomic_load_n(&slot->flags, __ATOMIC_ACQUIRE);
    if (handler == (uintptr_t)SIG_DFL) {
        restore_real_default(signo);
        raise(signo);
        return;
    }
    if (handler == (uintptr_t)SIG_IGN)
        return;
    if ((flags & (unsigned int)SA_SIGINFO) != 0)
        ((void (*)(int, siginfo_t *, void *))handler)(signo, info, context);
    else
        ((void (*)(int))handler)(signo);
    if ((flags & (unsigned int)SA_RESETHAND) != 0)
        __atomic_store_n(&slot->handler, (uintptr_t)SIG_DFL, __ATOMIC_RELEASE);
}

static void compat_segv_handler(int signo, siginfo_t *info, void *context) {
    (void)signo;
    if (info != NULL && info->si_code == SEGV_ACCERR) {
        siginfo_t translated = *info;
        translated.si_signo = SIGBUS;
        translated.si_code = DARWIN_FAULT_SIGBUS_CODE;
        deliver_to_guest(SIGBUS, &translated, context);
        return;
    }
    if (info != NULL && info->si_code == SEGV_MAPERR) {
        siginfo_t mapped = *info;
        mapped.si_signo = SIGSEGV;
        mapped.si_code = DARWIN_FAULT_SIGSEGV_CODE;
        deliver_to_guest(SIGSEGV, &mapped, context);
        return;
    }
    deliver_to_guest(SIGSEGV, info, context);
}

static void compat_bus_handler(int signo, siginfo_t *info, void *context) {
    (void)signo;
    if (info != NULL && info->si_code == BUS_ADRERR) {
        siginfo_t normalized = *info;
        normalized.si_signo = SIGBUS;
        normalized.si_code = DARWIN_FAULT_SIGBUS_CODE;
        deliver_to_guest(SIGBUS, &normalized, context);
        return;
    }
    deliver_to_guest(SIGBUS, info, context);
}

static int compat_sigaction_install(int signo, const struct sigaction *act, struct sigaction *oact) {
    sigaction_fn real = __atomic_load_n(&real_sigaction_fn, __ATOMIC_ACQUIRE);
    if (real == NULL) {
        errno = ENOSYS;
        return -1;
    }
    if (signo != SIGSEGV && signo != SIGBUS) {
        int rc = real(signo, act, oact);
        if (rc == 0 && act != NULL)
            compat_note_ignored(signo, act->sa_handler == SIG_IGN);
        return rc;
    }
    struct compat_disposition *slot = disposition_for(signo);
    if (oact != NULL) {
        memset(oact, 0, sizeof(*oact));
        oact->sa_handler = (sig_handler)__atomic_load_n(&slot->handler, __ATOMIC_ACQUIRE);
        oact->sa_flags = (int)__atomic_load_n(&slot->flags, __ATOMIC_ACQUIRE);
        oact->sa_mask = slot->mask;
    }
    if (act == NULL)
        return 0;
    compat_note_ignored(signo, act->sa_handler == SIG_IGN);
    unsigned int flags = (unsigned int)act->sa_flags;
    sigset_t mask = act->sa_mask;
    __atomic_store_n(&slot->flags, flags, __ATOMIC_RELEASE);
    __atomic_store_n(&slot->handler, (uintptr_t)act->sa_handler, __ATOMIC_RELEASE);
    slot->mask = mask;
    struct sigaction ours;
    memset(&ours, 0, sizeof(ours));
    ours.sa_sigaction = (signo == SIGSEGV) ? compat_segv_handler : compat_bus_handler;
    ours.sa_flags = SA_SIGINFO | (int)(flags & (unsigned int)(SA_RESTART | SA_ONSTACK | SA_NODEFER));
    ours.sa_mask = mask;
    return real(signo, &ours, NULL);
}

int sigaction(int signo, const struct sigaction *act, struct sigaction *oact) {
    return compat_sigaction_install(signo, act, oact);
}

sig_handler signal(int signo, sig_handler handler) {
    if (signo == SIGSEGV || signo == SIGBUS) {
        struct sigaction sa;
        struct sigaction old;
        memset(&sa, 0, sizeof(sa));
        memset(&old, 0, sizeof(old));
        sa.sa_handler = handler;
        sa.sa_flags = SA_RESTART;
        sigemptyset(&sa.sa_mask);
        if (compat_sigaction_install(signo, &sa, &old) != 0)
            return SIG_ERR;
        return old.sa_handler;
    }
    signal_fn real = __atomic_load_n(&real_signal_fn, __ATOMIC_ACQUIRE);
    if (real == NULL) {
        real = (signal_fn)dlsym(RTLD_NEXT, "signal");
        if (real != NULL)
            __atomic_store_n(&real_signal_fn, real, __ATOMIC_RELEASE);
    }
    if (real == NULL) {
        errno = ENOSYS;
        return SIG_ERR;
    }
    sig_handler previous = real(signo, handler);
    if (previous != SIG_ERR)
        compat_note_ignored(signo, handler == SIG_IGN);
    return previous;
}

static void install_translation_handlers(void) {
    sigaction_fn real = __atomic_load_n(&real_sigaction_fn, __ATOMIC_ACQUIRE);
    if (real == NULL)
        return;
    struct compat_disposition *slots[2] = { &guest_segv, &guest_bus };
    const int signos[2] = { SIGSEGV, SIGBUS };
    for (int i = 0; i < 2; i++) {
        struct sigaction old;
        memset(&old, 0, sizeof(old));
        if (real(signos[i], NULL, &old) == 0) {
            slots[i]->handler = (uintptr_t)old.sa_handler;
            slots[i]->flags = (unsigned int)old.sa_flags;
            slots[i]->mask = old.sa_mask;
        } else {
            slots[i]->handler = (uintptr_t)SIG_DFL;
            slots[i]->flags = 0;
            sigemptyset(&slots[i]->mask);
        }
        struct sigaction ours;
        memset(&ours, 0, sizeof(ours));
        ours.sa_sigaction = (signos[i] == SIGSEGV) ? compat_segv_handler : compat_bus_handler;
        ours.sa_flags = SA_SIGINFO;
        sigemptyset(&ours.sa_mask);
        (void)real(signos[i], &ours, NULL);
    }
}

static void compat_init(void) {
    __atomic_store_n(&real_mmap_fn, (mmap_fn)dlsym(RTLD_NEXT, "mmap"), __ATOMIC_RELEASE);
    __atomic_store_n(&real_mprotect_fn, (mprotect_fn)dlsym(RTLD_NEXT, "mprotect"), __ATOMIC_RELEASE);
    __atomic_store_n(&real_munmap_fn, (munmap_fn)dlsym(RTLD_NEXT, "munmap"), __ATOMIC_RELEASE);
    __atomic_store_n(&real_sigaction_fn, (sigaction_fn)dlsym(RTLD_NEXT, "sigaction"), __ATOMIC_RELEASE);
    __atomic_store_n(&real_signal_fn, (signal_fn)dlsym(RTLD_NEXT, "signal"), __ATOMIC_RELEASE);
    install_translation_handlers();
    compat_restore_ignored_from_env();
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
    uintptr_t range_lo = (uintptr_t)result;
    uintptr_t range_hi = (uintptr_t)result + plen;
    tracked_lock();
    int tracked_ok = tracked_add(range_lo, range_hi) == 0;
    if (!tracked_ok) {
        tracked_reclaim();
        tracked_ok = tracked_add(range_lo, range_hi) == 0;
    }
    tracked_unlock();
    /* A bookkeeping limit must not turn an otherwise valid allocation into ENOMEM; a
       mapping that cannot be tracked falls back to untracked host page semantics. */
    (void)tracked_ok;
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
        (void)tracked_remove(a, a + plen);
        tracked_unlock();
    }
    return rc;
}
