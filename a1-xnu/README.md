# A1 · XNU compatibility screen

Run `python3 -I inspect_a1.py` on AArch64 Linux. No root, firmware changes, downloads, or reboot. Only CPU model IDs and the two public Linux feature flags are returned. Linux may mask hardware capabilities. A negative result is insufficient evidence for a native arm64e build. A positive result still leaves EL1 access and platform support untested.

Optionally pass a locally built thin ARM64 Mach-O as a file argument. The parser checks top-level segment bounds and maps a standard ARM_THREAD_STATE64 LC_UNIXTHREAD entry to its file offset. It does not unpack IPSWs, examine nested fileset members, authenticate images, inspect code or determine bootability. A missing entry remains null. Run `python3 -m unittest` for synthetic fixtures.

References: [UniXNU macOS profile](https://unixnu.com/porting/macos), [Linux HWCAP](https://docs.kernel.org/arch/arm64/elf_hwcaps.html).
