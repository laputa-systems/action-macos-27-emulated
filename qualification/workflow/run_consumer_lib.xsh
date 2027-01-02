##! Library for qualifying one fleet CLI consumer on the emulated macOS runtime.
##!
##! Reads qualification/workflow/consumers.tsv, cross-builds the pinned consumer's
##! test executables for aarch64-apple-darwin with the repository's pinned Zig/Rust
##! toolchain, and runs every test executable through `macos27 run`. A compiled
##! guest shim creates /private/tmp/wq -> /Volumes/SystemRoot/tmp/wq so the absolute
##! /tmp/wq/<consumer> paths Cargo bakes into test binaries resolve in the guest.

const TARGET = "aarch64-apple-darwin"
const BASE_TMP = "/tmp/wq"
const GUEST_HOST_ROOT = "/Volumes/SystemRoot"
const DEFAULT_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
const SCHEMA = "action-macos-27.workflow-qualification.v1"
const SUMMARY_RE = rx"^test result: (ok|FAILED)\. ([0-9]+) passed; ([0-9]+) failed; ([0-9]+) ignored; ([0-9]+) measured; ([0-9]+) filtered out"


type Consumer = {
  name: Str,
  repository: Str,
  commit: Str,
  default_branch: Str,
  native_workflow: Str,
  native_job: Str,
  native_command: Str,
  cargo_test_args: Str,
  doctests: Bool,
}

type MatrixEntry = {name: Str, repository: Str, commit: Str}

type Artifact = {
  package: Str,
  target: Str,
  kinds: List[Str],
  relpath: Str,
  path: Str,
  key: Str,
  package_dir: Str,
}

type ArtifactRecord = {
  key: Str,
  package: Str,
  target: Str,
  size: Int,
  sha256: Str,
  macho_arm64: Bool,
}

type ParsedArtifacts = {tests: List[Artifact], bins: List[Artifact], errors: List[Str]}

type BuildOutcome = {
  build: BuildRecord,
  tests: List[Artifact],
  bins: List[Artifact],
}

type BuildRecord = {
  argv: List[Str],
  env: Map[Str],
  toolchain_channel: Str?,
  toolchain_cargo: Str,
  rc: Int,
  duration_ms: Int,
  stdout_sha256: Str,
  stderr_sha256: Str,
  stderr_tail: Str,
  build_errors: List[Str],
  test_binaries: List[ArtifactRecord],
  binaries: List[ArtifactRecord],
}

type Summary = {
  result: Str,
  passed: Int,
  failed: Int,
  ignored: Int,
  measured: Int,
  filtered_out: Int,
}

type LibtestResult = {tests: Map[Str], summaries: List[Summary]}

type GuestOutcome = {
  rc: Int,
  stdout: Bytes,
  stderr: Bytes,
  timed_out: Bool,
  duration_ms: Int,
  argv: List[Str],
}

type GuestRun = {
  key: Str,
  cwd: Str,
  harness: Str,
  rc: Int,
  timed_out: Bool,
  duration_ms: Int,
  stdout_sha256: Str,
  stderr_sha256: Str,
  stdout_bytes: Int,
  stderr_bytes: Int,
  summaries: List[Summary],
  stdout_tail: Str,
  stderr_tail: Str,
  argv: List[Str],
}

type CustomRun = {key: Str, rc: Int, timed_out: Bool}

type NativeRef = {workflow: Str, job: Str, command: Str}

type Execution = {
  launcher: Str,
  runtime_root: Str,
  mode: Str,
  build_root: Str,
  case_dir: Str,
  case_dir_rule: Str,
  guest_path_import: Str,
  runtime_provenance_sha256: Str,
}

type Counts = {passed: Int, failed: Int, ignored: Int, total: Int}

type ResultDoc = {
  schema: Str,
  consumer: Str,
  repository: Str,
  commit: Str,
  default_branch: Str,
  generated_at: Str,
  native_reference: NativeRef,
  execution: Execution,
  build: BuildRecord,
  guest_runs: List[GuestRun],
  tests: Map[Str],
  counts: Counts,
  custom_harnesses: List[CustomRun],
  failed_ids: List[Str],
  doctests: Bool,
  result: Str,
  error: Str,
}

type CargoLine = {
  reason: Str?,
  executable: Str?,
  manifest_path: Str?,
  package_id: Str?,
  target: TargetMsg?,
  profile: ProfileMsg?,
  message: CompilerMsg?,
}

type TargetMsg = {kind: List[Str]?, name: Str?}
type ProfileMsg = {test: Bool?}
type CompilerMsg = {level: Str?, rendered: Str?}

pure true_token(token: Str) -> Bool {
  token == "true" or token == "1" or token == "yes"
}

pure false_token(token: Str) -> Bool {
  token == "false" or token == "0" or token == "no"
}

## Parses a strict boolean flag (true/false, 1/0, yes/no); anything else fails.
export proc parse_bool_flag(label: Str, text: Str) -> Result[Bool, Error] {
  let token = text.trim().lower()
  if true_token(token) {
    return Ok(true)
  }
  if false_token(token) {
    return Ok(false)
  }
  fail f"invalid {label}: '{text}' (expected true, false, 1, 0, yes or no)"
}

## Reads the pinned consumer table from a TSV file.
export proc load_consumers(path: Path) -> Result[List[Consumer], Error] {
  let text = path.read_text()?
  let lines = text.lines()
  if lines.len() < 2 {
    fail f"{path.display()} has no consumer rows"
  }
  var rows: List[Consumer] = []
  for line in lines[1..] {
    if line.trim() == "" {
      continue
    }
    let fields = line.split("\t")
    if fields.len() != 8 and fields.len() != 9 {
      fail f"{path.display()} row has {fields.len()} fields, expected 8 or 9"
    }
    let doctests = if fields.len() == 9 {
      parse_bool_flag(f"{path.display()} doctests column", fields[8])?
    } else {
      false
    }
    rows += [Consumer(
      name: fields[0],
      repository: fields[1],
      commit: fields[2],
      default_branch: fields[3],
      native_workflow: fields[4],
      native_job: fields[5],
      native_command: fields[6],
      cargo_test_args: fields[7],
      doctests: doctests,
    )]
  }
  Ok(rows)
}

