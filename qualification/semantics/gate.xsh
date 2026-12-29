##! RLIMIT_DATA differential gate for the F4 semantics workflow (lane F4-17).
##!
##! Builds qualification/semantics/{rlimit_data,rlimit_host_check}.c with the pinned
##! zig, runs them inside the Darling guest through runtime/loader/loader.py, appends
##! their sections to semantics-<label>.txt in the format compare.py parses, compares
##! every section of that file against qualification/semantics/oracle/, and asserts the
##! host-limit markers: guest setrlimit(RLIMIT_DATA) leaves the host's
##! /proc/self/limits RLIMIT_DATA alone, and an externally lowered 4 GiB host
##! RLIMIT_DATA is visible to the guest and never raised.
##!
##! Subcommands:
##!   verify           build, run, compare and assert (default)
##!
##! Environment:
##!   RUNTIME_ROOT      Darling runtime root (default /opt/darling)
##!   RUNNER_LABEL      label of semantics-<label>.txt (default local)
##!   SEMANTICS_TIMEOUT per-program guest timeout in seconds (default 30)
##!
##! Usage:
##!   sh tools/xsh-run aarch64-unknown-linux-musl tools/xsh-runtime.lock \
##!     qualification/semantics/gate.xsh verify

const ROOT = "/tmp/f4-semantics"
const EXT_ROOT = "/tmp/f4-semantics-hostext"
const PROGRAMS = ["rlimit_data", "rlimit_host_check"]

const HOST_CHECK_ASSERTS = [
  "host_limit_present=1",
  "host_before_unlimited=1",
  "guest_set_1t_rc=0 errno=0",
  "host_after_set_unlimited=1",
  "guest_lower_512g_rc=0 errno=0",
  "host_after_lower_unlimited=1",
  "guest_values_kept=1",
  "host_rlimit_unchanged=1",
]

const HOST_EXTERNAL_ASSERTS = [
  "host_limit_present=1",
  "external_guest_sees_host_limit=1",
  "external_raise_rc=-1 errno=1",
  "external_1g_rc=-1 errno=22",
  "external_host_unchanged=1",
  "host_rlimit_unchanged=1",
]

const EXTERNAL_SCRIPT = r"""ulimit -Sd 4194304
ulimit -Hd 4194304
export HOME="$1/.home"
export TMPDIR="$1/.tmp"
export LANG=C.UTF-8
exec python3 runtime/loader/loader.py --runtime-root "$2" --case-dir "$1" --timeout "$3" --mode nonroot -- ./bin/rlimit_host_check
"""

type Capture = {rc: Int, stdout: Str, stderr: Str}

proc read_optional(path: Path) -> Str {
  if let Ok(text) = path.read_text() {
    return text
  }
  ""
}

proc run_captured(cmd: List[Str], envs: Map[Str, Str]) -> Result[Capture, Error] {
  let captured = env (envs) {
    run.capture --text @cmd
  }?
  let rc = captured.status.exit_code() ?? -1
  Ok(Capture(rc: rc, stdout: captured.stdout, stderr: captured.stderr))
}

proc build_program(binary: Path, source: Str, envs: Map[Str, Str]) -> Result[Capture, Error] {
  var cmd: List[Str] = [
    "zig",
    "cc",
    "-target",
    "aarch64-macos.27.0",
    "-O1",
    "-Wall",
    "-Wno-deprecated-declarations",
    "-o",
    binary.display(),
    source,
  ]
  run_captured(cmd, envs)
}

proc assert_markers(text: Str, markers: List[Str], what: Str) -> Result[Unit, Error] {
  for marker in markers {
    if !(marker in text) {
      fail f"{what}: missing expected line '{marker}'"
    }
  }
  Ok(())
}

proc prepare_root(root: Str, envs: Map[Str, Str]) -> Result[Unit, Error] {
  fp"{root}/bin".mkdir()?
  fp"{root}/.home/.darling".mkdir()?
  fp"{root}/.tmp".mkdir()?
  Ok(())
}

proc create_prefix(runtime_root: Str, envs: Map[Str, Str]) -> Result[Unit, Error] {
  let cmd: List[Str] = [f"{runtime_root}/bin/darling", "prefix", "create"]
  let _ = run_captured(cmd, envs)?
  Ok(())
}

