#!/usr/bin/env python3
"""Stage the pinned Darwin guest tools the XSH suite cases need in the Darling
guest (F4-15). Nothing is installed into the product runtime: the tools live
in the case-visible host tree under <root>/tools (guest path
/Volumes/SystemRoot<root>/tools), and run_suite.py puts <root>/tools/bin on
the guest PATH only for the cases listed in GUEST_TOOLS_CASES.

  - cargo/rustc: the pinned Rust 1.100.1 aarch64-apple-darwin rustup toolchain
    (qualification/usr/fetch-darwin-cargo.sh) for libc_hygiene's cargo metadata;
    the guest's CARGO_HOME/RUSTUP_HOME are the runner's own, exposed under
    /Volumes/SystemRoot, and the registry is warmed with `cargo metadata
    --locked` before the guest run (the cross-target build fetches only the
    crates that target needs).
  - python3: the pinned CPython 3.15.1 aarch64-apple-darwin release
    (laputa-systems/python-build release-eba18a204a0a) for signal_storm.
  - git: the pinned git 2.56.0 aarch64-apple-darwin release
    (laputa-systems/git-build release-ce37e7876c0f) for checker-modules.
  - pgrep: a wrapper over the guest's ps for process-failure-ownership (the
    runtime image has no pgrep).

Usage: python3 qualification/xsh/scripts/stage_guest_tools.py [root] [repo]
"""

import hashlib
import os
import shutil
import subprocess
import sys
import urllib.request

PYTHON_URL = ("https://github.com/laputa-systems/python-build/releases/download/"
              "release-eba18a204a0a33a6470be0469390eb7ff3583eeb/cpython-3.15.1-aarch64-apple-darwin.tar.xz")
PYTHON_SHA = "1afacadb4e010e824a78cbe6fa289f84ec0ffdffef228d5234a1704cbfc706f1"
GIT_URL = ("https://github.com/laputa-systems/git-build/releases/download/"
           "release-ce37e7876c0f365862c09b57805363e41acd6560/git-2.56.0-aarch64-apple-darwin.tar.xz")
GIT_SHA = "05f072a83d87bc36f92b874c7c0c715ce3f60c9f9a6f52e9f74ffb2e8762c20c"

PGREP_WRAPPER = """#!/bin/sh
# Minimal pgrep for the XSH guest environment: -P <ppid> lists the children of
# that process via the guest's ps (Darwin's pgrep is not in the runtime image).
ppid=
while [ $# -gt 0 ]; do
    case "$1" in
        -P) ppid=${2:-}; shift 2 ;;
        -P*) ppid=${1#-P}; shift ;;
        *) shift ;;
    esac
done
if [ -z "$ppid" ]; then
    echo "pgrep: only -P <ppid> is supported" >&2
    exit 2
fi
/bin/ps -axo pid=,ppid= | /usr/bin/awk -v p="$ppid" -v self="$$" '$2 == p && $1 != self { print $1; found = 1 } END { exit found ? 0 : 1 }'
"""


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download(url, dest):
    tmp = dest + ".tmp"
    with urllib.request.urlopen(url, timeout=300) as response, open(tmp, "wb") as handle:
        shutil.copyfileobj(response, handle)
    os.replace(tmp, dest)


def fetch_tree(tools, name, url, sha, strip):
    """Unpack the release under <tools>/<name>; the git release has bin/,
    libexec/, share/ at its archive root, the CPython release wraps them in
    python/ (strip 1)."""
    dest = os.path.join(tools, name)
    if os.path.isfile(os.path.join(dest, ".staged")):
        return
    assets = os.path.join(tools, "assets")
    os.makedirs(assets, exist_ok=True)
    archive = os.path.join(assets, name + ".tar.xz")
    if not os.path.isfile(archive) or sha256_file(archive) != sha:
        download(url, archive)
    if sha256_file(archive) != sha:
        raise SystemExit("{}: sha256 mismatch for {}".format(name, archive))
    shutil.rmtree(dest, ignore_errors=True)
    os.makedirs(dest)
    subprocess.run(["tar", "-xJf", archive, "-C", dest, "--strip-components", str(strip)], check=True)
    open(os.path.join(dest, ".staged"), "w").close()


