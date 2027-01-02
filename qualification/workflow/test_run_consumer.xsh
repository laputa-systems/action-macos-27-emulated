##! Self-tests for qualification/workflow/run_consumer_lib.xsh.
##!
##! Run with:
##!   sh tools/xsh-run aarch64-unknown-linux-musl tools/xsh-runtime.lock \
##!     qualification/workflow/test_run_consumer.xsh

use run_consumer_lib

type TestTarget = {kind: List[Str], name: Str}
type TestProfile = {test: Bool}
type TestMessage = {
  reason: Str,
  executable: Str?,
  manifest_path: Str?,
  target: TestTarget?,
  profile: TestProfile?,
  message: TestCompilerMessage?,
}
type TestCompilerMessage = {level: Str, rendered: Str}

proc require_true(label: Str, condition: Bool) {
  if !condition {
    fail f"selftest failed: {label}"
  }
}

proc require_str(label: Str, actual: Str, expected: Str) {
  if actual != expected {
    fail f"selftest failed: {label}: got '{actual}', expected '{expected}'"
  }
}

proc require_int(label: Str, actual: Int, expected: Int) {
  if actual != expected {
    fail f"selftest failed: {label}: got {actual}, expected {expected}"
  }
}

let rows = run_consumer_lib.load_consumers(p"qualification/workflow/consumers.tsv")?
require_int("manifest row count", rows.len(), 3)
let names = [row.name for row in rows]
require_true("manifest order", names.join(",") == "hi-lite,jaq,srv")
require_str("manifest repository", rows[0].repository, "laputa-systems/hi-lite")

require_int("select all", run_consumer_lib.select_consumers(rows, "all")?.len(), 3)
let subset = run_consumer_lib.select_consumers(rows, "srv, hi-lite")?
require_true("select order", [row.name for row in subset].join(",") == "srv,hi-lite")
let bad = run_consumer_lib.select_consumers(rows, "missing")
require_true("unknown consumer is rejected", bad is Err(_))

let matrix = run_consumer_lib.matrix_entries(rows, "srv,hi-lite")?
require_int("matrix count", matrix.len(), 2)
require_str("matrix name", matrix[0].name, "srv")
require_str("matrix repository", matrix[0].repository, "laputa-systems/srv")

tempdir dir {
  let output = dir / "github-output"
  output.write("existing\n")?
  let _ = run_consumer_lib.prepare_matrix(rows, "srv", output)?
  let text = output.read_text()?
  require_true("matrix output keeps prior lines", text.starts_with("existing\nmatrix="))
  require_true("matrix output contains srv", "\"name\":\"srv\"" in text)
}

let toolchain_dir = p"qualification/workflow"
let channel = run_consumer_lib.toolchain_channel(toolchain_dir)?
require_true("missing toolchain file returns null", channel == null)

tempdir dir {
  fp"{dir.display()}/rust-toolchain.toml".write("[toolchain]\nchannel = \"nightly-2026-11-09\"\n")?
  let found = run_consumer_lib.toolchain_channel(dir)?
  require_true("toolchain channel parsed", found == "nightly-2026-11-09")
}

let argv = run_consumer_lib.build_command("/usr/bin/cargo", rows[0])
require_str("build command program", argv[0], "/usr/bin/cargo")
require_str("build command subcommand", argv[1], "test")
require_true("build command carries locked", "--locked" in argv)
require_true("build command clears SDKROOT value", "env.SDKROOT.value=''" in argv)
require_true("build command clears SDKROOT relative", "env.SDKROOT.relative=false" in argv)
require_true("build command requests json", "--message-format=json" in argv)
require_true("build command targets darwin", "aarch64-apple-darwin" in argv)

require_str("sanitize separators", run_consumer_lib.sanitize("laputa-hi-lite/api v2"), "laputa-hi-lite-api-v2")
require_str("sanitize empty fallback", run_consumer_lib.sanitize("!!!"), "target")

