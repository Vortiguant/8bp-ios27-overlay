# 50 — Local environment audit (Windows host workflow)

Audit date 2026-12-31, agent 50. Read-only: nothing installed system-wide. Temp dir used:
`C:\Users\naira\AppData\Local\Temp\opencode\{venv,audit_files}`. Claims tagged VERIFIED / LIKELY / CLAIM.

## Host
- Win 11 Home 10.0.26200, Intel Ultra 9 275HX (24 threads), 31.4 GB RAM, RTX 5070 Ti Laptop, 372 GB free. VERIFIED.
- No WSL (not installed), no Docker. VERIFIED (`wsl -l -v` → not installed).

## Inventory
| Tool | Status | How to get | Needed |
|---|---|---|---|
| Python 3.13.17 (MSC x64) + pip 26.3.1 | PRESENT (`~/AppData/Local/Programs/Python/Python313`) | — | P0/P1/P2 |
| global pkgs: numpy 2.5.5, scipy 1.18.1, opencv-python-headless 5.1.0.95, onnxruntime 1.32.0, pillow 13.0.0, sounddevice, edge-tts | PRESENT (no requests/PyQt) | pip | Track A (P8) |
| git 2.45.1.windows.1 | PRESENT | — | all |
| MSVC cl.exe 19.44.35230 x64 (VS 2022 Build Tools 17.14.47, `C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools`) + Win SDK 10.0.26100 | PRESENT (not on PATH; use `vcvars64.bat`) | — | host tests P2 |
| VS LLVM dir | only clang-format/clang-tidy, NO clang.exe | — | — |
| clang / clang++ / gcc / g++ / make / nmake / cmake | ABSENT | Theos-windows or nothing | dylib needs cross-clang |
| dotnet | runtime 8.0.19 + 9.0.19 only, NO SDK | winget | not needed |
| Java, Node, rustc, go | ABSENT | winget | not needed |
| Xcode / xcrun / codesign / otool / ipsw / ldid / zsign | ABSENT | zsign → see below | P0/P6 |
| 7z | ABSENT (bsdtar `tar` 3.8.9 PRESENT; Python zipfile) | winget | unpack IPA/zip |
| curl.exe 8.23.0, winget 1.30.320, choco | PRESENT | — | bootstrap |
| gh (GitHub CLI) | ABSENT | winget install GitHub.cli | CI |
| Sideloadly | ABSENT | https://sideloadly.io/SideloadlySetup64.exe (51,752,556 B, site says v0.80.0, iOS 7–27+) | P0/P6 install |
| Apple Mobile Device Support / iTunes / Apple Devices | ABSENT | Sideloadly needs it (iTunes/Apple Devices driver) | device USB |
| libimobiledevice (ideviceinfo/idevicesyslog/ideviceinstaller) | ABSENT | pymobiledevice3 11.84.0 on PyPI (also needs Apple driver/libusb) | logs P0 |
| WSL | ABSENT | `wsl --install` (admin, not done) | not needed |

## Toolchain to ship GameTools.dylib (arm64 iOS, ObjC++/UIKit)
No local Apple SDK and no clang → cannot compile `.mm` here today. Options:

**(a) GitHub Actions macOS runner — RECOMMENDED, lowest friction.**
- Public repo standard runners are free (GitHub docs: "Standard GitHub-hosted runners in public repositories" do not draw included minutes; macOS 3/4-core billed $0.062/min only on private). VERIFIED via docs.github.com billing page.
- Reference `BasedBased2020/8bp-dumper/.github/workflows/build-dylib.yml` runs on `macos-14`: host tests `xcrun --sdk macosx clang++ -std=c++11 -Wall -Wextra -Werror`, dylib via `xcrun --sdk iphoneos clang++ ...`, uploads `EightBallOffsetDump.dylib` + `libloader`. VERIFIED (file fetched).
- Note: runner image ships iPhoneOS 18.x SDK; iOS 27-only symbols (`UITraitCollection.sceneCaptureState`) won't be in headers → call via `objc_msgSend`/runtime selector, or pin a newer `macos-26` image (LIKELY available). minos 15.0 fine.
- Workflow file runs with `workflow_dispatch` + push; `gh` optional (web UI works). Artifact download needs no Apple credentials; signing stays local.

**(b) Leeksov/theos-windows — viable local cross-compiler, user-scope, ~480 MB downloads.**
- Installs to `%USERPROFILE%\.theos` (no admin). Needs Git Bash (present), Python 3 + `pip install zstandard`, network. VERIFIED from README/install.sh.
- Assets reachable (HEAD 200): toolchain `theos-windows-toolchain.tar.gz` 157,650,603 B; SDK `iPhoneOS16.5-windows.sdk.tar.gz` 30,888,577 B; Strawberry Perl ~290 MB; theos git clone. VERIFIED.
- Provides patched `clang.exe`/lld for arm64 iOS + ldid + MSYS make. Caveats: SDK 16.5 only; README: "No spaces in project path" (this workspace path has spaces — clone/build under `C:\dev\...`); not installed here (audit read-only). LIKELY works, untested.
- For one dylib + one shim, Theos makefiles are optional: call `.theos/theos/toolchain/windows/iphone/bin/clang.exe -target arm64-apple-ios15.0.0 -isysroot .theos/theos/sdks/iPhoneOS16.5-windows.sdk -dynamiclib ...` directly.
- A pure-C++ core (AimGeometry/Trajectory) can be compiled locally with MSVC for host tests right now: VERIFIED `cl /std:c++20 /W4 /WX /EHsc` builds+runs a test.

