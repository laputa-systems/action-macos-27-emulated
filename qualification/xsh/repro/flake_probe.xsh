##! Repeated targeted probes for the F4 rotating flake class (lane F4-14).
##!
##! Each probe reproduces one flaky-class member under the frozen suite's guest
##! execution contract (same source staging, guest shim and loader invocation as
##! qualification/xsh/scripts/run_suite.py) but selects a single test ID and
##! repeats it. Every attempt records the guest rc, duration, per-test outcomes,
##! failed IDs and failure blocks, and keeps complete guest stdout/stderr under
##! <out>/<probe>/.
##!
##! Subcommands:
##!   install-runtime  install the fork runtime artifact named by FORK_RUN_ID/FORK_SHA
##!   setup            install the pinned cross toolchain and the guest host-root bridge
##!   build            stage and build the XSH verification products
##!   run              run the selected probes
##!
##! Usage:
##!   sh tools/xsh-run aarch64-unknown-linux-musl tools/xsh-runtime.lock \
##!     qualification/xsh/repro/flake_probe.xsh run --probes all --out-dir .work/tmp/flake-probe

const GUEST_ROOT = "/Volumes/SystemRoot"
const SRC_ROOT = "/tmp/f4-01/xsh-src"
const PRODUCTS = "/tmp/f4-01/xsh-src/target/aarch64-apple-darwin/verification"
const ARTIFACTS = "/tmp/f4-01/artifacts.jsonl"
const CASE_ROOT = "/tmp/f4-01/runs"
const SHIM_DIR = "/tmp/f4-01/bin"

type Context = {
  runtime_root: Str,
  out_dir: Path,
  zigcc: Str,
  sampler: Path,
  repeat_override: Int,
  timeout_override: Int,
  load_sample: Bool,
}

type RunPlan = {ctx: Context, selection: Str}
type Capture = {rc: Int, stdout: Str, stderr: Str, elapsed_ms: Int, timed_out: Bool}

type ProbeSpec = {
  name: Str,
  kind: Str,
  repeat: Int,
  timeout: Int,
  package: Str,
  target_kind: Str,
  target: Str,
  args: List[Str],
  ids: List[Str],
  jobs: Int,
  per_test_timeout: Str,
  source: Str,
  sampled: Bool,
  parallel: Int,
}

type OutcomeRow = {id: Str, outcome: Str}
type Block = {name: Str, text: Str}
type LoadLane = {
  lane: Int,
  rc: Int,
  failed: List[Str],
  summary: List[Str],
  outcomes: List[OutcomeRow],
  blocks: List[Block],
  stderr_tail: Str,
}
type Attempt = {
  attempt: Int,
  rc: Int,
  timed_out: Bool,
  duration_ms: Int,
  failed: List[Str],
  summary: List[Str],
  outcomes: List[OutcomeRow],
  blocks: List[Block],
  stderr_tail: Str,
  output: Str,
  lanes: List[LoadLane],
}
type ProbeResult = {probe: Str, attempts: List[Attempt]}

type EventRecord = {event: Str?, case_id: Str?, outcome: Str?}
type ArtifactTarget = {kind: List[Str]?, name: Str?}
type ArtifactMessage = {
  reason: Str?,
  executable: Str?,
  package_id: Str?,
  target: ArtifactTarget?,
  manifest_path: Str?,
}

pure guest_path(path: Path) -> Str {
  GUEST_ROOT + path.display()
}

pure list_join(items: List[Str], separator: Str) -> Str {
  items.join(separator)
}

pure cap_text(text: Str, limit: Int) -> Str {
  let n = text.count_chars()
  if n <= limit {
    return text
  }
  let half = limit / 2
  text[..half] + "\n...[trimmed]...\n" + text[n - half..]
}

pure trim_block(text: Str) -> Str {
  cap_text(text, 8000)
}

proc read_optional(path: Path) -> Str {
  if let Ok(text) = path.read_text() {
    return text
  }
  ""
}

proc loader_cmd(ctx: Context, case_dir: Path, timeout: Int, guest_argv: List[Str]) -> List[Str] {
  var cmd: List[Str] = [
    "python3",
    "runtime/loader/loader.py",
    "--runtime-root",
    ctx.runtime_root,
    "--case-dir",
    case_dir.display(),
    "--timeout",
    f"{timeout}",
    "--mode",
    "nonroot",
    "--env",
    "XSH_CODEGEN=llvm",
    "--env",
    "XSH_DEV_LINKER=system",
    "--env",
    "SSL_CERT_FILE=/etc/ssl/cert.pem",
    "--",
  ]
  for arg in guest_argv {
    cmd += [arg]
  }
  cmd
}

proc invoke_loader(cmd: List[Str], case_dir: Path) -> Result[Capture, Error] {
  let home = fp"{case_dir}/.home".display()
  let tmp = fp"{case_dir}/.tmp".display()
  let t0 = time.monotonic()?
  let captured = env ({HOME: home, TMPDIR: tmp, LANG: "C.UTF-8"}) {
    run.capture --text @cmd
  }?
  let t1 = time.monotonic()?
  let rc = captured.status.exit_code() ?? -1
  Ok(Capture(
    rc: rc,
    stdout: captured.stdout,
    stderr: captured.stderr,
    elapsed_ms: (t1 - t0) / 1000000,
    timed_out: "guest timed out after" in captured.stderr,
  ))
}

