#include <dlfcn.h>
#include <errno.h>
#include <pthread.h>
#include <sched.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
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
typedef int (*sigaction_fn)(int, const struct sigaction *, struct sigaction *);
typedef void (*sig_handler)(int);
typedef sig_handler (*signal_fn)(int, sig_handler);

int pthread_atfork(void (*prepare)(void), void (*parent)(void), void (*child)(void));
extern int syscall(int, ...);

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

/* Table ownership. `tracked_lock_word` is 0 when free and otherwise holds the owning
   thread's token ((uintptr_t)pthread_self() << 1 | 1). `tracked_fork_record` holds the
   token of the thread that acquired the lock in its fork prepare handler; only that
   thread writes it (prepare, its parent handler, or its own unlock if a fork path
   skipped the parent handler). `tracked_process_pid` names the process that last wrote
   the lock and table state; a thread whose kernel pid differs is in a fork child (see
   tracked_raw_process_id for the cached getpid caveat). A fork child has one thread at
   fork, so the inherited lock cannot belong to any live thread of this process and is
   taken over with the child's token. No waiting thread ever writes the lock word, the
   fork record or the process id. */
static struct guest_range tracked[TRACK_MAX];
static size_t tracked_count;
static uint64_t tracked_lock_word;
static uint64_t tracked_fork_record;
static pid_t tracked_process_pid;

#define TRACK_PID_ADOPTING ((pid_t)-1)
#define TRACK_LOCK_SPINS_BEFORE_YIELD 1024UL

static void spin_yield(void) {
#if defined(__aarch64__)
    __asm__ volatile("yield" ::: "memory");
#else
    __asm__ volatile("" ::: "memory");
#endif
}

static uint64_t tracked_self_token(void) {
    uintptr_t tid = (uintptr_t)pthread_self();
    if (tid == 0)
        tid = (uintptr_t)&tracked_lock_word;
    return (uint64_t)(tid << 1) | 1ULL;
}

static void tracked_wait(unsigned long *spins) {
    if (++*spins >= TRACK_LOCK_SPINS_BEFORE_YIELD) {
        *spins = 0;
        (void)sched_yield();
    } else {
        spin_yield();
    }
}

/* Darling's getpid() returns the libsystem_kernel __current_pid cache. The libsyscall
   __fork stub clears it in a fork child, but libsystem_kernel's internal posix_spawn
   fork (sys_posix_spawn -> sys_fork) does not, so a posix_spawn child before exec can
   still read the parent's pid from getpid(). Ask the kernel directly (Darwin
   SYS_getpid = 20) where the pid must identify the process. */
#define TRACK_SYS_GETPID 20
/* Darling routes syscall(2) to its BSD syscall table; the SDK deprecates syscall(2) but
   has no supported uncached getpid interface. */
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
static pid_t tracked_raw_process_id(void) {
    long raw = (long)syscall(TRACK_SYS_GETPID);
    if (raw <= 0)
        return getpid();
    return (pid_t)raw;
}
#pragma clang diagnostic pop

static int tracked_range_before(const struct guest_range *a, const struct guest_range *b) {
    return a->lo < b->lo || (a->lo == b->lo && a->hi < b->hi);
}

/* Restore the table invariants (page-aligned, lo < hi, sorted, disjoint) after a fork
   whose snapshot could have caught another thread inside a table update. Darling's
   posix_spawn and vfork fork inside libsystem_kernel without running the pthread_atfork
   handlers, so a child can inherit the table and a lock word held by a parent thread
   that does not exist in the child. This runs once in the child, under the lock the
   adopting thread just took. */
static void tracked_sanitize(void) {
    size_t n = tracked_count;
    if (n > TRACK_MAX)
        n = TRACK_MAX;
    size_t keep = 0;
    for (size_t i = 0; i < n; i++) {
        uintptr_t lo = tracked[i].lo;
        uintptr_t hi = tracked[i].hi;
        if (lo >= hi || (lo & (GUEST_PAGE - 1UL)) != 0 || (hi & (GUEST_PAGE - 1UL)) != 0)
            continue;
        tracked[keep++] = tracked[i];
    }
    if (keep > 1) {
        for (size_t start = keep / 2; start > 0; start--) {
            size_t root = start - 1;
            for (;;) {
                size_t child = 2 * root + 1;
                if (child >= keep)
                    break;
                if (child + 1 < keep && tracked_range_before(&tracked[child], &tracked[child + 1]))
                    child++;
                if (!tracked_range_before(&tracked[root], &tracked[child]))
                    break;
                struct guest_range tmp = tracked[root];
                tracked[root] = tracked[child];
                tracked[child] = tmp;
                root = child;
            }
        }
        for (size_t end = keep - 1; end > 0; end--) {
            struct guest_range tmp = tracked[0];
            tracked[0] = tracked[end];
            tracked[end] = tmp;
            size_t root = 0;
            for (;;) {
                size_t child = 2 * root + 1;
                if (child >= end)
                    break;
                if (child + 1 < end && tracked_range_before(&tracked[child], &tracked[child + 1]))
                    child++;
                if (!tracked_range_before(&tracked[root], &tracked[child]))
                    break;
                tmp = tracked[root];
                tracked[root] = tracked[child];
                tracked[child] = tmp;
                root = child;
            }
        }
    }
    size_t out = 0;
    for (size_t i = 0; i < keep; i++) {
        if (out > 0 && tracked[i].lo <= tracked[out - 1].hi) {
            if (tracked[i].hi > tracked[out - 1].hi)
                tracked[out - 1].hi = tracked[i].hi;
        } else {
            tracked[out++] = tracked[i];
        }
    }
    tracked_count = out;
}

