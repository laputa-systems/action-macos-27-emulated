#ifndef COMPAT_ONCE_H
#define COMPAT_ONCE_H

#include <sched.h>
#include <unistd.h>

/* Several wrappers share one lazy dlsym table. Using one table entry as the
   "resolved" sentinel lets another guest thread past the check while the rest
   of the table is still NULL, so a concurrent first call jumps to address 0.
   Publish the whole table from one initializer with a release store; other
   threads wait until the table is ready. A fork child that inherited an
   in-progress table takes the state over instead of waiting for a thread that
   does not exist in the child. */

#define COMPAT_ONCE_READY 2ULL

struct compat_once {
    unsigned long long word;
};

#define COMPAT_ONCE_INIT { 0ULL }

static inline int compat_once_ready(struct compat_once *once) {
    return __atomic_load_n(&once->word, __ATOMIC_ACQUIRE) == COMPAT_ONCE_READY;
}

/* Returns 1 when the caller owns publishing the table, 0 when it is ready. */
static inline int compat_once_begin(struct compat_once *once) {
    unsigned long long self = ((unsigned long long)(unsigned int)getpid() << 2) | 1ULL;
    for (;;) {
        unsigned long long word = __atomic_load_n(&once->word, __ATOMIC_ACQUIRE);
        if (word == COMPAT_ONCE_READY)
            return 0;
        if (word != self &&
            __atomic_compare_exchange_n(&once->word, &word, self, 0, __ATOMIC_ACQ_REL,
                                        __ATOMIC_ACQUIRE))
            return 1;
        if (word == self)
            sched_yield();
    }
}

static inline void compat_once_publish(struct compat_once *once) {
    __atomic_store_n(&once->word, COMPAT_ONCE_READY, __ATOMIC_RELEASE);
}

#endif