proc verify() -> Result[Unit, Error] {
  let runtime_root = env.get_or("RUNTIME_ROOT", "/opt/darling")?
  let label = env.get_or("RUNNER_LABEL", "local")?
  let timeout = (env.get_or("SEMANTICS_TIMEOUT", "30")?).parse_int()?
  let out_name = f"semantics-{label}.txt"

  var base_env: Map[Str, Str] = {
    HOME: f"{ROOT}/.home",
    TMPDIR: f"{ROOT}/.tmp",
    LANG: "C.UTF-8",
  }
  prepare_root(ROOT, base_env)?
  var prefix_env = base_env.set("DARLING_NONROOT", "1")
  create_prefix(runtime_root, prefix_env)?

  var run_text = read_optional(fp"{out_name}")
  for name in PROGRAMS {
    # The workflow's generic step already built and ran the program when it was
    # named in the semantics input; add its section only when it is missing.
    let header = f"=== {name}\n"
    if header in run_text {
      print f"PASS {name}: section present from the semantics run"
      continue
    }
    let binary = fp"{ROOT}/bin/{name}"
    let build = build_program(binary, f"qualification/semantics/{name}.c", base_env)?
    var guest_cmd: List[Str] = [
      "python3",
      "runtime/loader/loader.py",
      "--runtime-root",
      runtime_root,
      "--case-dir",
      ROOT,
      "--timeout",
      f"{timeout}",
      "--mode",
      "nonroot",
      "--",
      f"./bin/{name}",
    ]
    let guest = run_captured(guest_cmd, base_env)?
    var section = f"=== {name}\n--- build\n"
    section = section + build.stdout + build.stderr
    section = section + f"--- run (timeout {timeout}s)\n"
    section = section + guest.stdout + guest.stderr
    section = section + f"--- loader rc={guest.rc}\n"
    run_text = run_text + section
    fp"{out_name}".write(run_text)?
    print $section
  }
  assert_markers(run_text, HOST_CHECK_ASSERTS, "rlimit_host_check")?
  print "PASS rlimit_host_check: host RLIMIT_DATA unchanged by guest setrlimit"

  var compare_cmd: List[Str] = [
    "python3",
    "qualification/semantics/compare.py",
    "qualification/semantics/oracle",
    out_name,
  ]
  let compared = run_captured(compare_cmd, base_env)?
  print $compared.stdout
  if compared.stderr.trim() != "" {
    eprint $compared.stderr
  }
  if compared.rc != 0 {
    fail f"compare.py reported a difference or error (rc={compared.rc})"
  }

  var ext_env: Map[Str, Str] = {
    HOME: f"{EXT_ROOT}/.home",
    TMPDIR: f"{EXT_ROOT}/.tmp",
    LANG: "C.UTF-8",
  }
  prepare_root(EXT_ROOT, ext_env)?
  var ext_prefix_env = ext_env.set("DARLING_NONROOT", "1")
  create_prefix(runtime_root, ext_prefix_env)?
  let ext_build = build_program(
    fp"{EXT_ROOT}/bin/rlimit_host_check",
    "qualification/semantics/rlimit_host_check.c",
    ext_env,
  )?
  var ext_cmd: List[Str] = [
    "bash",
    "-c",
    EXTERNAL_SCRIPT,
    "bash",
    EXT_ROOT,
    runtime_root,
    f"{timeout}",
  ]
  let ext_run = run_captured(ext_cmd, ext_env)?
  var ext_text = "=== rlimit_host_check (external 4 GiB host RLIMIT_DATA)\n--- build\n"
  ext_text = ext_text + ext_build.stdout + ext_build.stderr
  ext_text = ext_text + f"--- run (timeout {timeout}s)\n"
  ext_text = ext_text + ext_run.stdout + ext_run.stderr
  ext_text = ext_text + f"--- loader rc={ext_run.rc}\n"
  let ext_name = f"semantics-hostext-{label}.txt"
  fp"{ext_name}".write(read_optional(fp"{ext_name}") + ext_text)?
  print $ext_text
  assert_markers(ext_run.stdout, HOST_EXTERNAL_ASSERTS, "rlimit_host_check external")?
  print "PASS rlimit_host_check external: a lowered 4 GiB host RLIMIT_DATA is seen and never raised"
  Ok(())
}

let argv = args
let command = if argv.len() >= 1 { argv[0] } else { "verify" }
if command == "verify" {
  verify()?
} else {
  eprint f"usage: gate.xsh [verify]; unknown command {command}"
  exit 64
}