let libtest_text = r"""running 4 tests
test a::one ... ok
test a::two ... FAILED
test a::three ... ignored, needs a tool
test a::panics - should panic ... ok

test result: FAILED. 2 passed; 1 failed; 1 ignored; 0 measured; 0 filtered out; finished in 0.01s
"""
let parsed = run_consumer_lib.parse_libtest(libtest_text)?
require_str("libtest passed", parsed.tests.get("a::one") ?? "", "passed")
require_str("libtest failed", parsed.tests.get("a::two") ?? "", "failed")
require_str("libtest ignored", parsed.tests.get("a::three") ?? "", "ignored")
require_str("libtest should panic", parsed.tests.get("a::panics") ?? "", "passed")
require_int("libtest summary count", parsed.summaries.len(), 1)
require_int("libtest summary failed", parsed.summaries[0].failed, 1)
require_str("libtest summary result", parsed.summaries[0].result, "FAILED")

let custom_text = "collector acceptance passed\n"
let custom_parsed = run_consumer_lib.parse_libtest(custom_text)?
require_int("custom harness has no test rows", custom_parsed.tests.len(), 0)
require_int("custom harness has no summaries", custom_parsed.summaries.len(), 0)

tempdir dir {
  let build_root = dir / "build"
  let pkg_a = dir / "src" / "a"
  let pkg_b = dir / "src" / "b"
  pkg_a.mkdir(parents: true)?
  pkg_b.mkdir(parents: true)?
  fp"{pkg_a.display()}/Cargo.toml".write("[package]\nname = \"alpha\"\n")?
  fp"{pkg_b.display()}/Cargo.toml".write("[package]\nname = \"beta\"\n")?
  let exe_a = fp"{build_root.display()}/target/aarch64-apple-darwin/debug/deps/funs-a"
  let exe_b = fp"{build_root.display()}/target/aarch64-apple-darwin/debug/deps/funs-b"
  let bin_exe = fp"{build_root.display()}/target/aarch64-apple-darwin/debug/alpha"
  var lines: List[Str] = []
  let messages: List[TestMessage] = [
    TestMessage(
      reason: "compiler-artifact", executable: exe_a.display(), manifest_path: fp"{pkg_a.display()}/Cargo.toml".display(),
      target: TestTarget(kind: ["test"], name: "funs"), profile: TestProfile(test: true), message: null,
    ),
    TestMessage(
      reason: "compiler-artifact", executable: exe_b.display(), manifest_path: fp"{pkg_b.display()}/Cargo.toml".display(),
      target: TestTarget(kind: ["test"], name: "funs"), profile: TestProfile(test: true), message: null,
    ),
    TestMessage(
      reason: "compiler-artifact", executable: bin_exe.display(), manifest_path: fp"{pkg_a.display()}/Cargo.toml".display(),
      target: TestTarget(kind: ["bin"], name: "alpha"), profile: TestProfile(test: false), message: null,
    ),
    TestMessage(
      reason: "compiler-artifact", executable: bin_exe.display(), manifest_path: fp"{pkg_a.display()}/Cargo.toml".display(),
      target: TestTarget(kind: ["custom-build"], name: "build-script-build"), profile: TestProfile(test: false), message: null,
    ),
    TestMessage(
      reason: "compiler-message", executable: null, manifest_path: null, target: null, profile: null,
      message: TestCompilerMessage(level: "error", rendered: "boom"),
    ),
  ]
  for message in messages {
    lines += [json.encode(message)?]
  }
  let parsed_artifacts = run_consumer_lib.parse_artifacts(lines.join("\n"), build_root)?
  require_int("artifact test count", parsed_artifacts.tests.len(), 2)
  require_str("artifact duplicate key a", parsed_artifacts.tests[0].key, "alpha-funs")
  require_str("artifact duplicate key b", parsed_artifacts.tests[1].key, "beta-funs")
  require_int("artifact bin count", parsed_artifacts.bins.len(), 1)
  require_str("artifact bin path", parsed_artifacts.bins[0].relpath, "target/aarch64-apple-darwin/debug/alpha")
  require_int("artifact compiler error count", parsed_artifacts.errors.len(), 1)
}

