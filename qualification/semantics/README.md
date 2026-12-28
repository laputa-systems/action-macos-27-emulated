# Debugger / signal semantics differential tests

Differential programs for the signal and debugger ABI surface changed by the fork's xnu fixes.
Each program is run natively on macOS 27.3 (the oracle, recorded in `oracle/<name>.txt`) and
inside Darling through `runtime/loader/loader.py` (`.github/workflows/f4-semantics.yml`), and
the two outputs must be identical (`compare.py`). They gate promoting the SIGSTOP/STKFLT split
(`laputa-systems/darling-xnu` `191d38e0`) to the pinned runtime release.

| program | covers |
|---|---|
| `sigstop_kill.c` | `kill(pid/-pgid, SIGSTOP)` stop, group stops, `SIGCONT` resume, back-to-back SIGSTOP+SIGCONT (pending stop discarded), repeated SIGSTOP while stopped |
| `sigstop_wait_status.c` | `wait4`/`waitid` encodings: `CLD_STOPPED`/`CLD_CONTINUED`/exit/killed, `WNOWAIT` peek, raw status bits (`0x117f`, `0x137f`, …), `WNOHANG` |
| `sigtstp_default_stop.c` | `SIGTSTP` default stop/resume, ignored `SIGTSTP`, group stop by `SIGTSTP` |
| `ptrace_attach.c` | `PT_ATTACHEXC`/`PT_ATTACH` attach stop (`0x117f` SIGSTOP), `PT_CONTINUE`, `PT_DETACH`, group sibling unaffected |
| `ptrace_traceme.c` | `PT_TRACE_ME` exec stop (`0x57f` SIGTRAP), `PT_CONTINUE`, `PT_KILL`, signal-on-continue |
| `spawn_suspended.c` | `POSIX_SPAWN_START_SUSPENDED` stop status (`0x7f`), `SIGCONT`, `PT_ATTACHEXC` to a start-suspended child |
| `proc_thread_state.c` | `PROC_PIDLISTTHREADS` + `PROC_PIDTHREADINFO.pth_run_state` (sleeping=WAITING, busy=RUNNING, stopped) and `PROC_PIDTBSDINFO.pbi_status` (`SSTOP`) |
| `mach_exceptions.c` | task exception port receives `EXC_BAD_ACCESS` (`KERN_INVALID_ADDRESS`) with the faulting thread port; `KERN_SUCCESS` reply |

Regenerate the oracle on macOS 27.3: `sh qualification/semantics/run_native.sh` (ad-hoc signs
`ptrace_attach` and `spawn_suspended` with the debugger entitlement, which PT_ATTACH needs on
modern macOS).

Compare a guest artifact text with the oracle:

```sh
python3 qualification/semantics/compare.py qualification/semantics/oracle semantics-ubuntu-26.04-arm.txt
```
