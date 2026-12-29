#!/bin/sh
# Stage the pinned Darwin guest tools the XSH suite cases need in the Darling
# guest (F4-15). Nothing is installed into the product runtime: the tools live
# in the case-visible host tree under <root>/tools (guest path
# /Volumes/SystemRoot<root>/tools), and run_suite.py puts <root>/tools/bin on
# the guest PATH only for the cases listed in GUEST_TOOLS_CASES.
#
#  - cargo/rustc: the pinned Rust 1.100.1 aarch64-apple-darwin rustup toolchain
#    (qualification/usr/fetch-darwin-cargo.sh) for libc_hygiene's cargo metadata;
#    CARGO_HOME is the host cargo home that build_host.sh already warmed.
#  - python3: the pinned CPython 3.15.1 aarch64-apple-darwin release
#    (laputa-systems/python-build release-eba18a204a0a) for signal_storm.
#  - git: the pinned git 2.56.0 aarch64-apple-darwin release
#    (laputa-systems/git-build release-ce37e7876c0f) for checker-modules.
#  - pgrep: a wrapper over the guest's ps for process-failure-ownership (the
#    runtime image has no pgrep).
#
# Usage: sh qualification/xsh/scripts/stage_guest_tools.sh [root] [repo]
set -eu
root=${1:-/tmp/f4-01}
repo=${2:-$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)}
tools="$root/tools"
bin="$tools/bin"
assets="$tools/assets"
mkdir -p "$bin" "$assets"

python_url=https://github.com/laputa-systems/python-build/releases/download/release-eba18a204a0a33a6470be0469390eb7ff3583eeb/cpython-3.15.1-aarch64-apple-darwin.tar.xz
python_sha=1afacadb4e010e824a78cbe6fa289f84ec0ffdffef228d5234a1704cbfc706f1
git_url=https://github.com/laputa-systems/git-build/releases/download/release-ce37e7876c0f365862c09b57805363e41acd6560/git-2.56.0-aarch64-apple-darwin.tar.xz
git_sha=05f072a83d87bc36f92b874c7c0c715ce3f60c9f9a6f52e9f74ffb2e8762c20c

if [ ! -x "$root/darwin-cargo/cargo" ] || [ ! -x "$root/darwin-cargo/rustc" ]; then
    sh "$repo/qualification/usr/fetch-darwin-cargo.sh" "$root/darwin-cargo" >/dev/null
fi

# fetch_tree <name> <url> <sha> [strip-components]: unpack under $tools/<name>
# (the git release has bin/, libexec/, share/ at its archive root; the CPython
# release wraps them in python/).
fetch_tree() {
    name=$1
    url=$2
    sha=$3
    strip=${4:-0}
    dest="$tools/$name"
    if [ -f "$dest/.staged" ]; then
        return 0
    fi
    archive="$assets/$name.tar.xz"
    if [ ! -f "$archive" ] || ! printf '%s  %s\n' "$sha" "$archive" | sha256sum -c - >/dev/null 2>&1; then
        curl -fsSL -o "$archive" "$url"
    fi
    printf '%s  %s\n' "$sha" "$archive" | sha256sum -c - >/dev/null
    rm -rf "$dest"
    mkdir -p "$dest"
    tar -xJf "$archive" -C "$dest" --strip-components "$strip"
    touch "$dest/.staged"
}

fetch_tree python "$python_url" "$python_sha" 1
test -x "$tools/python/bin/python3.15"
fetch_tree git "$git_url" "$git_sha"
test -x "$tools/git/bin/git"

guest=/Volumes/SystemRoot$root
cargo_home=${CARGO_HOME:-$HOME/.cargo}
rustup_home=${RUSTUP_HOME:-$HOME/.rustup}
real_cargo=$(realpath "$root/darwin-cargo/cargo")
real_rustc=$(realpath "$root/darwin-cargo/rustc")
case "$cargo_home" in /*) ;; *) cargo_home=$PWD/$cargo_home ;; esac
case "$rustup_home" in /*) ;; *) rustup_home=$PWD/$rustup_home ;; esac

cat > "$bin/python3" <<EOF
#!/bin/sh
exec $guest/tools/python/bin/python3.15 "\$@"
EOF

cat > "$bin/git" <<EOF
#!/bin/sh
exec $guest/tools/git/bin/git "\$@"
EOF

cat > "$bin/cargo" <<EOF
#!/bin/sh
export CARGO_HOME=/Volumes/SystemRoot$cargo_home
export RUSTUP_HOME=/Volumes/SystemRoot$rustup_home
export CARGO_NET_OFFLINE=true
exec /Volumes/SystemRoot$real_cargo "\$@"
EOF

cat > "$bin/rustc" <<EOF
#!/bin/sh
exec /Volumes/SystemRoot$real_rustc "\$@"
EOF

# Warm the cargo registry (the CARGO_HOME the guest reads) with the host cargo
# for everything `cargo metadata` resolves: the cross-target build only fetches
# the crates that target needs, so the guest's offline metadata would miss the
# crates resolved for other targets. The build-written registry cache already
# resolves with the guest's cargo 1.100.1 (only the missing crates failed).
if [ -f "$root/xsh-src/Cargo.toml" ] && host_cargo=$(command -v cargo); then
    ( cd "$root/xsh-src" && CARGO_HOME="$cargo_home" CARGO_NET_OFFLINE=false \
        "$host_cargo" metadata --locked --format-version=1 >/dev/null ) || \
        echo "warning: cargo metadata prefetch failed; libc_hygiene may miss crates" >&2
fi

cat > "$bin/pgrep" <<'EOF'
#!/bin/sh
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
EOF

chmod 755 "$bin/python3" "$bin/git" "$bin/cargo" "$bin/rustc" "$bin/pgrep"
echo "staged guest tools in $tools: $(ls "$bin" | tr '\n' ' ')"