## Selects consumers by name ("all", "", or a comma-separated list), preserving request order.
export proc select_consumers(rows: List[Consumer], spec: Str) -> Result[List[Consumer], Error] {
  if spec == "" or spec == "all" {
    return Ok(rows)
  }
  let names = [row.name for row in rows]
  var selected: List[Consumer] = []
  var chosen: List[Str] = []
  for item_raw in spec.split(",") {
    let item = item_raw.trim()
    if item == "" {
      continue
    }
    if !(item in names) {
      fail f"unknown consumer: {item} (known: {names.join(", ")})"
    }
    if item in chosen {
      continue
    }
    for row in rows {
      if row.name == item {
        selected += [row]
        chosen += [item]
      }
    }
  }
  Ok(selected)
}

pure alnum_char(ch: Str) -> Bool {
  (ch >= "a" and ch <= "z") or (ch >= "A" and ch <= "Z") or (ch >= "0" and ch <= "9")
}

pure label_char(ch: Str) -> Bool {
  alnum_char(ch) or ch == "." or ch == "_" or ch == "-"
}

pure valid_consumer_name(name: Str) -> Bool {
  if name == "" or ".." in name {
    return false
  }
  for ch in name {
    if !label_char(ch) {
      return false
    }
  }
  alnum_char(name[0..1])
}

pure valid_repository(repository: Str) -> Bool {
  let parts = repository.split("/")
  if parts.len() != 2 {
    return false
  }
  for part in parts {
    if part == "" or part == "." or part == ".." or ".." in part {
      return false
    }
    for ch in part {
      if !label_char(ch) {
        return false
      }
    }
  }
  true
}

pure valid_commit(commit: Str) -> Bool {
  if commit == "" or commit.starts_with("-") or ".." in commit {
    return false
  }
  for ch in commit {
    if ch <= " " {
      return false
    }
  }
  true
}

pure valid_cargo_test_args(cargo_test_args: Str) -> Bool {
  if cargo_test_args.trim() == "" {
    return false
  }
  for ch in cargo_test_args {
    if ch < " " {
      return false
    }
  }
  true
}

pure valid_optional_text(text: Str) -> Bool {
  for ch in text {
    if ch < " " {
      return false
    }
  }
  true
}

pure has_input_overrides(
  repository: Str,
  commit: Str,
  cargo_test_args: Str,
  doctests: Str,
  native_workflow: Str,
  native_job: Str,
) -> Bool {
  repository != "" or commit != "" or cargo_test_args != "" or doctests != "" or native_workflow != "" or native_job != ""
}

proc input_consumer(
  name: Str,
  repository: Str,
  commit: Str,
  cargo_test_args: Str,
  doctests: Str,
  native_workflow: Str,
  native_job: Str,
) -> Result[Consumer, Error] {
  if !valid_consumer_name(name) {
    fail f"invalid consumer name: '{name}' (expected an artifact label of letters, digits, '.', '_' or '-')"
  }
  if !valid_repository(repository) {
    fail f"invalid consumer repository: '{repository}' (expected OWNER/NAME)"
  }
  if !valid_commit(commit) {
    fail f"invalid consumer commit: '{commit}' (expected a 40-hex commit or ref)"
  }
  if !valid_cargo_test_args(cargo_test_args) {
    fail f"invalid cargo test args: '{cargo_test_args}'"
  }
  if !valid_optional_text(native_workflow) or !valid_optional_text(native_job) {
    fail "invalid native workflow or job: control characters are not allowed"
  }
  let doctests_flag = if doctests.trim() == "" {
    false
  } else {
    parse_bool_flag("doctests input", doctests)?
  }
  let args = cargo_test_args.trim()
  Ok(Consumer(
    name: name,
    repository: repository,
    commit: commit,
    default_branch: "",
    native_workflow: native_workflow.trim(),
    native_job: native_job.trim(),
    native_command: f"cargo test {args}",
    cargo_test_args: args,
    doctests: doctests_flag,
  ))
}

## Resolves a consumer row from input overrides, or looks the name up in the pinned table.
export proc resolve_consumer(
  rows: List[Consumer],
  name: Str,
  repository: Str,
  commit: Str,
  cargo_test_args: Str,
  doctests: Str,
  native_workflow: Str,
  native_job: Str,
) -> Result[Consumer, Error] {
  if has_input_overrides(repository, commit, cargo_test_args, doctests, native_workflow, native_job) {
    return input_consumer(name, repository, commit, cargo_test_args, doctests, native_workflow, native_job)
  }
  let selected = select_consumers(rows, name)?
  if selected.len() != 1 {
    fail f"unknown or ambiguous consumer: {name}"
  }
  Ok(selected[0])
}

## Builds the GitHub Actions matrix entries for the selected consumers.
export proc matrix_entries(rows: List[Consumer], spec: Str) -> Result[List[MatrixEntry], Error] {
  let selected = select_consumers(rows, spec)?
  Ok([MatrixEntry(name: row.name, repository: row.repository, commit: row.commit) for row in selected])
}

## Appends `matrix=<json>` to the GitHub Actions step output file.
export proc prepare_matrix(rows: List[Consumer], spec: Str, output: Path) -> Result[Unit, Error] {
  let entries = matrix_entries(rows, spec)?
  let existing = if output.exists()? { output.read_text()? } else { "" }
  let line = "matrix=" + json.encode(entries)? + "\n"
  output.write(existing + line)?
  Ok(())
}

## Reads the pinned Rust toolchain channel from a consumer's rust-toolchain.toml.
export proc toolchain_channel(src: Path) -> Result[Str?, Error] {
  let path = fp"{src.display()}/rust-toolchain.toml"
  if !(path.is_file() ?? false) {
    return Ok(null)
  }
  let text = path.read_text()?
  for line in text.lines() {
    let trimmed = line.trim()
    if trimmed.starts_with("channel") {
      let parts = trimmed.split("=")
      if parts.len() >= 2 {
        return Ok(parts[1].trim().replace("\"", with: ""))
      }
    }
  }
  Ok(null)
}

## Searches PATH for an executable.
export proc which(program: Str) -> Result[Path?, Error] {
  let entries = env.path_entries("PATH")?
  for entry in entries {
    if entry.empty {
      continue
    }
    let candidate = fp"{entry.path.display()}/{program}"
    if candidate.is_file() ?? false {
      if candidate.executable() ?? false {
        return Ok(candidate)
      }
    }
  }
  Ok(null)
}

