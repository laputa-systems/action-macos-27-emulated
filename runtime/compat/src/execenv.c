#include <crt_externs.h>
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <pthread.h>
#include <sched.h>
#include <signal.h>
#include <spawn.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define COMPAT_IGNORED_ENV "DARLING_COMPAT_IGNORED_SIGNALS"
#define COMPAT_MASK_ENV "DARLING_COMPAT_SIGNAL_MASK"
#define COMPAT_SYNC_ENV "DARLING_COMPAT_SYNC_FD"
#define COMPAT_LIBRARY_NAME "libdarwin27compat.dylib"
#define COMPAT_HELPER_PREFIX "XSH-SPAWN-HELPER:"
#define COMPAT_ENV_CAPACITY 512
#define COMPAT_ENV_ENTRIES 8
#define COMPAT_ENV_ENTRY_SIZE 1024
#define COMPAT_SYNC_TIMEOUT_MS 2000

typedef int (*compat_execve_fn)(const char *, char *const[], char *const[]);
typedef int (*compat_execv_fn)(const char *, char *const[]);
typedef int (*compat_execvp_fn)(const char *, char *const[]);
typedef int (*compat_sigaction_fn)(int, const struct sigaction *, struct sigaction *);
typedef int (*compat_posix_spawn_fn)(pid_t *, const char *, const posix_spawn_file_actions_t *,
                                     const posix_spawnattr_t *, char *const[], char *const[]);

extern char **environ;

/* The emulated hdiutil volume lives in src/exfat.c; every exec/spawn path
   routes a volume-tool request there through these helpers. */
extern int compat_exfat_is_volume_tool(const char *path);
extern int compat_exfat_run_volume_tool(int argc, char *const argv[]);
extern int compat_exfat_spawn_volume_tool(pid_t *pid, char *const argv[]);

static char compat_library_path[1024];

static compat_sigaction_fn compat_real_sigaction(void) {
    static compat_sigaction_fn fn;
    if (fn == NULL)
        fn = (compat_sigaction_fn)dlsym(RTLD_NEXT, "sigaction");
    return fn;
}

static compat_execve_fn compat_real_execve(void) {
    static compat_execve_fn fn;
    if (fn == NULL)
        fn = (compat_execve_fn)dlsym(RTLD_NEXT, "execve");
    return fn;
}

static compat_execv_fn compat_real_execv(void) {
    static compat_execv_fn fn;
    if (fn == NULL)
        fn = (compat_execv_fn)dlsym(RTLD_NEXT, "execv");
    return fn;
}

static compat_execvp_fn compat_real_execvp(void) {
    static compat_execvp_fn fn;
    if (fn == NULL)
        fn = (compat_execvp_fn)dlsym(RTLD_NEXT, "execvp");
    return fn;
}

static compat_posix_spawn_fn compat_real_posix_spawn(void) {
    static compat_posix_spawn_fn fn;
    if (fn == NULL)
        fn = (compat_posix_spawn_fn)dlsym(RTLD_NEXT, "posix_spawn");
    return fn;
}

static compat_posix_spawn_fn compat_real_posix_spawnp(void) {
    static compat_posix_spawn_fn fn;
    if (fn == NULL)
        fn = (compat_posix_spawn_fn)dlsym(RTLD_NEXT, "posix_spawnp");
    return fn;
}

static uint64_t compat_ignored_dispositions(void) {
    uint64_t mask = 0;
    compat_sigaction_fn query = compat_real_sigaction();
    if (query == NULL)
        return 0;
    for (int signo = 1; signo < 64; signo++) {
        if (signo == SIGKILL || signo == SIGSTOP)
            continue;
        struct sigaction action;
        memset(&action, 0, sizeof action);
        if (query(signo, NULL, &action) == 0 && (uintptr_t)action.sa_sigaction == (uintptr_t)SIG_IGN)
            mask |= 1ULL << (unsigned)signo;
    }
    return mask;
}

static uint64_t compat_blocked_mask(void) {
    sigset_t current;
    sigemptyset(&current);
    pthread_sigmask(SIG_SETMASK, NULL, &current);
    uint64_t mask = 0;
    for (int signo = 1; signo < 64; signo++) {
        if (sigismember(&current, signo) == 1)
            mask |= 1ULL << (unsigned)signo;
    }
    return mask;
}