tempdir dir {
  let good = dir / "good"
  good.write(bytes.from_ints([207, 250, 237, 254, 12, 0, 0, 1, 0, 0, 0, 0, 2, 0, 0, 0, 1, 0, 0, 0, 8, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0])?)?
  let bad_header = dir / "bad"
  bad_header.write("plain text")?
  require_true("macho arm64 accepted", run_consumer_lib.macho_arm64(good)?)
  require_true("macho text rejected", !(run_consumer_lib.macho_arm64(bad_header)?))
  require_true("macho missing rejected", !(run_consumer_lib.macho_arm64(dir / "missing")?))
}

tempdir dir {
  let src = dir / "src"
  fp"{src.display()}/sub".mkdir(parents: true)?
  fp"{src.display()}/sub/keep.txt".write("kept\n")?
  fp"{src.display()}/.git".mkdir(parents: true)?
  fp"{src.display()}/.git/config".write("skip\n")?
  fp"{src.display()}/target".mkdir(parents: true)?
  fp"{src.display()}/target/out".write("skip\n")?
  let dest = dir / "dest"
  let _ = run_consumer_lib.copy_source(src, dest)?
  require_true("copy keeps files", (fp"{dest.display()}/sub/keep.txt").is_file() ?? false)
  require_true("copy excludes .git", !((fp"{dest.display()}/.git").exists() ?? false))
  require_true("copy excludes target", !((fp"{dest.display()}/target").exists() ?? false))
}

let env_map = run_consumer_lib.build_env("/opt/toolchain/bin/cargo", p"/tmp/wq/sample", "/repo/toolchain/zigcc")?
require_str("build env rustc", (env_map.get("RUSTC") ?? bytes.from_text("")).utf8()?, "/opt/toolchain/bin/rustc")
require_str("build env linker", (env_map.get("CARGO_TARGET_AARCH64_APPLE_DARWIN_LINKER") ?? bytes.from_text("")).utf8()?, "/repo/toolchain/zigcc")
require_str("build env cc", (env_map.get("CC_aarch64_apple_darwin") ?? bytes.from_text("")).utf8()?, "/repo/toolchain/zigcc")
require_str("build env target dir", (env_map.get("CARGO_TARGET_DIR") ?? bytes.from_text("")).utf8()?, "/tmp/wq/sample/target")
require_true("build env PATH starts with toolchain bin", ((env_map.get("PATH") ?? bytes.from_text("")).utf8()?).starts_with("/opt/toolchain/bin:"))

require_str("resolve cli wins", run_consumer_lib.resolve_path("/cli", "/env", "/fallback"), "/cli")
require_str("resolve env wins", run_consumer_lib.resolve_path("", "/env", "/fallback"), "/env")
require_str("resolve fallback", run_consumer_lib.resolve_path("", "", "/fallback"), "/fallback")

let input_row = run_consumer_lib.resolve_consumer(
  rows,
  "hi-lite",
  "laputa-systems/hi-lite",
  "18336abf64ce2212681bfb38fbba616f0424b446",
  "--locked",
  ".github/workflows/ci.yml",
  "test",
)?
require_str("input row name", input_row.name, "hi-lite")
require_str("input row repository", input_row.repository, "laputa-systems/hi-lite")
require_str("input row commit", input_row.commit, "18336abf64ce2212681bfb38fbba616f0424b446")
require_str("input row native workflow", input_row.native_workflow, ".github/workflows/ci.yml")
require_str("input row native job", input_row.native_job, "test")
require_str("input row native command", input_row.native_command, "cargo test --locked")
require_str("input row default branch", input_row.default_branch, "")
require_true("input row carries cargo test args", "--locked" in run_consumer_lib.build_command("/usr/bin/cargo", input_row))

