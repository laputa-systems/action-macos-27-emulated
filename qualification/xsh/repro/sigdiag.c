/* Diagnostics for SIGPIPE becoming fatal while posix_spawn runs with
 * POSIX_SPAWN_SETSIGDEF for SIGPIPE.
 *
 * Resolves libsystem_kernel.dylib's sig_handlers[] array in this process from
 * the mapped Mach-O symbol table and prints, from a watcher thread, both the
 * sigaction(SIGPIPE) view and the raw sig_handlers[SIGPIPE] memory slot, plus
 * the guest /proc/self/status signal masks. Modes:
 *   nowrite     - 150 SETSIGDEF spawns, no pipe writes
 *   latewrite   - writes to a readerless pipe after 120 spawns
 *   defpipe     - writes throughout while spawning
 *   cow         - fork child writes a marker and sig_handlers[13]; the parent
 *                 checks whether either write is visible (shared vs COW)
 *   directwatch - one SETSIGDEF spawn, watcher only
 *   gdbwatch    - writes pid/addresses to addr, waits for the "go" file, runs
 *                 one SETSIGDEF spawn, then writes SIGPIPE again so an external
 *                 watchpoint always fires
 */
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <signal.h>
#include <spawn.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

extern char **environ;

static const char *mode = "nowrite";
static volatile int stop_spawn = 0;
static volatile int spawns_done = 0;
static volatile int watcher_stop = 0;
static volatile int skip_disp = 0;
static volatile unsigned long probe_var = 0;
static int spipe[2] = { -1, -1 };

static uint64_t sigh_slot = 0;
static uint64_t sigh_base = 0;
static uint64_t sigh_symoff = 0;
static uint64_t sys_sigaction_addr = 0;
static int slot_found = 0;

#define LINUX_SIGPIPE 13
#define HANDOFF_DIR "/Volumes/SystemRoot/tmp/f4-01/repro/sigdiag/gdbwatch-hs"

static uint64_t rd64(uint64_t addr) { return *(volatile uint64_t *)(uintptr_t)addr; }

static const char *disposition_of(int signo) {
    struct sigaction sa;
    memset(&sa, 0, sizeof sa);
    if (sigaction(signo, NULL, &sa) != 0) return "error";
    if (sa.sa_handler == SIG_IGN) return "ignore";
    if (sa.sa_handler == SIG_DFL) return "default";
    return "handler";
}

static const char *disposition(void) {
    return disposition_of(SIGPIPE);
}

struct mach_header64 {
    uint32_t magic, cputype, cpusubtype, filetype, ncmds, sizeofcmds, flags, reserved;
};
struct load_command64 { uint32_t cmd, cmdsize; };
struct segment_command64 {
    uint32_t cmd, cmdsize;
    char segname[16];
    uint64_t vmaddr, vmsize, fileoff, filesize;
    uint32_t maxprot, initprot, nsects, flags;
};
struct symtab_command64 { uint32_t cmd, cmdsize, symoff, nsyms, stroff, strsize; };
struct nlist64 { uint32_t n_strx; uint8_t n_type, n_sect; uint16_t n_desc; uint64_t n_value; };