static int compat_process_is_spawn_helper(void) {
    const char *argv0 = (*_NSGetArgv())[0];
    return argv0 != NULL && strncmp(argv0, COMPAT_HELPER_PREFIX, strlen(COMPAT_HELPER_PREFIX)) == 0;
}

static void compat_replay_environment(void) {
    const char *ignored = getenv(COMPAT_IGNORED_ENV);
    if (ignored != NULL && *ignored != '\0') {
        uint64_t mask = strtoull(ignored, NULL, 16);
        compat_sigaction_fn install = compat_real_sigaction();
        if (install != NULL) {
            for (int signo = 1; signo < 64; signo++) {
                if (signo == SIGKILL || signo == SIGSTOP ||
                    (mask & (1ULL << (unsigned)signo)) == 0)
                    continue;
                struct sigaction action;
                memset(&action, 0, sizeof action);
                action.sa_handler = SIG_IGN;
                sigemptyset(&action.sa_mask);
                (void)install(signo, &action, NULL);
            }
        }
    }
    const char *blocked = getenv(COMPAT_MASK_ENV);
    if (blocked != NULL && *blocked != '\0') {
        uint64_t mask = strtoull(blocked, NULL, 16);
        sigset_t set;
        sigemptyset(&set);
        for (int signo = 1; signo < 64; signo++) {
            if ((mask & (1ULL << (unsigned)signo)) != 0)
                sigaddset(&set, signo);
        }
        pthread_sigmask(SIG_SETMASK, &set, NULL);
    }
}

/* dyld reads DYLD_INSERT_LIBRARIES and DYLD_FORCE_FLAT_NAMESPACE before any
   guest code runs; Darling has no loader-side preload hook, so the compat
   layer is injected through them. They are emulator plumbing, not part of the
   guest environment Darwin would hand the program, so remove the entries that
   name only this library before main runs. Children get them back from the
   exec/spawn wrappers below. */
static void compat_hide_injection_variables(void) {
    const char *inserted = getenv("DYLD_INSERT_LIBRARIES");
    if (inserted == NULL || inserted[0] == '\0' || strchr(inserted, ':') != NULL)
        return;
    const char *base = strrchr(inserted, '/');
    base = base != NULL ? base + 1 : inserted;
    if (compat_library_path[0] == '\0' || (strcmp(inserted, compat_library_path) != 0 &&
        strcmp(base, COMPAT_LIBRARY_NAME) != 0))
        return;
    unsetenv("DYLD_INSERT_LIBRARIES");
    const char *flat = getenv("DYLD_FORCE_FLAT_NAMESPACE");
    if (flat != NULL && strcmp(flat, "1") == 0)
        unsetenv("DYLD_FORCE_FLAT_NAMESPACE");
}

__attribute__((constructor)) static void compat_execenv_initialize(void) {
    Dl_info info;
    if (dladdr((void *)&compat_execenv_initialize, &info) != 0 && info.dli_fname != NULL &&
        info.dli_fname[0] == '/' && strlen(info.dli_fname) < sizeof compat_library_path) {
        strcpy(compat_library_path, info.dli_fname);
    } else {
        const char *inserted = getenv("DYLD_INSERT_LIBRARIES");
        if (inserted != NULL && inserted[0] == '/' && strlen(inserted) < sizeof compat_library_path)
            strcpy(compat_library_path, inserted);
    }
    compat_hide_injection_variables();
    int sync_fd = -1;
    const char *sync_text = getenv(COMPAT_SYNC_ENV);
    if (sync_text != NULL) {
        int parsed = atoi(sync_text);
        if (parsed >= 3)
            sync_fd = parsed;
    }
    compat_replay_environment();
    unsetenv(COMPAT_IGNORED_ENV);
    unsetenv(COMPAT_MASK_ENV);
    if (sync_fd >= 0 && !compat_process_is_spawn_helper()) {
        /* The spawning wrapper waits for this byte before it returns, so a
           signal sent immediately after spawn meets the dispositions replayed
           above rather than the runtime's defaults. */
        typedef ssize_t (*compat_write_fn)(int, const void *, size_t);
        compat_write_fn real_write = (compat_write_fn)dlsym(RTLD_NEXT, "write");
        char byte = 'x';
        if (real_write != NULL) {
            ssize_t written = real_write(sync_fd, &byte, 1);
            (void)written;
        }
        close(sync_fd);
        unsetenv(COMPAT_SYNC_ENV);
    }
}

