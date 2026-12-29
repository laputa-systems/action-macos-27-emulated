#!/usr/bin/env python3
"""Diagnostic: run the staged Darwin guest tools (stage_guest_tools.py) through
runtime/loader/loader.py and print what the guest reports (F4-15). Runs only
when candidate_run.sh is asked for it: XSH_SUITE_EXTRA_ARGS=diag:<...>.

Usage: python3 qualification/xsh/scripts/guest_tools_smoke.py <runtime-root> <root> <repo>
"""

import os
import shutil
import subprocess
import sys

GUEST_SHELL_SOURCE = "qualification/usr/guest_shell.c"
GUEST_SCRIPT = """export PATH={tools}/bin:/usr/bin:/bin:/usr/sbin:/sbin:/usr/local/bin
echo '== which'
command -v python3 git cargo rustc pgrep || true
echo '== python3 --version'
python3 --version 2>&1; echo python_version_rc=$?
echo '== python3 without compat'
env -u DYLD_INSERT_LIBRARIES -u DYLD_FORCE_FLAT_NAMESPACE {tools}/python/bin/python3.15 --version 2>&1; echo python_nocompat_rc=$?
echo '== python3 with executable_path rpath'
{tools}/python-ep/bin/python3.15 --version 2>&1; echo python_ep_rc=$?
echo '== rpath probes'
./bin/lp_probe 2>&1; echo lp_probe_rc=$?
./bin/ep_probe 2>&1; echo ep_probe_rc=$?
echo '== git --version'
git --version 2>&1; echo git_rc=$?
echo '== cargo --version'
cargo --version 2>&1; echo cargo_version_rc=$?
echo '== cargo metadata (xsh-src)'
cargo metadata --locked --format-version=1 --manifest-path /Volumes/SystemRoot/tmp/f4-01/xsh-src/Cargo.toml > "$PWD/.home/meta.json" 2> "$PWD/.home/meta.err"; echo cargo_metadata_rc=$?
head -c 400 "$PWD/.home/meta.err"; echo; wc -c "$PWD/.home/meta.json"
echo '== ulimit'
/bin/sh -c 'ulimit -S -s 256; echo ulimit_rc=$?; ulimit -S -s'
XSH=/Volumes/SystemRoot/tmp/f4-01/xsh-src/target/aarch64-apple-darwin/verification/xsh
if [ -x "$XSH" ]; then
"$XSH" --version 2>&1; echo xsh_version_rc=$?
/bin/sh -c 'ulimit -S -s 256 || exit 99; exec "$@"' small-stack "$XSH" --version 2>&1; echo ulimit_xsh_rc=$?
printf 'print 41+1\\n' > "$PWD/.home/stack.xsh"
/bin/sh -c 'ulimit -S -s 256 || exit 99; exec "$@"' small-stack "$XSH" "$PWD/.home/stack.xsh" 2>&1; echo ulimit_xsh_script_rc=$?
# the frozen small-eval-stack script: 40 nested parens, cold XDG_CACHE_HOME
mkdir -p "$PWD/.home/cold-cache"
XDG_CACHE_HOME="$PWD/.home/cold-cache" /bin/sh -c 'ulimit -S -s 256 || exit 99; exec "$@"' small-stack "$XSH" {case_dir}/nested.xsh 2>&1; echo ulimit_nested_rc=$?
else
echo 'ulimit_xsh skipped: xsh not visible'
fi
echo '== pgrep'
sleep 20 &
child=$!
sleep 0.2
echo pgrep_child=$child listed=[$(pgrep -P $$ | tr '\\n' ' ')]
kill $child 2>/dev/null || true
echo '== end'
"""


def find_zig():
    zig = shutil.which("zig")
    if zig:
        return zig
    temp = os.environ.get("RUNNER_TEMP", "/tmp")
    if os.path.isdir(temp):
        for name in sorted(os.listdir(temp)):
            candidate = os.path.join(temp, name, "zig")
            if name.startswith("zig-aarch64-linux-") and os.access(candidate, os.X_OK):
                return candidate
    return None