static int parse_image(uint64_t base, uint64_t *slot_out, uint64_t *symoff_out, uint64_t *sysact_out) {
    const struct mach_header64 *h = (const struct mach_header64 *)(uintptr_t)base;
    if (h->magic != 0xfeedfacf) return -1;
    uint64_t text_vm = 0, link_vm = 0, link_off = 0;
    uint32_t symoff = 0, nsyms = 0, stroff = 0;
    int have_sym = 0, have_text = 0, have_link = 0;
    uint64_t lc_addr = base + sizeof(struct mach_header64);
    for (uint32_t i = 0; i < h->ncmds; i++) {
        const struct load_command64 *lc = (const struct load_command64 *)(uintptr_t)lc_addr;
        if (lc->cmdsize < 8) return -2;
        if (lc->cmd == 0x19) {
            const struct segment_command64 *seg = (const struct segment_command64 *)(uintptr_t)lc_addr;
            if (strncmp(seg->segname, "__TEXT", 16) == 0) { text_vm = seg->vmaddr; have_text = 1; }
            if (strncmp(seg->segname, "__LINKEDIT", 16) == 0) { link_vm = seg->vmaddr; link_off = seg->fileoff; have_link = 1; }
        } else if (lc->cmd == 0x2) {
            const struct symtab_command64 *st = (const struct symtab_command64 *)(uintptr_t)lc_addr;
            symoff = st->symoff; nsyms = st->nsyms; stroff = st->stroff; have_sym = 1;
        }
        lc_addr += lc->cmdsize;
    }
    if (!have_text || !have_link || !have_sym) return -3;
    uint64_t slide = base - text_vm;
    uint64_t linkedit = slide + link_vm;
    uint64_t syms = linkedit + (symoff - link_off);
    uint64_t strs = linkedit + (stroff - link_off);
    uint64_t slot = 0, sysact = 0;
    uint64_t symoff_val = 0;
    int got = 0;
    for (uint32_t i = 0; i < nsyms; i++) {
        const struct nlist64 *nl = (const struct nlist64 *)(uintptr_t)(syms + (uint64_t)i * sizeof(struct nlist64));
        const char *name = (const char *)(uintptr_t)(strs + nl->n_strx);
        if (nl->n_sect == 0 || nl->n_value == 0) continue; /* skip undefined symbols */
        if (strcmp(name, "_sig_handlers") == 0 || strcmp(name, "sig_handlers") == 0) {
            slot = slide + nl->n_value + LINUX_SIGPIPE * 8;
            symoff_val = nl->n_value + LINUX_SIGPIPE * 8;
            got |= 1;
        } else if (strcmp(name, "_sys_sigaction") == 0 || strcmp(name, "sys_sigaction") == 0) {
            sysact = slide + nl->n_value;
            got |= 2;
        }
        if (got == 3) break;
    }
    if (!got) return -4;
    *slot_out = slot;
    *symoff_out = symoff_val;
    *sysact_out = sysact;
    return 0;
}

static int resolve_libsystem_kernel(void) {
    FILE *f = fopen("/proc/self/maps", "r");
    if (f == NULL) return -10;
    char line[1024];
    int err = -11;
    while (fgets(line, sizeof line, f) != NULL) {
        if (strstr(line, "libsystem_kernel.dylib") == NULL) continue;
        unsigned long long start = 0, end = 0, off = 0;
        char perms[8] = {0};
        if (sscanf(line, "%llx-%llx %7s %llx", &start, &end, perms, &off) != 4) continue;
        uint64_t base = (uint64_t)start - (uint64_t)off;
        const struct mach_header64 *h = (const struct mach_header64 *)(uintptr_t)base;
        if (h->magic != 0xfeedfacfu) continue;
        uint64_t slot = 0, symoff = 0, sysact = 0;
        int r = parse_image(base, &slot, &symoff, &sysact);
        if (r == 0) {
            sigh_base = base;
            sigh_slot = slot;
            sigh_symoff = symoff;
            sys_sigaction_addr = sysact;
            slot_found = 1;
            err = 0;
            break;
        }
        err = r;
    }
    fclose(f);
    return err;
}

static void read_status(char *out, size_t outlen) {
    char pnd[64] = "?", shd[64] = "?", blk[64] = "?", ign[64] = "?", cgt[64] = "?";
    FILE *f = fopen("/proc/self/status", "r");
    if (f != NULL) {
        char line[512];
        while (fgets(line, sizeof line, f) != NULL) {
            char *dst = NULL;
            size_t n = 0;
            if (strncmp(line, "SigPnd:", 7) == 0) { dst = pnd; n = sizeof pnd; }
            else if (strncmp(line, "ShdPnd:", 7) == 0) { dst = shd; n = sizeof shd; }
            else if (strncmp(line, "SigBlk:", 7) == 0) { dst = blk; n = sizeof blk; }
            else if (strncmp(line, "SigIgn:", 7) == 0) { dst = ign; n = sizeof ign; }
            else if (strncmp(line, "SigCgt:", 7) == 0) { dst = cgt; n = sizeof cgt; }
            if (dst != NULL) {
                char *v = line + 7;
                while (*v == ' ' || *v == '\t') v++;
                size_t len = strlen(v);
                while (len > 0 && (v[len - 1] == '\n' || v[len - 1] == ' ')) len--;
                if (len >= n) len = n - 1;
                memcpy(dst, v, len);
                dst[len] = '\0';
            }
        }
        fclose(f);
    }
    const char *disp = skip_disp ? "skip" : disposition();
    char mem[32] = "na";
    if (slot_found) {
        snprintf(mem, sizeof mem, "%llx", (unsigned long long)rd64(sigh_slot));
    }
    snprintf(out, outlen, "disp=%s mem=%s Pnd=%s Shd=%s Blk=%s Ign=%s Cgt=%s",
        disp, mem, pnd, shd, blk, ign, cgt);
}