def write_wrapper(path, text):
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.chmod(path, 0o755)


def main(argv):
    root = os.path.abspath(argv[1]) if len(argv) > 1 and argv[1] else "/tmp/f4-01"
    script_dir = os.path.dirname(os.path.abspath(__file__))
    repo = os.path.abspath(argv[2]) if len(argv) > 2 and argv[2] else os.path.dirname(os.path.dirname(os.path.dirname(script_dir)))
    tools = os.path.join(root, "tools")
    bin_dir = os.path.join(tools, "bin")
    os.makedirs(bin_dir, exist_ok=True)

    darwin_cargo = os.path.join(root, "darwin-cargo")
    if not (os.access(os.path.join(darwin_cargo, "cargo"), os.X_OK)
            and os.access(os.path.join(darwin_cargo, "rustc"), os.X_OK)):
        subprocess.run(["sh", os.path.join(repo, "qualification", "usr", "fetch-darwin-cargo.sh"), darwin_cargo],
                       check=True, stdout=subprocess.DEVNULL)

    fetch_tree(tools, "python", PYTHON_URL, PYTHON_SHA, 1)
    if not os.access(os.path.join(tools, "python", "bin", "python3.15"), os.X_OK):
        raise SystemExit("python tree has no bin/python3.15")
    fetch_tree(tools, "git", GIT_URL, GIT_SHA, 0)
    if not os.access(os.path.join(tools, "git", "bin", "git"), os.X_OK):
        raise SystemExit("git tree has no bin/git")

    guest = "/Volumes/SystemRoot" + root
    cargo_home = os.path.abspath(os.environ.get("CARGO_HOME") or os.path.join(os.path.expanduser("~"), ".cargo"))
    rustup_home = os.path.abspath(os.environ.get("RUSTUP_HOME") or os.path.join(os.path.expanduser("~"), ".rustup"))
    real_cargo = os.path.realpath(os.path.join(darwin_cargo, "cargo"))
    real_rustc = os.path.realpath(os.path.join(darwin_cargo, "rustc"))

    write_wrapper(os.path.join(bin_dir, "python3"),
                  "#!/bin/sh\nexec {}/tools/python/bin/python3.15 \"$@\"\n".format(guest))
    write_wrapper(os.path.join(bin_dir, "git"),
                  "#!/bin/sh\nexec {}/tools/git/bin/git \"$@\"\n".format(guest))
    write_wrapper(os.path.join(bin_dir, "cargo"),
                  "#!/bin/sh\n"
                  "export CARGO_HOME=/Volumes/SystemRoot{}\n"
                  "export RUSTUP_HOME=/Volumes/SystemRoot{}\n"
                  "export CARGO_NET_OFFLINE=true\n"
                  "exec /Volumes/SystemRoot{} \"$@\"\n".format(cargo_home, rustup_home, real_cargo))
    write_wrapper(os.path.join(bin_dir, "rustc"),
                  "#!/bin/sh\nexec /Volumes/SystemRoot{} \"$@\"\n".format(real_rustc))
    write_wrapper(os.path.join(bin_dir, "pgrep"), PGREP_WRAPPER)

    # Warm the cargo registry (the CARGO_HOME the guest reads) with the host
    # cargo for everything `cargo metadata` resolves: the cross-target build
    # only fetches the crates that target needs, so the guest's offline metadata
    # would miss the crates resolved for other targets.
    manifest = os.path.join(root, "xsh-src", "Cargo.toml")
    host_cargo = shutil.which("cargo")
    if os.path.isfile(manifest) and host_cargo:
        env = dict(os.environ)
        env["CARGO_HOME"] = cargo_home
        env["CARGO_NET_OFFLINE"] = "false"
        result = subprocess.run([host_cargo, "metadata", "--locked", "--format-version=1"],
                                cwd=os.path.dirname(manifest), env=env,
                                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        if result.returncode != 0:
            sys.stderr.write("warning: cargo metadata prefetch failed; libc_hygiene may miss crates\n")

    print("staged guest tools in {}: {}".format(tools, " ".join(sorted(os.listdir(bin_dir)))))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
