#!/usr/bin/env python3
"""Generate the strict Darwin link-time TBD stubs from the symbol allowlists.

Each stubs/.../*.tbd is written from symbols/<name>.txt: one mangled symbol per line
('_' prefixed as Mach-O spells it). The TBD files declare exactly those symbols as
exports and nothing else, so the strict linker (-Wl,-undefined,error) resolves an import
only when it is explicitly allowlisted for that library.
"""

import argparse
import pathlib
import sys

STUBS = [
    {
        "symbols": "Security.txt",
        "tbd": "System/Library/Frameworks/Security.framework/Security.tbd",
        "install_name": "/System/Library/Frameworks/Security.framework/Versions/A/Security",
    },
    {
        "symbols": "CoreFoundation.txt",
        "tbd": "System/Library/Frameworks/CoreFoundation.framework/CoreFoundation.tbd",
        "install_name": "/System/Library/Frameworks/CoreFoundation.framework/Versions/A/CoreFoundation",
    },
    {
        "symbols": "Hypervisor.txt",
        "tbd": "System/Library/Frameworks/Hypervisor.framework/Hypervisor.tbd",
        "install_name": "/System/Library/Frameworks/Hypervisor.framework/Versions/A/Hypervisor",
    },
    {
        "symbols": "libiconv.txt",
        "tbd": "usr/lib/libiconv.tbd",
        "install_name": "/usr/lib/libiconv.2.dylib",
    },
]


def read_symbols(path: pathlib.Path) -> list[str]:
    symbols = []
    seen = set()
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if not line.startswith("_"):
            raise SystemExit(f"{path}: symbol must be Mach-O mangled (leading _): {line}")
        if any(ch.isspace() for ch in line):
            raise SystemExit(f"{path}: invalid symbol: {line!r}")
        if line in seen:
            raise SystemExit(f"{path}: duplicate symbol: {line}")
        seen.add(line)
        symbols.append(line)
    return symbols


def render(install_name: str, symbols: list[str]) -> str:
    header = (
        "--- !tapi-tbd\n"
        "tbd-version: 4\n"
        "targets: [ arm64-macos ]\n"
        f"install-name: {install_name}\n"
        "current-version: 1\n"
        "compatibility-version: 1\n"
    )
    if not symbols:
        return header + "exports: []\n...\n"
    listing = ", ".join(symbols)
    return (
        header
        + "exports:\n"
        "  - targets: [ arm64-macos ]\n"
        f"    symbols: [ {listing} ]\n"
        "...\n"
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="fail if a committed TBD differs")
    parser.add_argument("--root", default=str(pathlib.Path(__file__).resolve().parent))
    args = parser.parse_args()
    root = pathlib.Path(args.root)
    status = 0
    for entry in STUBS:
        symbols = read_symbols(root / "symbols" / entry["symbols"])
        expected = render(entry["install_name"], symbols)
        tbd = root / "stubs" / entry["tbd"]
        if args.check:
            actual = tbd.read_text() if tbd.exists() else ""
            if actual != expected:
                print(f"error: {tbd} differs from symbols/{entry['symbols']}", file=sys.stderr)
                status = 1
            else:
                print(f"ok: {tbd} ({len(symbols)} symbols)")
        else:
            tbd.parent.mkdir(parents=True, exist_ok=True)
            tbd.write_text(expected)
            print(f"wrote {tbd} ({len(symbols)} symbols)")
    return status


if __name__ == "__main__":
    raise SystemExit(main())