proc prepare_case(short: Str) -> Result[Path, Error] {
  let dir = fp"{CASE_ROOT}/{short}"
  dir.remove()?
  fp"{dir}/bin".mkdir()?
  fp"{dir}/.home".mkdir()?
  fp"{dir}/.tmp".mkdir()?
  Ok(dir)
}

proc install_guest_shim(ctx: Context) -> Result[Path, Error] {
  let out = fp"{SHIM_DIR}/f401_shim"
  fp"{SHIM_DIR}".mkdir()?
  if !(out.exists() ?? false) {
    var cmd: List[Str] = [
      ctx.zigcc,
      "-O1",
      "-Wall",
      "-o",
      out.display(),
      "qualification/xsh/scripts/guest_shim.c",
    ]
    run @cmd
  }
  Ok(out)
}

proc stage_shim(ctx: Context, case_dir: Path) -> Result[Path, Error] {
  let shim = install_guest_shim(ctx)?
  let dest = fp"{case_dir}/bin/f401_shim"
  let _ = fs.copy_file(shim, dest, overwrite: true, mode: 0o755)?
  Ok(dest)
}

proc build_guest_probe(ctx: Context, source: Str) -> Result[Path, Error] {
  let stem = source.replace(".c", with: "")
  let out = fp"{SHIM_DIR}/{stem}"
  fp"{SHIM_DIR}".mkdir()?
  var cmd: List[Str] = [
    ctx.zigcc,
    "-O1",
    "-Wall",
    "-o",
    out.display(),
    f"qualification/xsh/repro/{source}",
  ]
  run @cmd
  Ok(out)
}