struct compat_environment {
    char *items[COMPAT_ENV_CAPACITY];
    char entries[COMPAT_ENV_ENTRIES][COMPAT_ENV_ENTRY_SIZE];
    int used;
};


struct compat_signal_guard {
    sigset_t previous;
    int active;
};

static void compat_mask_to_set(uint64_t mask, sigset_t *set) {
    sigemptyset(set);
    for (int signo = 1; signo < 64; signo++) {
        if ((mask & (1ULL << (unsigned)signo)) != 0)
            sigaddset(set, signo);
    }
}

/* Darwin exec keeps ignored dispositions and the signal mask, and the compat
   layer is injected through DYLD_INSERT_LIBRARIES. Darling derives both the
   dispositions and the environment of a replacement image from its own spawn
   path: a fresh environment loses the injected dylib (the child then hangs in
   Directory Services startup without the launchd shim) and inherited SIG_IGN
   entries do not survive. Carry both across in marker variables that the
   compat constructor replays before the new program runs. Until that replay
   the new image still has the default disposition, so ignored signals that
   the caller did not already block are blocked across the exec (the mask
   survives exec); the replayed mask then unblocks them. */
static void compat_guard_ignored_signals(uint64_t guard_mask, struct compat_signal_guard *guard) {
    guard->active = 0;
    if (guard_mask == 0)
        return;
    sigset_t set;
    compat_mask_to_set(guard_mask, &set);
    if (pthread_sigmask(SIG_BLOCK, &set, &guard->previous) == 0)
        guard->active = 1;
}

static void compat_restore_signal_mask(const struct compat_signal_guard *guard, int saved_errno) {
    if (guard->active)
        (void)pthread_sigmask(SIG_SETMASK, &guard->previous, NULL);
    errno = saved_errno;
}

static char *const *compat_build_environment(char *const envp[], struct compat_environment *buffer,
                                             uint64_t ignored_mask, uint64_t blocked_mask,
                                             int inject_library, int sync_fd, int force_mask_env) {
    if (envp == NULL)
        return NULL;
    int count = 0;
    while (envp[count] != NULL && count < COMPAT_ENV_CAPACITY - COMPAT_ENV_ENTRIES - 1)
        count++;
    if (envp[count] != NULL)
        return envp;
    int changed = 0;
    int out = 0;
    int has_insert = 0;
    int has_flat = 0;
    int has_sync = 0;
    for (int index = 0; index < count; index++) {
        const char *entry = envp[index];
        if (strncmp(entry, COMPAT_IGNORED_ENV "=", strlen(COMPAT_IGNORED_ENV) + 1) == 0 ||
            strncmp(entry, COMPAT_MASK_ENV "=", strlen(COMPAT_MASK_ENV) + 1) == 0) {
            changed = 1;
            continue;
        }
        if (strncmp(entry, "DYLD_INSERT_LIBRARIES=", 22) == 0)
            has_insert = 1;
        else if (strncmp(entry, "DYLD_FORCE_FLAT_NAMESPACE=", 26) == 0)
            has_flat = 1;
        else if (strncmp(entry, COMPAT_SYNC_ENV "=", strlen(COMPAT_SYNC_ENV) + 1) == 0)
            has_sync = 1;
        buffer->items[out++] = (char *)entry;
    }
    buffer->used = 0;
    if (ignored_mask != 0) {
        snprintf(buffer->entries[buffer->used], COMPAT_ENV_ENTRY_SIZE, "%s=%llx",
                 COMPAT_IGNORED_ENV, (unsigned long long)ignored_mask);
        buffer->items[out++] = buffer->entries[buffer->used++];
        changed = 1;
    }
    if (blocked_mask != 0 || force_mask_env) {
        snprintf(buffer->entries[buffer->used], COMPAT_ENV_ENTRY_SIZE, "%s=%llx",
                 COMPAT_MASK_ENV, (unsigned long long)blocked_mask);
        buffer->items[out++] = buffer->entries[buffer->used++];
        changed = 1;
    }
    if (inject_library && compat_library_path[0] != '\0' && !has_insert) {
        snprintf(buffer->entries[buffer->used], COMPAT_ENV_ENTRY_SIZE, "DYLD_INSERT_LIBRARIES=%s",
                 compat_library_path);
        buffer->items[out++] = buffer->entries[buffer->used++];
        changed = 1;
        has_insert = 1;
        if (!has_flat) {
            snprintf(buffer->entries[buffer->used], COMPAT_ENV_ENTRY_SIZE,
                     "DYLD_FORCE_FLAT_NAMESPACE=1");
            buffer->items[out++] = buffer->entries[buffer->used++];
            has_flat = 1;
        }
    } else if (inject_library && has_insert && !has_flat && compat_library_path[0] != '\0') {
        for (int index = 0; index < count; index++) {
            if (strncmp(envp[index], "DYLD_INSERT_LIBRARIES=", 22) != 0)
                continue;
            const char *inserted = envp[index] + 22;
            if (strstr(inserted, compat_library_path) != NULL) {
                snprintf(buffer->entries[buffer->used], COMPAT_ENV_ENTRY_SIZE,
                         "DYLD_FORCE_FLAT_NAMESPACE=1");
                buffer->items[out++] = buffer->entries[buffer->used++];
                changed = 1;
            }
            break;
        }
    }
    if (sync_fd >= 0 && !has_sync) {
        snprintf(buffer->entries[buffer->used], COMPAT_ENV_ENTRY_SIZE, "%s=%d", COMPAT_SYNC_ENV,
                 sync_fd);
        buffer->items[out++] = buffer->entries[buffer->used++];
        changed = 1;
    }
    if (!changed)
        return envp;
    buffer->items[out] = NULL;
    return (char *const *)buffer->items;
}