static uint64_t dlsym_addr(const char *name) {
    return (uint64_t)(uintptr_t)dlsym(RTLD_DEFAULT, name);
}

static void report(const char *tag) {
    char buf[512];
    read_status(buf, sizeof buf);
    fprintf(stderr, "STATUS %s %s\n", tag, buf);
    fflush(stderr);
}

static void *watcher(void *unused) {
    (void)unused;
    char last[512] = "";
    char buf[512];
    int i = 0;
    while (!watcher_stop) {
        read_status(buf, sizeof buf);
        if (strcmp(buf, last) != 0) {
            fprintf(stderr, "WATCH i=%d spawns=%d %s\n", i, spawns_done, buf);
            fflush(stderr);
            strcpy(last, buf);
        }
        if (i % 2000 == 0) {
            fprintf(stderr, "WATCH-TICK i=%d spawns=%d %s\n", i, spawns_done, buf);
            fflush(stderr);
        }
        usleep(1000);
        i++;
    }
    return NULL;
}

static int spawn_once(void) {
    posix_spawnattr_t attr;
    sigset_t onlypipe;
    sigemptyset(&onlypipe);
    sigaddset(&onlypipe, SIGPIPE);
    posix_spawnattr_init(&attr);
    posix_spawnattr_setsigdefault(&attr, &onlypipe);
    posix_spawnattr_setflags(&attr, POSIX_SPAWN_SETSIGDEF);
    pid_t pid = 0;
    char *argv[] = { "sh", "-c", "exec 0<&-; exit 0", NULL };
    int rc = posix_spawn(&pid, "/bin/sh", NULL, &attr, argv, environ);
    posix_spawnattr_destroy(&attr);
    if (rc == 0 && pid > 0) {
        int status = 0;
        while (waitpid(pid, &status, 0) < 0 && errno == EINTR) {}
    }
    return rc;
}

static void *spawner(void *unused) {
    (void)unused;
    for (int i = 0; i < 400 && !stop_spawn; i++) {
        int rc = spawn_once();
        if (rc != 0 && spawns_done < 3) {
            fprintf(stderr, "SPAWN-ERROR i=%d rc=%d\n", i, rc);
            fflush(stderr);
        }
        spawns_done = i + 1;
    }
    return NULL;
}

static int wait_for_file(const char *path, int max_ms, char *buf, size_t buflen) {
    for (int t = 0; t < max_ms / 10; t++) {
        FILE *f = fopen(path, "r");
        if (f != NULL) {
            size_t n = fread(buf, 1, buflen - 1, f);
            fclose(f);
            buf[n] = '\0';
            if (n > 0) return 0;
        }
        usleep(10000);
    }
    return -1;
}

static int write_text(const char *path, const char *text) {
    FILE *f = fopen(path, "w");
    if (f == NULL) return -1;
    fputs(text, f);
    fclose(f);
    return 0;
}

static void sleep_ms(int ms) { usleep((useconds_t)ms * 1000); }

static int spawn_check_child(const char *variant, int setdef_pipe, int setdef_hup) {
    posix_spawnattr_t attr;
    sigset_t defaults;
    int use_attr = setdef_pipe || setdef_hup;
    sigemptyset(&defaults);
    if (use_attr) {
        posix_spawnattr_init(&attr);
        if (setdef_pipe) sigaddset(&defaults, SIGPIPE);
        if (setdef_hup) sigaddset(&defaults, SIGHUP);
        posix_spawnattr_setsigdefault(&attr, &defaults);
        posix_spawnattr_setflags(&attr, POSIX_SPAWN_SETSIGDEF);
    }
    pid_t pid = 0;
    char *child_argv[] = { "./bin/sigdiag", "childdisp", (char *)variant, NULL };
    int rc = posix_spawn(&pid, "./bin/sigdiag", NULL, use_attr ? &attr : NULL, child_argv, environ);
    if (use_attr) posix_spawnattr_destroy(&attr);
    if (rc == 0 && pid > 0) {
        int status = 0;
        while (waitpid(pid, &status, 0) < 0 && errno == EINTR) {}
    }
    return rc;
}

