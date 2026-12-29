#!/bin/sh
# Native macOS oracle for the debugger/signal semantics programs (qualification/semantics).
#
# Compiles each program with the system clang, ad-hoc signs the ptrace ones with the debugger
# entitlement (required for task_for_pid/PT_ATTACH on modern macOS), runs it, and records the
# normalized output under qualification/semantics/oracle/<name>.txt. Run on macOS 27.3.
#
# Usage: sh qualification/semantics/run_native.sh [name ...]
set -eu
dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
repo=$(CDPATH= cd -- "$dir/../.." && pwd)
out="$dir/oracle"
work="${TMPDIR:-/tmp}/f4-semantics-native-$$"
mkdir -p "$out" "$work"
trap 'rm -rf "$work"' EXIT

if [ "$#" -gt 0 ]; then
    names="$*"
else
    names="sigstop_kill sigstop_wait_status sigtstp_default_stop ptrace_attach ptrace_traceme spawn_suspended proc_thread_state mach_exceptions rlimit_data"
fi

cat > "$work/debug.entitlements" <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>com.apple.security.cs.debugger</key>
    <true/>
    <key>com.apple.security.get-task-allow</key>
    <true/>
</dict>
</plist>
EOF

for name in $names; do
    src="$dir/$name.c"
    bin="$work/$name"
    clang -O1 -Wall -Wno-deprecated-declarations -o "$bin" "$src"
    case "$name" in
        ptrace_attach|spawn_suspended)
            codesign --force --sign - --entitlements "$work/debug.entitlements" --timestamp=none "$bin" 2>/dev/null
            ;;
    esac
    "$bin" > "$out/$name.txt" 2>&1 || true
    echo "oracle $name: $(wc -l < "$out/$name.txt") lines"
done
