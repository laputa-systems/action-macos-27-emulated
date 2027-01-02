#!/usr/bin/env python3
"""Report and verify symbol closure of an arm64 Mach-O executable.

Checks that every undefined (imported) symbol is bound to an explicit dylib ordinal and
that none uses the Mach-O dynamic-lookup ordinal 0xfe (which -undefined dynamic_lookup
produces). For the Security, CoreFoundation and libiconv imports it also checks the exact
symbol set against the allowlists in toolchain/relink/symbols/*.txt.

Exit status is non-zero when closure fails.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import struct
import sys

MH_MAGIC_64 = 0xFEEDFACF
LC_SYMTAB = 0x2
LC_LOAD_DYLIB = 0xC
LC_ID_DYLIB = 0xD
LC_LOAD_WEAK_DYLIB = 0x80000018
LC_REEXPORT_DYLIB = 0x8000001F
LC_LAZY_LOAD_DYLIB = 0x20
N_STAB = 0xE0
N_TYPE = 0x0E
N_UNDF = 0x0
N_EXT = 0x01
DYNAMIC_LOOKUP_ORDINAL = 0xFE
# lld Mach-O encodes an unresolved (dynamic-lookup) import with library ordinal 0.
UNRESOLVED_ORDINAL = 0x00
EXECUTABLE_ORDINAL = 0xFF

DYLIB_COMMANDS = {
    LC_LOAD_DYLIB,
    LC_LOAD_WEAK_DYLIB,
    LC_REEXPORT_DYLIB,
    LC_LAZY_LOAD_DYLIB,
}


def cstr(data: bytes, start: int) -> str:
    end = data.index(b"\0", start)
    return data[start:end].decode("utf-8", "replace")


def parse(path: pathlib.Path):
    data = path.read_bytes()
    magic, cputype, cpusubtype, filetype, ncmds, sizeofcmds, flags, _ = struct.unpack_from(
        "<IIIIIIII", data, 0
    )
    if magic != MH_MAGIC_64:
        raise SystemExit(f"{path}: not a 64-bit little-endian Mach-O (magic {magic:#x})")
    offset = 32
    dylibs: list[str] = []
    id_name = ""
    symtab = None
    for _ in range(ncmds):
        cmd, cmdsize = struct.unpack_from("<II", data, offset)
        if cmd in DYLIB_COMMANDS or cmd == LC_ID_DYLIB:
            name_offset = struct.unpack_from("<I", data, offset + 8)[0]
            name = cstr(data, offset + name_offset)
            if cmd == LC_ID_DYLIB:
                id_name = name
            else:
                dylibs.append(name)
        elif cmd == LC_SYMTAB:
            symtab = struct.unpack_from("<IIII", data, offset + 8)
        offset += cmdsize
    if symtab is None:
        raise SystemExit(f"{path}: no LC_SYMTAB")
    symoff, nsyms, stroff, strsize = symtab
    imports: list[tuple[str, int, bool]] = []
    locals_defined = 0
    for index in range(nsyms):
        n_strx, n_type, n_sect, n_desc, n_value = struct.unpack_from(
            "<IBBHQ", data, symoff + index * 16
        )
        if n_type & N_STAB:
            continue
        if (n_type & N_TYPE) == N_UNDF and (n_type & N_EXT):
            if n_value == 0:
                name = cstr(data, stroff + n_strx)
                ordinal = (n_desc >> 8) & 0xFF
                weak = bool(n_desc & 0x0040)
                imports.append((name, ordinal, weak))
        else:
            locals_defined += 1
    return {
        "dylibs": dylibs,
        "id": id_name,
        "imports": imports,
        "defined": locals_defined,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("binary", type=pathlib.Path)
    parser.add_argument(
        "--symbols-dir",
        type=pathlib.Path,
        default=pathlib.Path(__file__).resolve().parent / "symbols",
    )
    parser.add_argument("--json", type=pathlib.Path)
    args = parser.parse_args()

    parsed = parse(args.binary)
    dylibs = parsed["dylibs"]
    groups: dict[int, list[str]] = {}
    dynamic_lookup: list[str] = []
    for name, ordinal, _weak in parsed["imports"]:
        if ordinal in (DYNAMIC_LOOKUP_ORDINAL, UNRESOLVED_ORDINAL):
            dynamic_lookup.append(name)
            continue
        if ordinal == EXECUTABLE_ORDINAL:
            raise SystemExit(f"{args.binary}: import {name} uses executable ordinal")
        groups.setdefault(ordinal, []).append(name)

    errors: list[str] = []
    if dynamic_lookup:
        errors.append(
            f"{len(dynamic_lookup)} imports use the dynamic-lookup/unresolved ordinal (0xfe or 0)"
        )

    allowlists = {}
    for lib in ("Security", "CoreFoundation", "Hypervisor", "libiconv"):
        allow_path = args.symbols_dir / f"{lib}.txt"
        if allow_path.exists():
            allowlists[lib] = {
                line.strip()
                for line in allow_path.read_text().splitlines()
                if line.strip() and not line.startswith("#")
            }

    resolved = []
    for ordinal in sorted(groups):
        names = sorted(groups[ordinal])
        if 1 <= ordinal <= len(dylibs):
            lib = dylibs[ordinal - 1]
        else:
            lib = f"<ordinal {ordinal}>"
            errors.append(f"imports use out-of-range dylib ordinal {ordinal}")
        resolved.append({"ordinal": ordinal, "library": lib, "symbols": names})
        for key, allow in allowlists.items():
            if lib.endswith(f"/{key}.framework/Versions/A/{key}") or (
                key == "libiconv" and "/libiconv" in lib
            ):
                unexpected = sorted(set(names) - allow)
                if unexpected:
                    errors.append(f"{lib}: non-allowlisted imports: {unexpected}")

    report = {
        "binary": str(args.binary),
        "defined_symbols": parsed["defined"],
        "dylibs": dylibs,
        "import_groups": resolved,
        "dynamic_lookup_imports": sorted(dynamic_lookup),
        "total_imports": len(parsed["imports"]),
        "errors": errors,
    }
    for group in resolved:
        print(f"library[{group['ordinal']}] {group['library']}: {len(group['symbols'])} imports")
        for symbol in group["symbols"]:
            print(f"    {symbol}")
    print(f"dynamic_lookup_ordinal_imports: {len(dynamic_lookup)}")
    print(f"total_imports: {len(parsed['imports'])}")
    if errors:
        for error in errors:
            print(f"closure-fail: {error}", file=sys.stderr)
    if args.json:
        args.json.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    if not errors:
        print("closure: strict (no dynamic-lookup imports)")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