int main(int argc, char **argv) {
    if (argc > 1) mode = argv[1];
    if (strcmp(mode, "childdisp") == 0) {
        const char *variant = argc > 2 ? argv[2] : "?";
        printf("CHILDDISP %s PIPE=%s HUP=%s USR1=%s\n", variant,
            disposition_of(SIGPIPE), disposition_of(SIGHUP), disposition_of(SIGUSR1));
        fflush(stdout);
        return 0;
    }
    int resolve_err = resolve_libsystem_kernel();
    printf("sigdiag start mode=%s pid=%d hostpid=%ld slot=%d err=%d\n",
        mode, (int)getpid(), (long)getpid(), slot_found, resolve_err);
    printf("SLOT found=%d base=0x%llx off=0x%llx slot=0x%llx sys_sigaction=0x%llx sigaction=0x%llx\n",
        slot_found, (unsigned long long)sigh_base, (unsigned long long)sigh_symoff,
        (unsigned long long)sigh_slot, (unsigned long long)sys_sigaction_addr,
        (unsigned long long)(uintptr_t)&sigaction);
    fflush(stdout);
    report("start");
    if (signal(SIGPIPE, SIG_IGN) == SIG_ERR) {
        perror("signal");
        return 80;
    }
    report("after-ign");
    if (slot_found) {
        printf("SLOT-AFTER-IGN mem=0x%llx\n", (unsigned long long)rd64(sigh_slot));
        fflush(stdout);
    }
    if (pipe(spipe) != 0) {
        perror("pipe");
        return 81;
    }
    close(spipe[0]);

    pthread_t watch_thread;
    if (pthread_create(&watch_thread, NULL, watcher, NULL) != 0) {
        perror("pthread_create watcher");
        return 82;
    }

    if (strcmp(mode, "cow") == 0) {
        pid_t pid = fork();
        if (pid == 0) {
            sleep_ms(50);
            probe_var = 0x1234;
            if (slot_found) *(volatile uint64_t *)(uintptr_t)sigh_slot = 0;
            sleep_ms(150);
            _exit(0);
        }
        unsigned long seen_var = 0;
        uint64_t seen_pop = slot_found ? rd64(sigh_slot) : 0;
        for (int i = 0; i < 300; i++) {
            if (probe_var != seen_var) {
                seen_var = probe_var;
                fprintf(stderr, "COW-CHANGE i=%d probe_var=%lx\n", i, seen_var);
                fflush(stderr);
            }
            if (slot_found) {
                uint64_t m = rd64(sigh_slot);
                if (m != seen_pop) {
                    seen_pop = m;
                    fprintf(stderr, "COW-CHANGE i=%d slot=%llx disp=%s\n", i, (unsigned long long)m, disposition());
                    fflush(stderr);
                }
            }
            sleep_ms(1);
        }
        int st = 0;
        waitpid(pid, &st, 0);
        watcher_stop = 1;
        printf("sigdiag cow survived probe_var=%lx slot=%llx disp=%s\n",
            probe_var, (unsigned long long)(slot_found ? rd64(sigh_slot) : 0), disposition());
        fflush(stdout);
        return 0;
    }

    if (strcmp(mode, "spawncheck") == 0) {
        if (signal(SIGHUP, SIG_IGN) == SIG_ERR || signal(SIGPIPE, SIG_IGN) == SIG_ERR) {
            perror("signal");
            return 80;
        }
        usleep(20000);
        int r1 = spawn_check_child("plain", 0, 0);
        int r2 = spawn_check_child("defpipe", 1, 0);
        int r3 = spawn_check_child("defhup", 0, 1);
        report("after-children");
        watcher_stop = 1;
        printf("sigdiag spawncheck survived rc=%d,%d,%d hup=%s pipe=%s\n",
            r1, r2, r3, disposition_of(SIGHUP), disposition_of(SIGPIPE));
        fflush(stdout);
        return 0;
    }

    if (strcmp(mode, "directwatch") == 0) {
        report("pre-spawn");
        int rc = spawn_once();
        report("post-spawn");
        watcher_stop = 1;
        printf("sigdiag directwatch survived rc=%d\n", rc);
        fflush(stdout);
        return 0;
    }

    if (strcmp(mode, "gdbwatch") == 0) {
        skip_disp = 1;
        char path[512];
        char info[1024];
        long hostpid = -1;
        char linkbuf[64];
        ssize_t n = readlink("/proc/self", linkbuf, sizeof linkbuf - 1);
        if (n > 0) {
            linkbuf[n] = '\0';
            hostpid = strtol(linkbuf, NULL, 10);
        }
        snprintf(path, sizeof path, "%s/addr", HANDOFF_DIR);
        snprintf(info, sizeof info,
            "pid=%ld\nhostpid=%ld\nslot=0x%llx\nbase=0x%llx\nsys_sigaction=0x%llx\nsigaction=0x%llx\ndsigaction=0x%llx\ndsignal=0x%llx\nfound=%d\n",
            (long)getpid(), hostpid, (unsigned long long)sigh_slot,
            (unsigned long long)sigh_base, (unsigned long long)sys_sigaction_addr,
            (unsigned long long)(uintptr_t)&sigaction,
            (unsigned long long)dlsym_addr("sigaction"),
            (unsigned long long)dlsym_addr("signal"), slot_found);
        if (write_text(path, info) != 0) {
            fprintf(stderr, "gdbwatch: cannot write %s: %s\n", path, strerror(errno));
            fflush(stderr);
        }
        fprintf(stderr, "gdbwatch: waiting for go at %s/go\n", HANDOFF_DIR);
        fflush(stderr);
        snprintf(path, sizeof path, "%s/go", HANDOFF_DIR);
        wait_for_file(path, 30000, info, sizeof info);
        fprintf(stderr, "gdbwatch: go=%s\n", info);
        fflush(stderr);
        report("pre-spawn");
        int rc = spawn_once();
        report("post-spawn");
        sleep_ms(300);
        /* triggers the watchpoint even if the parent did not write during the spawn */
        fprintf(stderr, "gdbwatch: benign write\n");
        fflush(stderr);
        signal(SIGPIPE, SIG_IGN);
        sleep_ms(300);
        watcher_stop = 1;
        printf("sigdiag gdbwatch survived rc=%d\n", rc);
        fflush(stdout);
        return 0;
    }

    if (strcmp(mode, "nowrite") == 0) {
        pthread_t spawn_thread;
        if (pthread_create(&spawn_thread, NULL, spawner, NULL) != 0) {
            perror("pthread_create spawner");
            return 83;
        }
        for (int t = 0; t < 20000 && spawns_done < 150; t++) {
            sleep_ms(1);
        }
        report("nowrite-end");
        stop_spawn = 1;
        watcher_stop = 1;
        printf("sigdiag nowrite survived spawns=%d\n", spawns_done);
        fflush(stdout);
        return 0;
    }

    pthread_t spawn_thread;
    if (pthread_create(&spawn_thread, NULL, spawner, NULL) != 0) {
        perror("pthread_create spawner");
        return 83;
    }

    if (strcmp(mode, "latewrite") == 0) {
        for (int t = 0; t < 20000 && spawns_done < 120; t++) {
            sleep_ms(1);
        }
        report("pre-write");
        fprintf(stderr, "LATEWRITE about to write spawns=%d\n", spawns_done);
        fflush(stderr);
        ssize_t n = write(spipe[1], "x", 1);
        int err = errno;
        fprintf(stderr, "LATEWRITE write returned n=%zd errno=%d\n", n, err);
        fflush(stderr);
        report("post-write");
        for (int i = 0; i < 200; i++) {
            write(spipe[1], "x", 1);
        }
        report("post-loop");
        stop_spawn = 1;
        watcher_stop = 1;
        printf("sigdiag latewrite survived spawns=%d\n", spawns_done);
        fflush(stdout);
        return 0;
    }

    int epipe = 0, other = 0, unexpected = 0;
    for (int i = 0; i < 4000; i++) {
        if (strcmp(disposition(), "ignore") != 0) {
            unexpected++;
            fprintf(stderr, "DISPOSITION-CHANGED i=%d disp=%s\n", i, disposition());
            fflush(stderr);
        }
        ssize_t n = write(spipe[1], "x", 1);
        if (n < 0 && errno == EPIPE) {
            epipe++;
        } else {
            other++;
        }
    }
    stop_spawn = 1;
    watcher_stop = 1;
    report("defpipe-end");
    printf("sigdiag defpipe epipe=%d other=%d unexpected=%d spawns=%d\n", epipe, other, unexpected, spawns_done);
    fflush(stdout);
    return 0;
}