let override_commit = "0123456789abcdef0123456789abcdef01234567"
let overridden = run_consumer_lib.resolve_consumer(
  rows, "hi-lite", "laputa-systems/hi-lite", override_commit, "--workspace --locked", "", "",
)?
require_str("input override commit wins over table", overridden.commit, override_commit)
require_str("input override args win over table", overridden.cargo_test_args, "--workspace --locked")
require_true("input override args reach build command", "--workspace" in run_consumer_lib.build_command("/usr/bin/cargo", overridden))

let new_cli = run_consumer_lib.resolve_consumer(
  rows, "new-cli", "laputa-systems/new-cli", "main", "--locked", "", "",
)?
require_str("input row allows a new consumer name", new_cli.name, "new-cli")
require_str("input row accepts a ref commit", new_cli.commit, "main")

let table_row = run_consumer_lib.resolve_consumer(rows, "srv", "", "", "", "", "")?
require_str("table row repository", table_row.repository, "laputa-systems/srv")
require_str("table row commit", table_row.commit, "940a8d84a8c9f9edaacb8ff84bcb20be39a5616a")
let unknown_table = run_consumer_lib.resolve_consumer(rows, "missing", "", "", "", "", "")
require_true("unknown table consumer rejected", unknown_table is Err(_))

let partial_repo = run_consumer_lib.resolve_consumer(
  rows, "hi-lite", "", "18336abf64ce2212681bfb38fbba616f0424b446", "--locked", "", "",
)
require_true("partial override without repository rejected", partial_repo is Err(_))
let partial_commit = run_consumer_lib.resolve_consumer(
  rows, "hi-lite", "laputa-systems/hi-lite", "", "--locked", "", "",
)
require_true("partial override without commit rejected", partial_commit is Err(_))
let partial_args = run_consumer_lib.resolve_consumer(
  rows, "hi-lite", "laputa-systems/hi-lite", override_commit, "", "", "",
)
require_true("partial override without cargo test args rejected", partial_args is Err(_))
let blank_args = run_consumer_lib.resolve_consumer(
  rows, "hi-lite", "laputa-systems/hi-lite", override_commit, "   ", "", "",
)
require_true("blank cargo test args rejected", blank_args is Err(_))
let bad_name = run_consumer_lib.resolve_consumer(
  rows, "../escape", "laputa-systems/hi-lite", override_commit, "--locked", "", "",
)
require_true("path traversal consumer name rejected", bad_name is Err(_))
let bad_repository = run_consumer_lib.resolve_consumer(
  rows, "hi-lite", "hi-lite", override_commit, "--locked", "", "",
)
require_true("repository without owner rejected", bad_repository is Err(_))
let bad_repository_traversal = run_consumer_lib.resolve_consumer(
  rows, "hi-lite", "laputa-systems/../hi-lite", override_commit, "--locked", "", "",
)
require_true("repository traversal rejected", bad_repository_traversal is Err(_))
let bad_commit = run_consumer_lib.resolve_consumer(
  rows, "hi-lite", "laputa-systems/hi-lite", "abc def", "--locked", "", "",
)
require_true("commit with whitespace rejected", bad_commit is Err(_))
let bad_commit_option = run_consumer_lib.resolve_consumer(
  rows, "hi-lite", "laputa-systems/hi-lite", "-c", "--locked", "", "",
)
require_true("option-like commit rejected", bad_commit_option is Err(_))
let bad_args_control = run_consumer_lib.resolve_consumer(
  rows, "hi-lite", "laputa-systems/hi-lite", override_commit, "--locked\t--quiet", "", "",
)
require_true("tab in cargo test args rejected", bad_args_control is Err(_))
let bad_native = run_consumer_lib.resolve_consumer(
  rows, "hi-lite", "laputa-systems/hi-lite", override_commit, "--locked", ".github/workflows/ci.yml\nx", "",
)
require_true("newline in native workflow rejected", bad_native is Err(_))

print "selftest: all checks passed"