static int compat_environment_loads_compat(char *const envp[]) {
    if (envp == NULL || compat_library_path[0] == '\0')
        return 1;
    for (int index = 0; envp[index] != NULL; index++) {
        if (strncmp(envp[index], "DYLD_INSERT_LIBRARIES=", 22) == 0)
            return strstr(envp[index] + 22, compat_library_path) != NULL;
    }
    return 1;
}

static void compat_exec_volume_tool(char *const argv[]) {
    int argc = 0;
    if (argv != NULL) {
        while (argv[argc] != NULL && argc < 128)
            argc++;
    }
    _exit(compat_exfat_run_volume_tool(argc, argv));
}

static int compat_exec_path(const char *path, char *const argv[], char *const envp[]) {
    if (compat_exfat_is_volume_tool(path))
        compat_exec_volume_tool(argv);
    compat_execve_fn real = compat_real_execve();
    if (real == NULL) {
        errno = ENOSYS;
        return -1;
    }
    return real(path, argv, envp);
}

int execve(const char *path, char *const argv[], char *const envp[]) {
    if (compat_exfat_is_volume_tool(path))
        compat_exec_volume_tool(argv);
    uint64_t ignored = compat_ignored_dispositions();
    uint64_t blocked = compat_blocked_mask();
    uint64_t guard = ignored & ~blocked;
    struct compat_environment buffer;
    char *const *environment = compat_build_environment(envp, &buffer, ignored, blocked, 1, -1,
                                                        guard != 0);
    struct compat_signal_guard signal_guard;
    int replayable = environment != envp && environment != NULL &&
                     compat_library_path[0] != '\0' && compat_environment_loads_compat(environment);
    compat_guard_ignored_signals(replayable ? guard : 0, &signal_guard);
    int result = compat_exec_path(path, argv, environment);
    compat_restore_signal_mask(&signal_guard, errno);
    return result;
}

int execv(const char *path, char *const argv[]) {
    if (compat_exfat_is_volume_tool(path))
        compat_exec_volume_tool(argv);
    uint64_t ignored = compat_ignored_dispositions();
    uint64_t blocked = compat_blocked_mask();
    uint64_t guard = ignored & ~blocked;
    struct compat_environment buffer;
    char *const *environment = compat_build_environment((char *const *)environ, &buffer, ignored,
                                                        blocked, 1, -1, guard != 0);
    struct compat_signal_guard signal_guard;
    int replayable = environment != (char *const *)environ && compat_library_path[0] != '\0' &&
                     compat_environment_loads_compat(environment);
    compat_guard_ignored_signals(replayable ? guard : 0, &signal_guard);
    int result;
    if (environment == (char *const *)environ) {
        compat_execv_fn real = compat_real_execv();
        if (real != NULL) {
            result = real(path, argv);
            compat_restore_signal_mask(&signal_guard, errno);
            return result;
        }
    }
    result = compat_exec_path(path, argv, environment);
    compat_restore_signal_mask(&signal_guard, errno);
    return result;
}