/* Called when the recorded process id is not this thread's. A pid of 0 is this
   process's first use of the layer. Any other pid is a fork child whose atfork child
   handler did not run (vfork, posix_spawn, a raw __fork, or a fork child handler
   skipped): its one thread takes the inherited lock with its own token and holds it.
   Threads created by the child before its first tracked call wait on the adopting
   state and then contend for the lock normally. */
static int tracked_adopt_process(pid_t me, uint64_t token) {
    for (;;) {
        pid_t known = __atomic_load_n(&tracked_process_pid, __ATOMIC_ACQUIRE);
        if (known == me)
            return 0;
        if (known == 0) {
            pid_t expected = 0;
            if (__atomic_compare_exchange_n(&tracked_process_pid, &expected, me, 0, __ATOMIC_ACQ_REL,
                                            __ATOMIC_ACQUIRE))
                return 0;
            continue;
        }
        if (known == TRACK_PID_ADOPTING) {
            if (__atomic_load_n(&tracked_lock_word, __ATOMIC_ACQUIRE) == token)
                return 1;
            spin_yield();
            continue;
        }
        pid_t expected = known;
        if (__atomic_compare_exchange_n(&tracked_process_pid, &expected, TRACK_PID_ADOPTING, 0,
                                        __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
            uint64_t inherited_lock = __atomic_load_n(&tracked_lock_word, __ATOMIC_ACQUIRE);
            uint64_t inherited_fork = __atomic_load_n(&tracked_fork_record, __ATOMIC_ACQUIRE);
            __atomic_store_n(&tracked_lock_word, token, __ATOMIC_RELEASE);
            __atomic_store_n(&tracked_fork_record, 0, __ATOMIC_RELAXED);
            /* A lock held by a forking thread in prepare protected a consistent
               snapshot; a lock held by any other thread may have been mid-update. */
            if (inherited_lock != 0 && inherited_fork == 0)
                tracked_sanitize();
            __atomic_store_n(&tracked_process_pid, me, __ATOMIC_RELEASE);
            return 1;
        }
    }
}

/* Blocking lock acquisition. A waiting thread only reads the lock word: the owner
   releases it in its parent handler (or the child's copy is reset by the child handler),
   and no elapsed time makes an owner considered dead. The prepare handler holds the lock
   across the fork snapshot, so a waiter blocks until the fork has finished its snapshot
   and the parent or child side has resolved the lock. The only non-owner that takes the
   lock is a fork child's single-threaded adoption below. */
static void tracked_lock(void) {
    uint64_t token = tracked_self_token();
    pid_t cached = getpid();
    pid_t known = __atomic_load_n(&tracked_process_pid, __ATOMIC_ACQUIRE);
    int verified = 0;
    if (known != cached) {
        pid_t me = tracked_raw_process_id();
        verified = 1;
        if (known != me && tracked_adopt_process(me, token))
            return;
    }
    uint64_t cur = __atomic_load_n(&tracked_lock_word, __ATOMIC_ACQUIRE);
    if (cur == token)
        return;
    if (cur == 0 && __atomic_compare_exchange_n(&tracked_lock_word, &cur, token, 0, __ATOMIC_ACQUIRE,
                                                __ATOMIC_RELAXED))
        return;
    if (cur == token)
        return;
    if (!verified) {
        /* The cached pid matched the recorded one, but a posix_spawn child can
           inherit a held lock while its pid cache still names the parent; verify
           against the kernel before waiting on a lock that may be a parent's. */
        pid_t me = tracked_raw_process_id();
        if (me != known && tracked_adopt_process(me, token))
            return;
    }
    unsigned long spins = 0;
    for (;;) {
        if (cur == 0 && __atomic_compare_exchange_n(&tracked_lock_word, &cur, token, 0, __ATOMIC_ACQUIRE,
                                                    __ATOMIC_RELAXED))
            return;
        if (cur == token)
            return;
        tracked_wait(&spins);
        cur = __atomic_load_n(&tracked_lock_word, __ATOMIC_ACQUIRE);
    }
}

static void tracked_unlock(void) {
    uint64_t token = tracked_self_token();
    uint64_t expected = token;
    if (!__atomic_compare_exchange_n(&tracked_lock_word, &expected, 0, 0, __ATOMIC_RELEASE,
                                     __ATOMIC_RELAXED))
        return;
    /* An owner whose fork path skipped the parent handler releases the fork record on
       its own next unlock; no other thread writes it. */
    expected = token;
    (void)__atomic_compare_exchange_n(&tracked_fork_record, &expected, 0, 0, __ATOMIC_RELEASE,
                                      __ATOMIC_RELAXED);
}

static void tracked_fork_prepare(void) {
    uint64_t token = tracked_self_token();
    tracked_lock();
    /* Record the lock this forking thread holds across the fork snapshot. */
    __atomic_store_n(&tracked_fork_record, token, __ATOMIC_RELEASE);
}

static void tracked_fork_parent(void) {
    tracked_unlock();
}

static void tracked_fork_child(void) {
    /* The child has one thread: the parent's lock and fork record cannot belong to any
       live thread here. */
    __atomic_store_n(&tracked_fork_record, 0, __ATOMIC_RELAXED);
    __atomic_store_n(&tracked_lock_word, 0, __ATOMIC_RELAXED);
    __atomic_store_n(&tracked_process_pid, tracked_raw_process_id(), __ATOMIC_RELEASE);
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
