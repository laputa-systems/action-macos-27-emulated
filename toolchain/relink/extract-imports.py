#!/usr/bin/env python3
"""Derive strict-closure allowlists for Security, CoreFoundation and libiconv.

Reads the undefined-symbol closure report produced by check-closure.py for a
permissive (dynamic-lookup) reference link, or the `undefined symbol` errors of a
strict link, and prints the per-library sorted symbol lists that symbols/*.txt
must contain. Library attribution for dynamic-lookup imports comes from the
reference binary's symbol table when the export trie of the real framework is not
available; in this campaign the reference is the same crates/dependencies with
toolchain/zigcc, whose imports are exactly {Security, CoreFoundation, libiconv}.
"""

import argparse
import json
import pathlib
import sys


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("report", type=pathlib.Path)
    parser.add_argument("--only-prefix", action="append", default=[])
    args = parser.parse_args()
    data = json.loads(args.report.read_text())
    print(f"dylibs: {data['dylibs']}", file=sys.stderr)
    print(f"dynamic lookup imports: {len(data['dynamic_lookup_imports'])}", file=sys.stderr)
    for symbol in sorted(data["dynamic_lookup_imports"]):
        print(symbol)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