static int compat_colon_exec(const char *file, char *const argv[], char *const envp[]) {
    if (strchr(file, '/') != NULL)
        return compat_exec_path(file, argv, envp);
    const char *path = getenv("PATH");
    if (path == NULL)
        path = "/usr/bin:/bin";
    int saved = ENOENT;
    int denied = 0;
    const char *segment = path;
    for (;;) {
        const char *colon = strchr(segment, ':');
        size_t length = colon != NULL ? (size_t)(colon - segment) : strlen(segment);
        char candidate[4096];
        if (length + 1 + strlen(file) < sizeof candidate) {
            if (length > 0)
                memcpy(candidate, segment, length);
            candidate[length] = '/';
            strcpy(candidate + length + 1, file);
            compat_exec_path(candidate, argv, envp);
            if (errno == EACCES)
                denied = 1;
            else if (errno != ENOENT)
                saved = errno;
            if (errno != ENOENT && errno != EACCES && errno != ENOTDIR)
                return -1;
        }
        if (colon == NULL)
            break;
        segment = colon + 1;
    }
    errno = denied ? EACCES : saved;
    return -1;
}

int execvp(const char *file, char *const argv[]) {
    if (compat_exfat_is_volume_tool(file))
        compat_exec_volume_tool(argv);
    uint64_t ignored = compat_ignored_dispositions();
    uint64_t blocked = compat_blocked_mask();
    uint64_t guard = ignored & ~blocked;
    struct compat_environment buffer;
    char *const *environment = compat_build_environment((char *const *)environ, &buffer, ignored,
                                                        blocked, 1, -1, guard != 0);
    struct compat_signal_guard signal_guard;
    int replayable = environment != (char *const *)environ && compat_library_path[0] != '\0' &&
                     compat_environment_loads_compat(environment);
    compat_guard_ignored_signals(replayable ? guard : 0, &signal_guard);
    int result;
    if (environment == (char *const *)environ) {
        compat_execvp_fn real = compat_real_execvp();
        if (real != NULL) {
            result = real(file, argv);
            compat_restore_signal_mask(&signal_guard, errno);
            return result;
        }
    }
    result = compat_colon_exec(file, argv, environment);
    compat_restore_signal_mask(&signal_guard, errno);
    return result;
}

