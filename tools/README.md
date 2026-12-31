# 8 Ball Pool 56.36.1 packaging tools

Pure Python 3.13 stdlib (no `lief` writes, no third-party packages). Everything here
operates on copies; the source IPA is opened read-only and never modified in place.

| File | Purpose |
|---|---|
| `pack_ipa.py` | Inject `LC_LOAD_DYLIB` + dylib, optionally replace libloader with the shim, rewrite the IPA deterministically, write `<out>.manifest.json` |
| `verify_ipa.py` | Parse the packed `pool`, list load commands, confirm dylib payload, libloader replacement, no duplicate entries; exit 0/1 |
| `sign_ipa.py` | Thin wrapper around `tools/zsign/zsign.exe` (or `--zsign`); masks secrets; preflight PR #391 marker check |
| `tests/test_pack.py` | Unit/integration tests against the real workspace IPA |

## Pinned facts (8 Ball Pool 56.36.1 decrypted IPA)

- Input IPA: `ipa/8BallPool_56.36.1_decrypted.ipa` (3381 entries, no duplicate names).
- `Payload/pool.app/pool`: 82,954,064 bytes, arm64 Mach-O, sha256
  `f26e002233291b1405025866b634b7663f0a88834e25357665e36248cf644c90`.
- Header: 127 load commands, `sizeofcmds` 0x37e8, load commands end at 0x3808,
  first section (`__text`) at 0x4000 → 0x7f8 bytes of header slack.
- Original `Payload/pool.app/Frameworks/libloader.framework/libloader`: sha256
  `0ca763b2c4cceb611e850e930943557a1880331d9af85004387f1830afd81b37` (Appdome loader).

## What the packer changes

Only two files inside the zip are ever touched, plus one new entry:

1. `Payload/pool.app/pool` — a single `LC_LOAD_DYLIB` command for `@rpath/<name>`
   is appended at the end of the existing load commands (offset 0x3808 for the
   pinned build), with `ncmds` +1 and `sizeofcmds` + `cmdsize`. Command layout:
   `cmd=0xc, cmdsize=24+align8(len(path)+1)=48, nameoff=24, timestamp=2`,
   with `current_version`/`compatibility_version` copied from the dylib's own
   `LC_ID_DYLIB` (so dyld's version check cannot reject the payload; for the
   current CI dylib that is `0.0.0`); remaining slack is zeroed. File size is
   unchanged and **no byte is shifted**: everything from 0x4000 to EOF (all of
   `__TEXT` and the rest of the binary) is byte-identical.
2. `Payload/pool.app/Frameworks/libloader.framework/libloader` — replaced with
   the `--shim` payload when given (must be arm64 Mach-O 64 LE).
3. New entry `Payload/pool.app/Frameworks/<name>` (mode `0100755`, matching
   the other framework binaries) — the `--dylib` payload (must start with
   `0xfeedfacf`, cputype `0x0100000c`, filetype `MH_DYLIB`, and carry one
   `LC_ID_DYLIB` whose install name is exactly `@rpath/<name>`).

All other zip entries are copied with their original filename, compression method,
`date_time` and `external_attr` preserved. The modified/new entries get fixed
`date_time` 2026-01-01 00:00:00 and DEFLATED, so repeated packs of the same inputs
are stable. Modified entries keep their original Unix permissions.

`--name` sets the dylib file name (default `GameTools.dylib`). It must be a plain
name ending in `.dylib` (no path separators); it becomes both
`Frameworks/<name>` and the load path `@rpath/<name>`. The dylib’s own install
name (`-install_name @rpath/<name>`) must match; the packer also copies the
dylib's `current_version` and `compatibility_version` into the new load command.
`verify_ipa.py` re-checks that the load command's version requirements are
satisfied by the `Frameworks/<name>` dylib. If an input already contains
`Frameworks/<name>`, its entry is replaced; if the pool already has a load command
for that path the packer refuses.

`--no-dylib` skips the dylib and the load command (shim-only or repack inspection).
`--force` allows packing an IPA whose `pool` hash/size differs from the pinned one;
without it a mismatch is an error. `--quiet` suppresses the summary.

Outputs: `<out>.ipa` (written atomically via a temp file in the same directory) and
`<out>.ipa.manifest.json` (input/output paths, original/new pool hashes, dylib and
shim hashes, entry counts, load-command counts, new dylib path, slack before/after).

## Runbook: pack → verify → sign → install

Run from the workspace root in PowerShell. Build `dist/GameTools.dylib` and
`dist/libloader` first (see `dylib/README.md` / CI). Outputs go under `build/`.

### 1. Pack

```powershell
python tools/pack_ipa.py `
  --ipa "ipa\8BallPool_56.36.1_decrypted.ipa" `
  --dylib "dist\GameTools.dylib" `
  --shim "dist\libloader" `
  --out "build\8BallPool_56.36.1_GameTools.ipa"
```

