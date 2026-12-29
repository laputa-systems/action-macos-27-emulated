##! Standalone deterministic reproducer for xsht cancellation and process-family teardown (F4-13).
##!
##! Drives the failing xsht scenarios in the Darling guest, without the full XSH corpus,
##! through runtime/loader/loader.py, and records the host process tree, per-thread states,
##! open descriptors and syscall/wchan of every guest process while each scenario runs
##! (guest processes are Linux processes; see host_sampler.c).
##!
##! Subcommands:
##!   install-runtime  install the fork runtime artifact named by FORK_RUN_ID/FORK_SHA
##!   setup            install the pinned cross toolchain and the guest host-root bridge
##!   build            stage and build the XSH verification products
##!   run              run the scenarios and print PASS/FAIL per scenario
##!
##! Scenarios (all fail deterministically on the unfixed runtime):
##!   probe          guest probe of proc_listpids(PROC_ALL_PIDS)+getsid session membership
##!                  and of a SIGKILLed orphan leaving the listing within xsht's 2 s GRACE
##!   iso_orphan     the frozen each_ended_test_fails_by_name_and_the_rest_still_report
##!                  fixture under `xsht test --isolate-files --jobs 1`
##!   iso_ordinary   the frozen ordinary_selections_report_the_same_with_and_without_isolation
##!                  fixture: nine selections with and without --isolate-files agree
##!   top_timeout    scripts.top's per-test timeout path on
##!                  tests/xsh/lint-typed-advice.xsh::test_list_any_union_advice_covers_closed_writes
##!                  with one guard test after it: timed_out unwinds without the
##!                  6 s cancellation abort and the guard still runs.
##!   corpus         the full scripts.top selection (every tests/xsh/*.xsh) with the default
##!                  120 s per-test timeout while sampling: fails while xsht aborts with
##!                  `native test thread remains running after 6s of cancellation`.
##!   stdlib         the full scripts.stdlib selection (every tests/xsh/stdlib/*.xsh) with the
##!                  default 120 s per-test timeout while sampling: fails while xsht dies by
##!                  SIGPIPE (status 141) before the run_finished event.

const GUEST_ROOT = "/Volumes/SystemRoot"
const TOP_TIMEOUT_ID = "tests/xsh/lint-typed-advice.xsh::test_list_any_union_advice_covers_closed_writes"
const TOP_GUARD_ID = "tests/xsh/lint-unused-export.xsh::test_lint_reports_no_finding_inside_an_embedded_library"

const MIXED = r"""test a_pass { assert true }
test b_abort { |ctx|
  (ctx.temp_root / "left").write("behind")?
  run sh -c r"sleep 60 >/dev/null 2>&1 & echo $! > orphan.pid; kill -ABRT $PPID"
  time.sleep(20s)
}
test c_killed { run sh -c r"kill -KILL $PPID"; time.sleep(20s) }
test d_told_to_stop { run sh -c r"kill -TERM $PPID"; time.sleep(20s) }
test e_timeout { |ctx| test.timeout(ctx, 40ms); time.sleep(20s) }
test f_skip { test.skip("known fixture skip") }
test g_failure { assert false, "known fixture failure" }
test h_pass { assert true }
"""
const PEER = "test peer { assert true }\n"
const ORDINARY = r"""test a_pass { print "printed by a_pass" }
test b_skip { test.skip("known fixture skip") }
test c_failure { print "printed by c_failure"; assert false, "known fixture failure" }
test d_timeout { |ctx| test.timeout(ctx, 40ms); time.sleep(20s) }
test e_pass { |ctx| assert ctx.file.exists()?; run echo "written by a child" }
"""
const BROKEN = "test never { let n: Int = \"text\" }\n"

const ISO_ORPHAN_EXPECTED = "tests/mixed.xsh::a_pass=passed,tests/mixed.xsh::b_abort=failed,tests/mixed.xsh::c_killed=failed,tests/mixed.xsh::d_told_to_stop=failed,tests/mixed.xsh::e_timeout=timed_out,tests/mixed.xsh::f_skip=skipped,tests/mixed.xsh::g_failure=failed,tests/mixed.xsh::h_pass=passed,tests/peer.xsh::peer=passed"

type Context = {
  runtime_root: Str,
  out_dir: Path,
  zigcc: Str,
  xsht: Path,
  xsh: Path,
  sampler: Path,
  timeout_secs: Int,
  top_timeout_secs: Int,
  sample_interval_ms: Int,
}

type Selection = {args: List[Str], status: Int}
type Outcome = {id: Str, outcome: Str}
type EventRecord = {event: Str, case_id: Str?, outcome: Str?}
type RunResult = {rc: Int, stdout: Str, stderr: Str}
type Capture = {rc: Int, stdout: Str, stderr: Str, elapsed_ms: Int, timed_out: Bool}
type ScenarioResult = {name: Str, passed: Bool, assertions: List[Str], rc: Int}
type RunPlan = {ctx: Context, scenarios: Str}

pure guest_path(path: Path) -> Str {
  GUEST_ROOT + path.display()
}

pure drop_last_space_word(line: Str) -> Str {
  var cut = -1
  var i = 0
  let n = line.count_chars()
  while i < n {
    if line[i..i + 1] == " " {
      cut = i
    }
    i += 1
  }
  if cut < 0 {
    return line
  }
  line[..cut]
}

pure untimed(text: Str) -> Str {
  var lines: List[Str] = []
  for line in text.lines() {
    if " ... " in line {
      lines += [drop_last_space_word(line)]
    } else {
      lines += [line]
    }
  }
  lines.join("\n")
}

pure list_join(items: List[Str], separator: Str) -> Str {
  items.join(separator)
}

proc invoke_loader(cmd: List[Str], case_dir: Path) -> Result[RunResult, Error] {
  let home = fp"{case_dir}/.home".display()
  let tmp = fp"{case_dir}/.tmp".display()
  let captured = env ({HOME: home, TMPDIR: tmp, LANG: "C.UTF-8"}) {
    run.capture --text @cmd
  }?
  let rc = captured.status.exit_code() ?? -1
  Ok(RunResult(rc: rc, stdout: captured.stdout, stderr: captured.stderr))
}