static int compat_spawn_common(compat_posix_spawn_fn real, pid_t *pid, const char *path,
                               const posix_spawn_file_actions_t *file_actions,
                               const posix_spawnattr_t *attr, char *const argv[],
                               char *const envp[]) {
    short flags = 0;
    sigset_t defaults;
    sigset_t requested_mask;
    int has_defaults = 0;
    int has_mask = 0;
    sigemptyset(&defaults);
    sigemptyset(&requested_mask);
    if (attr != NULL) {
        (void)posix_spawnattr_getflags(attr, &flags);
        if ((flags & POSIX_SPAWN_SETSIGDEF) != 0) {
            if (posix_spawnattr_getsigdefault(attr, &defaults) == 0)
                has_defaults = 1;
        }
        if ((flags & POSIX_SPAWN_SETSIGMASK) != 0) {
            if (posix_spawnattr_getsigmask(attr, &requested_mask) == 0)
                has_mask = 1;
        }
    }
    uint64_t ignored = compat_ignored_dispositions();
    if (has_defaults) {
        /* The runtime resets the signals named in POSIX_SPAWN_SETSIGDEF in the
           spawned child (sys_posix_spawn runs work in the fork child). Only keep
           the compat replay from restoring SIG_IGN for them; the caller's own
           dispositions must stay untouched: a thread writing to a broken pipe
           while a spawn is in flight would otherwise die from the temporary
           SIG_DFL (the compat library runs in every guest process). */
        for (int signo = 1; signo < 64; signo++) {
            if (sigismember(&defaults, signo) == 1)
                ignored &= ~(1ULL << (unsigned)signo);
        }
    }
    uint64_t blocked = 0;
    if (has_mask) {
        for (int signo = 1; signo < 64; signo++) {
            if (sigismember(&requested_mask, signo) == 1)
                blocked |= 1ULL << (unsigned)signo;
        }
    } else {
        blocked = compat_blocked_mask();
    }
    /* Without POSIX_SPAWN_SETSIGMASK the child inherits the caller's mask, so
       the guard bits can be added there. With an explicit mask the attribute
       is the caller's to own and the startup window stays open for ignored
       signals it does not block. */
    uint64_t guard = has_mask ? 0 : (ignored & ~blocked);

    int helper = argv != NULL && argv[0] != NULL &&
                 strncmp(argv[0], COMPAT_HELPER_PREFIX, strlen(COMPAT_HELPER_PREFIX)) == 0;
    int loads_compat = compat_environment_loads_compat(envp);
    int want_sync = loads_compat && (ignored != 0 || helper);
    int sync_pipe[2] = { -1, -1 };
    if (want_sync) {
        if (pipe(sync_pipe) == 0) {
            int flags_read = fcntl(sync_pipe[0], F_GETFD);
            if (flags_read >= 0)
                (void)fcntl(sync_pipe[0], F_SETFD, flags_read | FD_CLOEXEC);
            int flags_write = fcntl(sync_pipe[1], F_GETFD);
            if (flags_write >= 0)
                (void)fcntl(sync_pipe[1], F_SETFD, flags_write & ~FD_CLOEXEC);
        } else {
            sync_pipe[0] = sync_pipe[1] = -1;
        }
    }
    struct compat_environment buffer;
    char *const *environment = compat_build_environment(envp, &buffer, ignored, blocked, 1,
                                                        sync_pipe[1], guard != 0);
    if (environment == envp || !loads_compat || compat_library_path[0] == '\0')
        guard = 0;
    posix_spawn_file_actions_t temporary_actions;
    const posix_spawn_file_actions_t *effective_actions = file_actions;
    int temporary_actions_live = 0;
    if (sync_pipe[1] >= 0) {
        if (effective_actions == NULL) {
            if (posix_spawn_file_actions_init(&temporary_actions) == 0) {
                effective_actions = &temporary_actions;
                temporary_actions_live = 1;
            }
        }
        if (effective_actions != NULL)
            (void)posix_spawn_file_actions_addinherit_np(
                (posix_spawn_file_actions_t *)effective_actions, sync_pipe[1]);
    }

    struct compat_signal_guard signal_guard;
    compat_guard_ignored_signals(guard, &signal_guard);
    int result = real(pid, path, effective_actions, attr, argv, environment);
    int spawn_errno = errno;
    compat_restore_signal_mask(&signal_guard, spawn_errno);
    if (temporary_actions_live)
        posix_spawn_file_actions_destroy(&temporary_actions);

    if (sync_pipe[1] >= 0)
        close(sync_pipe[1]);
    if (sync_pipe[0] >= 0) {
        if (result == 0) {
            struct pollfd waiting = { .fd = sync_pipe[0], .events = POLLIN };
            int elapsed = 0;
            while (elapsed < COMPAT_SYNC_TIMEOUT_MS) {
                int ready = poll(&waiting, 1, COMPAT_SYNC_TIMEOUT_MS - elapsed);
                if (ready > 0) {
                    char byte;
                    ssize_t got = read(sync_pipe[0], &byte, 1);
                    if (got != -1 || errno != EINTR)
                        break;
                } else if (ready == 0) {
                    break;
                } else if (errno != EINTR) {
                    break;
                }
                elapsed += 1;
            }
        }
        close(sync_pipe[0]);
    }
    return result;
}

int posix_spawn(pid_t *pid, const char *path, const posix_spawn_file_actions_t *file_actions,
                const posix_spawnattr_t *attr, char *const argv[], char *const envp[]) {
    if (compat_exfat_is_volume_tool(path))
        return compat_exfat_spawn_volume_tool(pid, argv);
    compat_posix_spawn_fn real = compat_real_posix_spawn();
    if (real == NULL)
        return ENOSYS;
    return compat_spawn_common(real, pid, path, file_actions, attr, argv, envp);
}

int posix_spawnp(pid_t *pid, const char *file, const posix_spawn_file_actions_t *file_actions,
                 const posix_spawnattr_t *attr, char *const argv[], char *const envp[]) {
    if (compat_exfat_is_volume_tool(file))
        return compat_exfat_spawn_volume_tool(pid, argv);
    compat_posix_spawn_fn real = compat_real_posix_spawnp();
    if (real == NULL)
        return ENOSYS;
    return compat_spawn_common(real, pid, file, file_actions, attr, argv, envp);
}
