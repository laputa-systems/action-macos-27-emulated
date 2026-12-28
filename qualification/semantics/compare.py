#!/usr/bin/env python3
"""Compare guest semantics output (f4-semantics artifact text) with the macOS oracle files.

Usage: compare.py <oracle-dir> <semantics-output.txt>

Each program's section in the guest output is the text between the `--- run (...)` marker and
the `--- loader rc=` marker; it must equal the oracle file `oracle/<name>.txt` (compared line
by line after stripping trailing spaces). Prints PASS/DIFF per program and a final summary;
exits non-zero when any program differs.
"""

import difflib
import os
import sys


def parse_guest(text):
    sections = {}
    name = None
    in_run = False
    lines = []
    for line in text.splitlines():
        if line.startswith("=== "):
            if name is not None:
                sections[name] = "\n".join(lines)
            name = line[4:].strip()
            in_run = False
            lines = []
        elif line.startswith("--- run "):
            in_run = True
            lines = []
        elif line.startswith("--- loader rc="):
            in_run = False
        elif in_run:
            lines.append(line.rstrip())
    if name is not None:
        sections[name] = "\n".join(lines)
    return sections


def oracle_text(path):
    with open(path, encoding="utf-8") as fh:
        return "\n".join(l.rstrip() for l in fh.read().splitlines())


def main():
    if len(sys.argv) != 3:
        sys.stderr.write(__doc__)
        return 2
    oracle_dir, guest_path = sys.argv[1], sys.argv[2]
    with open(guest_path, encoding="utf-8", errors="replace") as fh:
        guest = parse_guest(fh.read())
    names = sorted(guest)
    bad = 0
    for name in names:
        oracle_file = os.path.join(oracle_dir, name + ".txt")
        if not os.path.exists(oracle_file):
            print("SKIP %s (no oracle)" % name)
            continue
        want = oracle_text(oracle_file)
        got = guest[name]
        if want == got:
            print("PASS %s" % name)
        else:
            bad += 1
            print("DIFF %s" % name)
            for line in difflib.unified_diff(want.splitlines(), got.splitlines(),
                                             fromfile="oracle/" + name, tofile="guest/" + name, lineterm=""):
                print("  " + line)
    print("summary: %d compared, %d differ" % (len(names), bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
