import base64, hashlib, json, os, shutil, subprocess, sys, time
TIMEOUT = os.environ.get("LOADER_TIMEOUT", "90")
CASES = [
    ("cli.xsh.prebuilt_smoke.v1", ["./bin/xsh_prebuilt", "bin/xsh_smoke.xsh"]),
    ("cli.xsh.fs_workload.v1", ["./bin/xsh_prebuilt", "bin/xsh_fs_workload.xsh"]),
    ("cli.xsh.subprocess.v1", ["./bin/xsh_prebuilt", "bin/xsh_subprocess.xsh"]),
    ("cli.xsh.concurrency.v1", ["./bin/xsh_prebuilt", "bin/xsh_concurrency.xsh"]),
    ("cli.xsh.network.v1", ["./bin/xsh_prebuilt", "bin/xsh_network.xsh"]),
    ("cli.macho.hello.v1", ["./bin/hello", "one", "two three", ""]),
    ("cli.fs.mmap.v1", ["./bin/mmap_probe"]),
    ("cli.identity.alias_policy.v1", ["./bin/identity_alias_probe"]),
    ("cli.process.pty.v1", ["./bin/pty_probe"]),
]
only = sys.argv[1:]
for cid, argv in CASES:
    if only and cid not in only:
        continue
    rec = json.load(open("/work/oracle/%s.json" % cid))
    case_dir = "/tmp/case-%s-%d" % (cid, os.getpid())
    shutil.rmtree(case_dir, ignore_errors=True)
    os.makedirs(case_dir + "/.home")
    os.makedirs(case_dir + "/.tmp")
    shutil.copytree("/work/fixtures/bin", case_dir + "/bin")
    if os.path.isdir("/work/fixtures/malformed"):
        shutil.copytree("/work/fixtures/malformed", case_dir + "/malformed")
    base_env = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C.UTF-8",
                "HOME": case_dir + "/.home", "TMPDIR": case_dir + "/.tmp"}
    pre = subprocess.run(["/opt/darling-user/bin/darling", "prefix", "create"], cwd=case_dir,
                         env=dict(base_env, DARLING_NONROOT="1"), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    started = time.monotonic()
    proc = subprocess.run(["python3", "/work/runtime/loader/loader.py", "--runtime-root", "/opt/darling-user",
                           "--case-dir", case_dir, "--timeout", TIMEOUT, "--mode", "nonroot", "--"] + argv,
                          cwd=case_dir, env=base_env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    elapsed = time.monotonic() - started
    out_sha = hashlib.sha256(proc.stdout).hexdigest()
    err_sha = hashlib.sha256(proc.stderr).hexdigest()
    out_b64 = base64.b64encode(proc.stdout).decode()
    exit_ok = proc.returncode == rec["exit_code"]
    out_ok = out_b64 == rec["stdout_b64"]
    err_b64 = base64.b64encode(proc.stderr).decode()
    err_ok = err_b64 == rec["stderr_b64"]
    print("%s loader_rc=%d elapsed=%.2fs exit_ok=%s stdout_ok=%s stderr_ok=%s out_sha=%s oracle_sha=%s" % (
        cid, proc.returncode, elapsed, exit_ok, out_ok, err_ok, out_sha, rec["stdout_sha256"]))
    if not (exit_ok and out_ok and err_ok):
        print("  stdout=%r" % proc.stdout[:400])
        print("  stderr=%r" % proc.stderr[:400])
    sys.stdout.flush()
    shutil.rmtree(case_dir, ignore_errors=True)