proc build_host_sampler(ctx: Context) -> Result[Path, Error] {
  let out = fp"{SHIM_DIR}/host_sampler"
  fp"{SHIM_DIR}".mkdir()?
  var cmd: List[Str] = [
    "zig",
    "cc",
    "-O2",
    "-Wall",
    "-o",
    out.display(),
    "qualification/xsh/repro/host_sampler.c",
  ]
  run @cmd
  Ok(out)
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

proc manifest_package(manifest_path: Str) -> Str {
  if manifest_path == "" {
    return ""
  }
  if let Ok(text) = fp"{manifest_path}".read_text() {
    for line in text.lines() {
      let trimmed = line.trim()
      if trimmed.starts_with("name =") or trimmed.starts_with("name=") {
        let parts = trimmed.split("=")
        if parts.len() >= 2 {
          return parts[1].trim().replace("\"", with: "")
        }
      }
    }
  }
  ""
}

proc resolve_binary(package: Str, kind: Str, target: Str) -> Result[Str, Error] {
  let text = fp"{ARTIFACTS}".read_text()?
  var found: Str? = null
  for line in text.lines() {
    let trimmed = line.trim()
    if "\"executable\":\"" in trimmed or "\"executable\": \"" in trimmed {
      if let Ok(raw) = json.decode(trimmed) {
        if let Ok(msg) = raw.require(ArtifactMessage) {
          let executable = msg.executable ?? ""
          if (msg.reason ?? "") != "compiler-artifact" or executable == "" {
            continue
          }
          if let t = msg.target {
            let kinds = t.kind ?? []
            var resolved_kind = "other"
            if "lib" in kinds {
              resolved_kind = "lib"
            } else if "bin" in kinds {
              resolved_kind = "bin"
            } else if "test" in kinds {
              resolved_kind = "test"
            } else if kinds.len() > 0 {
              resolved_kind = kinds[0]
            }
            let target_name = t.name ?? ""
            var pkg = manifest_package(msg.manifest_path ?? "")
            if pkg == "" {
              pkg = package_from_id(msg.package_id ?? "")
            }
            if pkg == "" {
              pkg = target_name
            }
            let key = if resolved_kind == "lib" { pkg } else { target_name }
            if pkg == package and resolved_kind == kind and key == target {
              # Cargo reports a unit more than once while it finishes; the
              # last compiler-artifact for it is the final executable.
              found = executable
            }
          }
        }
      }
    }
  }
  if let executable = found {
    return Ok(executable)
  }
  fail f"no built executable for {package} {kind} {target}"
}

proc test_line_summary(text: Str) -> List[Str] {
  var lines: List[Str] = []
  for line in text.lines() {
    if line.starts_with("test result:") or line.starts_with("running ") {
      lines += [line.trim()]
    }
  }
  lines
}

proc parse_libtest(text: Str, key: Str) -> List[OutcomeRow] {
  var rows: List[OutcomeRow] = []
  for line in text.lines() {
    if line.starts_with("test ") and " ... " in line {
      let parts = line.split(" ... ")
      if parts.len() == 2 {
        let head = parts[0].trim()
        let fields = head.fields()
        var name = ""
        if fields.len() >= 2 {
          name = fields[1..].join(" ")
        }
        let status = parts[1].trim()
        var outcome = "passed"
        if status.starts_with("FAILED") {
          outcome = "failed"
        } else if status.starts_with("ignored") {
          outcome = "skipped"
        }
        if name != "" {
          rows += [OutcomeRow(id: f"{key}::{name}", outcome: outcome)]
        }
      }
    }
  }
  rows
}

proc extract_blocks(text: Str, suffix: Str) -> List[Block] {
  var blocks: List[Block] = []
  var name: Str? = null
  var buffer: List[Str] = []
  for line in text.lines() {
    let trimmed = line.trim()
    let is_header = trimmed.starts_with("---- ") and trimmed.ends_with(suffix)
    let is_end = trimmed == "failures:" or trimmed.starts_with("test result:")
    if is_header or is_end {
      if name != null {
        blocks += [Block(name: name ?? "", text: trim_block(buffer.join("\n")))]
        name = null
        buffer = []
      }
      if is_header {
        let rest = trimmed[5..]
        let cut = rest.count_chars() - suffix.count_chars()
        name = rest[..cut].trim()
      }
    } else if name != null {
      buffer += [line]
    }
  }
  if name != null {
    blocks += [Block(name: name ?? "", text: trim_block(buffer.join("\n")))]
  }
  blocks
}

proc read_outcomes(events: Path) -> List[OutcomeRow] {
  var rows: List[OutcomeRow] = []
  if !(events.exists() ?? false) {
    return rows
  }
  let text = events.read_text() ?? ""
  for line in text.lines() {
    let trimmed = line.trim()
    continue when trimmed == ""
    if let Ok(raw) = json.decode(trimmed) {
      if let Ok(event) = raw.require(EventRecord) {
        if (event.event ?? "") == "case_finished" {
          rows += [OutcomeRow(id: event.case_id ?? "?", outcome: event.outcome ?? "?")]
        }
      }
    }
  }
  rows
}

proc write_attempt_files(probe_dir: Path, label: Str, out: Str, err: Str) -> Result[Unit, Error] {
  fp"{probe_dir}/{label}-stdout.txt".write(cap_text(out, 8388608))?
  fp"{probe_dir}/{label}-stderr.txt".write(cap_text(err, 1048576))?
  Ok(())
}

proc failed_rows(outcomes: List[OutcomeRow]) -> List[Str] {
  [row.id for row in outcomes if row.outcome != "passed"]
}

proc check_failed(rows: List[Str]) -> List[Str] {
  [id for id in rows if !id.starts_with("running ")]
}

proc save_results(probe_dir: Path, name: Str, attempts: List[Attempt]) -> Result[Unit, Error] {
  let payload = ProbeResult(probe: name, attempts: attempts)
  fp"{probe_dir}/results.json".write(json.encode(payload)? + "\n")?
  Ok(())
}

proc effective_repeat(ctx: Context, spec: ProbeSpec) -> Int {
  if ctx.repeat_override > 0 {
    return ctx.repeat_override
  }
  spec.repeat
}

proc effective_timeout(ctx: Context, spec: ProbeSpec) -> Int {
  if ctx.timeout_override > 0 {
    return ctx.timeout_override
  }
  spec.timeout
}

proc run_libtest(ctx: Context, spec: ProbeSpec, probe_dir: Path) -> Result[Unit, Error] {
  let executable = resolve_binary(spec.package, spec.target_kind, spec.target)?
  print f"{spec.name} binary={executable}"
  let repeat = effective_repeat(ctx, spec)
  let timeout = effective_timeout(ctx, spec)
  var attempts: List[Attempt] = []
  var index = 0
  while index < repeat {
    let case_dir = prepare_case(f"fp-{spec.name}-{index}")?
    let _ = stage_shim(ctx, case_dir)?
    let staged = fp"{case_dir}/bin/{spec.target}"
    let _ = fs.copy_file(fp"{executable}", staged, overwrite: true, mode: 0o755)?
    var guest_argv: List[Str] = ["./bin/f401_shim", guest_path(staged)]
    for arg in spec.args {
      guest_argv += [arg]
    }
    let cmd = loader_cmd(ctx, case_dir, timeout, guest_argv)
    let res = if ctx.load_sample {
      let samples = fp"{probe_dir}/attempt-{index}-proc-samples.txt"
      let sampler_argv: List[Str] = [
        ctx.sampler.display(),
        samples.display(),
        "250",
        f"{timeout + 10}",
      ]
      let handle = spawn run @sampler_argv ?
      let got = invoke_loader(cmd, case_dir)?
      let _ = handle.cancel(signal: "TERM", kill_after: 1s)
      got
    } else {
      invoke_loader(cmd, case_dir)?
    }
    let rows = parse_libtest(res.stdout, spec.target)
    let failed = [row.id for row in rows if row.outcome == "failed"]
    write_attempt_files(probe_dir, f"attempt-{index}", res.stdout, res.stderr)?
    attempts += [Attempt(
      attempt: index,
      rc: res.rc,
      timed_out: res.timed_out,
      duration_ms: res.elapsed_ms,
      failed: failed,
      summary: test_line_summary(res.stdout),
      outcomes: rows,
      blocks: extract_blocks(res.stdout, " stdout ----"),
      stderr_tail: cap_text(res.stderr, 1000),
      output: "",
      lanes: [],
    )]
    save_results(probe_dir, spec.name, attempts)?
    print f"{spec.name} attempt={index} rc={res.rc} duration_ms={res.elapsed_ms} failed={failed.len()}"
    case_dir.remove()?
    index += 1
  }
  Ok(())
}

proc xsht_argv(spec: ProbeSpec, events: Path) -> List[Str] {
  var argv: List[Str] = [
    "test",
    "--events-jsonl",
    guest_path(events),
    "--jobs",
    f"{spec.jobs}",
  ]
  if spec.per_test_timeout != "" {
    argv += ["--timeout", spec.per_test_timeout]
  }
  for test_id in spec.ids {
    argv += ["--exact-id", test_id]
  }
  for arg in spec.args {
    argv += [arg]
  }
  argv
}

proc stage_xsht(case_dir: Path) -> Result[Unit, Error] {
  let xsht = fp"{PRODUCTS}/xsht"
  let xsh = fp"{PRODUCTS}/xsh"
  let _ = fs.copy_file(xsht, fp"{case_dir}/bin/xsht", overwrite: true, mode: 0o755)?
  let _ = fs.copy_file(xsh, fp"{case_dir}/bin/xsh", overwrite: true, mode: 0o755)?
  Ok(())
}

proc run_xsht(ctx: Context, spec: ProbeSpec, probe_dir: Path) -> Result[Unit, Error] {
  let repeat = effective_repeat(ctx, spec)
  let timeout = effective_timeout(ctx, spec)
  var attempts: List[Attempt] = []
  var index = 0
  while index < repeat {
    let case_dir = prepare_case(f"fp-{spec.name}-{index}")?
    let _ = stage_shim(ctx, case_dir)?
    stage_xsht(case_dir)?
    let events = fp"{case_dir}/.tmp/events.jsonl"
    var guest_argv: List[Str] = [
      "./bin/f401_shim",
      guest_path(fp"{case_dir}/bin/xsht"),
    ]
    for arg in xsht_argv(spec, events) {
      guest_argv += [arg]
    }
    let cmd = loader_cmd(ctx, case_dir, timeout, guest_argv)
    let res = if spec.sampled {
      let samples = fp"{probe_dir}/attempt-{index}-proc-samples.txt"
      let sampler_argv: List[Str] = [
        ctx.sampler.display(),
        samples.display(),
        "250",
        f"{timeout + 10}",
      ]
      let handle = spawn run @sampler_argv ?
      let got = invoke_loader(cmd, case_dir)?
      let _ = handle.cancel(signal: "TERM", kill_after: 1s)
      got
    } else {
      invoke_loader(cmd, case_dir)?
    }
    let rows = read_outcomes(events)
    let failed = failed_rows(rows)
    write_attempt_files(probe_dir, f"attempt-{index}", res.stdout, res.stderr)?
    let events_copy = fp"{probe_dir}/attempt-{index}-events.jsonl"
    if events.exists() ?? false {
      let _ = fs.copy_file(events, events_copy, overwrite: true)?
    }
    attempts += [Attempt(
      attempt: index,
      rc: res.rc,
      timed_out: res.timed_out,
      duration_ms: res.elapsed_ms,
      failed: failed,
      summary: test_line_summary(res.stdout),
      outcomes: rows,
      blocks: extract_blocks(res.stdout, " ----"),
      stderr_tail: cap_text(res.stderr, 1000),
      output: "",
      lanes: [],
    )]
    save_results(probe_dir, spec.name, attempts)?
    print f"{spec.name} attempt={index} rc={res.rc} duration_ms={res.elapsed_ms} outcomes={rows.len()} failed={failed.len()}"
    case_dir.remove()?
    index += 1
  }
  Ok(())
}

proc xsht_lane(ctx: Context, spec: ProbeSpec, attempt: Int, lane: Int, timeout: Int) -> Result[LoadLane, Error] {
  let case_dir = prepare_case(f"fp-{spec.name}-lane-{lane}")?
  let _ = stage_shim(ctx, case_dir)?
  stage_xsht(case_dir)?
  let events = fp"{case_dir}/.tmp/events.jsonl"
  var guest_argv: List[Str] = [
    "./bin/f401_shim",
    guest_path(fp"{case_dir}/bin/xsht"),
  ]
  for arg in xsht_argv(spec, events) {
    guest_argv += [arg]
  }
  let cmd = loader_cmd(ctx, case_dir, timeout, guest_argv)
  let lane_dir = fp"{ctx.out_dir}/{spec.name}"
  let res = if ctx.load_sample {
    let samples = fp"{lane_dir}/attempt-{attempt}-lane-{lane}-proc-samples.txt"
    let sampler_argv: List[Str] = [
      ctx.sampler.display(),
      samples.display(),
      "500",
      f"{timeout + 15}",
    ]
    let handle = spawn run @sampler_argv ?
    let got = invoke_loader(cmd, case_dir)?
    let _ = handle.cancel(signal: "TERM", kill_after: 1s)
    got
  } else {
    invoke_loader(cmd, case_dir)?
  }
  let rows = read_outcomes(events)
  write_attempt_files(lane_dir, f"attempt-{attempt}-lane-{lane}", res.stdout, res.stderr)?
  let events_copy = fp"{lane_dir}/attempt-{attempt}-lane-{lane}-events.jsonl"
  if events.exists() ?? false {
    let _ = fs.copy_file(events, events_copy, overwrite: true)?
  }
  case_dir.remove()?
  Ok(LoadLane(
    lane: lane,
    rc: res.rc,
    failed: failed_rows(rows),
    summary: test_line_summary(res.stdout),
    outcomes: rows,
    blocks: extract_blocks(res.stdout, " ----"),
    stderr_tail: cap_text(res.stderr, 1000),
  ))
}

proc run_xsht_load(ctx: Context, spec: ProbeSpec, probe_dir: Path) -> Result[Unit, Error] {
  let repeat = effective_repeat(ctx, spec)
  let timeout = effective_timeout(ctx, spec)
  var attempts: List[Attempt] = []
  var index = 0
  while index < repeat {
    let t0 = time.monotonic()?
    var lanes: List[LoadLane] = []
    let lane_ids = range(spec.parallel) |> par-map(jobs: spec.parallel) { |lane| xsht_lane(ctx, spec, index, lane, timeout)? }
    lanes = lane_ids
    let t1 = time.monotonic()?
    var failed: List[Str] = []
    for lane in lanes {
      for id in lane.failed {
        if !(id in failed) {
          failed += [id]
        }
      }
    }
    attempts += [Attempt(
      attempt: index,
      rc: 0,
      timed_out: false,
      duration_ms: (t1 - t0) / 1000000,
      failed: failed,
      summary: [],
      outcomes: [],
      blocks: [],
      stderr_tail: "",
      output: "",
      lanes: lanes,
    )]
    save_results(probe_dir, spec.name, attempts)?
    print f"{spec.name} attempt={index} duration_ms={(t1 - t0) / 1000000} failed={failed.len()}"
    index += 1
  }
  Ok(())
}

proc run_cprobe(ctx: Context, spec: ProbeSpec, probe_dir: Path) -> Result[Unit, Error] {
  let binary = build_guest_probe(ctx, spec.source)?
  let stem = spec.source.replace(".c", with: "")
  let repeat = effective_repeat(ctx, spec)
  let timeout = effective_timeout(ctx, spec)
  var attempts: List[Attempt] = []
  var index = 0
  while index < repeat {
    let case_dir = prepare_case(f"fp-{spec.name}-{index}")?
    let _ = stage_shim(ctx, case_dir)?
    let staged = fp"{case_dir}/bin/{stem}"
    let _ = fs.copy_file(binary, staged, overwrite: true, mode: 0o755)?
    var guest_argv: List[Str] = [
      "./bin/f401_shim",
      guest_path(staged),
    ]
    for arg in spec.args {
      guest_argv += [arg]
    }
    let cmd = loader_cmd(ctx, case_dir, timeout, guest_argv)
    let res = invoke_loader(cmd, case_dir)?
    write_attempt_files(probe_dir, f"attempt-{index}", res.stdout, res.stderr)?
    attempts += [Attempt(
      attempt: index,
      rc: res.rc,
      timed_out: res.timed_out,
      duration_ms: res.elapsed_ms,
      failed: [],
      summary: [],
      outcomes: [],
      blocks: [],
      stderr_tail: cap_text(res.stderr, 1000),
      output: cap_text(res.stdout, 8000),
      lanes: [],
    )]
    save_results(probe_dir, spec.name, attempts)?
    print f"{spec.name} attempt={index} rc={res.rc} duration_ms={res.elapsed_ms}"
    case_dir.remove()?
    index += 1
  }
  Ok(())
}

pure libtest_spec(
  name: Str,
  package: Str,
  target_kind: Str,
  target: Str,
  args: List[Str],
  repeat: Int,
  timeout: Int,
) -> ProbeSpec {
  ProbeSpec(
    name: name, kind: "libtest", repeat: repeat, timeout: timeout, package: package,
    target_kind: target_kind, target: target, args: args, ids: [], jobs: 1,
    per_test_timeout: "", source: "", sampled: false, parallel: 1,
  )
}

pure xsht_spec(
  name: Str,
  ids: List[Str],
  repeat: Int,
  timeout: Int,
  per_test_timeout: Str,
  sampled: Bool,
) -> ProbeSpec {
  ProbeSpec(
    name: name, kind: "xsht", repeat: repeat, timeout: timeout, package: "",
    target_kind: "", target: "", args: [], ids: ids, jobs: 1,
    per_test_timeout: per_test_timeout, source: "", sampled: sampled, parallel: 1,
  )
}

pure load_spec(
  name: Str,
  ids: List[Str],
  repeat: Int,
  timeout: Int,
  per_test_timeout: Str,
  parallel: Int,
) -> ProbeSpec {
  ProbeSpec(
    name: name, kind: "xsht_load", repeat: repeat, timeout: timeout, package: "",
    target_kind: "", target: "", args: [], ids: ids, jobs: 1,
    per_test_timeout: per_test_timeout, source: "", sampled: false, parallel: parallel,
  )
}

pure cprobe_spec(name: Str, source: Str, repeat: Int, timeout: Int, args: List[Str]) -> ProbeSpec {
  ProbeSpec(
    name: name, kind: "cprobe", repeat: repeat, timeout: timeout, package: "",
    target_kind: "", target: "", args: args, ids: [], jobs: 1,
    per_test_timeout: "", source: source, sampled: false, parallel: 1,
  )
}

const TOP_BPM_ID = "tests/xsh/binding-publication-matrix.xsh::test_published_list_readers_in_plain_profile_and_trace"
const TOP_SCALAR_ID = "tests/xsh/scalar-routes-live-contexts.xsh::test_an_owned_child_is_fed_and_its_signal_is_served_during_scalar_work"
const TOP_SIGNAL_ID = "tests/xsh/signal-hook-publication.xsh::test_a_hook_delivered_during_in_place_statements"
const TOP_REGROUP_ID = "tests/xsh/process-regrouped-cancel.xsh::test_pipeline_cancellation_stops_a_regrouped_first_stage"

proc all_specs() -> List[ProbeSpec] {
  [
    libtest_spec("lib_unlisted", "xsh", "lib", "xsh", ["spawn_closes_unlisted_descriptors"], 15, 120),
    libtest_spec("lib_process", "xsh", "lib", "xsh", ["runtime::process::tests::"], 2, 240),
    libtest_spec("lib_pending_signal", "xsh", "lib", "xsh", [
      "--exact", "runtime::process::tests::pending_signal_relay_skips_shared_signals_and_re_raises_thread_private_ones",
    ], 3, 120),
    libtest_spec("lib_live_handles", "xsh", "test", "integration", [
      "--exact", "runtime::process::sigterm_cancels_live_spawned_process_handles",
    ], 3, 120),
    libtest_spec("lib_integration_storm", "xsh", "test", "integration", [
      "signal_storm_leaves_no_orphans_and_runs_cleanup_once_in_order",
    ], 3, 240),
    libtest_spec("lib_integration_term", "xsh", "test", "integration", [
      "--exact", "runtime::process::sigterm_after_stream_output_cancels_descendants_and_reports_cleanup_failure",
    ], 3, 240),
    libtest_spec("lib_net_job", "xsh", "test", "integration", [
      "--exact", "runtime::process::sigterm_drains_process_net_job_and_parallel_workers_with_trace_parentage",
    ], 3, 240),
    libtest_spec("lib_pipeline_resume", "xsh", "test", "integration", [
      "--exact", "runtime::process::pipeline_job_stops_and_resumes_two_stages",
    ], 3, 120),
    libtest_spec("lib_integration_full", "xsh", "test", "integration", [
      "--skip", "split::", "--skip", "runtime::coverage::",
      "--skip", "libc_hygiene::",
      "--skip", "signal_storm_oracle_rejects_a_descendant_that_escapes_cleanup",
    ], 1, 900),
    libtest_spec("lib_parity_catchup", "xsh", "test", "xshi_parity", [
      "--test-threads=4",
      "catchup::fatal_crash_signal_during_a_command_restores_the_outer_terminal",
    ], 5, 180),
    libtest_spec("lib_parity_catchup_sigterm", "xsh", "test", "xshi_parity", [
      "--test-threads=4",
      "catchup::sigterm_and_sighup_end_a_blocked_foreground_child_and_exit_promptly",
    ], 10, 180),
    libtest_spec("lib_parity_editor", "xsh", "test", "xshi_parity", [
      "--test-threads=4",
      "editor::repeated_stop_resume_preserves_command_boundaries",
    ], 5, 180),
    libtest_spec("lib_journal", "xsh-root", "test", "journal", [], 30, 120),
    libtest_spec("lib_descriptors", "oxish-client", "test", "descriptors", [], 15, 120),
    libtest_spec("lib_soundness", "xsh-fuzz", "test", "soundness", [], 3, 900),
    xsht_spec("top_bpm", [TOP_BPM_ID], 3, 700, "120s", false),
    xsht_spec("top_scalar_routes", [TOP_SCALAR_ID], 5, 140, "120s", false),
    xsht_spec("top_signal_hook", [TOP_SIGNAL_ID], 5, 140, "120s", false),
    xsht_spec("top_regrouped_cancel", [TOP_REGROUP_ID], 10, 140, "120s", false),
    load_spec("top_rotating_load", [TOP_BPM_ID, TOP_SCALAR_ID, TOP_SIGNAL_ID, TOP_REGROUP_ID], 3, 700, "120s", 4),
    load_spec("top_scalar_load", [TOP_SCALAR_ID], 2, 140, "120s", 4),
    xsht_spec("stdlib_sparse", [
      "tests/xsh/stdlib/fs_prims.xsh::test_copy_file_sparse_always_turns_zero_blocks_into_holes",
    ], 1, 150, "120s", true),
    xsht_spec("stdlib_fifo", [
      "tests/xsh/stdlib/fs_prims.xsh::test_copy_file_streams_fifo_bytes_and_refuses_same_fifo_without_a_writer",
      "tests/xsh/stdlib/fs_prims.xsh::test_copy_file_streams_every_byte_to_a_fifo_destination",
      "tests/xsh/stdlib/process.xsh::test_fifo_redirect_waits_end_on_signals_and_run_the_hook",
    ], 2, 700, "120s", false),
    xsht_spec("stdlib_daemon", [
      "tests/xsh/stdlib/unix_daemon.xsh::test_daemon_start_forwards_startup_signals_the_worker_receives_after_setup",
    ], 5, 140, "120s", false),
    xsht_spec("stdlib_module", [
      "tests/xsh/stdlib/module.xsh::test_module_contract_retained_schema_callback_crosses_programs",
    ], 3, 140, "120s", false),
    xsht_spec("stdlib_unix_poll", [
      "tests/xsh/stdlib/unix_poll.xsh::test_unix_poll_ends_for_a_captured_signal_until_it_is_taken",
      "tests/xsh/stdlib/unix_poll.xsh::test_unix_poll_fds_signal_ends_an_indefinite_wait_with_the_shutdown_status",
    ], 5, 700, "120s", false),
    load_spec("stdlib_unix_poll_load", [
      "tests/xsh/stdlib/unix_poll.xsh::test_unix_poll_ends_for_a_captured_signal_until_it_is_taken",
      "tests/xsh/stdlib/unix_poll.xsh::test_unix_poll_fds_signal_ends_an_indefinite_wait_with_the_shutdown_status",
    ], 3, 700, "120s", 4),
    cprobe_spec("fd_inherit_probe", "fd_inherit_probe.c", 2, 60, []),
    cprobe_spec("fd_helper_probe", "fd_inherit_probe.c", 1, 90, ["helper", guest_path(fp"{PRODUCTS}/xsh")]),
    cprobe_spec("orphan_probe", "probe_session.c", 1, 60, []),
    cprobe_spec("pending_probe", "pending_probe.c", 3, 60, []),
    cprobe_spec("signal_reporting_probe", "signal_reporting_probe.c", 2, 60, []),
    cprobe_spec("rusage_probe", "rusage_probe.c", 1, 90, []),
    cprobe_spec("seek_walk_probe", "seek_walk_probe.c", 1, 60, []),
    cprobe_spec("rlimit_data_probe", "rlimit_data_probe.c", 1, 60, []),
    cprobe_spec("rlimit_data_free", "rlimit_data_probe.c", 1, 60, ["nolimit"]),
  ]
}

proc select_specs(selection: Str) -> Result[List[ProbeSpec], Error] {
  let specs = all_specs()
  if selection == "all" {
    return Ok(specs)
  }
  var chosen: List[ProbeSpec] = []
  for part in selection.split(",") {
    let name = part.trim()
    continue when name == ""
    var found = false
    for spec in specs {
      if spec.name == name {
        chosen += [spec]
        found = true
      }
    }
    if !found {
      fail f"unknown probe {name}"
    }
  }
  Ok(chosen)
}

proc run_probes(ctx_in: Context, selection: Str) -> Result[Unit, Error] {
  let sampler = build_host_sampler(ctx_in)?
  let ctx = Context(
    runtime_root: ctx_in.runtime_root,
    out_dir: ctx_in.out_dir,
    zigcc: ctx_in.zigcc,
    sampler: sampler,
    repeat_override: ctx_in.repeat_override,
    timeout_override: ctx_in.timeout_override,
    load_sample: ctx_in.load_sample,
  )
  let specs = select_specs(selection)?
  var summary: List[Str] = []
  for spec in specs {
    let probe_dir = fp"{ctx.out_dir}/{spec.name}"
    probe_dir.mkdir()?
    if spec.kind == "libtest" {
      run_libtest(ctx, spec, probe_dir)?
    } else if spec.kind == "xsht" {
      run_xsht(ctx, spec, probe_dir)?
    } else if spec.kind == "xsht_load" {
      run_xsht_load(ctx, spec, probe_dir)?
    } else if spec.kind == "cprobe" {
      run_cprobe(ctx, spec, probe_dir)?
    } else {
      fail f"unknown probe kind {spec.kind}"
    }
    summary += [spec.name]
  }
  fp"{ctx.out_dir}/summary.txt".write(list_join(summary, "\n") + "\n")?
  print f"flake probes done: {summary.len()} probes"
  Ok(())
}

proc parse_run_args(argv: List[Str]) -> Result[RunPlan, Error] {
  var runtime_root = env.get_or("RUNTIME_ROOT", "/opt/darling")?
  var selection = env.get_or("PROBES", "all")?
  var out_dir = fp".work/tmp/flake-probe"
  var repeat_override = (env.get_or("REPEAT", "0")?).parse_int()?
  var timeout_override = (env.get_or("TIMEOUT", "0")?).parse_int()?
  let load_sample = (env.get_or("FLAKE_LOAD_SAMPLE", "0")?) == "1"
  let zigcc = "toolchain/zigcc"
  var i = 0
  while i < argv.len() {
    let key = argv[i]
    if i + 1 >= argv.len() {
      fail f"missing value for {key}"
    }
    let value = argv[i + 1]
    if key == "--probes" {
      selection = value
    } else if key == "--runtime-root" {
      runtime_root = value
    } else if key == "--out-dir" {
      out_dir = fp"{value}"
    } else if key == "--repeat" {
      repeat_override = value.parse_int()?
    } else if key == "--timeout" {
      timeout_override = value.parse_int()?
    } else {
      fail f"unknown argument {key}"
    }
    i += 2
  }
  out_dir.mkdir()?
  let ctx = Context(
    runtime_root: runtime_root,
    out_dir: out_dir,
    zigcc: zigcc,
    sampler: fp"",
    repeat_override: repeat_override,
    timeout_override: timeout_override,
    load_sample: load_sample,
  )
  Ok(RunPlan(ctx: ctx, selection: selection))
}

proc install_runtime() -> Result[Unit, Error] {
  let run_id = env.get_or("FORK_RUN_ID", "")?
  let sha = env.get_or("FORK_SHA", "")?
  if run_id == "" or sha == "" {
    print "install-runtime: no fork artifact requested"
    return Ok(())
  }
  let repo = env.get_or("GITHUB_REPOSITORY", "laputa-systems/action-macos-27-emulated")?
  let dir = p".work/tmp/forkrt"
  dir.remove()?
  dir.mkdir()?
  let artifact = f"darling-runtime-arm64-{sha}"
  var download: List[Str] = ["gh", "run", "download", run_id, "-R", repo, "-n", artifact, "-D", dir.display()]
  run @download
  var checksum: List[Str] = ["sha256sum", "-c", "artifacts.sha256"]
  cd (dir) {
    run @checksum
  }
  let macho = fp"{dir}/darling-macho.tar.xz"
  let host = fp"{dir}/darling-host-arm64.tar.xz"
  var probe_cmd: List[Str] = ["tar", "-tJf", macho.display()]
  let listing = run.capture --text @probe_cmd
  let first = (listing.stdout.lines()[0] ?? "").trim()
  let macho_root = if first.starts_with("./libexec/") { "/opt/darling" } else { "/" }
  var mkdir_cmd: List[Str] = ["sudo", "mkdir", "-p", "/opt/darling"]
  run @mkdir_cmd
  var macho_cmd: List[Str] = ["sudo", "tar", "-xJf", macho.display(), "-C", macho_root]
  run @macho_cmd
  var host_cmd: List[Str] = ["sudo", "tar", "-xJf", host.display(), "-C", "/"]
  run @host_cmd
  let uid = run.text id -u
  let gid = run.text id -g
  let owner = f"{uid.trim()}:{gid.trim()}"
  var chown_cmd: List[Str] = ["sudo", "chown", "-R", owner, "/opt/darling"]
  run @chown_cmd
  var chmod_cmd: List[Str] = ["sudo", "chmod", "-R", "a-s", "/opt/darling"]
  run @chmod_cmd
  let marker_dir = p"/opt/darling/.macos27"
  marker_dir.mkdir()?
  fp"{marker_dir}/fork-runtime.json".write(f"fork_sha={sha}\nfork_run_id={run_id}\n")?
  print f"install-runtime: installed fork runtime {sha} from run {run_id}"
  Ok(())
}

proc setup_host() -> Result[Unit, Error] {
  var toolchain: List[Str] = ["sh", "toolchain/setup_cross.sh"]
  run @toolchain
  var volumes: List[Str] = ["sudo", "mkdir", "-p", "/Volumes"]
  run @volumes
  var bridge: List[Str] = ["sudo", "ln", "-sfn", "/", "/Volumes/SystemRoot"]
  run @bridge
  p"/tmp/f4-01".mkdir()?
  Ok(())
}

# DIAGNOSTIC ONLY: build the probes from laputa-systems/xsh at an arbitrary ref
# (e.g. an upstream fix branch) instead of the frozen pin archive. The frozen
# corpus pin and manifests are untouched; the probe results are labelled with
# the ref in the output directory.
proc diagnostic_build(ref: Str) -> Result[Unit, Error] {
  let src = fp"{SRC_ROOT}"
  let marker = fp"{SRC_ROOT}/.diagnostic-ref"
  let current = read_optional(marker)
  if !(fp"{SRC_ROOT}/Cargo.toml".exists() ?? false) or current.trim() != ref {
    src.remove()?
    p"/tmp/f4-01/artifacts.jsonl".remove()?
    src.mkdir()?
    var init: List[Str] = ["git", "-C", SRC_ROOT, "init", "-q"]
    run @init
    var remote: List[Str] = ["git", "-C", SRC_ROOT, "remote", "add", "origin", "https://github.com/laputa-systems/xsh"]
    run @remote
    var fetch: List[Str] = ["git", "-C", SRC_ROOT, "fetch", "-q", "--depth", "1", "origin", ref]
    run @fetch
    var checkout: List[Str] = ["git", "-C", SRC_ROOT, "checkout", "-q", "FETCH_HEAD"]
    run @checkout
    marker.write(ref + "\n")?
    print f"diagnostic build: laputa-systems/xsh {ref}"
  }
  var build: List[Str] = ["sh", "qualification/xsh/scripts/build_host.sh", SRC_ROOT, "/tmp/f4-01"]
  run @build
  Ok(())
}

proc build_products() -> Result[Unit, Error] {
  p".work/tmp/prebuild".mkdir()?
  let ref = env.get_or("XSH_SRC_REF", "")?
  if ref != "" {
    diagnostic_build(ref)?
    return Ok(())
  }
  var build: List[Str] = ["sh", "qualification/xsh/scripts/candidate_run.sh", "build", ".work/tmp/prebuild"]
  run @build
  Ok(())
}

let argv = args
if argv.len() < 1 {
  eprint "usage: flake_probe.xsh <install-runtime|setup|build|run> [options]"
  exit 64
}
let command = argv[0]
let rest = argv[1..]
if command == "install-runtime" {
  install_runtime()?
} else if command == "setup" {
  setup_host()?
} else if command == "build" {
  build_products()?
} else if command == "run" {
  let plan = parse_run_args(rest)?
  run_probes(plan.ctx, plan.selection)?
} else {
  eprint f"usage: flake_probe.xsh <install-runtime|setup|build|run> [options]; unknown command {command}"
  exit 64
}