## Resolves cargo from the consumer's pinned toolchain, falling back to PATH.
export proc find_cargo(channel: Str?) -> Result[Str, Error] {
  if channel != null {
    let requested = channel ?? ""
    let rustup = which("rustup")?
    if let rustup_path = rustup {
      let argv: List[Str] = [rustup_path.display(), "which", "--toolchain", requested, "cargo"]
      let cmd = process.command_argv(rustup_path.display(), argv, timeout: time.seconds(60))
      let captured = process.capture(cmd, max_output: 1048576)?
      if (captured.status.exit_code() ?? -1) == 0 {
        let candidate = captured.stdout.utf8()?.trim()
        if candidate != "" and (fp"{candidate}".executable() ?? false) {
          return Ok(candidate)
        }
      }
    }
  }
  let cargo = which("cargo")?
  if let cargo_path = cargo {
    return Ok(cargo_path.display())
  }
  fail "cargo not found in PATH or rustup"
}

## Builds the isolated environment for the cross-build, with the pinned toolchain binaries first.
export proc build_env(cargo: Str, build_root: Path, zigcc: Str) -> Result[Map[Bytes], Error] {
  let base_path = env.get_or("PATH", DEFAULT_PATH)?
  let cargo_dir = fp"{cargo}".parent()
  let rustc = fp"{cargo_dir.display()}/rustc"
  let rustdoc = fp"{cargo_dir.display()}/rustdoc"
  var m: Map[Bytes] = {}
  m = m.set("PATH", bytes.from_text(f"{cargo_dir.display()}:{base_path}"))
  m = m.set("HOME", bytes.from_text(env.get_or("HOME", "/root")?))
  m = m.set("LANG", bytes.from_text("C.UTF-8"))
  m = m.set("RUSTC", bytes.from_text(rustc.display()))
  m = m.set("RUSTDOC", bytes.from_text(rustdoc.display()))
  m = m.set("RUSTC_WRAPPER", bytes.from_text(""))
  m = m.set("CARGO_BUILD_RUSTC_WRAPPER", bytes.from_text(""))
  m = m.set("RUSTC_WORKSPACE_WRAPPER", bytes.from_text(""))
  m = m.set("RUSTFLAGS", bytes.from_text("-C debuginfo=0"))
  m = m.set("MACOSX_DEPLOYMENT_TARGET", bytes.from_text("27.0"))
  m = m.set("CARGO_TARGET_AARCH64_APPLE_DARWIN_LINKER", bytes.from_text(zigcc))
  m = m.set("CC_aarch64_apple_darwin", bytes.from_text(zigcc))
  m = m.set("AR_aarch64_apple_darwin", bytes.from_text(env.get_or("AR_aarch64_apple_darwin", "/usr/bin/ar")?))
  m = m.set("CARGO_TARGET_DIR", bytes.from_text(f"{build_root.display()}/target"))
  m = m.set("CARGO_INCREMENTAL", bytes.from_text("0"))
  m = m.set("CARGO_TERM_COLOR", bytes.from_text("never"))
  m = m.set("ZIG", bytes.from_text(env.get_or("ZIG", "zig")?))
  for name in ["CARGO_HOME", "RUSTUP_HOME", "RUNNER_TEMP"] {
    if let Ok(value) = env.get(name) {
      m = m.set(name, bytes.from_text(value))
    }
  }
  Ok(m)
}

## Builds the cargo test --no-run command line with the consumer's locked arguments.
export pure build_command(cargo: Str, row: Consumer) -> List[Str] {
  var argv: List[Str] = [cargo, "test"]
  for arg in row.cargo_test_args.fields() {
    argv += [arg]
  }
  argv += [
    "--no-run",
    "--target",
    TARGET,
    "--message-format=json",
    "--config",
    "env.SDKROOT.value=''",
    "--config",
    "env.SDKROOT.relative=false",
  ]
  argv
}

## Builds the cargo test --doc command line used when doctests run in the guest.
export pure doctest_command(cargo: Str, row: Consumer) -> List[Str] {
  var argv: List[Str] = [cargo, "test"]
  for arg in row.cargo_test_args.fields() {
    argv += [arg]
  }
  argv += [
    "--doc",
    "--target",
    TARGET,
    "--no-fail-fast",
    "--config",
    "env.SDKROOT.value=''",
    "--config",
    "env.SDKROOT.relative=false",
  ]
  argv
}

## Builds the target runner script cargo invokes for each cross-compiled doctest executable.
export pure target_runner_script(
  case_dir: Str, launcher: Str, runtime_root: Str, timeout: Int
) -> Str {
  f"""#!/bin/sh
set -eu
exe=$1
shift
case "$exe" in
  /*) host_exe=$exe ;;
  *) host_exe=$(pwd -P)/$exe ;;
esac
if [ ! -f "$host_exe" ]; then
  echo "wq_target_runner: missing doctest executable: $host_exe" >&2
  exit 2
fi
case_dir='{case_dir}'
stage="\$case_dir/bin/wq_doctest.$$"
cp "$host_exe" "$stage"
chmod 755 "$stage"
guest_cwd="/Volumes/SystemRoot$(pwd -P)"
cd "\$case_dir"
exec env -i PATH='{DEFAULT_PATH}' HOME="\$case_dir/.home" TMPDIR="\$case_dir/.tmp" LANG=C.UTF-8 '{launcher}' run --runtime-root '{runtime_root}' --mode auto --timeout {timeout} --env "WQ_CWD=$guest_cwd" -- ./bin/wq_run "./bin/wq_doctest.$$" "$@"
"""
}

## Converts an artifact key into a filename-safe token.
export pure sanitize(name: Str) -> Str {
  var out = ""
  var last_dash = false
  for ch in name {
    if (ch >= "a" and ch <= "z") or (ch >= "A" and ch <= "Z") or (ch >= "0" and ch <= "9") or ch == "." or ch == "_" or ch == "-" {
      out = out + ch
      last_dash = false
    } else if out != "" and !last_dash {
      out = out + "-"
      last_dash = true
    }
  }
  if out.ends_with("-") {
    let n = out.count_chars()
    out = out[..n - 1]
  }
  if out == "" {
    "target"
  } else {
    out
  }
}

pure package_from_id(id: Str) -> Str {
  var tail = id
  if "#" in id {
    let parts = id.split("#")
    tail = parts[parts.len() - 1]
  }
  if "@" in tail {
    let parts = tail.split("@")
    tail = parts[0]
  }
  tail
}