proc sample_run(
  ctx: Context,
  label: Str,
  case_dir: Path,
  guest_argv: List[Str],
  guest_cwd: Str?,
  guest_tmpdir: Str?,
  timeout_secs: Int,
  samples_path: Path?,
  sampler_max_secs: Int,
) -> Result[Capture, Error] {
  var cmd: List[Str] = [
    "python3",
    "runtime/loader/loader.py",
    "--runtime-root",
    ctx.runtime_root,
    "--case-dir",
    case_dir.display(),
    "--timeout",
    f"{timeout_secs}",
    "--mode",
    "nonroot",
    "--env",
    "XSH_CODEGEN=llvm",
    "--env",
    "XSH_DEV_LINKER=system",
    "--env",
    "SSL_CERT_FILE=/etc/ssl/cert.pem",
  ]
  let cwd = guest_cwd
  if cwd != null {
    cmd += ["--env", f"REPRO_GUEST_CWD={cwd}"]
  }
  let tmp = guest_tmpdir
  if tmp != null {
    cmd += ["--env", f"REPRO_GUEST_TMPDIR={tmp}"]
  }
  cmd += ["--"]
  for arg in guest_argv {
    cmd += [arg]
  }
  let diag = fp"{ctx.out_dir}/diagnostics"
  diag.mkdir()?
  let t0 = time.monotonic()?
  let result = if let samples = samples_path {
    let sampler_argv: List[Str] = [
      ctx.sampler.display(),
      samples.display(),
      f"{ctx.sample_interval_ms}",
      f"{sampler_max_secs}",
    ]
    let handle = spawn run @sampler_argv ?
    let spin_dir = fp"{ctx.out_dir}/diagnostics/spin-{label}"
    spin_dir.mkdir()?
    let self = applet.current_exe()?.display()
    var watch_argv: List[Str] = [
      self,
      "qualification/xsh/repro/run_repro.xsh",
      "spin-watch",
      spin_dir.display(),
      fp"{spin_dir}/stop".display(),
    ]
    let watcher = spawn run @watch_argv ?
    let got = invoke_loader(cmd, case_dir)?
    fp"{spin_dir}/stop".write("stop")?
    let _ = handle.cancel(signal: "TERM", kill_after: 1s)
    let _ = watcher.cancel(signal: "TERM", kill_after: 1s)
    got
  } else {
    invoke_loader(cmd, case_dir)?
  }
  let t1 = time.monotonic()?
  let elapsed_ms = (t1 - t0) / 1000000
  let timed_out = "guest timed out after" in result.stderr
  fp"{diag}/{label}.stdout".write(result.stdout)?
  fp"{diag}/{label}.stderr".write(result.stderr)?
  fp"{diag}/{label}.cmd".write(list_join(cmd, " ") + "\n")?
  let dserver_log = fp"{case_dir}/.home/.darling/private/var/log/dserver.log"
  if dserver_log.exists()? {
    let _ = fs.copy_file(dserver_log, fp"{diag}/{label}.dserver.log", overwrite: true)?
  }
  Ok(Capture(rc: result.rc, stdout: result.stdout, stderr: result.stderr, elapsed_ms: elapsed_ms, timed_out: timed_out))
}

proc read_events(path: Path) -> Result[List[Outcome], Error] {
  var outcomes: List[Outcome] = []
  if !(path.exists()?) {
    return Ok(outcomes)
  }
  let text = path.read_text()?
  for line in text.lines() {
    let trimmed = line.trim()
    continue when trimmed == ""
    if let Ok(raw) = json.decode(trimmed) {
      let event = raw.require(EventRecord)?
      if event.event == "case_finished" {
        outcomes += [Outcome(id: event.case_id ?? "?", outcome: event.outcome ?? "?")]
      }
    }
  }
  Ok(outcomes)
}

proc prepare_guest_case(name: Str, ctx: Context) -> Result[Path, Error] {
  let case_dir = fp"/tmp/f4-01/repro/{name}/case"
  case_dir.remove()?
  fp"{case_dir}/bin".mkdir()?
  fp"{case_dir}/.home".mkdir()?
  fp"{case_dir}/.tmp".mkdir()?
  var build: List[Str] = [ctx.zigcc, "-O1", "-Wall", "-o", fp"{case_dir}/bin/repro_shim".display(), "qualification/xsh/repro/repro_shim.c"]
  run @build
  let _ = fs.copy_file(ctx.xsht, fp"{case_dir}/bin/xsht", overwrite: true, mode: 0o755)?
  let _ = fs.copy_file(ctx.xsh, fp"{case_dir}/bin/xsh", overwrite: true, mode: 0o755)?
  Ok(case_dir)
}

proc warm_prefix(ctx: Context, case_dir: Path) -> Result[Unit, Error] {
  var cmd: List[Str] = [
    "python3",
    "runtime/loader/loader.py",
    "--runtime-root",
    ctx.runtime_root,
    "--case-dir",
    case_dir.display(),
    "--timeout",
    "60",
    "--mode",
    "nonroot",
    "--",
    "./bin/repro_shim",
    guest_path(fp"{case_dir}/bin/xsht"),
    "--version",
  ]
  let _ = invoke_loader(cmd, case_dir)?
  Ok(())
}

proc build_sampler(ctx_zigcc: Str) -> Result[Path, Error] {
  let sampler = fp"/tmp/f4-01/repro/host_sampler"
  sampler.parent().mkdir()?
  var cmd: List[Str] = ["zig", "cc", "-O2", "-Wall", "-o", sampler.display(), "qualification/xsh/repro/host_sampler.c"]
  run @cmd
  Ok(sampler)
}

proc report(result: ScenarioResult) -> ScenarioResult {
  let label = if result.passed { "PASS" } else { "FAIL" }
  print f"[{label}] {result.name}"
  for assertion in result.assertions {
    print f"    {assertion}"
  }
  result
}

proc leftover_names(dir: Path) -> Result[List[Str], Error] {
  let names = [e.name for e in fs.children(dir)?]
  Ok(names)
}

proc leftover_count(dir: Path) -> Result[Int, Error] {
  let names = [e.name for e in fs.children(dir)?]
  Ok(names.len())
}

proc scenario_probe(ctx: Context) -> Result[ScenarioResult, Error] {
  let case_dir = p"/tmp/f4-01/repro/probe/case"
  case_dir.remove()?
  fp"{case_dir}/bin".mkdir()?
  fp"{case_dir}/.home".mkdir()?
  fp"{case_dir}/.tmp".mkdir()?
  let bin = fp"{case_dir}/bin/probe_session"
  var build: List[Str] = [ctx.zigcc, "-O1", "-Wall", "-o", bin.display(), "qualification/xsh/repro/probe_session.c"]
  run @build
  let diag = fp"{ctx.out_dir}/diagnostics/probe"
  diag.mkdir()?
  let out = sample_run(ctx, "probe", case_dir, ["./bin/probe_session"], null, null, ctx.timeout_secs, fp"{diag}/proc-samples.txt", 90)?
  var assertions: List[Str] = []
  assertions += [f"loader rc={out.rc} timed_out={out.timed_out} elapsed_ms={out.elapsed_ms}"]
  for line in out.stdout.lines() {
    if "vanished from session listing after" in line {
      assertions += [line.trim()]
    }
  }
  let failures_lines = [line for line in out.stdout.lines() if "FAIL" in line]
  assertions += [f"failure lines={failures_lines.len()}"]
  let passed = out.rc == 0 and !out.timed_out and ("probe_session done: failures=0" in out.stdout)
  Ok(ScenarioResult(name: "probe", passed: passed, assertions: assertions, rc: out.rc))
}