**(c) llvm-mingw — NO.** No Apple ObjC runtime/UIKit headers, no Mach-O linkedit for iOS; only useful for plain C++ (MSVC already covers that).

## Local steps that DO work on this box
- **Offset re-derivation (P0/P1):** Python 3.13 stdlib + `capstone 5.0.9` (works in temp venv; existing `poolinspect/a64.py`, `objc_dump.py` import it).
- **Mach-O LC_LOAD_DYLIB insert (P0/P6):** `pool` has 2040 spare header bytes (sizeofcmds ends 0x3808, first section 0x4000). Pure-Python in-place insert of 72-byte LC at 0x3808: diff = 52 bytes, file size and all other bytes identical, reparses as 128 cmds / 107 libs. VERIFIED (`audit_files/raw_add_dylib_test2.py`). Recommend this over lief.
  - `lief 1.0.0` installs cleanly (`pip install lief capstone requests` in temp venv) and `Binary.add_library()` parses/writes, **but** on write it re-encodes chained fixups (0x2a1e8→0x2a150) and shrinks the file 1.74 MB; semantics on device unverified. Use only for reading/inspection. VERIFIED.
  - zsign v1.1.3 itself has `-l dylib` / `-w` (weak) / `-D rm_dylib` injection — can add the load command at sign time. VERIFIED from help text.
- **zsign (P0/P6):** `https://github.com/zhlynn/zsign/releases/download/v1.1.3/zsign-windows-x64.zip` (1,817,076 B, SHA-256 `6fb5e12a…bad77f7` matches release SHA256SUMS.txt). Ran on this box: `zsign --help` OK; `zsign -a -f` ad-hoc signed raw-patched 83 MB `pool` in 0.05 s, output reparses 128 cmds/107 libs, codesig 0x1fa560 intact. VERIFIED. Dev-cert sign: `zsign -k dev.p12 -p pass -m dev.mobileprovision -b com.miniclip.8ballpoolmult in.ipa -o out.ipa`; dylib `-a`/no entitlements slot per PLAN §1.3.
- **IPA repack (P0/P6):** stdlib `zipfile` (keep unix permissions + symlinks; `poolinspect/extract.py`, `symlinks.py` exist); validate entry count/CRC. bsdtar available but zipfile is safer.
- **Device install/logs (P0/1):** Sideloadly (download above; needs Apple Mobile Device Support) or `pip install pymobiledevice3` (11.84.0; needs drivers). Neither Apple driver nor Sideloadly is installed today.
- **Extra facts:** `pool` SHA-256 = `f26e002233291b1405025866b634b7663f0a88834e25357665e36248cf644c90` (matches PLAN expected). `LC_ENCRYPTION_INFO_64` present with cryptid 0 (decrypted). VERIFIED via lief.

## Bootstrap commands (run when implementing; nothing done yet)
```powershell
# 1. temp venv (already created during audit): capstone, lief, requests, pymobiledevice3 optional
C:\Users\naira\AppData\Local\Temp\opencode\venv\Scripts\python.exe -m pip install capstone lief requests pymobiledevice3

# 2. zsign v1.1.3 -> tools\zsign (temp download already at audit_files\zsign\zsign.exe)
New-Item -ItemType Directory -Force tools\zsign | Out-Null
curl.exe -L -o tools\zsign\zsign.zip https://github.com/zhlynn/zsign/releases/download/v1.1.3/zsign-windows-x64.zip
Expand-Archive tools\zsign\zsign.zip tools\zsign -Force
# expected sha256 6fb5e12a5b7179cfe7e729aa471b35ccf86474eba33d8203df119bf62bad77f7

# 3. Sideloadly (user install; pulls Apple Mobile Device Support on first run)
curl.exe -L -o $env:TEMP\SideloadlySetup64.exe https://sideloadly.io/SideloadlySetup64.exe

# 4. gh CLI (for workflow dispatch / artifact download)
winget install --id GitHub.cli -e

# 5. optional local cross-compiler: Theos for Windows (install into %USERPROFILE%\.theos; build from a space-free path e.g. C:\dev\8bp)
powershell -ExecutionPolicy Bypass -Command "iwr https://raw.githubusercontent.com/Leeksov/theos-windows/master/install.ps1 -OutFile $env:TEMP\i.ps1; & $env:TEMP\i.ps1"
# sources: github.com/Leeksov/theos-windows (v1.0.0), Leeksov/theos-sdk-windows (iPhoneOS16.5-windows.sdk), theos/theos

# 6. local host tests with MSVC (no install)
cmd /c '"C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat" && cl /nologo /std:c++20 /EHsc /W4 /WX /O2 /Fe:build\test.exe tests\test.cpp'
```

## Recommendation
Build `GameTools.dylib` + `libloader_shim` in GitHub Actions (public repo, `macos-14`/`macos-15` runner, free); keep Mach-O patching, IPA repack, and zsign signing local on Windows (all verified working). Install Theos-windows only if offline rebuilds become daily pain. Track B Phase 0 needs: zsign + Sideloadly + Apple device driver + a GitHub repo for CI; no local compiler is a blocker for none of them.