proc manifest_package(manifest_path: Str) -> Result[Str, Error] {
  if manifest_path == "" {
    return Ok("")
  }
  if fp"{manifest_path}".is_file() ?? false {
    let text = fp"{manifest_path}".read_text()?
    for line in text.lines() {
      let trimmed = line.trim()
      if trimmed.starts_with("name =") or trimmed.starts_with("name=") {
        let parts = trimmed.split("=")
        if parts.len() >= 2 {
          return Ok(parts[1].trim().replace("\"", with: ""))
        }
      }
    }
  }
  Ok("")
}

pure cap_tail(text: Str, limit: Int) -> Str {
  let n = text.count_chars()
  if n <= limit {
    return text
  }
  text[n - limit..]
}

## Reads a Mach-O ARM64 executable header check.
export proc macho_arm64(path: Path) -> Result[Bool, Error] {
  if !(path.is_file() ?? false) {
    return Ok(false)
  }
  let raw = path.read_prefix(16)?
  if raw.len() < 16 {
    return Ok(false)
  }
  let magic = bytes.from_ints([207, 250, 237, 254])?
  let cpu = bytes.from_ints([12, 0, 0, 1])?
  let filetype = bytes.from_ints([2, 0, 0, 0])?
  Ok(raw.starts_with(magic) and raw.slice(4, 4) == cpu and raw.slice(12, 4) == filetype)
}

## Parses cargo's JSON message stream into test executables, binary executables and errors.
export proc parse_artifacts(stdout_text: Str, build_root: Path) -> Result[ParsedArtifacts, Error] {
  var tests: List[Artifact] = []
  var bins: List[Artifact] = []
  var errors: List[Str] = []
  var key_counts: Map[Int] = {}
  for line in stdout_text.lines() {
    let trimmed = line.trim()
    if !trimmed.starts_with("{") {
      continue
    }
    let decoded = json.decode(trimmed)
    if decoded is Err(_) {
      continue
    }
    let raw = decoded ?? ""
    let parsed = raw.require(CargoLine)
    if parsed is Err(_) {
      continue
    }
    let message = parsed ?? CargoLine(reason: "", executable: null, manifest_path: null, package_id: null, target: null, profile: null, message: null)
    let reason = message.reason ?? ""
    if reason == "compiler-message" {
      if let compiler = message.message {
        if (compiler.level ?? "") == "error" {
          errors += [cap_tail((compiler.rendered ?? "").trim(), 2000)]
        }
      }
      continue
    }
    if reason != "compiler-artifact" {
      continue
    }
    let executable_opt = message.executable
    if executable_opt == null {
      continue
    }
    let executable = executable_opt ?? ""
    let target_opt = message.target
    if target_opt == null {
      continue
    }
    let target = target_opt ?? TargetMsg(kind: null, name: null)
    let kinds: List[Str] = target.kind ?? []
    if ("custom-build" in kinds) or ("proc-macro" in kinds) {
      continue
    }
    let manifest_path = message.manifest_path ?? ""
    var pkg = manifest_package(manifest_path)?
    if pkg == "" {
      pkg = package_from_id(message.package_id ?? "")
    }
    let package_dir = if manifest_path == "" {
      f"{build_root.display()}/src"
    } else {
      fp"{manifest_path}".parent().display()
    }
    let target_name = target.name ?? "unknown"
    let executable_path = fp"{executable}"
    let relpath = executable_path.relative_to(build_root).display()
    if relpath.starts_with("/") {
      fail f"executable outside build root: {executable}"
    }
    var is_test = false
    if let profile = message.profile {
      is_test = profile.test ?? false
    }
    if is_test {
      let base_key = sanitize(f"{pkg}/{target_name}")
      let seen = key_counts.get(base_key) ?? 0
      let next = seen + 1
      key_counts = key_counts.set(base_key, next)
      let key = if next == 1 { base_key } else { f"{base_key}-{next}" }
      tests += [Artifact(
        package: pkg,
        target: target_name,
        kinds: kinds,
        relpath: relpath,
        path: executable,
        key: key,
        package_dir: package_dir,
      )]
    } else if "bin" in kinds {
      bins += [Artifact(
        package: pkg,
        target: target_name,
        kinds: kinds,
        relpath: relpath,
        path: executable,
        key: "",
        package_dir: package_dir,
      )]
    }
  }
  let sorted_tests = tests |> sort-by .key
  let sorted_bins = bins |> sort-by .target
  Ok(ParsedArtifacts(tests: sorted_tests, bins: sorted_bins, errors: errors))
}

## Parses libtest output lines and summaries.
export proc parse_libtest(stdout_text: Str) -> Result[LibtestResult, Error] {
  var tests: Map[Str] = {}
  var summaries: List[Summary] = []
  for line in stdout_text.lines() {
    if line.starts_with("test ") and (" ... " in line) {
      let parts = line.split(" ... ")
      if parts.len() == 2 {
        let head = parts[0].trim()
        let fields = head.fields()
        if fields.len() >= 2 {
          var name = fields[1..].join(" ")
          let panic_suffix = " - should panic"
          if name.ends_with(panic_suffix) {
            let n = name.count_chars()
            name = name[..n - panic_suffix.count_chars()]
          }
          let status = parts[1].trim()
          var outcome = "passed"
          if status.starts_with("FAILED") {
            outcome = "failed"
          } else if status.starts_with("ignored") {
            outcome = "ignored"
          }
          if name != "" {
            tests = tests.set(name, outcome)
          }
        }
      }
      continue
    }
    if SUMMARY_RE.matches(line) {
      let captures = SUMMARY_RE.captures(line)
      if captures.len() >= 7 {
        summaries += [Summary(
          result: captures[1],
          passed: captures[2].parse_int()?,
          failed: captures[3].parse_int()?,
          ignored: captures[4].parse_int()?,
          measured: captures[5].parse_int()?,
          filtered_out: captures[6].parse_int()?,
        )]
      }
    }
  }
  Ok(LibtestResult(tests: tests, summaries: summaries))
}

## True when a libtest output has at least one summary and every summary is fully ok.
export pure summaries_ok(summaries: List[Summary]) -> Bool {
  if summaries.len() == 0 {
    return false
  }
  for summary in summaries {
    if summary.result != "ok" or summary.failed != 0 {
      return false
    }
  }
  true
}

