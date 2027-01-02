# toolchain/relink — strict symbol closure for the Darwin release link

`toolchain/zigcc` is the bring-up wrapper: it passes `-Wl,-undefined,dynamic_lookup`, so any
import the Zig linker cannot resolve from a stub is accepted and left to dyld at runtime. That is
acceptable for exploratory cross builds but not for the production XSH release link, because a
missing framework/iconv symbol would silently produce a binary that fails only when executed.

`toolchain/relink/` makes the release link strict without any Apple SDK/sysroot:

- `-Wl,-undefined,error` replaces `-Wl,-undefined,dynamic_lookup`: an undefined symbol fails the
  link.
- Every linker-resolvable symbol in the hand-written stubs
  (`System/Library/Frameworks/{Security,CoreFoundation,Hypervisor}.framework/*.tbd`,
  `usr/lib/libiconv.tbd`) is declared explicitly in
  `symbols/{Security,CoreFoundation,Hypervisor,libiconv}.txt`
  and generated into the TBD files by `gen-stubs.py`. Zig 0.17.1's TBD parser needs the
  `exports: - targets: [ arm64-macos ] / symbols: [...]` form; `exports: []` accepts nothing.
- `strictcc` also refuses any `-Wl,-undefined,dynamic_lookup` argument passed through the command
  line, so the permissive policy cannot be reintroduced by a cargo flag.

## Files

| file | purpose |
|---|---|
| `strictcc` | POSIX `sh` linker/CC driver over `zig cc`, same target rewrite contract as `toolchain/zigcc` (`arm64-apple-macos*` → `aarch64-macos.*`, default `aarch64-macos.27.0`, drops `-arch`), plus `-mcpu=apple-m1` → `-mcpu=apple_m1` (the upstream CFLAGS spelling is Apple clang's; Zig accepts its own `apple_m1` alias), `-Wl,-undefined,error`, the stub `-F`/`-L` paths, and refusal of `dynamic_lookup`. |
| `symbols/*.txt` | The complete, exact allowlist of Mach-O-mangled symbols imported from Security, CoreFoundation, Hypervisor and libiconv by the XSH release dist link at `c7b6006068c183d49c1b57be0e878270c2543d17` (generated from the link's undefined-symbol list; no wildcard). |
| `gen-stubs.py` | Generates the TBD stubs from `symbols/*.txt`; `--check` fails if a committed stub differs. |
| `stubs/` | Generated text TBD v4 stubs with empty-adjacent Apple content (install names only plus allowlisted symbol names). |
| `check-closure.py` | Post-link Mach-O audit: every undefined symbol must bind to an explicit dylib ordinal; zero imports may use the dynamic-lookup ordinal `0xfe`; the Security/CoreFoundation/Hypervisor/libiconv import sets must equal the allowlists exactly. |
| `test-negative.sh` | Positive and negative controls against the strict driver. |

## Negative controls

`sh toolchain/relink/test-negative.sh` (with Zig 0.17.1 on PATH) proves:

1. an allowlisted Security symbol links under `-undefined,error`;
2. a non-allowlisted symbol fails the link with `undefined symbol: _<name>`;
3. removing the allowlisted symbol from the stub (so it is no longer declared) makes the same
   program fail the link;
4. `-Wl,-undefined,dynamic_lookup` is refused before Zig runs.

In addition the release build itself is the negative control for the full link: the first dist
link under strict mode fails if any transitively imported symbol is missing from the allowlists.

## Regenerating the allowlists

After adding a feature or dependency that imports a new system symbol, the strict link fails with
`undefined symbol: _<name> ... referenced by ...`. Add the symbol to the matching
`symbols/<library>.txt`, run `python3 toolchain/relink/gen-stubs.py`, then rebuild. Never add a
wildcard or re-enable `dynamic_lookup`.