proc scenario_iso_orphan(ctx: Context) -> Result[ScenarioResult, Error] {
  let case_dir = prepare_guest_case("iso_orphan", ctx)?
  let work = p"/tmp/f4-01/repro/iso_orphan/work"
  work.remove()?
  fp"{work}/tests".mkdir()?
  fp"{work}/tmp".mkdir()?
  fp"{work}/tests/mixed.xsh".write(MIXED)?
  fp"{work}/tests/peer.xsh".write(PEER)?
  let events = fp"{work}/events.jsonl"
  events.remove()?
  var guest_argv: List[Str] = [
    "./bin/repro_shim",
    guest_path(fp"{case_dir}/bin/xsht"),
    "test",
    "tests/",
    "--events-jsonl",
    guest_path(events),
    "--isolate-files",
  ]
  let diag = fp"{ctx.out_dir}/diagnostics/iso_orphan"
  diag.mkdir()?
  let out = sample_run(ctx, "iso_orphan", case_dir, guest_argv, guest_path(work), guest_path(fp"{work}/tmp"), ctx.timeout_secs, fp"{diag}/proc-samples.txt", 90)?
  let outcomes = read_events(events)?
  let observed = list_join([f"{o.id}={o.outcome}" for o in outcomes] |> sort(), ",")
  let expected = list_join(ISO_ORPHAN_EXPECTED.split(",") |> sort(), ",")
  let combined = out.stdout + out.stderr
  let bad_tokens = [
    "timed out stopping isolated file descendants",
    "could not verify process-family cleanup",
    "the file supervisor failed",
    "the file supervisor could not verify",
  ]
  var bad: List[Str] = []
  for token in bad_tokens {
    if token in combined {
      bad += [token]
    }
  }
  var assertions: List[Str] = [
    f"loader rc={out.rc} timed_out={out.timed_out} elapsed_ms={out.elapsed_ms}",
    f"outcomes match frozen oracle: {observed == expected}",
    f"no supervisor cleanup error: {bad.len() == 0}",
    f"orphan.pid present: {fp"{work}/orphan.pid".exists()?}",
    f"TMPDIR empty after run: {leftover_count(fp"{work}/tmp")? == 0}",
  ]
  if observed != expected {
    assertions += [f"observed={observed}"]
  }
  for token in bad {
    assertions += [f"forbidden stderr/stdout token: {token}"]
  }
  let leftovers = leftover_count(fp"{work}/tmp")?
  if leftovers > 0 {
    assertions += [f"left in TMPDIR: {list_join(leftover_names(fp"{work}/tmp")?, ", ")}"]
  }
  let passed = out.rc == 1 and !out.timed_out and observed == expected and bad.len() == 0 and leftovers == 0
  Ok(ScenarioResult(name: "iso_orphan", passed: passed, assertions: assertions, rc: out.rc))
}

proc scenario_iso_ordinary(ctx: Context) -> Result[ScenarioResult, Error] {
  let case_dir = prepare_guest_case("iso_ordinary", ctx)?
  let work = p"/tmp/f4-01/repro/iso_ordinary/work"
  work.remove()?
  fp"{work}/tests".mkdir()?
  fp"{work}/tmp".mkdir()?
  fp"{work}/tests/broken.xsh".write(BROKEN)?
  fp"{work}/tests/ordinary.xsh".write(ORDINARY)?
  fp"{work}/tests/peer.xsh".write(PEER)?
  warm_prefix(ctx, case_dir)?
  let diag = fp"{ctx.out_dir}/diagnostics/iso_ordinary"
  diag.mkdir()?
  let selections: List[Selection] = [
    Selection(args: [], status: 1),
    Selection(args: ["tests/ordinary.xsh::"], status: 1),
    Selection(args: ["_pass", "peer"], status: 0),
    Selection(args: ["--exact", "tests/ordinary.xsh::b_skip"], status: 0),
    Selection(args: ["--exact-id", "tests/ordinary.xsh::b_skip"], status: 2),
    Selection(args: ["--nocapture", "ordinary"], status: 1),
    Selection(args: ["--fail-fast"], status: 1),
    Selection(args: ["--fail-fast", "ordinary", "peer"], status: 1),
    Selection(args: ["--timeout", "none", "peer", "--force-frames"], status: 0),
  ]
  let gxsht = guest_path(fp"{case_dir}/bin/xsht")
  var mismatches: List[Str] = []
  var index = 0
  for selection in selections {
    var base: List[Str] = ["test"]
    base += selection.args
    base += ["--jobs", "1"]
    var ordinary_argv: List[Str] = ["./bin/repro_shim", gxsht]
    ordinary_argv += base
    var isolated_argv: List[Str] = ["./bin/repro_shim", gxsht]
    isolated_argv += base
    isolated_argv += ["--isolate-files"]
    let work_tmp = guest_path(fp"{work}/tmp")
    let ordinary = sample_run(ctx, f"ordinary-{index}", case_dir, ordinary_argv, guest_path(work), work_tmp, ctx.timeout_secs, fp"{diag}/sampler-ordinary-{index}.txt", 60)?
    let isolated = sample_run(ctx, f"isolated-{index}", case_dir, isolated_argv, guest_path(work), work_tmp, ctx.timeout_secs, fp"{diag}/sampler-isolated-{index}.txt", 60)?
    let leftover = leftover_count(fp"{work}/tmp")?
    if leftover > 0 {
      mismatches += [f"selection {index} left {leftover} entries in TMPDIR: {list_join(leftover_names(fp"{work}/tmp")?, ", ")}"]
    }
    let same = ordinary.rc == isolated.rc and untimed(ordinary.stdout) == untimed(isolated.stdout) and ordinary.stderr == isolated.stderr
    if !same or ordinary.timed_out or isolated.timed_out {
      let args_text = list_join(["--jobs", "1"] + selection.args, " ")
      mismatches += [f"selection {index} ({args_text}) differs"]
      let dump = f"args: {args_text}\n--- ordinary rc={ordinary.rc} timed_out={ordinary.timed_out}\n{ordinary.stdout}\n--- ordinary stderr\n{ordinary.stderr}\n--- isolated rc={isolated.rc} timed_out={isolated.timed_out}\n{isolated.stdout}\n--- isolated stderr\n{isolated.stderr}\n"
      fp"{diag}/diff-{index}.txt".write(dump)?
    }
    if ordinary.rc != selection.status {
      mismatches += [f"selection {index} rc={ordinary.rc} expected={selection.status}"]
    }
    index += 1
  }
  var keep_argv: List[Str] = ["./bin/repro_shim", gxsht, "test", "--keep-temp", "e_pass", "--isolate-files"]
  let keep = sample_run(ctx, "keep-temp", case_dir, keep_argv, guest_path(work), guest_path(fp"{work}/tmp"), ctx.timeout_secs, fp"{diag}/sampler-keep-temp.txt", 60)?
  let kept = leftover_count(fp"{work}/tmp")?
  var assertions: List[Str] = [f"selections matched: {selections.len() - mismatches.len()}/{selections.len()}"]
  for mismatch in mismatches {
    assertions += [mismatch]
  }
  if keep.rc != 0 or keep.timed_out {
    assertions += [f"--keep-temp e_pass rc={keep.rc} expected 0"]
  } else {
    assertions += [f"--keep-temp e_pass rc=0 kept={kept}"]
  }
  let passed = mismatches.len() == 0 and keep.rc == 0 and !keep.timed_out and kept == 1
  Ok(ScenarioResult(name: "iso_ordinary", passed: passed, assertions: assertions, rc: 0))
}