## True when one guest run is ok: libtest runs need a clean exit and all summaries ok.
export pure guest_run_ok(harness: Str, rc: Int, timed_out: Bool, summaries: List[Summary]) -> Bool {
  if harness != "libtest" {
    return true
  }
  if rc != 0 or timed_out {
    return false
  }
  summaries_ok(summaries)
}

## True when every libtest guest run exited cleanly and all of its summaries are ok.
export pure libtest_runs_ok(guest_runs: List[GuestRun]) -> Bool {
  for guest_run in guest_runs {
    if !guest_run_ok(guest_run.harness, guest_run.rc, guest_run.timed_out, guest_run.summaries) {
      return false
    }
  }
  true
}

## True when a custom harness exited cleanly.
export pure custom_run_ok(rc: Int, timed_out: Bool) -> Bool {
  rc == 0 and !timed_out
}

## True when every custom-harness guest run exited cleanly.
export pure custom_runs_ok(custom: List[CustomRun]) -> Bool {
  for item in custom {
    if !custom_run_ok(item.rc, item.timed_out) {
      return false
    }
  }
  true
}

## Returns the failed test ID recorded for a custom harness that exited nonzero or timed out.
export pure custom_harness_failed_ids(key: Str, rc: Int, timed_out: Bool) -> List[Str] {
  if rc != 0 or timed_out {
    return [f"{key}::custom-harness"]
  }
  []
}

## Counts test outcomes by status over the collected test map (libtest, doctest and custom IDs).
export pure counts_from_tests(tests: Map[Str]) -> Counts {
  var passed = 0
  var failed = 0
  var ignored = 0
  for {key: name, value: status} in tests {
    if status == "passed" {
      passed += 1
    } else if status == "failed" {
      failed += 1
    } else if status == "ignored" {
      ignored += 1
    }
  }
  Counts(passed: passed, failed: failed, ignored: ignored, total: tests.len())
}

## Final pass predicate: every harness class ok and no failed test ID.
export pure run_passed(
  libtest_ok: Bool, custom_ok: Bool, doctest_ok: Bool, failed_ids: List[Str]
) -> Bool {
  libtest_ok and custom_ok and doctest_ok and failed_ids.len() == 0
}

## Copies a source tree, excluding VCS metadata, build output and scratch directories.
export proc copy_source(src: Path, dest: Path) -> Result[Unit, Error] {
  if dest.exists(follow_symlinks: false)? {
    dest.remove()?
  }
  dest.mkdir(parents: true)?
  let cwd = fs.cwd()?
  let absolute_src = if src.display().starts_with("/") {
    src
  } else {
    fp"{cwd.display()}/{src.display()}"
  }
  let entries = fs.walk(absolute_src, gitignore: false, hidden: true)?
  for entry in entries {
    let rel = entry.path.relative_to(absolute_src)
    let rel_text = rel.display()
    if rel_text == "." or rel_text == "" {
      continue
    }
    var excluded = false
    for component in rel_text.split("/") {
      if component == ".git" or component == "target" or component == ".work" or component == ".cache" or component == "__pycache__" {
        excluded = true
      }
    }
    if excluded {
      continue
    }
    let destination = fp"{dest.display()}/{rel_text}"
    if entry.kind == "dir" {
      if !(destination.exists() ?? false) {
        destination.mkdir(parents: true)?
      }
    } else if entry.kind == "symlink" {
      let parent = destination.parent()
      if !(parent.exists() ?? false) {
        parent.mkdir(parents: true)?
      }
      if !(destination.exists(follow_symlinks: false) ?? false) {
        let link_target = entry.path.readlink()?
        destination.symlink(to: link_target)?
      }
    } else if entry.kind == "file" {
      let parent = destination.parent()
      if !(parent.exists() ?? false) {
        parent.mkdir(parents: true)?
      }
      let _ = fs.copy_file(entry.path, destination, overwrite: true)?
    }
  }
  Ok(())
}

## Builds the consumer's test executables for aarch64-apple-darwin.
export proc run_build(
  row: Consumer, root: Path, checkout: Path, build_root: Path, results_dir: Path
) -> Result[BuildOutcome, Error] {
  let src = fp"{build_root.display()}/src"
  copy_source(checkout, src)?
  let channel = toolchain_channel(src)?
  let cargo = find_cargo(channel)?
  let zigcc = fp"{root.display()}/toolchain/zigcc"
  if !(zigcc.is_file() ?? false) {
    fail f"missing pinned zigcc wrapper: {zigcc.display()}"
  }
  let env_map = build_env(cargo, build_root, zigcc.display())?
  let argv = build_command(cargo, row)
  let command = process.command_argv(cargo, argv, cwd: src, env: env_map, env_clear: true, timeout: time.seconds(2700))
  let started = time.monotonic()?
  let captured = process.capture(command, max_output: 134217728)
  let ending = time.monotonic()?
  var rc = 1
  var stdout = b""
  var stderr = b""
  match captured {
    Ok(result) => {
      rc = result.status.exit_code() ?? 1
      stdout = result.stdout
      stderr = result.stderr
    }
    Err(ProcessError.Timeout {..}) => {
      rc = 124
      stderr = bytes.from_text("cargo test --no-run timed out\n")
    }
    Err(error) => {
      fail f"cargo build capture failed: {error.message}"
    }
  }
  let duration_ms = (ending - started) / 1000000
  fp"{results_dir.display()}/build.jsonl".write(stdout)?
  fp"{results_dir.display()}/build.stderr".write(stderr)?
  let stdout_text = stdout.utf8()?
  let stderr_text = stderr.utf8()?
  let parsed = parse_artifacts(stdout_text, build_root)?
  var test_records: List[ArtifactRecord] = []
  for artifact in parsed.tests {
    test_records += [artifact_record(artifact)?]
  }
  var bin_records: List[ArtifactRecord] = []
  for artifact in parsed.bins {
    bin_records += [artifact_record(artifact)?]
  }
  var env_record: Map[Str] = {}
  for {key, value} in env_map {
    env_record = env_record.set(key, value.utf8()?)
  }
  let build = BuildRecord(
    argv: argv,
    env: env_record,
    toolchain_channel: channel,
    toolchain_cargo: cargo,
    rc: rc,
    duration_ms: duration_ms,
    stdout_sha256: hash.sha256(stdout).hex(),
    stderr_sha256: hash.sha256(stderr).hex(),
    stderr_tail: cap_tail(stderr_text, 4000),
    build_errors: parsed.errors,
    test_binaries: test_records,
    binaries: bin_records,
  )
  Ok(BuildOutcome(build: build, tests: parsed.tests, bins: parsed.bins))
}

