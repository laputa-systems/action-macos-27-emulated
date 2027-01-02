# Darwin link-time stubs (no Apple content)

Text-based TBD stubs written for this campaign so the Linux-host Zig linker can resolve the
framework and library names that Darwin programs link against without any Apple SDK/sysroot:

| stub | install name | symbols |
|---|---|---|
| `System/Library/Frameworks/Security.framework/Security.tbd` | `/System/Library/Frameworks/Security.framework/Versions/A/Security` | none declared; `-Wl,-undefined,dynamic_lookup` leaves resolution to dyld at runtime, where Darling's guest frameworks provide the real symbols |
| `System/Library/Frameworks/CoreFoundation.framework/CoreFoundation.tbd` | `/System/Library/Frameworks/CoreFoundation.framework/Versions/A/CoreFoundation` | same |
| `System/Library/Frameworks/Hypervisor.framework/Hypervisor.tbd` | `/System/Library/Frameworks/Hypervisor.framework/Versions/A/Hypervisor` | same |
| `usr/lib/libiconv.tbd` | `/usr/lib/libiconv.2.dylib` | same |

`toolchain/zigcc` always passes `-F <stubs>/System/Library/Frameworks -L <stubs>/usr/lib
-Wl,-undefined,dynamic_lookup` for the Darwin target. The stubs contain only the standard install
names and no Apple code, symbols or headers; every cross-built artifact is executed in the Darling
guest and compared byte-exact with the native Mac oracle receipt, so unresolved runtime symbols fail
the case instead of passing silently.
