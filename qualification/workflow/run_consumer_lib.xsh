##! Library for qualifying one fleet CLI consumer on the emulated macOS runtime.
##!
##! Reads qualification/workflow/consumers.tsv, cross-builds the pinned consumer's
##! test executables for aarch64-apple-darwin with the repository's pinned Zig/Rust
##! toolchain, imports the source tree and executables at the same /tmp path inside
##! the Darling prefix, and runs every test executable through `macos27 run`.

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
}

type MatrixEntry = {name: Str, repository: Str, commit: Str}

type Artifact = {
  package: Str,
  target: Str,
  kinds: List[Str],
  relpath: Str,
  path: Str,
  key: Str,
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
}

type CustomRun = {key: Str, rc: Int, timed_out: Bool}

type NativeRef = {workflow: Str, job: Str, command: Str}

type Execution = {
  launcher: Str,
  runtime_root: Str,
  mode: Str,
  build_root: Str,
  case_dir: Str,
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
    if fields.len() != 8 {
      fail f"{path.display()} row has {fields.len()} fields, expected 8"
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
  var m: Map[Bytes] = {}
  m = m.set("PATH", bytes.from_text(f"{cargo_dir.display()}:{base_path}"))
  m = m.set("HOME", bytes.from_text(env.get_or("HOME", "/root")?))
  m = m.set("LANG", bytes.from_text("C.UTF-8"))
  m = m.set("RUSTC", bytes.from_text(rustc.display()))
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
      )]
    } else if "bin" in kinds {
      bins += [Artifact(
        package: pkg,
        target: target_name,
        kinds: kinds,
        relpath: relpath,
        path: executable,
        key: "",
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

## Copies a source tree, excluding VCS metadata, build output and scratch directories.
export proc copy_source(src: Path, dest: Path) -> Result[Unit, Error] {
  if dest.exists(follow_symlinks: false)? {
    dest.remove()?
  }
  dest.mkdir(parents: true)?
  let entries = fs.walk(src, gitignore: false, hidden: true)?
  for entry in entries {
    let rel = entry.path.relative_to(src)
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

proc create_prefix(runtime_root: Path, case_dir: Path) -> Result[Path, Error] {
  let runtime = fp"{runtime_root.display()}/bin/darling"
  if !(runtime.is_file() ?? false) or !(runtime.executable() ?? false) {
    fail f"runtime launcher missing: {runtime.display()}"
  }
  let home = fp"{case_dir.display()}/.home"
  if !(home.exists() ?? false) {
    home.mkdir(parents: true)?
  }
  let tmp = fp"{case_dir.display()}/.tmp"
  if !(tmp.exists() ?? false) {
    tmp.mkdir(parents: true)?
  }
  var env_map = pruned_env(case_dir).set("DARLING_NONROOT", bytes.from_text("1"))
  let argv: List[Str] = [runtime.display(), "prefix", "create"]
  let command = process.command_argv(runtime.display(), argv, cwd: case_dir, env: env_map, env_clear: true, timeout: time.seconds(120))
  let captured = process.capture(command, max_output: 4194304)?
  let rc = captured.status.exit_code() ?? 1
  if rc != 0 {
    fail f"darling prefix create failed rc={rc} stderr={(captured.stderr.decode_lossy()).trim()}"
  }
  let prefix = fp"{case_dir.display()}/.home/.darling"
  if !(prefix.is_dir() ?? false) {
    fail f"prefix create did not create {prefix.display()}"
  }
  Ok(prefix)
}

proc warmup_prefix(launcher: Path, runtime_root: Path, case_dir: Path) -> Result[Unit, Error] {
  # The first guest execution copies the 1.8 GiB Darling image into the fresh
  # prefix, replacing the prefix tree; run one trivial guest before staging the
  # source tree and executables under <prefix>/private/tmp.
  let zig = which("zig")?
  if zig == null {
    fail "zig not found in PATH for the prefix warm-up probe"
  }
  let zig_path = zig ?? p"/nonexistent-zig"
  let source = fp"{case_dir.display()}/warmup.c"
  source.write("#include <stdio.h>\nint main(void) { puts(\"wq_warmup\"); return 0; }\n")?
  let probe = fp"{case_dir.display()}/bin/wq_warmup"
  let build_argv: List[Str] = [
    zig_path.display(),
    "cc",
    "-target",
    "aarch64-macos.27.0",
    "-O0",
    "-o",
    probe.display(),
    source.display(),
  ]
  let build_cmd = process.command_argv(zig_path.display(), build_argv, cwd: case_dir, timeout: time.seconds(180))
  let build_result = process.capture(build_cmd, max_output: 4194304)?
  let build_rc = build_result.status.exit_code() ?? 1
  if build_rc != 0 {
    fail f"warm-up probe build failed rc={build_rc}: {(build_result.stderr.decode_lossy()).trim()}"
  }
  probe.chmod(0o755)?
  let run_argv: List[Str] = [
    launcher.display(),
    "run",
    "--runtime-root",
    runtime_root.display(),
    "--mode",
    "auto",
    "--timeout",
    "180",
    "--",
    "./bin/wq_warmup",
  ]
  let run_cmd = process.command_argv(
    launcher.display(), run_argv, cwd: case_dir, env: pruned_env(case_dir), env_clear: true,
    timeout: time.seconds(360),
  )
  let run_result = process.capture(run_cmd, max_output: 4194304)?
  let run_rc = run_result.status.exit_code() ?? 1
  if run_rc != 0 {
    fail f"prefix warm-up run failed rc={run_rc}: {(run_result.stderr.decode_lossy()).trim()}"
  }
  Ok(())
}

proc stage_guest_tree(build_root: Path, prefix: Path, consumer: Str) -> Result[Path, Error] {
  let dest_root = fp"{prefix.display()}/private/tmp/wq/{consumer}"
  if dest_root.exists(follow_symlinks: false)? {
    dest_root.remove()?
  }
  dest_root.mkdir(parents: true)?
  copy_source(fp"{build_root.display()}/src", fp"{dest_root.display()}/src")?
  Ok(dest_root)
}

proc stage_artifact(dest_root: Path, artifact: Artifact) -> Result[Path, Error] {
  let dest = fp"{dest_root.display()}/{artifact.relpath}"
  let parent = dest.parent()
  if !(parent.exists() ?? false) {
    parent.mkdir(parents: true)?
  }
  let _ = fs.copy_file(fp"{artifact.path}", dest, overwrite: true)?
  dest.chmod(0o755)?
  Ok(dest)
}

proc run_guest_test(launcher: Path, runtime_root: Path, case_dir: Path, key: Str, timeout: Int) -> Result[GuestOutcome, Error] {
  let argv: List[Str] = [
    launcher.display(),
    "run",
    "--runtime-root",
    runtime_root.display(),
    "--mode",
    "auto",
    "--timeout",
    f"{timeout}",
    "--",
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
      result: "fail",
      error: reason,
    )
    write_result(results_dir, doc)?
    print f"qualification: {row.name} result=fail passed=0 failed=0 ignored=0 binaries=0 custom=0"
    return Ok(1)
  }

  let prefix = create_prefix(runtime_root, case_dir)?
  warmup_prefix(launcher, runtime_root, case_dir)?
  let dest_root = stage_guest_tree(build_root, prefix, row.name)?
  for artifact in bins {
    let _ = stage_artifact(dest_root, artifact)?
  }
  for artifact in tests {
    let staged = fp"{case_dir.display()}/bin/{artifact.key}"
    let _ = fs.copy_file(fp"{artifact.path}", staged, overwrite: true)?
    staged.chmod(0o755)?
    let _ = stage_artifact(dest_root, artifact)?
  }

  for artifact in tests {
    let outcome = run_guest_test(launcher, runtime_root, case_dir, artifact.key, timeout)?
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
      let custom_failed = outcome.rc != 0 or outcome.timed_out
      if custom_failed and !((artifact.key + "::custom-harness") in failed_ids) {
        failed_ids += [artifact.key + "::custom-harness"]
      }
      custom += [CustomRun(key: artifact.key, rc: outcome.rc, timed_out: outcome.timed_out)]
    }
    let show_failure = outcome.rc != 0 or outcome.timed_out
    guest_runs += [GuestRun(
      key: artifact.key,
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
    )]
  }

  var passed = 0
  var failed = 0
  var ignored = 0
  for {key: name, value: status} in tests_map {
    if status == "passed" {
      passed += 1
    } else if status == "failed" {
      failed += 1
    } else if status == "ignored" {
      ignored += 1
    }
  }
  let counts = Counts(passed: passed, failed: failed, ignored: ignored, total: tests_map.len())

  var libtest_ok = true
  for guest_run in guest_runs {
    if guest_run.harness == "libtest" {
      if guest_run.rc != 0 or guest_run.timed_out {
        libtest_ok = false
      } else if guest_run.summaries.len() == 0 {
        libtest_ok = false
      } else {
        let last = guest_run.summaries[guest_run.summaries.len() - 1]
        if last.failed != 0 {
          libtest_ok = false
        }
      }
    }
  }
  var custom_ok = true
  for item in custom {
    if item.rc != 0 or item.timed_out {
      custom_ok = false
    }
  }
  let passed_run = libtest_ok and custom_ok and failed_ids.len() == 0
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