def run(argv, **kwargs):
    return subprocess.run(argv, check=False, **kwargs)


def main(argv):
    if len(argv) < 4:
        sys.stderr.write("usage: guest_tools_smoke.py <runtime-root> <root> <repo>\n")
        return 2
    runtime_root, root, repo = os.path.abspath(argv[1]), os.path.abspath(argv[2]), os.path.abspath(argv[3])
    case_dir = os.path.join(root, "smoke")
    shutil.rmtree(case_dir, ignore_errors=True)
    for sub in ("bin", "lib", ".home", ".tmp"):
        os.makedirs(os.path.join(case_dir, sub))

    zig = find_zig()
    if not zig:
        print("smoke: no zig on PATH")
        return 2

    def zig_cc(*args):
        result = run([zig, "cc", "-target", "aarch64-macos.27.0", "-O1", *args])
        if result.returncode != 0:
            raise SystemExit("zig cc failed for {}".format(args[-1]))

    zig_cc("-o", os.path.join(case_dir, "bin", "guest_shell"), os.path.join(repo, GUEST_SHELL_SOURCE))
    os.chmod(os.path.join(case_dir, "bin", "guest_shell"), 0o755)

    # Minimal @loader_path/@executable_path rpath fixture.
    with open(os.path.join(case_dir, "probe_lib.c"), "w") as handle:
        handle.write("int probe_answer(void) { return 42; }\n")
    with open(os.path.join(case_dir, "probe_main.c"), "w") as handle:
        handle.write("#include <stdio.h>\nint probe_answer(void);\nint main(void) { printf(\"probe=%d\\n\", probe_answer()); return 0; }\n")
    zig_cc("-dynamiclib", "-o", os.path.join(case_dir, "lib", "libprobe.dylib"), os.path.join(case_dir, "probe_lib.c"))
    for name, rpath in (("lp_probe", "@loader_path/../lib"), ("ep_probe", "@executable_path/../lib")):
        zig_cc("-o", os.path.join(case_dir, "bin", name), os.path.join(case_dir, "probe_main.c"),
               "-L" + os.path.join(case_dir, "lib"), "-lprobe", "-Wl,-rpath," + rpath)

    # Copy of the staged CPython with the rpath rewritten from @loader_path/../lib
    # to @executable_path/.. and libpython placed one directory up (same length,
    # so the load command is unchanged).
    source_python = os.path.join(root, "tools", "python")
    if os.path.isdir(source_python):
        target_python = os.path.join(root, "tools", "python-ep")
        shutil.rmtree(target_python, ignore_errors=True)
        shutil.copytree(source_python, target_python)
        shutil.copyfile(os.path.join(source_python, "lib", "libpython3.15.dylib"),
                        os.path.join(target_python, "libpython3.15.dylib"))
        binary = os.path.join(target_python, "bin", "python3.15")
        data = open(binary, "rb").read()
        old = b"@loader_path/../lib\x00"
        new = b"@executable_path/..\x00"
        assert len(old) == len(new)
        index = data.find(old)
        if index >= 0:
            with open(binary, "wb") as handle:
                handle.write(data[:index] + new + data[index + len(old):])

    # The frozen small-eval-stack script: 40 nested parens.
    nested = "".join("1 + (" for _ in range(40))
    with open(os.path.join(case_dir, "nested.xsh"), "w") as handle:
        handle.write("let value = " + nested + "1 + 1" + ")" * 40 + "\nprint ${value}\n")

    script = GUEST_SCRIPT.format(tools="/Volumes/SystemRoot" + root + "/tools",
                                 case_dir="/Volumes/SystemRoot" + root + "/smoke")
    result = run([sys.executable, os.path.join(repo, "runtime", "loader", "loader.py"),
                  "--runtime-root", runtime_root, "--case-dir", case_dir,
                  "--timeout", "180", "--mode", "nonroot", "--",
                  "./bin/guest_shell", "-c", script], cwd=case_dir)
    print("smoke loader rc={}".format(result.returncode))
    return result.returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv))
