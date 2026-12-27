#include <dlfcn.h>
#include <stddef.h>
#include <string.h>

/* Darling's flat namespace resolves a dlopen'd framework's undefined symbols
   without first pulling CoreFoundation in through the framework's own
   LC_LOAD_DYLIB chain, so ColorSync's ___CFConstantStringClassReference (and
   Security's own CoreFoundation references) fail to bind when a process opens
   Security or CoreServices directly. macOS dyld loads the dependent
   CoreFoundation first. Preload the guest's CoreFoundation so the flat
   namespace holds its exports before the requesting framework binds. */

typedef void *(*compat_dlopen_fn)(const char *, int);

static compat_dlopen_fn compat_real_dlopen(void) {
    static compat_dlopen_fn fn;
    if (fn == NULL)
        fn = (compat_dlopen_fn)dlsym(RTLD_NEXT, "dlopen");
    return fn;
}

static int compat_path_has(const char *path, const char *needle) {
    if (path == NULL)
        return 0;
    size_t length = strlen(needle);
    for (const char *at = path; *at != '\0'; at++) {
        if (strncmp(at, needle, length) == 0)
            return 1;
    }
    return 0;
}

static int compat_needs_corefoundation(const char *path) {
    return compat_path_has(path, "/Security.framework/") ||
           compat_path_has(path, "/CoreServices.framework/") ||
           compat_path_has(path, "/ColorSync.framework/");
}

static void compat_preload_corefoundation(void) {
    static int state;
    int seen = __atomic_load_n(&state, __ATOMIC_ACQUIRE);
    if (seen == 2)
        return;
    int expected = 0;
    if (!__atomic_compare_exchange_n(&state, &expected, 1, 0, __ATOMIC_ACQ_REL, __ATOMIC_RELAXED))
        return;
    compat_dlopen_fn real = compat_real_dlopen();
    if (real != NULL)
        real("/System/Library/Frameworks/CoreFoundation.framework/Versions/A/CoreFoundation",
             RTLD_NOW | RTLD_GLOBAL);
    __atomic_store_n(&state, 2, __ATOMIC_RELEASE);
}

void *dlopen(const char *path, int mode) {
    compat_dlopen_fn real = compat_real_dlopen();
    if (real == NULL) {
        return NULL;
    }
    if (compat_needs_corefoundation(path))
        compat_preload_corefoundation();
    return real(path, mode);
}