proc artifact_record(artifact: Artifact) -> Result[ArtifactRecord, Error] {
  let path = fp"{artifact.path}"
  let metadata = path.metadata()?
  Ok(ArtifactRecord(
    key: artifact.key,
    package: artifact.package,
    target: artifact.target,
    size: metadata.size,
    sha256: hash.sha256(path)?.hex(),
    macho_arm64: macho_arm64(path)?,
  ))
}

pure pruned_env(case_dir: Path) -> Map[Bytes] {
  var m: Map[Bytes] = {}
  m = m.set("PATH", bytes.from_text(os_path_default()))
  m = m.set("HOME", bytes.from_text(f"{case_dir.display()}/.home"))
  m = m.set("TMPDIR", bytes.from_text(f"{case_dir.display()}/.tmp"))
  m = m.set("LANG", bytes.from_text("C.UTF-8"))
  m
}

pure os_path_default() -> Str {
  DEFAULT_PATH
}

const RUN_SHIM_SOURCE = r"""#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

int main(int argc, char **argv) {
  if (argc < 2) {
    fprintf(stderr, "wq_run: missing guest program\n");
    return 2;
  }
  char cwd[PATH_MAX];
  char exe[PATH_MAX * 2];
  if (getcwd(cwd, sizeof cwd) == NULL) {
    perror("wq_run: getcwd");
    return 2;
  }
  if (snprintf(exe, sizeof exe, "%s/%s", cwd, argv[1]) >= (int) sizeof exe) {
    fprintf(stderr, "wq_run: program path too long\n");
    return 2;
  }
  unlink("/private/tmp/wq");
  if (symlink("/Volumes/SystemRoot/tmp/wq", "/private/tmp/wq") != 0) {
    perror("wq_run: symlink /private/tmp/wq");
    return 2;
  }
  const char *wd = getenv("WQ_CWD");
  if (wd != NULL && wd[0] != '\0' && chdir(wd) != 0) {
    perror("wq_run: chdir WQ_CWD");
    return 2;
  }
  execv(exe, &argv[1]);
  perror("wq_run: exec");
  return 127;
}
"""

proc build_run_shim(case_dir: Path) -> Result[Path, Error] {
  let zig = which("zig")?
  if zig == null {
    fail "zig not found in PATH for the guest runner shim"
  }
  let zig_path = zig ?? p"/nonexistent-zig"
  let source = fp"{case_dir.display()}/wq_run.c"
  source.write(RUN_SHIM_SOURCE)?
  let shim = fp"{case_dir.display()}/bin/wq_run"
  let argv: List[Str] = [
    zig_path.display(),
    "cc",
    "-target",
    "aarch64-macos.27.0",
    "-O0",
    "-o",
    shim.display(),
    source.display(),
  ]
  let command = process.command_argv(zig_path.display(), argv, timeout: time.seconds(180))
  let captured = process.capture(command, max_output: 4194304)?
  let rc = captured.status.exit_code() ?? 1
  if rc != 0 {
    fail f"guest runner shim build failed rc={rc}: {(captured.stderr.decode_lossy()).trim()}"
  }
  shim.chmod(0o755)?
  Ok(shim)
}

proc run_guest_test(launcher: Path, runtime_root: Path, case_dir: Path, key: Str, package_cwd: Str, timeout: Int) -> Result[GuestOutcome, Error] {
  let argv: List[Str] = [
    launcher.display(),
    "run",
    "--runtime-root",
    runtime_root.display(),
    "--mode",
    "auto",
    "--timeout",
    f"{timeout}",
    "--env",
    f"WQ_CWD={package_cwd}",
    "--",
    "./bin/wq_run",
    f"./bin/{key}",
    "--test-threads=1",
  ]
  let command = process.command_argv(
    launcher.display(), argv, cwd: case_dir, env: pruned_env(case_dir), env_clear: true,
    timeout: time.seconds(timeout + 180),
  )
  let started = time.monotonic()?
  let captured = process.capture(command, max_output: 134217728)
  let ending = time.monotonic()?
  let duration_ms = (ending - started) / 1000000
  match captured {
    Ok(result) => Ok(GuestOutcome(
      rc: result.status.exit_code() ?? 1,
      stdout: result.stdout,
      stderr: result.stderr,
      timed_out: false,
      duration_ms: duration_ms,
      argv: argv,
    ))
    Err(ProcessError.Timeout {..}) => Ok(GuestOutcome(
      rc: 124,
      stdout: b"",
      stderr: b"guest run timed out\n",
      timed_out: true,
      duration_ms: duration_ms,
      argv: argv,
    ))
    Err(error) => fail f"macos27 run capture failed for {key}: {error.message}"
  }
}

proc write_target_runner(
  case_dir: Path, launcher: Path, runtime_root: Path, timeout: Int
) -> Result[Path, Error] {
  let path = fp"{case_dir.display()}/bin/wq_target_runner"
  path.write(target_runner_script(case_dir.display(), launcher.display(), runtime_root.display(), timeout))?
  path.chmod(0o755)?
  Ok(path)
}

proc run_doctests(
  row: Consumer,
  root: Path,
  build_root: Path,
  runner: Path,
) -> Result[GuestOutcome, Error] {
  let src = fp"{build_root.display()}/src"
  let channel = toolchain_channel(src)?
  let cargo = find_cargo(channel)?
  let zigcc = fp"{root.display()}/toolchain/zigcc"
  if !(zigcc.is_file() ?? false) {
    fail f"missing pinned zigcc wrapper: {zigcc.display()}"
  }
  var env_map = build_env(cargo, build_root, zigcc.display())?
  env_map = env_map.set("CARGO_TARGET_AARCH64_APPLE_DARWIN_RUNNER", bytes.from_text(runner.display()))
  let argv = doctest_command(cargo, row)
  let command = process.command_argv(cargo, argv, cwd: src, env: env_map, env_clear: true, timeout: time.seconds(2700))
  let started = time.monotonic()?
  let captured = process.capture(command, max_output: 134217728)
  let ending = time.monotonic()?
  let duration_ms = (ending - started) / 1000000
  match captured {
    Ok(result) => Ok(GuestOutcome(
      rc: result.status.exit_code() ?? 1,
      stdout: result.stdout,
      stderr: result.stderr,
      timed_out: false,
      duration_ms: duration_ms,
      argv: argv,
    ))
    Err(ProcessError.Timeout {..}) => Ok(GuestOutcome(
      rc: 124,
      stdout: b"",
      stderr: bytes.from_text("cargo test --doc timed out\n"),
      timed_out: true,
      duration_ms: duration_ms,
      argv: argv,
    ))
    Err(error) => fail f"cargo doctest capture failed: {error.message}"
  }
}

