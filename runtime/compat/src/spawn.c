#include <crt_externs.h>
#include <dlfcn.h>
#include <errno.h>
#include <limits.h>
#include <spawn.h>
#include <stdio.h>
#include <stddef.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define COMPAT_INSERT_PREFIX "DYLD_INSERT_LIBRARIES="
#define COMPAT_FLAT_ENTRY "DYLD_FORCE_FLAT_NAMESPACE=1"

static char saved_insert[sizeof(COMPAT_INSERT_PREFIX) + PATH_MAX];
static int saved_ready;

typedef int (*execve_fn)(const char *, char *const[], char *const[]);
typedef int (*posix_spawn_fn)(pid_t *, const char *, const posix_spawn_file_actions_t *,
                              const posix_spawnattr_t *, char *const[], char *const[]);

/* The compat layer is reached through DYLD_INSERT_LIBRARIES. A child spawned with a cleared or
   replaced environment would lose it and hit the runtime's per-user launchd lookup hang (the
   shim in launchd.c). Re-inject the absolute library path for the child, then remove the two
   loader variables from this process's environment so children see the same environment the
   oracle host would give them. */
__attribute__((constructor)) static void compat_spawn_init(void) {
    const char *inserted = getenv("DYLD_INSERT_LIBRARIES");
    if (inserted == NULL || inserted[0] == '\0')
        return;
    if (strlen(inserted) >= PATH_MAX)
        return;
    memcpy(saved_insert, COMPAT_INSERT_PREFIX, sizeof(COMPAT_INSERT_PREFIX) - 1);
    strcpy(saved_insert + sizeof(COMPAT_INSERT_PREFIX) - 1, inserted);
    saved_ready = 1;
    unsetenv("DYLD_INSERT_LIBRARIES");
    unsetenv("DYLD_FORCE_FLAT_NAMESPACE");
}

static char **compat_env_augmented(char *const envp[]) {
    if (!saved_ready)
        return NULL;
    if (envp == NULL)
        envp = *_NSGetEnviron();
    size_t count = 0;
    int has_insert = 0;
    int has_flat = 0;
    if (envp != NULL) {
        for (; envp[count] != NULL; count++) {
            if (strncmp(envp[count], COMPAT_INSERT_PREFIX, sizeof(COMPAT_INSERT_PREFIX) - 1) == 0)
                has_insert = 1;
            else if (strcmp(envp[count], COMPAT_FLAT_ENTRY) == 0)
                has_flat = 1;
        }
    }
    if (has_insert)
        return NULL;
    char **augmented = malloc((count + 3) * sizeof(char *));
    if (augmented == NULL)
        return NULL;
    for (size_t i = 0; i < count; i++)
        augmented[i] = envp[i];
    size_t out = count;
    augmented[out++] = saved_insert;
    if (!has_flat)
        augmented[out++] = (char *)COMPAT_FLAT_ENTRY;
    augmented[out] = NULL;
    return augmented;
}

static execve_fn real_execve(void) {
    return (execve_fn)dlsym(RTLD_NEXT, "execve");
}

int execve(const char *path, char *const argv[], char *const envp[]) {
    execve_fn real = real_execve();
    if (real == NULL) {
        errno = ENOSYS;
        return -1;
    }
    char **augmented = compat_env_augmented(envp);
    if (augmented == NULL)
        return real(path, argv, envp);
    int rc = real(path, argv, augmented);
    int saved = errno;
    free(augmented);
    errno = saved;
    return rc;
}

int execv(const char *path, char *const argv[]) {
    return execve(path, argv, *_NSGetEnviron());
}

static int exec_search(const char *file, const char *search, char *const argv[]) {
    execve_fn real = real_execve();
    if (real == NULL) {
        errno = ENOSYS;
        return -1;
    }
    if (file == NULL || file[0] == '\0') {
        errno = ENOENT;
        return -1;
    }
    char **augmented = compat_env_augmented(*_NSGetEnviron());
    char *const *envp = augmented != NULL ? augmented : *_NSGetEnviron();
    int rc;
    if (strchr(file, '/') != NULL) {
        rc = real(file, argv, envp);
    } else {
        if (search == NULL)
            search = "/usr/bin:/bin";
        char path[PATH_MAX];
        int saved = ENOENT;
        rc = -1;
        const char *cursor = search;
        for (;;) {
            const char *colon = strchr(cursor, ':');
            size_t dir_len = colon != NULL ? (size_t)(colon - cursor) : strlen(cursor);
            int written;
            if (dir_len == 0)
                written = snprintf(path, sizeof(path), "%s", file);
            else
                written = snprintf(path, sizeof(path), "%.*s/%s", (int)dir_len, cursor, file);
            if (written > 0 && (size_t)written < sizeof(path)) {
                rc = real(path, argv, envp);
                if (rc == -1) {
                    if (errno == EACCES)
                        saved = EACCES;
                    else if (errno != ENOENT && errno != ENOTDIR)
                        break;
                }
            }
            if (colon == NULL)
                break;
            cursor = colon + 1;
        }
        if (rc == -1)
            errno = saved;
    }
    int saved = errno;
    free(augmented);
    errno = saved;
    return rc;
}

int execvp(const char *file, char *const argv[]) {
    return exec_search(file, getenv("PATH"), argv);
}

int execvP(const char *file, const char *search_path, char *const argv[]) {
    return exec_search(file, search_path, argv);
}

int posix_spawn(pid_t *pid, const char *path, const posix_spawn_file_actions_t *file_actions,
                const posix_spawnattr_t *attrp, char *const argv[], char *const envp[]) {
    posix_spawn_fn real = (posix_spawn_fn)dlsym(RTLD_NEXT, "posix_spawn");
    if (real == NULL)
        return ENOSYS;
    char **augmented = compat_env_augmented(envp);
    if (augmented == NULL)
        return real(pid, path, file_actions, attrp, argv, envp);
    int rc = real(pid, path, file_actions, attrp, argv, augmented);
    free(augmented);
    return rc;
}

int posix_spawnp(pid_t *pid, const char *file, const posix_spawn_file_actions_t *file_actions,
                 const posix_spawnattr_t *attrp, char *const argv[], char *const envp[]) {
    posix_spawn_fn real = (posix_spawn_fn)dlsym(RTLD_NEXT, "posix_spawnp");
    if (real == NULL)
        return ENOSYS;
    char **augmented = compat_env_augmented(envp);
    if (augmented == NULL)
        return real(pid, file, file_actions, attrp, argv, envp);
    int rc = real(pid, file, file_actions, attrp, argv, augmented);
    free(augmented);
    return rc;
}