proc scenario_spawn_storm(ctx: Context) -> Result[ScenarioResult, Error] {
  let case_dir = p"/tmp/f4-01/repro/spawn_storm/case"
  case_dir.remove()?
  fp"{case_dir}/bin".mkdir()?
  fp"{case_dir}/.home".mkdir()?
  fp"{case_dir}/.tmp".mkdir()?
  let bin = fp"{case_dir}/bin/spawn_probe"
  var build: List[Str] = [ctx.zigcc, "-O1", "-Wall", "-o", bin.display(), "qualification/xsh/repro/spawn_probe.c"]
  run @build
  let _ = fs.copy_file(ctx.xsht, fp"{case_dir}/bin/xsht", overwrite: true, mode: 0o755)?
  let diag = fp"{ctx.out_dir}/diagnostics/spawn_storm"
  diag.mkdir()?
  var guest_argv: List[Str] = [
    "./bin/spawn_probe",
    guest_path(fp"{case_dir}/bin/xsht"),
    "120",
    "8",
    "2000",
  ]
  let out = sample_run(ctx, "spawn_storm", case_dir, guest_argv, null, null, 180, fp"{diag}/proc-samples.txt", 150)?
  var assertions: List[Str] = [
    f"loader rc={out.rc} timed_out={out.timed_out} elapsed_ms={out.elapsed_ms}",
  ]
  for line in out.stdout.lines() {
    if line.starts_with("spawn_probe done:") {
      assertions += [line.trim()]
    }
  }
  let slow_lines = [line for line in out.stdout.lines() if line.starts_with("spawn ")]
  assertions += [f"slow or failed spawns={slow_lines.len()}"]
  for line in slow_lines {
    assertions += [line.trim()]
  }
  let passed = out.rc == 0 and !out.timed_out and ("spawn_probe done:" in out.stdout) and ("slow=0 " in out.stdout)
  Ok(ScenarioResult(name: "spawn_storm", passed: passed, assertions: assertions, rc: out.rc))
}

proc scenario_top_storm(ctx: Context) -> Result[ScenarioResult, Error] {
  let case_dir = prepare_guest_case("top_storm", ctx)?
  let events = fp"{case_dir}/.tmp/events.jsonl"
  events.remove()?
  var guest_argv: List[Str] = [
    "./bin/repro_shim",
    guest_path(fp"{case_dir}/bin/xsht"),
    "test",
    "--timeout",
    f"{ctx.top_timeout_secs}s",
    "--events-jsonl",
    guest_path(events),
    "tests/xsh/lint-typed-advice.xsh",
    "tests/xsh/lint-strings.xsh",
    "tests/xsh/lint-unused-export.xsh",
    "tests/xsh/lint-size-literal.xsh",
    "tests/xsh/lint-slices-destructuring.xsh",
    "tests/xsh/lint-callables.xsh",
    "tests/xsh/lint-remove-default-boundaries.xsh",
  ]
  let diag = fp"{ctx.out_dir}/diagnostics/top_storm"
  diag.mkdir()?
  let loader_timeout = ctx.top_timeout_secs * 8 + 60
  let out = sample_run(ctx, "top_storm", case_dir, guest_argv, "/tmp/f4-01/xsh-src", null, loader_timeout, fp"{diag}/proc-samples.txt", 120)?
  let outcomes = read_events(events)?
  let combined = out.stdout + out.stderr
  let no_abort = !("native test thread remains running after" in combined)
  var timed_out = 0
  var failed = 0
  var passed_count = 0
  for outcome in outcomes {
    if outcome.outcome == "timed_out" {
      timed_out += 1
    } else if outcome.outcome == "failed" {
      failed += 1
    } else if outcome.outcome == "passed" {
      passed_count += 1
    }
  }
  var assertions: List[Str] = [
    f"loader rc={out.rc} timed_out={out.timed_out} elapsed_ms={out.elapsed_ms}",
    f"no cancellation abort: {no_abort}",
    f"outcomes={outcomes.len()} passed={passed_count} failed={failed} timed_out={timed_out}",
  ]
  if !no_abort {
    for line in combined.lines() {
      if "native test thread remains running" in line {
        assertions += [f"stderr: {line.trim()}"]
      }
    }
  }
  let passed = !out.timed_out and no_abort and outcomes.len() > 0
  Ok(ScenarioResult(name: "top_storm", passed: passed, assertions: assertions, rc: out.rc))
}

# The full scripts.top selection: every tests/xsh/*.xsh file with xsht's default per-test
# timeout (120 s), exactly as the frozen scripts.top case runs it, while sampling the guest
# processes. Fails when xsht aborts with `native test thread remains running after 6s of
# cancellation` (the run stops before emitting a run_finished event).
proc scenario_corpus(ctx: Context) -> Result[ScenarioResult, Error] {
  let case_dir = prepare_guest_case("corpus", ctx)?
  let events = fp"{case_dir}/.tmp/events.jsonl"
  events.remove()?
  let listing = run.text sh -c r"cd /tmp/f4-01/xsh-src && ls tests/xsh/*.xsh"
  var files: List[Str] = []
  for line in listing.lines() {
    let name = line.trim()
    if name.ends_with(".xsh") {
      files += [name]
    }
  }
  var guest_argv: List[Str] = [
    "./bin/repro_shim",
    guest_path(fp"{case_dir}/bin/xsht"),
    "test",
    "--events-jsonl",
    guest_path(events),
  ]
  for file in files {
    guest_argv += [file]
  }
  let diag = fp"{ctx.out_dir}/diagnostics/corpus"
  diag.mkdir()?
  let out = sample_run(ctx, "corpus", case_dir, guest_argv, "/tmp/f4-01/xsh-src", null, ctx.timeout_secs, fp"{diag}/proc-samples.txt", ctx.timeout_secs)?
  let outcomes = read_events(events)?
  let combined = out.stdout + out.stderr
  let no_abort = !("native test thread remains running after" in combined)
  let finished = "run_finished" in events.read_text()?
  var cancelled = 0
  var timed_out = 0
  var failed = 0
  var passed_count = 0
  for outcome in outcomes {
    if outcome.outcome == "cancelled" {
      cancelled += 1
    } else if outcome.outcome == "timed_out" {
      timed_out += 1
    } else if outcome.outcome == "failed" {
      failed += 1
    } else if outcome.outcome == "passed" {
      passed_count += 1
    }
  }
  var assertions: List[Str] = [
    f"files={files.len()} loader rc={out.rc} timed_out={out.timed_out} elapsed_ms={out.elapsed_ms}",
    f"no cancellation abort: {no_abort}",
    f"run_finished event: {finished}",
    f"outcomes={outcomes.len()} passed={passed_count} failed={failed} timed_out={timed_out} cancelled={cancelled}",
  ]
  if !no_abort {
    for line in combined.lines() {
      if "native test thread remains running" in line {
        assertions += [f"stderr: {line.trim()}"]
      }
    }
  }
  let passed = !out.timed_out and no_abort and finished and outcomes.len() > 0
  Ok(ScenarioResult(name: "corpus", passed: passed, assertions: assertions, rc: out.rc))
}