Expected summary: `load cmds: 127 -> 128`, `sizeofcmds 0x37e8 -> 0x3818`,
`header slack 0x7f8 -> 0x7c8`, `+ LC_LOAD_DYLIB @rpath/GameTools.dylib (48 B at 0x3808)`,
`entries: 3381 -> 3382`, plus `build\8BallPool_56.36.1_GameTools.ipa.manifest.json`.
Use `--name Other.dylib` only if the dylib was built with a matching install name.

### 2. Verify

```powershell
python tools/verify_ipa.py `
  --ipa "build\8BallPool_56.36.1_GameTools.ipa" `
  --expect-libloader-sha256 "<sha256 of dist\libloader>"
```

Exit 0 = pass. It prints arm64, `ncmds` (128), `sizeofcmds`, header slack (0x7c8),
every `LC_LOAD_DYLIB` entry, confirms `@rpath/GameTools.dylib` and an arm64 Mach-O
payload at `Frameworks/GameTools.dylib`, confirms libloader no longer matches the
original Appdome hash `0ca763b2…` (override with `--allow-original-libloader` only
for diagnostics), and confirms no duplicate zip entry names. Exit 1 with `FAIL:`
lines otherwise. Running it on the original IPA fails as expected (no dylib).

### 3. Sign (one signer, host-side only)

```powershell
# zsign v1.1.3 (>= build 1075760) at tools\zsign\zsign.exe, or pass --zsign
python tools\sign_ipa.py --check

$env:ZSIGN_CERT    = "C:\path\dev.p12"
$env:ZSIGN_PASS    = "<password>"
$env:ZSIGN_PROFILE = "C:\path\dev.mobileprovision"
python tools\sign_ipa.py `
  "build\8BallPool_56.36.1_GameTools.ipa" `
  --out "build\8BallPool_56.36.1_GameTools_signed.ipa"
```

- **One-signer rule:** this script is the only signer. Do not pre-sign the dylib or
  shim with another tool, do not re-sign the output with Sideloadly/ESign, and
  never sign on-device. zsign signs `pool`, `GameTools.dylib` and the shim in one
  pass with the same certificate/team; mixing signers/teams breaks library
  validation and modern AMFI checks. If Sideloadly is used only as an installer
  for the already-signed IPA, disable its re-sign/auto-resign path; if it must
  re-sign, skip `sign_ipa.py` and let Sideloadly be the single signer.
- **zsign ≥ 1075760** (merge commit of PR #391; first release v1.1.1, pinned
  v1.1.3). Pre-#391 builds emit SHA1 primary CodeDirectories and non-canonical DER
  entitlements, rejected on modern iOS; `/tmp`-style or on-device mmap signing is
  out. `--check` scans the binary for the PR #391 marker (`legacy_sha1`), prints
  the version output, compares against build 1075760 / v1.1.1 (warns if older or
  unparseable) and refuses binaries without the marker. Signing performs the
  same marker check.
- Secrets come from flags (`--cert`, `--password`, `--profile`) or env
  (`ZSIGN_CERT`, `ZSIGN_PASS`, `ZSIGN_PROFILE`). They are never written to disk
  and are masked (`********`) in the printed command and in captured zsign
  output. The password is still passed to zsign via argv, so it is briefly
  visible to process listings; prefer env vars over shell history. Empty
  passwords are allowed with `--password ""`.
- Passthrough flags: `--debug` (`-d`), `--force` (`-f`), `--quiet` (`-q`),
  `--zip-level N` (`-z`, 0–9). Invocation shape:
  `zsign -k cert -p *** -m profile -o out in`.
- Get zsign: `https://github.com/zhlynn/zsign/releases` (`zsign-windows-x64.zip`,
  v1.1.3 sha256 `6fb5e12a…bad77f7`). Place under `tools/zsign/` (never commit
  certs/profiles/passwords).
- Dylibs must have no entitlements slot; zsign’s current default (SHA256-only,
  canonical DER) handles that. Do not pass `-l` to zsign — the packer already
  inserted the load command.

### 4. Install

- Sideloadly 0.80+ on Windows with Apple Mobile Device Support (iTunes/Apple
  Devices driver); connect the device, open the signed IPA, use the same Apple ID
  / cert as the signer. Paid dev cert preferred; a free Apple ID renames the
  bundle ID (Apple/Game Center sign-in breaks; link the test account by
  email/Facebook from inside the game).
- Or Xcode Devices / Apple Configurator on macOS. Do not install with a second
  signer.
- First launch: expected path is shim `b0` forwarding to `UIApplicationMain`;
  check Console for Appdome/kill events per the roadmap gates.
- After install, keep the exact signed IPA; refreshes must re-sign the same
  packed IPA with the same cert/team (no re-pack with a different dylib name in
  between).

## Tests

```powershell
python -m unittest discover -s tools/tests -t . -v
```

The suite packs the real workspace IPA once into `%TEMP%\opencode\packtests\packtest-*`
(removed afterwards), validates pool size/load commands/diff confinement to the
header region, verifies copied zip metadata, payload bytes, manifest hashes,
`verify_ipa.py` exit codes (0 packed, 1 original), synthetic packer edge cases,
and signer masking/version/marker logic. It asserts the source IPA’s sha256 and
size are unchanged.
