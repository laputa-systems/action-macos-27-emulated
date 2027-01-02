/* Deterministic check of the F4-65 signal-reporting flag (ticket AMAC-65).
 *
 * darlingserver keeps a byte in this process's libsystem_kernel.dylib data,
 * __dserver_signals_reported, that tells sigexc_handler whether the process's
 * signals are reported to the server (a debugger or a tracer receives them).
 * While it is 0 and a thread is not inside a call a signal may interrupt,
 * ordinary signals are delivered without any darlingserver RPC (sigexc.c,
 * sigexc_local_delivery).  The flag starts as 1 and is published by the
 * server through set_signal_reporting_flag, registered when libpthread starts.
 *
 * The probe resolves the flag's address from the mapped image's symbol table
 * (like sigdiag.c resolves sig_handlers[]) and prints its value, then sends
 * itself SIGTERM and prints the value seen from the handler.
 *
 * Exit status:
 *   0  symbol present, flag 0 before and inside the handler (local delivery)
 *   7  symbol absent: a runtime from before F4-65 (server path for every signal)
 *   8  symbol present but the flag is not 0 (server path; check the server)
 */
#define _POSIX_C_SOURCE 200809L
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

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

static volatile unsigned char *flag_addr;
static volatile sig_atomic_t handler_ran;
static volatile int handler_saw = -1;

static void record(int sig) {
    handler_ran = sig;
    handler_saw = flag_addr != NULL ? (int)*flag_addr : -1;
}

static int parse_image(uint64_t base, uint64_t *flag_out, int *found_out) {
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
    *found_out = 0;
    for (uint32_t i = 0; i < nsyms; i++) {
        const struct nlist64 *nl = (const struct nlist64 *)(uintptr_t)(syms + (uint64_t)i * sizeof(struct nlist64));
        if (nl->n_sect == 0 || nl->n_value == 0) continue;
        const char *name = (const char *)(uintptr_t)(strs + nl->n_strx);
        if (strcmp(name, "___dserver_signals_reported") == 0 || strcmp(name, "__dserver_signals_reported") == 0) {
            *flag_out = slide + nl->n_value;
            *found_out = 1;
            return 0;
        }
    }
    return 0;
}

static int resolve_flag(void) {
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
        uint64_t addr = 0;
        int found = 0;
        int r = parse_image(base, &addr, &found);
        if (r == 0) {
            if (found) {
                flag_addr = (volatile unsigned char *)(uintptr_t)addr;
                err = 0;
                break;
            }
            err = 1; /* image parsed, symbol not present */
            break;
        }
        err = r;
    }
    fclose(f);
    return err;
}

int main(void) {
    int resolved = resolve_flag();
    if (resolved != 0) {
        printf("signal_reporting: symbol absent from libsystem_kernel.dylib (resolve=%d): pre-F4-65 runtime, every signal takes the server path\n", resolved);
        fflush(stdout);
        return 7;
    }
    int before = (int)*flag_addr;
    printf("signal_reporting: symbol present flag=%d\n", before);
    fflush(stdout);
    struct sigaction action = {0};
    action.sa_handler = record;
    if (sigemptyset(&action.sa_mask) || sigaction(SIGTERM, &action, NULL)) {
        perror("sigaction");
        return 9;
    }
    if (kill(getpid(), SIGTERM) != 0) {
        perror("kill");
        return 9;
    }
    printf("signal_reporting: handler ran=%d saw_flag=%d\n", (int)handler_ran, handler_saw);
    fflush(stdout);
    if (before != 0 || handler_saw != 0) {
        printf("signal_reporting: FAIL flag is not 0 (before=%d in_handler=%d)\n", before, handler_saw);
        return 8;
    }
    printf("signal_reporting: PASS local delivery (no server path for an ordinary signal)\n");
    return 0;
}