# The full scripts.stdlib selection (every tests/xsh/stdlib/*.xsh) with xsht's default
# per-test timeout while sampling. Aborts observed on the runners (exit status 141,
# SIGPIPE, before a run_finished event) fail the scenario.
proc scenario_stdlib(ctx: Context) -> Result[ScenarioResult, Error] {
  let case_dir = prepare_guest_case("stdlib", ctx)?
  let events = fp"{case_dir}/.tmp/events.jsonl"
  events.remove()?
  let listing = run.text sh -c r"cd /tmp/f4-01/xsh-src && ls tests/xsh/stdlib/*.xsh"
  var files: List[Str] = []
  for line in listing.lines() {
    let name = line.trim()
    if name.ends_with(".xsh") {
      files += [name]
    }
  }
  var guest_argv: List[Str] = [
    "./bin/repro_shim",
    guest_path(fp"{case_dir}/bin/xsht"),
    "test",
    "--events-jsonl",
    guest_path(events),
  ]
  for file in files {
    guest_argv += [file]
  }
  let diag = fp"{ctx.out_dir}/diagnostics/stdlib"
  diag.mkdir()?
  let out = sample_run(ctx, "stdlib", case_dir, guest_argv, "/tmp/f4-01/xsh-src", null, ctx.timeout_secs, fp"{diag}/proc-samples.txt", ctx.timeout_secs)?
  let outcomes = read_events(events)?
  let combined = out.stdout + out.stderr
  let no_abort = !("native test thread remains running after" in combined)
  let finished = "run_finished" in events.read_text()?
  var cancelled = 0
  var timed_out = 0
  var failed = 0
  var passed_count = 0
  for outcome in outcomes {
    if outcome.outcome == "cancelled" {
      cancelled += 1
    } else if outcome.outcome == "timed_out" {
      timed_out += 1
    } else if outcome.outcome == "failed" {
      failed += 1
    } else if outcome.outcome == "passed" {
      passed_count += 1
    }
  }
  var assertions: List[Str] = [
    f"files={files.len()} loader rc={out.rc} timed_out={out.timed_out} elapsed_ms={out.elapsed_ms}",
    f"no cancellation abort: {no_abort}",
    f"run_finished event: {finished}",
    f"outcomes={outcomes.len()} passed={passed_count} failed={failed} timed_out={timed_out} cancelled={cancelled}",
  ]
  if !finished {
    for line in combined.lines() {
      if "SIGPIPE" in line or "signal 13" in line {
        assertions += [f"output: {line.trim()}"]
      }
    }
  }
  let passed = !out.timed_out and no_abort and finished and outcomes.len() > 0
  Ok(ScenarioResult(name: "stdlib", passed: passed, assertions: assertions, rc: out.rc))
}

# SIGPIPE handling in xsht: the first run signals SIGPIPE to itself (a process
# that ignores it survives); the second runs tests/xsh/process-duplex.xsh, whose
# write_stdin to a child that closed stdin raises SIGPIPE and must become EPIPE.
# Runs sigspawn.c in each spawner mode: SIGPIPE is ignored, then writes to a
# readerless pipe run concurrently with spawns. A mode that dies with SIGPIPE
# (rc 141) or sees a non-ignored disposition fails.
proc scenario_sigspawn(ctx: Context) -> Result[ScenarioResult, Error] {
  let diag = fp"{ctx.out_dir}/diagnostics/sigspawn"
  diag.mkdir()?
  var assertions: List[Str] = []
  var all_ok = true
  for mode in ["plain", "def", "mask", "both", "fork", "forkdef", "defpipe"] {
    let case_dir = fp"/tmp/f4-01/repro/sigspawn/{mode}"
    case_dir.remove()?
    fp"{case_dir}/bin".mkdir()?
    fp"{case_dir}/.home".mkdir()?
    fp"{case_dir}/.tmp".mkdir()?
    let bin = fp"{case_dir}/bin/sigspawn"
    var build: List[Str] = [ctx.zigcc, "-O1", "-Wall", "-o", bin.display(), "qualification/xsh/repro/sigspawn.c"]
    run @build
    let out = sample_run(ctx, f"sigspawn-{mode}", case_dir, ["./bin/sigspawn", mode], null, null, 30, fp"{diag}/{mode}.samples", 40)?
    fp"{diag}/{mode}.stdout".write(out.stdout)?
    fp"{diag}/{mode}.stderr".write(out.stderr)?
    let done = "sigspawn done" in out.stdout
    let epipe_zero = "epipe=0" in out.stdout
    let ok = out.rc == 0 and done and !epipe_zero
    if !ok {
      all_ok = false
    }
    assertions += [f"mode={mode} rc={out.rc} timed_out={out.timed_out} done={done} ok={ok}"]
    if !ok {
      for line in out.stdout.lines() {
        assertions += [f"  {mode}: {line.trim()}"]
      }
    }
  }
  let passed = all_ok
  Ok(ScenarioResult(name: "sigspawn", passed: passed, assertions: assertions, rc: 0))
}

# Watches the SIGPIPE disposition and the guest /proc/self/status signal masks
# while posix_spawn runs with POSIX_SPAWN_SETSIGDEF for SIGPIPE: "nowrite" does
# not write to the pipe at all, "latewrite" writes only after 120 spawns and
# "defpipe" writes throughout.
proc scenario_sigdiag(ctx: Context) -> Result[ScenarioResult, Error] {
  let diag = fp"{ctx.out_dir}/diagnostics/sigdiag"
  diag.mkdir()?
  var assertions: List[Str] = []
  var all_ok = true
  for mode in ["nowrite", "latewrite", "defpipe", "cow", "directwatch", "spawncheck"] {
    let case_dir = fp"/tmp/f4-01/repro/sigdiag/{mode}"
    case_dir.remove()?
    fp"{case_dir}/bin".mkdir()?
    fp"{case_dir}/.home".mkdir()?
    fp"{case_dir}/.tmp".mkdir()?
    let bin = fp"{case_dir}/bin/sigdiag"
    var build: List[Str] = [ctx.zigcc, "-O1", "-Wall", "-o", bin.display(), "qualification/xsh/repro/sigdiag.c"]
    run @build
    let out = sample_run(ctx, f"sigdiag-{mode}", case_dir, ["./bin/sigdiag", mode], null, null, 30, fp"{diag}/{mode}.samples", 40)?
    fp"{diag}/{mode}.stdout".write(out.stdout)?
    fp"{diag}/{mode}.stderr".write(out.stderr)?
    let marker = f"sigdiag {mode} "
    let done = marker in out.stdout
    var ok = out.rc == 0 and done
    if mode == "spawncheck" {
      # plain: the compat replay carries SIG_IGN (execenv's mask includes
      # SIGPIPE); SETSIGDEF{SIGPIPE}: the runtime resets it in the child;
      # SETSIGDEF{SIGHUP}: HUP resets while SIGPIPE stays replayed.
      let want_plain = "CHILDDISP plain PIPE=ignore HUP=ignore" in out.stdout
      let want_pipe = "CHILDDISP defpipe PIPE=default HUP=ignore" in out.stdout
      let want_hup = "CHILDDISP defhup PIPE=ignore HUP=default" in out.stdout
      assertions += [f"  spawncheck: plain={want_plain} defpipe={want_pipe} defhup={want_hup}"]
      if !(want_plain and want_pipe and want_hup) {
        ok = false
      }
    }
    if !ok {
      all_ok = false
    }
    assertions += [f"mode={mode} rc={out.rc} timed_out={out.timed_out} done={done} ok={ok}"]
    if !ok {
      for line in out.stdout.lines() {
        if "CHILDDISP" in line or "sigdiag " in line {
          assertions += [f"  {mode}: {line.trim()}"]
        }
      }
      for line in out.stderr.lines() {
        if "STATUS " in line or "WATCH" in line or "LATEWRITE" in line or "DISPOSITION" in line or "SPAWN" in line or "COW-CHANGE" in line or "SLOT" in line {
          assertions += [f"  {mode}: {line.trim()}"]
        }
      }
    }
  }
  let g = sigdiag_gdbwatch(ctx, diag)?
  assertions += g.assertions
  if !g.ok {
    all_ok = false
  }
  let passed = all_ok
  Ok(ScenarioResult(name: "sigdiag", passed: passed, assertions: assertions, rc: 0))
}

