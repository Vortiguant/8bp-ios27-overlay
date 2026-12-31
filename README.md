# 8 Ball Pool — iOS 27 project

Plan and working code for the 8 Ball Pool 56.36.1 (5385) overlay/aim assistant.
Read `PLAN.md` (v2) and `ROADMAP.md` (v2) first. Evidence lives in `research/`.

## Layout

| Path | What | State |
|---|---|---|
| `PLAN.md`, `ROADMAP.md` | Decision, verified offsets, gates, phases | v2, 2026-12-31 |
| `research/` | Six agent reports + `tools/` (offset verifier, Mach-O/ObjC parsers, `offsets_verified.json`) | done |
| `tracka/` | Track A — external CV assistant (PC-side, zero footprint on phone) | runnable on file source |
| `dylib/` | Track B — in-app dylib (`Probe.mm`, `Overlay.mm`, `VersionFence.mm`, `AimGeometry.h`, `Offsets.h`, forwarding shim, `build.sh`, README) | C++ host-tested; ObjC++ needs CI compile |
| `tools/` | `gen_offsets.py`, `pack_ipa.py`, `verify_ipa.py`, `sign_ipa.py`, tests, README | tested on the real IPA |
| `SIGNING_KSIGN.md` | KSign on-device signing runbook: cert inputs, paid vs free cert, install, Gate 0b checks | 2026-12-31 |
| `.github/workflows/build.yml` | macOS CI: host tests + iOS dylib + shim artifacts | GitHub Actions |

## Quick start

Track A (works here, needs numpy/opencv):

```
python -m unittest discover -s tracka/tests -t .            # 80 tests
python -m tracka.main --source file:clip.mp4 --headless --max-frames 15 --stats stats.json --save out.mp4
python -m tracka.tools.latency_probe --source file:clip.mp4 --frames 30
```

Live capture: `python -m tracka.main --source dshow:0 --width 1920 --height 1080 --fps 60` (iPhone USB-C DP → HDMI → MS2130/MS2131 card, MJPG 1080p60; `--list-devices`, `--backend msmf`, `--rotate`, `--quad`, `--overlay-pos` — see `tracka/README.md`).

Track B (needs GitHub Actions macOS for the dylib):

```
python tools/gen_offsets.py --check                          # offsets drift guard
# push repo -> CI builds dist/GameTools.dylib + dist/libloader (shim)
python tools/pack_ipa.py --ipa ipa/8BallPool_56.36.1_decrypted.ipa \
    --dylib dist/GameTools.dylib --shim dist/libloader --out dist/patched.ipa
python tools/verify_ipa.py --ipa dist/patched.ipa
python tools/sign_ipa.py --check                             # then sign with zsign >= 1075760 or Sideloadly
```

KSign (on-device) signing and Gate 0b install runbook: [`SIGNING_KSIGN.md`](SIGNING_KSIGN.md).

Tests: `python -m unittest discover -s tools/tests -t .` (14 tests, 1 skipped without `tools/zsign/zsign.exe`).
Host C++ tests: `dylib/tests/test_aim.cpp` — 91 assertions, MSVC `/std:c++20 /W4 /WX`.

## Hard rules (from PLAN §9 / ROADMAP)

- Track A is the product; Track B is a lab build gated on Gate 0b (shim survives launch on device).
- Original `libloader` never stays in a re-signed IPA. The shim exports only `_b0` → `UIApplicationMain`.
- One signer; dylib + shim same team, no entitlements slot; never double-sign.
- Test account only; read-only by default; every write/automation toggle OFF. Any Miniclip warning → drop the account.