proc stage_case_binaries(case_dir: Path, tests: List[Artifact]) -> Result[Unit, Error] {
  let bin_dir = fp"{case_dir.display()}/bin"
  if !(bin_dir.exists() ?? false) {
    bin_dir.mkdir(parents: true)?
  }
  for artifact in tests {
    let dest = fp"{bin_dir.display()}/{artifact.key}"
    let _ = fs.copy_file(fp"{artifact.path}", dest, overwrite: true)?
    dest.chmod(0o755)?
  }
  Ok(())
}

proc write_result(results_dir: Path, doc: ResultDoc) -> Result[Unit, Error] {
  let json_path = fp"{results_dir.display()}/{doc.consumer}-result.json"
  json.write(json_path, doc, pretty: true)?
  let summary = f"consumer={doc.consumer} result={doc.result} passed={doc.counts.passed} failed={doc.counts.failed} ignored={doc.counts.ignored} total={doc.counts.total} commit={doc.commit}\n"
  fp"{results_dir.display()}/summary.txt".write(summary)?
  Ok(())
}

pure empty_counts() -> Counts {
  Counts(passed: 0, failed: 0, ignored: 0, total: 0)
}

## Runs the cross-build and guest tests for one consumer and writes its result artifact.
export proc qualify(
  row: Consumer, root: Path, checkout: Path, launcher: Path, runtime_root: Path, out_dir: Path, timeout: Int
) -> Result[Int, Error] {
  let results_dir = fp"{out_dir.display()}/{row.name}"
  if results_dir.exists(follow_symlinks: false)? {
    results_dir.remove()?
  }
  fp"{results_dir.display()}/logs".mkdir(parents: true)?
  let build_root = fp"{BASE_TMP}/{row.name}"
  if build_root.exists(follow_symlinks: false)? {
    build_root.remove()?
  }
  build_root.mkdir(parents: true)?
  let case_dir = fp"{BASE_TMP}/case/{row.name}"
  if case_dir.exists(follow_symlinks: false)? {
    case_dir.remove()?
  }
  fp"{case_dir.display()}/bin".mkdir(parents: true)?

  let build_outcome = run_build(row, root, checkout, build_root, results_dir)?
  let build = build_outcome.build
  let tests = build_outcome.tests
  let bins = build_outcome.bins

  let marker = fp"{runtime_root.display()}/.macos27/runtime-provenance.json"
  let provenance_sha = if marker.is_file() ?? false { hash.sha256(marker)?.hex() } else { "" }
  let generated = time.format(time.now(), "%Y-%m-%dT%H:%M:%SZ", utc: true) ?? ""
  let native = NativeRef(workflow: row.native_workflow, job: row.native_job, command: row.native_command)
  let execution = Execution(
    launcher: launcher.display(),
    runtime_root: runtime_root.display(),
    mode: "auto (unprivileged runtime selects nonroot)",
    build_root: build_root.display(),
    case_dir: case_dir.display(),
    case_dir_rule: "case_dir holds staged binaries; each test runs with cwd=package manifest directory via WQ_CWD",
    guest_path_import: GUEST_HOST_ROOT + build_root.display(),
    runtime_provenance_sha256: provenance_sha,
  )
  var guest_runs: List[GuestRun] = []
  var tests_map: Map[Str] = {}
  var custom: List[CustomRun] = []
  var failed_ids: List[Str] = []

  if build.rc != 0 or tests.len() == 0 {
    let reason = if build.rc != 0 { "cross-build failed" } else { "no test executables produced" }
    let doc = ResultDoc(
      schema: SCHEMA,
      consumer: row.name,
      repository: row.repository,
      commit: row.commit,
      default_branch: row.default_branch,
      generated_at: generated,
      native_reference: native,
      execution: execution,
      build: build,
      guest_runs: [],
      tests: {},
      counts: empty_counts(),
      custom_harnesses: [],
      failed_ids: [],
      doctests: row.doctests,
      result: "fail",
      error: reason,
    )
    write_result(results_dir, doc)?
    print f"qualification: {row.name} result=fail passed=0 failed=0 ignored=0 binaries=0 custom=0"
    return Ok(1)
  }

  let _ = build_run_shim(case_dir)?
  stage_case_binaries(case_dir, tests)?

  for artifact in tests {
    let package_cwd = GUEST_HOST_ROOT + artifact.package_dir
    let outcome = run_guest_test(launcher, runtime_root, case_dir, artifact.key, package_cwd, timeout)?
    let stdout = outcome.stdout
    let stderr = outcome.stderr
    let logs = fp"{results_dir.display()}/logs"
    fp"{logs.display()}/{artifact.key}.stdout".write(stdout)?
    fp"{logs.display()}/{artifact.key}.stderr".write(stderr)?
    let stdout_text = stdout.utf8()?
    let stderr_text = stderr.utf8()?
    let parsed = parse_libtest(stdout_text)?
    for {key: test_name, value: status} in parsed.tests {
      let full = f"{artifact.key}::{test_name}"
      tests_map = tests_map.set(full, status)
      if status == "failed" and !(full in failed_ids) {
        failed_ids += [full]
      }
    }
    let is_libtest = parsed.tests.len() > 0 or parsed.summaries.len() > 0
    let harness = if is_libtest { "libtest" } else { "custom" }
    if harness == "custom" {
      for failed_id in custom_harness_failed_ids(artifact.key, outcome.rc, outcome.timed_out) {
        if !(failed_id in failed_ids) {
          failed_ids += [failed_id]
        }
      }
      custom += [CustomRun(key: artifact.key, rc: outcome.rc, timed_out: outcome.timed_out)]
    }
    let show_failure = outcome.rc != 0 or outcome.timed_out
    guest_runs += [GuestRun(
      key: artifact.key,
      cwd: package_cwd,
      harness: harness,
      rc: outcome.rc,
      timed_out: outcome.timed_out,
      duration_ms: outcome.duration_ms,
      stdout_sha256: hash.sha256(stdout).hex(),
      stderr_sha256: hash.sha256(stderr).hex(),
      stdout_bytes: stdout.len(),
      stderr_bytes: stderr.len(),
      summaries: parsed.summaries,
      stdout_tail: if show_failure { cap_tail(stdout_text, 4000) } else { "" },
      stderr_tail: if show_failure { cap_tail(stderr_text, 4000) } else { "" },
      argv: outcome.argv,
    )]
  }

  var doctest_ok = true
  if row.doctests {
    let runner = write_target_runner(case_dir, launcher, runtime_root, timeout)?
    let outcome = run_doctests(row, root, build_root, runner)?
    let stdout = outcome.stdout
    let stderr = outcome.stderr
    let logs = fp"{results_dir.display()}/logs"
    fp"{logs.display()}/doctests.stdout".write(stdout)?
    fp"{logs.display()}/doctests.stderr".write(stderr)?
    let stdout_text = stdout.utf8()?
    let stderr_text = stderr.utf8()?
    let parsed = parse_libtest(stdout_text)?
    for {key: test_name, value: status} in parsed.tests {
      let full = f"doctests::{test_name}"
      tests_map = tests_map.set(full, status)
      if status == "failed" and !(full in failed_ids) {
        failed_ids += [full]
      }
    }
    let is_libtest = parsed.tests.len() > 0 or parsed.summaries.len() > 0
    let harness = if is_libtest { "libtest" } else { "custom" }
    if outcome.rc != 0 or outcome.timed_out {
      doctest_ok = false
    }
    let show_failure = outcome.rc != 0 or outcome.timed_out
    guest_runs += [GuestRun(
      key: "doctests",
      cwd: GUEST_HOST_ROOT + f"{build_root.display()}/src",
      harness: harness,
      rc: outcome.rc,
      timed_out: outcome.timed_out,
      duration_ms: outcome.duration_ms,
      stdout_sha256: hash.sha256(stdout).hex(),
      stderr_sha256: hash.sha256(stderr).hex(),
      stdout_bytes: stdout.len(),
      stderr_bytes: stderr.len(),
      summaries: parsed.summaries,
      stdout_tail: if show_failure { cap_tail(stdout_text, 4000) } else { "" },
      stderr_tail: if show_failure { cap_tail(stderr_text, 4000) } else { "" },
      argv: outcome.argv,
    )]
  }

  let counts = counts_from_tests(tests_map)
  let libtest_ok = libtest_runs_ok(guest_runs)
  let custom_ok = custom_runs_ok(custom)
  let passed_run = run_passed(libtest_ok, custom_ok, doctest_ok, failed_ids)
  let result = if passed_run { "pass" } else { "fail" }
  let doc = ResultDoc(
    schema: SCHEMA,
    consumer: row.name,
    repository: row.repository,
    commit: row.commit,
    default_branch: row.default_branch,
    generated_at: generated,
    native_reference: native,
    execution: execution,
    build: build,
    guest_runs: guest_runs,
    tests: tests_map,
    counts: counts,
    custom_harnesses: custom,
    failed_ids: failed_ids |> sort(),
    doctests: row.doctests,
    result: result,
    error: "",
  )
  write_result(results_dir, doc)?
  print f"qualification: {row.name} result={result} passed={counts.passed} failed={counts.failed} ignored={counts.ignored} binaries={guest_runs.len()} custom={custom.len()}"
  if passed_run {
    Ok(0)
  } else {
    Ok(1)
  }
}

