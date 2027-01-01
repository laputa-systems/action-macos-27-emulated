#include <dirent.h>
#include <dlfcn.h>
#include <errno.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

#include "compat_once.h"

/* Darwin's /usr/bin/locale -a lists C.UTF-8, whose locale directory in the
   Darling image only carries LC_CTYPE while Darling's Apple locale tool
   requires every category entry before it reports a directory. Present the
   missing category names when that tool scans /usr/share/locale/C.UTF-8. */

#define COMPAT_LOCALE_DIR "/usr/share/locale/C.UTF-8"
#define COMPAT_LOCALE_MAX 16

typedef DIR *(*opendir_fn)(const char *);
typedef struct dirent *(*readdir_fn)(DIR *);
typedef int (*closedir_fn)(DIR *);

static opendir_fn real_opendir;
static readdir_fn real_readdir;
static closedir_fn real_closedir;

static const char *const compat_locale_categories[] = {
    "LC_COLLATE",
    "LC_MESSAGES",
    "LC_MONETARY",
    "LC_NUMERIC",
    "LC_TIME",
};
#define COMPAT_LOCALE_CATEGORY_COUNT \
    (sizeof compat_locale_categories / sizeof compat_locale_categories[0])

struct compat_locale_dir {
    DIR *dir;
    int injected;
};

static struct compat_locale_dir compat_locale_dirs[COMPAT_LOCALE_MAX];
static int compat_locale_count;
static int compat_locale_lock;

static void compat_locale_acquire(void) {
    while (__atomic_exchange_n(&compat_locale_lock, 1, __ATOMIC_ACQUIRE) != 0) {
    }
}

static void compat_locale_release(void) { __atomic_store_n(&compat_locale_lock, 0, __ATOMIC_RELEASE); }

static struct compat_once compat_locale_once = COMPAT_ONCE_INIT;

static int compat_locale_resolve(void) {
    if (compat_once_ready(&compat_locale_once))
        return 0;
    opendir_fn opendir_symbol = (opendir_fn)dlsym(RTLD_NEXT, "opendir");
    readdir_fn readdir_symbol = (readdir_fn)dlsym(RTLD_NEXT, "readdir");
    closedir_fn closedir_symbol = (closedir_fn)dlsym(RTLD_NEXT, "closedir");
    if (opendir_symbol == NULL || readdir_symbol == NULL || closedir_symbol == NULL) {
        errno = ENOSYS;
        return -1;
    }
    if (compat_once_begin(&compat_locale_once)) {
        real_opendir = opendir_symbol;
        real_readdir = readdir_symbol;
        real_closedir = closedir_symbol;
        compat_once_publish(&compat_locale_once);
    }
    return 0;
}

DIR *opendir(const char *path) {
    if (compat_locale_resolve() != 0)
        return NULL;
    DIR *dir = real_opendir(path);
    if (dir != NULL && path != NULL && strcmp(path, COMPAT_LOCALE_DIR) == 0) {
        compat_locale_acquire();
        if (compat_locale_count < COMPAT_LOCALE_MAX) {
            compat_locale_dirs[compat_locale_count].dir = dir;
            compat_locale_dirs[compat_locale_count].injected = 0;
            compat_locale_count++;
        }
        compat_locale_release();
    }
    return dir;
}

static struct compat_locale_dir *compat_locale_find(DIR *dir) {
    for (int i = 0; i < compat_locale_count; i++) {
        if (compat_locale_dirs[i].dir == dir)
            return &compat_locale_dirs[i];
    }
    return NULL;
}

struct dirent *readdir(DIR *dir) {
    if (compat_locale_resolve() != 0)
        return NULL;
    struct dirent *entry = real_readdir(dir);
    if (entry != NULL)
        return entry;
    compat_locale_acquire();
    struct compat_locale_dir *slot = compat_locale_find(dir);
    if (slot == NULL || slot->injected >= (int)COMPAT_LOCALE_CATEGORY_COUNT) {
        compat_locale_release();
        return NULL;
    }
    const char *name = compat_locale_categories[slot->injected];
    slot->injected++;
    static __thread struct dirent synthetic;
    memset(&synthetic, 0, sizeof synthetic);
    synthetic.d_type = DT_DIR;
    size_t length = strlen(name);
    if (length >= sizeof synthetic.d_name)
        length = sizeof synthetic.d_name - 1;
    memcpy(synthetic.d_name, name, length);
    synthetic.d_name[length] = '\0';
    synthetic.d_namlen = (uint16_t)length;
    synthetic.d_reclen = (uint16_t)(offsetof(struct dirent, d_name) + length + 1);
    compat_locale_release();
    return &synthetic;
}

int closedir(DIR *dir) {
    if (compat_locale_resolve() != 0)
        return -1;
    compat_locale_acquire();
    for (int i = 0; i < compat_locale_count; i++) {
        if (compat_locale_dirs[i].dir == dir) {
            compat_locale_dirs[i] = compat_locale_dirs[compat_locale_count - 1];
            compat_locale_count--;
            break;
        }
    }
    compat_locale_release();
    return real_closedir(dir);
}