# Runs sigdiag gdbwatch: the guest resolves sig_handlers[SIGPIPE] in its mapped
# libsystem_kernel.dylib, writes the host pid and addresses to addr, and waits
# for go. An external gdb (attached to the guest process) arms a hardware
# watchpoint on the slot and conditional breakpoints on sigaction/sys_sigaction
# for writes, reports them, and detaches.
type GdbwatchResult = {ok: Bool, assertions: List[Str]}

proc sigdiag_gdbwatch(ctx: Context, diag: Path) -> Result[GdbwatchResult, Error] {
  var assertions: List[Str] = []
  let mode = "gdbwatch"
  let case_dir = fp"/tmp/f4-01/repro/sigdiag/{mode}"
  case_dir.remove()?
  fp"{case_dir}/bin".mkdir()?
  fp"{case_dir}/.home".mkdir()?
  fp"{case_dir}/.tmp".mkdir()?
  let bin = fp"{case_dir}/bin/sigdiag"
  var build: List[Str] = [ctx.zigcc, "-O1", "-Wall", "-o", bin.display(), "qualification/xsh/repro/sigdiag.c"]
  run @build
  # Handshake files stay outside case_dir: the loader fails the run when
  # anything inside the fixture directory changes.
  let hs_dir = p"/tmp/f4-01/repro/sigdiag/gdbwatch-hs"
  hs_dir.remove()?
  hs_dir.mkdir()?
  let addr_path = fp"{hs_dir}/addr"
  let go_path = fp"{hs_dir}/go"
  let ready_path = fp"{hs_dir}/ready"
  addr_path.write("")?
  go_path.write("")?
  ready_path.write("")?
  let out_path = fp"{diag}/gdbwatch.stdout"
  let err_path = fp"{diag}/gdbwatch.stderr"
  let gdb_out = fp"{diag}/gdbwatch.gout"
  let gdb_err = fp"{diag}/gdbwatch.gerr"
  let script_path = fp"{diag}/gdbwatch.cmds"
  let gdb_log = fp"{diag}/gdbwatch.gdb.txt"
  var cmd: List[Str] = [
    "python3",
    "runtime/loader/loader.py",
    "--runtime-root",
    ctx.runtime_root,
    "--case-dir",
    case_dir.display(),
    "--timeout",
    "45",
    "--mode",
    "nonroot",
    "--env",
    "XSH_CODEGEN=llvm",
    "--env",
    "XSH_DEV_LINKER=system",
    "--env",
    "SSL_CERT_FILE=/etc/ssl/cert.pem",
    "--",
    "./bin/sigdiag",
    mode,
  ]
  let home = fp"{case_dir}/.home".display()
  let tmp = fp"{case_dir}/.tmp".display()
  let rc = env ({HOME: home, TMPDIR: tmp, LANG: "C.UTF-8"}) {
    let loader = spawn run --timeout=60s @cmd > $out_path 2> $err_path ?
    var info = ""
    var tries = 0
    while info == "" and tries < 400 {
      time.sleep(50ms)
      info = read_optional(addr_path)
      tries += 1
    }
    if info != "" {
      var hostpid = ""
      var slot = ""
      var sysact = ""
      var dsigact = ""
      for line in info.lines() {
        let parts = line.trim().split("=")
        if parts.len() == 2 {
          if parts[0] == "hostpid" { hostpid = parts[1] }
          if parts[0] == "slot" { slot = parts[1] }
          if parts[0] == "sys_sigaction" { sysact = parts[1] }
          if parts[0] == "dsigaction" { dsigact = parts[1] }
        }
      }
      var script = "set pagination off\nset confirm off\n"
      script += "info proc mappings\n"
      var slot_ok = slot != "" and slot != "0x0" and slot != "0"
      if slot_ok {
        script += f"watch *(unsigned long long*){slot}\n"
      }
      var next = 2
      if dsigact != "" and dsigact != "0x0" and dsigact != "0" {
        script += f"break *{dsigact} if $x1 != 0\ncommands {next}\nsilent\nprintf \"SIGACT-ENTRY inf=%d thr=%d sig=%lx nsv=%lx osv=%lx ret=%lx handler=%lx\\n\", $_inferior, $_thread, $x0, $x1, $x2, $x30, *(unsigned long*)$x1\nx/2gx $x29\nx/32gx $sp\ncontinue\nend\n"
        next += 1
      }
      if sysact != "" and sysact != "0x0" and sysact != "0" {
        script += f"break *{sysact} if $x1 != 0\ncommands {next}\nsilent\nprintf \"SYSACT-ENTRY inf=%d thr=%d sig=%lx nsa=%lx osa=%lx ret=%lx handler=%lx\\n\", $_inferior, $_thread, $x0, $x1, $x2, $x30, *(unsigned long*)$x1\nx/2gx $x29\nx/32gx $sp\ncontinue\nend\n"
        next += 1
      }
      script += f"shell echo ready > {ready_path.display()}\n"
      script += "continue\n"
      script += "printf \"WATCH-HIT pc=%lx sp=%lx\\n\", $pc, $sp\n"
      script += "bt 16\n"
      script += "info registers x0 x1 x2 x8 x29 x30 sp pc\n"
      script += "x/8i $pc\n"
      script += "x/32gx $sp\n"
      script += "detach\nquit\n"
      script_path.write(script)?
      var gdb_cmd: List[Str] = ["sudo", "-n", "gdb", "-batch", "-p", hostpid, "-x", script_path.display()]
      let gdb = spawn run --timeout=40s @gdb_cmd > $gdb_out 2> $gdb_err ?
      var armed = false
      var t2 = 0
      while !armed and t2 < 300 {
        time.sleep(50ms)
        armed = read_optional(ready_path) != ""
        t2 += 1
      }
      let _ = go_path.write("go")?
      let _ = wait gdb?
      gdb_log.write(read_optional(gdb_out) + read_optional(gdb_err))?
    }
    let status = wait loader?
    status.exit_code() ?? -1
  }?
  let out_text = read_optional(out_path)
  let err_text = read_optional(err_path)
  let done = "sigdiag gdbwatch survived" in out_text
  let ok = rc == 0 and done
  assertions += [f"mode=gdbwatch rc={rc} done={done} ok={ok}"]
  for line in out_text.lines() {
    if "SLOT" in line or "sigdiag gdbwatch" in line {
      assertions += [f"  out: {line.trim()}"]
    }
  }
  for line in read_optional(gdb_log).lines() {
    if "WATCH-HIT" in line or "SIGACT-ENTRY" in line or "SYSACT-ENTRY" in line or "watchpoint" in line or "Breakpoint" in line {
      assertions += [f"  gdb: {line.trim()}"]
    }
  }
  if !ok {
    for line in err_text.lines() {
      if "STATUS " in line or "WATCH" in line or "SLOT" in line or "gdbwatch:" in line {
        assertions += [f"  gdbwatch: {line.trim()}"]
      }
    }
  }
  Ok({ok: ok, assertions: assertions})
}