## Installs the repository's pinned Zig and Rust cross toolchain.
export proc setup_toolchain(root: Path) -> Result[Unit, Error] {
  let script = fp"{root.display()}/toolchain/setup_cross.sh"
  if !(script.is_file() ?? false) {
    fail f"missing cross toolchain setup script: {script.display()}"
  }
  let argv: List[Str] = ["sh", "toolchain/setup_cross.sh"]
  let command = process.command_argv("sh", argv, cwd: root, timeout: time.seconds(1200))
  let captured = process.capture(command, max_output: 4194304)?
  let rc = captured.status.exit_code() ?? 1
  let output = captured.stdout.decode_lossy()
  let errors = captured.stderr.decode_lossy()
  if output != "" {
    print $output.trim_end()
  }
  if errors != "" {
    eprint $errors.trim_end()
  }
  if rc != 0 {
    fail f"toolchain/setup_cross.sh failed rc={rc}"
  }
  Ok(())
}

## Creates the host /Volumes/SystemRoot -> / bridge used by the guest host-root view.
export proc ensure_host_bridge() -> Result[Unit, Error] {
  let mkdir_argv: List[Str] = ["sudo", "-n", "mkdir", "-p", "/Volumes"]
  let mkdir_cmd = process.command_argv("sudo", mkdir_argv, timeout: time.seconds(60))
  let mkdir_result = process.capture(mkdir_cmd, max_output: 1048576)?
  let mkdir_rc = mkdir_result.status.exit_code() ?? 1
  if mkdir_rc != 0 {
    fail f"sudo -n mkdir -p /Volumes failed rc={mkdir_rc}: {(mkdir_result.stderr.decode_lossy()).trim()}"
  }
  let link_argv: List[Str] = ["sudo", "-n", "ln", "-sfn", "/", "/Volumes/SystemRoot"]
  let link_cmd = process.command_argv("sudo", link_argv, timeout: time.seconds(60))
  let link_result = process.capture(link_cmd, max_output: 1048576)?
  let link_rc = link_result.status.exit_code() ?? 1
  if link_rc != 0 {
    fail f"sudo -n ln -sfn / /Volumes/SystemRoot failed rc={link_rc}: {(link_result.stderr.decode_lossy()).trim()}"
  }
  Ok(())
}

## Resolves a path argument from CLI or environment with a fallback.
export pure resolve_path(cli: Str, env_value: Str, fallback: Str) -> Str {
  if cli != "" {
    return cli
  }
  if env_value != "" {
    return env_value
  }
  fallback
}
