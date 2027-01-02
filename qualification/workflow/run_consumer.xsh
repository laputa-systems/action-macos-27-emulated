##! Entry point for qualifying one fleet CLI consumer on the emulated macOS runtime.
##!
##! Subcommands:
##!   matrix  append the selected consumer matrix to GITHUB_OUTPUT
##!   setup   install the pinned Zig and Rust cross toolchain
##!   bridge  create the host /Volumes/SystemRoot -> / bridge
##!   qualify build and run one consumer from CONSUMER/LAUNCHER/RUNTIME_ROOT
##!
##! Environment:
##!   ONLY         comma-separated consumer names for matrix (default all)
##!   GITHUB_OUTPUT step output file for matrix
##!   CONSUMER     consumer name for qualify
##!   CONSUMER_REPOSITORY / CONSUMER_COMMIT / CONSUMER_CARGO_TEST_ARGS / CONSUMER_DOCTESTS
##!                synthesize the consumer row for qualify from workflow inputs instead of
##!                consumers.tsv; repository, commit and cargo test args are then required and
##!                override the pinned table; doctests is true/false (default false)
##!   CONSUMER_NATIVE_WORKFLOW / CONSUMER_NATIVE_JOB
##!                optional native macOS leg recorded in the result JSON for a synthesized row
##!   LAUNCHER     path to the macos27 launcher
##!   RUNTIME_ROOT Darling install root (default /opt/darling)
##!   CHECKOUT     consumer checkout (default consumers/<consumer>)
##!   OUT_DIR      result output directory (default results)
##!   TIMEOUT      per-executable guest timeout in seconds (default 900)

use run_consumer_lib

let manifest = p"qualification/workflow/consumers.tsv"
let argv = args
if argv.len() < 1 {
  eprint "usage: run_consumer.xsh <matrix|setup|bridge|qualify>"
  exit 2
}
let command = argv[0]
let cwd = fs.cwd()?

if command == "matrix" {
  let only = env.get_or("ONLY", "all")?
  let output_text = env.get_or("GITHUB_OUTPUT", "")?
  if output_text == "" {
    eprint "matrix requires GITHUB_OUTPUT"
    exit 2
  }
  let rows = run_consumer_lib.load_consumers(manifest)?
  run_consumer_lib.prepare_matrix(rows, only, fp"{output_text}")?
} else if command == "setup" {
  run_consumer_lib.setup_toolchain(cwd)
} else if command == "bridge" {
  run_consumer_lib.ensure_host_bridge()?
} else if command == "qualify" {
  let consumer = env.get_or("CONSUMER", "")?
  if consumer == "" {
    eprint "qualify requires CONSUMER"
    exit 2
  }
  let checkout_text = run_consumer_lib.resolve_path(
    env.get_or("CHECKOUT", "")?,
    "",
    f"consumers/{consumer}",
  )
  let launcher_text = run_consumer_lib.resolve_path("", env.get_or("LAUNCHER", "")?, "launcher/macos27")
  let runtime_text = run_consumer_lib.resolve_path("", env.get_or("RUNTIME_ROOT", "")?, "/opt/darling")
  let out_text = run_consumer_lib.resolve_path(env.get_or("OUT_DIR", "")?, "", "results")
  let timeout = (env.get_or("TIMEOUT", "900")?).parse_int()?
  let rows = run_consumer_lib.load_consumers(manifest)?
  let row = run_consumer_lib.resolve_consumer(
    rows,
    consumer,
    env.get_or("CONSUMER_REPOSITORY", "")?,
    env.get_or("CONSUMER_COMMIT", "")?,
    env.get_or("CONSUMER_CARGO_TEST_ARGS", "")?,
    env.get_or("CONSUMER_DOCTESTS", "")?,
    env.get_or("CONSUMER_NATIVE_WORKFLOW", "")?,
    env.get_or("CONSUMER_NATIVE_JOB", "")?,
  )?
  let checkout = if checkout_text.starts_with("/") {
    fp"{checkout_text}"
  } else {
    fp"{cwd.display()}/{checkout_text}"
  }
  let launcher = if launcher_text.starts_with("/") {
    fp"{launcher_text}"
  } else {
    fp"{cwd.display()}/{launcher_text}"
  }
  let out_dir = if out_text.starts_with("/") {
    fp"{out_text}"
  } else {
    fp"{cwd.display()}/{out_text}"
  }
  let rc = run_consumer_lib.qualify(
    row, cwd, checkout, launcher, fp"{runtime_text}", out_dir, timeout,
  )?
  if rc != 0 {
    exit rc
  }
} else {
  eprint f"usage: run_consumer.xsh <matrix|setup|bridge|qualify>; unknown command {command}"
  exit 2
}