proc scenario_duplex(ctx: Context) -> Result[ScenarioResult, Error] {
  let diag = fp"{ctx.out_dir}/diagnostics/duplex"
  diag.mkdir()?
  let probe_case = p"/tmp/f4-01/repro/duplex/probe/case"
  probe_case.remove()?
  fp"{probe_case}/bin".mkdir()?
  fp"{probe_case}/.home".mkdir()?
  fp"{probe_case}/.tmp".mkdir()?
  let probe_bin = fp"{probe_case}/bin/sigprobe"
  var build: List[Str] = [ctx.zigcc, "-O1", "-Wall", "-o", probe_bin.display(), "qualification/xsh/repro/sigprobe.c"]
  run @build
  let probe_out = sample_run(ctx, "sigprobe", probe_case, ["./bin/sigprobe"], null, null, ctx.timeout_secs, null, 60)?
  fp"{diag}/sigprobe.stdout".write(probe_out.stdout)?
  fp"{diag}/sigprobe.stderr".write(probe_out.stderr)?
  let probe_ok = probe_out.rc == 0 and "survived SIGPIPE to self" in probe_out.stdout
  let spawn_case = p"/tmp/f4-01/repro/duplex/spawn/case"
  spawn_case.remove()?
  fp"{spawn_case}/bin".mkdir()?
  fp"{spawn_case}/.home".mkdir()?
  fp"{spawn_case}/.tmp".mkdir()?
  let spawn_bin = fp"{spawn_case}/bin/sigspawn"
  var build_spawn: List[Str] = [ctx.zigcc, "-O1", "-Wall", "-o", spawn_bin.display(), "qualification/xsh/repro/sigspawn.c"]
  run @build_spawn
  let spawn_out = sample_run(ctx, "sigspawn", spawn_case, ["./bin/sigspawn"], null, null, ctx.timeout_secs, null, 120)?
  fp"{diag}/sigspawn.stdout".write(spawn_out.stdout)?
  fp"{diag}/sigspawn.stderr".write(spawn_out.stderr)?
  let spawn_ok = spawn_out.rc == 0 and "sigspawn done" in spawn_out.stdout and "epipe=0" not in spawn_out.stdout
  let case_dir = prepare_guest_case("duplex", ctx)?
  let events = fp"{case_dir}/.tmp/events.jsonl"
  events.remove()?
  var guest_argv: List[Str] = [
    "./bin/repro_shim",
    guest_path(fp"{case_dir}/bin/xsht"),
    "test",
    "--events-jsonl",
    guest_path(events),
    "tests/xsh/process-duplex.xsh",
  ]
  let out = sample_run(ctx, "duplex", case_dir, guest_argv, "/tmp/f4-01/xsh-src", null, ctx.timeout_secs, fp"{diag}/proc-samples.txt", 120)?
  let outcomes = read_events(events)?
  let combined = out.stdout + out.stderr
  let no_abort = !("native test thread remains running after" in combined)
  let finished = "run_finished" in events.read_text()?
  var passed_count = 0
  var failed = 0
  for outcome in outcomes {
    if outcome.outcome == "passed" {
      passed_count += 1
    } else if outcome.outcome == "failed" {
      failed += 1
    }
  }
  let assertions: List[Str] = [
    f"sigprobe rc={probe_out.rc} ok={probe_ok}",
    f"sigspawn rc={spawn_out.rc} ok={spawn_ok}",
    f"loader rc={out.rc} timed_out={out.timed_out} elapsed_ms={out.elapsed_ms}",
    f"no cancellation abort: {no_abort}",
    f"run_finished event: {finished}",
    f"outcomes={outcomes.len()} passed={passed_count} failed={failed}",
  ]
  let passed = probe_ok and spawn_ok and !out.timed_out and out.rc == 0 and no_abort and finished and outcomes.len() > 0
  Ok(ScenarioResult(name: "duplex", passed: passed, assertions: assertions, rc: out.rc))
}

proc scenario_top_timeout(ctx: Context) -> Result[ScenarioResult, Error] {
  let case_dir = prepare_guest_case("top_timeout", ctx)?
  let events = fp"{case_dir}/.tmp/events.jsonl"
  events.remove()?
  var guest_argv: List[Str] = [
    "./bin/repro_shim",
    guest_path(fp"{case_dir}/bin/xsht"),
    "test",
    "--jobs",
    "1",
    "--timeout",
    f"{ctx.top_timeout_secs}s",
    "--events-jsonl",
    guest_path(events),
    "--exact-id",
    TOP_TIMEOUT_ID,
    "--exact-id",
    TOP_GUARD_ID,
  ]
  let diag = fp"{ctx.out_dir}/diagnostics/top_timeout"
  diag.mkdir()?
  let loader_timeout = ctx.top_timeout_secs + 120
  let out = sample_run(ctx, "top_timeout", case_dir, guest_argv, "/tmp/f4-01/xsh-src", null, loader_timeout, fp"{diag}/proc-samples.txt", ctx.top_timeout_secs + 60)?
  let outcomes = read_events(events)?
  var target_ok = false
  var guard_ok = false
  for outcome in outcomes {
    if outcome.id == TOP_TIMEOUT_ID and outcome.outcome == "timed_out" {
      target_ok = true
    }
    if outcome.id == TOP_GUARD_ID and outcome.outcome == "passed" {
      guard_ok = true
    }
  }
  let combined = out.stdout + out.stderr
  let no_abort = !("native test thread remains running after" in combined)
  let observed = list_join([f"{o.id}={o.outcome}" for o in outcomes], ",")
  var assertions: List[Str] = [
    f"loader rc={out.rc} timed_out={out.timed_out} elapsed_ms={out.elapsed_ms}",
    f"target outcome timed_out: {target_ok}",
    f"guard test passed after the timeout: {guard_ok}",
    f"no cancellation abort: {no_abort}",
    f"outcomes: {observed}",
  ]
  if !no_abort {
    for line in combined.lines() {
      if "native test thread remains running" in line {
        assertions += [f"stderr: {line.trim()}"]
      }
    }
  }
  let passed = !out.timed_out and target_ok and guard_ok and no_abort
  Ok(ScenarioResult(name: "top_timeout", passed: passed, assertions: assertions, rc: out.rc))
}

