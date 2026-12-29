#!/bin/sh
# Capture a host backtrace of a guest process that spins in user space.
#
# The xsht 6 s cancellation abort has a pre-exec posix_spawn child left in
# state R, syscall "running" for the whole run (F4-13 corpus scenario). This
# watcher looks for a single-threaded process named xsht-test-* that stays in
# that state for several consecutive samples and runs gdb against it.
#
# Usage: spin_watch.sh OUTDIR STOPFILE
out="$1"
stop="$2"
mkdir -p "$out"
counts="$out/.counts"
: > "$counts"
while [ ! -e "$stop" ]; do
  for proc in /proc/[0-9]*; do
    pid="${proc#/proc/}"
    comm=$(cat "$proc/comm" 2>/dev/null) || continue
    case "$comm" in
      xsht-test-*) ;;
      *) continue ;;
    esac
    if [ -e "$out/bt-$pid.txt" ]; then
      continue
    fi
    threads=$(ls "$proc/task" 2>/dev/null | wc -l | tr -d ' ')
    [ "$threads" = "1" ] || continue
    read_state=$(awk '{print $3}' "$proc/stat" 2>/dev/null)
    [ "$read_state" = "R" ] || continue
    syscall=$(cat "$proc/syscall" 2>/dev/null | awk '{print $1}')
    [ "$syscall" = "running" ] || continue
    n=0
    if grep -q "^$pid " "$counts"; then
      n=$(awk -v p="$pid" '$1 == p {print $2}' "$counts")
    fi
    n=$((n + 1))
    ( grep -v "^$pid " "$counts" || true; printf '%s %s\n' "$pid" "$n" ) > "$counts.new"
    mv "$counts.new" "$counts"
    if [ "$n" -ge 6 ]; then
      cp "$proc/maps" "$out/maps-$pid.txt" 2>/dev/null || true
      tr '\0' ' ' < "$proc/cmdline" > "$out/cmdline-$pid.txt" 2>/dev/null || true
      if ! gdb -p "$pid" -batch -ex 'set pagination off' -ex 'thread apply all bt' -ex 'x/12i $pc' -ex 'info registers' > "$out/bt-$pid.txt" 2>&1; then
        sudo -n gdb -p "$pid" -batch -ex 'set pagination off' -ex 'thread apply all bt' -ex 'x/12i $pc' -ex 'info registers' > "$out/bt-$pid.txt" 2>&1 || true
      fi
    fi
  done
  sleep 1
done