proc parse_run_args(argv: List[Str]) -> Result[RunPlan] {
  var runtime_root = env.get_or("RUNTIME_ROOT", "/opt/darling")?
  var scenarios = env.get_or("SCENARIOS", "probe,iso_orphan,iso_ordinary,top_timeout,spawn_storm,top_storm,corpus,stdlib")?
  var out_dir = fp".work/tmp/xsht-repro"
  var zigcc = "toolchain/zigcc"
  var xsht = "/tmp/f4-01/xsh-src/target/aarch64-apple-darwin/verification/xsht"
  var xsh = "/tmp/f4-01/xsh-src/target/aarch64-apple-darwin/verification/xsh"
  var timeout_secs = 180
  var top_timeout_secs = 20
  var sample_interval_ms = 500
  var i = 0
  while i < argv.len() {
    let key = argv[i]
    if i + 1 >= argv.len() {
      fail f"missing value for {key}"
    }
    let value = argv[i + 1]
    if key == "--scenarios" {
      scenarios = value
    } else if key == "--runtime-root" {
      runtime_root = value
    } else if key == "--out-dir" {
      out_dir = fp"{value}"
    } else if key == "--zigcc" {
      zigcc = value
    } else if key == "--xsht" {
      xsht = value
    } else if key == "--xsh" {
      xsh = value
    } else if key == "--timeout" {
      timeout_secs = value.parse_int()?
    } else if key == "--top-timeout" {
      top_timeout_secs = value.parse_int()?
    } else if key == "--sample-interval-ms" {
      sample_interval_ms = value.parse_int()?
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
    xsht: fp"{xsht}",
    xsh: fp"{xsh}",
    sampler: fp"",
    timeout_secs: timeout_secs,
    top_timeout_secs: top_timeout_secs,
    sample_interval_ms: sample_interval_ms,
  )
  Ok(RunPlan(ctx: ctx, scenarios: scenarios))
}

proc run_scenarios(ctx_in: Context, scenarios: List[Str]) -> Result[Unit, Error] {
  let sampler = build_sampler(ctx_in.zigcc)?
  let ctx = Context(
    runtime_root: ctx_in.runtime_root,
    out_dir: ctx_in.out_dir,
    zigcc: ctx_in.zigcc,
    xsht: ctx_in.xsht,
    xsh: ctx_in.xsh,
    sampler: sampler,
    timeout_secs: ctx_in.timeout_secs,
    top_timeout_secs: ctx_in.top_timeout_secs,
    sample_interval_ms: ctx_in.sample_interval_ms,
  )
  let diag = fp"{ctx.out_dir}/diagnostics"
  diag.mkdir()?
  var results: List[ScenarioResult] = []
  for name in scenarios {
    let scenario = name.trim()
    if scenario == "probe" {
      results += [report(scenario_probe(ctx)?)]
    } else if scenario == "iso_orphan" {
      results += [report(scenario_iso_orphan(ctx)?)]
    } else if scenario == "iso_ordinary" {
      results += [report(scenario_iso_ordinary(ctx)?)]
    } else if scenario == "spawn_storm" {
      results += [report(scenario_spawn_storm(ctx)?)]
    } else if scenario == "top_storm" {
      results += [report(scenario_top_storm(ctx)?)]
    } else if scenario == "corpus" {
      results += [report(scenario_corpus(ctx)?)]
    } else if scenario == "stdlib" {
      results += [report(scenario_stdlib(ctx)?)]
    } else if scenario == "duplex" {
      results += [report(scenario_duplex(ctx)?)]
    } else if scenario == "sigspawn" {
      results += [report(scenario_sigspawn(ctx)?)]
    } else if scenario == "sigdiag" {
      results += [report(scenario_sigdiag(ctx)?)]
    } else if scenario == "top_timeout" {
      results += [report(scenario_top_timeout(ctx)?)]
    } else {
      fail f"unknown scenario {scenario}"
    }
  }
  fp"{diag}/summary.json".write(json.encode(results)? + "\n")?
  let failed = [r.name for r in results if !r.passed]
  print f"reproducer summary: {results.len()} scenarios, failed={list_join(failed, ",")}"
  Ok(())
}

proc read_optional(path: Path) -> Str {
  if let Ok(text) = path.read_text() {
    return text
  }
  ""
}

# Watches /proc for a guest thread that stays in state R with syscall "running"
# (a userspace spin) for a few samples and captures gdb backtraces of its process.
# The xsht corpus abort has a pre-exec posix_spawn child (single-threaded, comm
# xsht-test-<n>) or a test thread of the xsht runner spinning in userspace.
proc spin_watch(out_in: Str, stop_in: Str) -> Result[Unit, Error] {
  let out = fp"{out_in}"
  let stop = fp"{stop_in}"
  out.mkdir()?
  var counts: List[Str] = []
  var dumped: List[Str] = []
  var dumps = 0
  while !stop.exists()? {
    for entry in fs.children(p"/proc")? {
      if let Ok(pid) = entry.name.parse_int() {
        let dir = fp"/proc/{entry.name}"
        let comm = read_optional(fp"{dir}/comm").trim()
        let cmdline = read_optional(fp"{dir}/cmdline")
        let is_xsht = comm.starts_with("xsht-test-") or (comm == "main" and "bin/xsht test" in cmdline)
        if is_xsht {
          if let Ok(tasks) = fs.children(fp"{dir}/task") {
            for task in tasks {
              let key = f"{entry.name}-{task.name}"
              let tdir = fp"{dir}/task/{task.name}"
              let stat = read_optional(fp"{tdir}/stat")
              let fields = stat.split(") ")
              var running = false
              if fields.len() >= 2 {
                if fields[1].starts_with("R ") and read_optional(fp"{tdir}/syscall").trim().starts_with("running") {
                  running = true
                }
              }
              if running and !(key in dumped) {
                var n = 1
                var next_counts: List[Str] = []
                for row in counts {
                  let parts = row.split(":")
                  if parts.len() == 2 and parts[0] == key {
                    if let Ok(previous) = parts[1].parse_int() {
                      n = previous + 1
                    }
                  } else {
                    next_counts += [row]
                  }
                }
                next_counts += [f"{key}:{n}"]
                counts = next_counts
                if n >= 4 and dumps < 8 {
                  dumps += 1
                  dumped += [key]
                  let report = fp"{out}/spin-{key}.txt"
                  let _ = report.write(f"pid={entry.name} tid={task.name} comm={comm}\ncmdline={cmdline}\nmaps:\n" + read_optional(fp"{dir}/maps"))
                  let ex: List[Str] = [
                    "gdb",
                    "-p",
                    f"{pid}",
                    "-batch",
                    "-ex",
                    "set pagination off",
                    "-ex",
                    "info threads",
                    "-ex",
                    "thread apply all bt",
                    "-ex",
                    r"x/16i $pc",
                    "-ex",
                    "info registers",
                  ]
                  if let Ok(captured) = run.capture --text @ex {
                    fp"{out}/gdb-{key}.txt".write(captured.stdout + captured.stderr)?
                  } else {
                    let sudo_ex: List[Str] = ["sudo", "-n", @ex]
                    if let Ok(captured) = run.capture --text @sudo_ex {
                      fp"{out}/gdb-{key}.txt".write(captured.stdout + captured.stderr)?
                    }
                  }
                }
              } else {
                var next_counts: List[Str] = []
                for row in counts {
                  if !row.starts_with(key + ":") {
                    next_counts += [row]
                  }
                }
                counts = next_counts
              }
            }
          }
        }
      }
    }
    time.sleep(250ms)
  }
  Ok(())
}

proc install_gdb() -> Result[Unit, Error] {
  var update: List[Str] = ["sudo", "apt-get", "update", "-qq"]
  run @update
  var install: List[Str] = ["sudo", "apt-get", "install", "-y", "-qq", "gdb"]
  run @install
  Ok(())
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

proc build_products() -> Result[Unit, Error] {
  p".work/tmp/prebuild".mkdir()?
  var build: List[Str] = ["sh", "qualification/xsh/scripts/candidate_run.sh", "build", ".work/tmp/prebuild"]
  run @build
  Ok(())
}

let argv = args
if argv.len() < 1 {
  eprint "usage: run_repro.xsh <install-runtime|install-gdb|setup|build|run|spin-watch> [options]"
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
} else if command == "install-gdb" {
  install_gdb()?
} else if command == "spin-watch" {
  if rest.len() < 2 {
    eprint "usage: run_repro.xsh spin-watch OUTDIR STOPFILE"
    exit 64
  }
  spin_watch(rest[0], rest[1])?
} else if command == "run" {
  let plan = parse_run_args(rest)?
  run_scenarios(plan.ctx, plan.scenarios.split(","))?
  let summary_path = fp"{plan.ctx.out_dir}/diagnostics/summary.json"
  let summary = json.read(summary_path)?
  let results = summary.require(List[ScenarioResult])?
  let failed = [r for r in results if !r.passed]
  exit 1 if failed.len() > 0
} else {
  eprint f"usage: run_repro.xsh <install-runtime|install-gdb|setup|build|run|spin-watch> [options]; unknown command {command}"
  exit 64
}
