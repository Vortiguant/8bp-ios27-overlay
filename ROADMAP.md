# 8 Ball Pool iOS 27 — Execution Roadmap (v2, revised 2026-12-31)

Companion to `PLAN.md` v2. Order matters. Every phase ends with a **gate** (pass/fail). Do not start the next phase until the gate passes; if a gate fails, take the listed fallback before spending more time. Evidence for every number here is in `research/`.

**Track A starts today** (Phase A0–A5, parallel, no phone hacking). **Track B Phase 0 is gated** — do not write product dylib code until Gate 0b passes.

Hardware/setup assumed: Windows 11 PC (this box: Python 3.13, MSVC 19.44, no clang), spare iPhone on iOS 27.x, throwaway 8BP account bound to email/Facebook, paid Apple Developer account ($99/yr recommended; free cert only for first smoke test, 7-day re-sign, forces bundle-ID rename), GitHub account (public repo for free macOS CI), USB-C→HDMI + MS2130/MS2131 card (Track A wired; AirPlay fallback needs no dongle).

---

## Phase 0 — Ground truth on device (2–3 days) · Track B

Goal: prove the two facts everything rests on before writing product code. Read `research/20_libloader.md` and `40_critique.md` first.

1. **Prep.** Spare iPhone on 27.x, fresh Apple ID, fresh 8BP guest account (email/Facebook linked). Install Apple Mobile Device Support + Sideloadly 0.80 (`https://sideloadly.io/SideloadlySetup64.exe`). Download host `zsign` build **≥ 1075760** (PR #391) into `tools/zsign/` (or plan to sign only via Sideloadly). Get the IPA: workspace copy sha256 `f26e0022…4c90`, verify `pool` hash; keep a second independent source for provenance.
2. **Baseline (0d):** on the *stock* App Store app: record login options available (Apple/GC/email/FB), ads load, one full match. This is the comparison for everything later. Also record current version (56.36.1 on 2026-12-31).
3. **Gate 0a — naive inject (expect kill):** original 7.2 MB libloader kept + trivial test dylib in `Frameworks/` + `LC_LOAD_DYLIB @rpath/test.dylib` + re-sign with our team → install. Expect Appdome `EQSA` alert / kill (I4/I6/I7/D4). Capture Console via `idevicesyslog`/Console.app: record which event IDs fire and when. **This is evidence, not a bug.** If it *doesn't* kill, record that too (means checks are not all live) and still use the shim — the plan does not depend on Appdome not noticing.
4. **Gate 0b — forwarding shim (the whole Track B):** build `libloader_replacement.m` from PLAN §3.7 in CI (only export `b0` → `UIApplicationMain(argc, argv, principal, delegate)`); replace `Payload/pool.app/Frameworks/libloader.framework/libloader` (keep Info.plist); add one `LC_LOAD_DYLIB @rpath/GameTools.dylib` into `pool` header slack with the pure-Python patcher (`tools/pack_ipa.py`); put a read-only `GameTools.dylib` in `Frameworks/`; sign with ONE signer (Sideloadly paid or zsign ≥ 1075760; dylib + shim: same team, no entitlements slot; app: profile entitlements only — strip app groups/aps/applesignin/game-center/associated-domains). Install, launch.
   - **Gate 0b pass:** menu within 60 s; one full match; 30 min idle; cold start ×10; zero `ad_kill_app`/Appdome events in Console; ads still initialise. Verify the shim's only export is `b0` with the trie parser.
   - **Fail → fallbacks, in order:** (a) confirm the shim isn't returning early (test `b0` forwarding with a log line in a lab build; check `main` gets called at all); (b) try the alternative: constructor in our dylib patches GOT `0x10440fa30` to UIKit `UIApplicationMain` and `b0` stays `ret` (needs the slide: `image_base + 0x10440fa30`, obtainable from any loaded image); (c) if still dead, **stop Track B**, go Track A only.
5. **Gate 0c — UADQ probe:** debug-only build logs whether `DCAppAttestService` key generation/attestation is invoked, errors, and whether rewarded ads still complete; console watch for `UADQ`/`com.unity3d.ads.uadq`. Do not hook UADQ. Outcome: harmless ad telemetry (continue) vs something that gates gameplay (accept risk on throwaway account, note it).
6. **Gate 0e — wire check (replace v1 Gate 7):** mitmproxy the test device through a few matches if the app doesn't pin; if pinning blocks, stop — do not defeat it. Look for integrity/attestation/device fields in Miniclip API payloads. One day. Result is evidence, not assumption.

**Gate 0 = 0b + 0c + 0e recorded.** Fallback: Track A only (it is the product anyway).

---

## Phase 1 — Validate reads + overlay on live device (2–3 days) · Track B

Goal: trust the numbers. Do this only **after** Gate 0b (debugger/LLDB and `get-task-allow` are dead before the shim — D1/D2/D4).

1. Bare read-only probe dylib: ctor → main-runloop 60 Hz timer → GameManager chain (`+0x430` table, `+0x500` cue, `+0x3e8` guide, `+0x28` angle, `+0x3f0` power, `+0x498` balls) + `mStateManager (+0x550)` state id, `mHasEnteredPlayerTurn (+0x81f)`, `mGameMode (+0x624)`, `Table.mPaused (+0x610)`. No writes, no files.
2. Temporary on-screen debug HUD: ball count, cue pos, power, aim deg, mode, turn flag. Compare with the screen.
3. Practice/friendly match: 16 balls on break, numbers/positions match, aim follows drag, power follows slider, states 2/4 after potting.
4. **Projection:** draw a filled dot at every converted ball position. Find `CCGLView_MCPlatform` in `UIWindowScene.windows`, use Cocos `convertToWindowSpace:` / bounds conversion. If compressed, fit a per-resolution affine from ≥ 6 known ball centers (screenshot + live positions) and store per-resolution; the repo's constants are single-device only.
5. Test on ≥ 2 resolutions if available.

**Gate 1:** dots on all balls for 5 min of play, offsets read correctly across a full rack, zero crashes, projection error < 5 px. **Fallback:** drop in-game drawing; dump geometry to PC (screen-space mapping via Track A CV) while keeping exact ball state from memory reads.

---

## Phase 2 — Clean-room core + host-tested geometry (3–4 days) · Track B

1. New sources in `dylib/`: `Offsets.h` (generated from `research/tools/offsets_verified.json`, version-fenced to 56.36.1), `VersionFence.mm`, `Probe.mm`, `AimGeometry.h`, `Solver.h/.cpp`, `Overlay.mm`, `libloader_replacement.m`, `build.sh`, `.github/workflows/build.yml`.
2. Strip from blueprint habits: no trace files/JSONL/Documents output in release, no `MSHook` strings, generic dylib name, `-fvisibility=hidden`, `strip -x`.
3. Implement pure C++ (clean-room, no lift from unlicensed repo):
   - direct-pot solver: legal target × 6 pockets → ghost ball, heading, cut, clearance, blockers; refuse `cut_not_forward`, blocked, ghost outside table.
   - aim-ray solver: ray from cue → first ball hit → ghost ball + target direction; else first cushion → mirror reflection.
   - best-shot ranking; bank solver (mirror pocket across cushions, line segments).
4. Host tests: `clang++ -std=c++20 -Wall -Wextra -Werror` on macOS runner and `cl /std:c++20 /EHsc /W4 /WX` locally; 100+ checks incl. all refusal cases and rack fixtures.

**Gate 2:** all host tests green in CI; dylib builds arm64 with only Foundation/UIKit/CoreGraphics; `strings` on dylib has no `trace`, `probe`, `hook`, `8bp`, `frida`, `appdome`.

---

## Phase 3 — Track B MVP: read-only aim assist (3–4 days)

1. Overlay window + floating button + panel (one switch per feature): `UIWindowLevelAlert-1`, clear, passthrough `hitTest:`, 0.5 s freshness watchdog, state gate = `mStateManager.stateId == 4` ∧ `mHasEnteredPlayerTurn` ∧ `cue.enabled` ∧ `cue.aimEnabled` ∧ `cue.inputActive` ∧ `!Table.mPaused` ∧ `mGameMode ∈ {5,7}` ∧ settled. (`mPowerMode` is not required.)
2. Draw T1: extended aim ray (2 rails max, dashed beyond game line), ghost ball, object-ball line to pocket + pocket ring (green legal / red foul or scratch), best-shot label + ringed target/pocket, illegal-target warnings.
3. Legality from `mPlayerClassificationBackup` (0 open, 1 solids, 2 stripes); 8-ball legal only after 7 of own group potted.
4. Hide overlay when capture: poll `sceneCaptureState` OR `UIScreen.isCaptured` (0.25 s; also re-read on foreground; handle Live Activity glitch) and immediately on `userDidTakeScreenshotNotification`.
5. CI → IPA via `tools/pack_ipa.py` → sign (one signer) → Sideloadly → device.

**Gate 3:** aim ray, ghost ball, pocket rings correct on 20 consecutive shots across direct, cut, blocked; recording (QuickTime USB, ReplayKit broadcast, USB-C mirror, AirPlay) hides overlay; 30 min without crash. **Fallback:** ghost ball + target line only.

---

## Phase 4 — Physics and accuracy (2-day timebox) · Track B

1. Debug-build opt-in trace collection: 60 Hz snapshots for 30–50 clean shots (banks, multi-ball).
2. Fitted rollout (`Forecast.h`): constants from PLAN §3.5; replay traces, measure endpoint error. Expect tens of units — do not ship full multi-cushion.
3. **Exact bridge (timebox 2 days, default-off):** clone live `Table` state into a synthetic object and call the shared C++ numeric step `0x100027c14(Table* x0, void* state x1, int x2)` (x2 = 1 frame / 0 single-shot; reached from `Table update:` → `0x100028488` and `simulateShot:time:` → `0x100027afc`). Validate predicted vs live at +0.25/+0.5/+1/+2 s. If it crashes or error > 1 unit after the timebox: drop it.
4. Default shipped scope: direct ghost ball + exact 1-rail geometry + ray to first contact.

**Gate 4:** direct ghost ball/direction exact; 1-rail geometry exact; forecast restricted as above (or bridge < 1 unit error with the switch on). **Fallback = default outcome:** geometry-only Tier 1.

---

## Phase 5 — Tier 1 completion: power/spin + polish (2–3 days)

1. Read power/spin; optional guarded setters via IMP swap (`setPower:`, `updateEnglish:`/`setEnglish:`) installed only for the active trial object, one store, readback, restore immediately; default OFF. Auto-aim single aim write (`VisualGuide+0x28`) behind its own off-by-default switch.
2. Power slider with % readout + ± steppers; spin pad. Drag-to-set aim optional, off by default.
3. HUD: groups, turn indicator, ball numbers, solver readout.
4. Styling: identity colors, compact, remember panel position.
5. Device regression: power-0 aim preview shows labeled 50% preview; staleness clears lines; leaving match clears everything.

**Gate 5 (rewritten):** write path fires **only** when its toggle is enabled — prove with a debug build that toggling everything off leaves game-object memory untouched (snapshot diff across one match), and with assist on, exactly one aim double / one power store per arm recorded and read back. No leftover swizzle after a shot.

---

## Phase 6 — Hardening and distribution (2–3 days)

1. Confirm shim in final IPA: `otool -L pool` shows only the single libloader load command (our shim) + `@rpath/GameTools.dylib`; no `com.appdome` strings at runtime; zero Appdome events in Console over 30 min.
2. Strip identifiers: dylib filename, constructor names, log strings. No `NSLog`/`os_log` in release; no sandbox files. UADQ hooks absent (never existed).
3. Signing runbook: one signer pinned (Sideloadly 0.80 paid or zsign ≥ 1075760 host-side); dylib + shim no entitlements slot, same team; app entitlements limited to profile; 7-day free / 1-year paid.
4. Version fence: `CFBundleShortVersionString != 56.36.1` → remain inert, log nothing.
5. Behavioral defaults: visual-only on first launch; every write/automation toggle OFF.
6. Private README: install/use; keep signing assets out of git.

**Gate 6:** signed IPA installs and runs; `otool -L`/image-list proof; no unexpected strings/artifacts; clean cold start ×10. **Fallback:** stay on one iOS version/device combo; document.

---

## Phase 7 — Tier 2 automation (optional; throwaway accounts only)

Do one feature at a time, each behind an OFF-by-default switch. Only direct-pot auto-aim has blueprint device history; everything else is unverified.

1. **Auto-aim single write:** arm → select target ball + pocket → wait for the human's power pull → compute → write `guide+0x28` once → read back → verify launch heading. Human pulls power and releases. No auto-fire.
2. **Humanization** — principles only, no invented constants: never two identical headings; let the human's own drag adjustments happen; do not bypass the input path.
3. Combination/kick/position-play solvers (draw only).
4. **AutoPlay/AutoQueue: cut.** Not in the roadmap.

**Gate 7 (replaced):** feature survives 20 sessions on a throwaway account with no warning popup AND the wire check from Gate 0e shows no new integrity field being sent after enabling. Any warning → stop that account, no appeal, no reuse of device/Apple ID.

---

## Phase 8 — Track A external CV (the product; start day 1, parallel) — 5–8 days

See `research/60_trackA.md`. No phone interaction; all aim/power/spin/touch stays human.

- **A0 (½ day):** capture source working here with a file/video source; wire path ready: iPhone 15+ USB-C DP → USB-C→HDMI → MS2130/MS2131 → `cv2.VideoCapture(CAP_DSHOW)` MJPG 1080p60. AirPlay fallback: Mirlow/UxPlay + window capture (`windows-capture`).
- **A1 (1 day):** calibration — felt-color mode mask + play rectangle, or 4-corner click; homography to 254×127.
- **A2 (1–2 days):** ball detection v1 classical (threshold → connected components → area/aspect/fill → whitest = cue → stripe/solid/8), track across frames; v2 YOLO11 seg ONNX (7 classes) if classical recall < 90%; classical scan measured 9.5 ms @540×960, 38.6 ms @1080p; YOLO11m CPU 160 ms → DirectML or smaller model.
- **A3 (1 day):** guideline extraction — white HSV mask → Canny → Hough → RANSAC anchored at cue; extend ray, reflect at cushions.
- **A4 (1–2 days):** geometry — port AimGeometry direct-pot + 1–2 rail banks; ghost ball, target line, pocket rings, best-shot label.
- **A5 (1 day):** overlay — click-through layered Win32 window (`WS_EX_LAYERED|WS_EX_TRANSPARENT`) or PySide6 over the mirrored feed; latency probe.

**Files:** `tracka/capture.py`, `calibrate.py`, `detect.py`, `guideline.py`, `geometry.py`, `overlay.py`, `main.py`, `tools/latency_probe.py`.

**Gate 8:** 20-shot accuracy test on 1080p60: ball recall ≥ 90%, cue ball < 5 px, guideline ≤ 1°, latency phone→PC→screen < 100 ms wired / < 150 ms AirPlay (measure; if AirPlay exceeds, wired only or adjust budget), every drawn line matches the real shot. **Fallback:** manual 4-corner + manual cue/object click still useful.

---

## Phase 9 — Maintain, measure, decide (ongoing)

1. **Telemetry diary (throwaway accounts only):** sessions, warnings, coin/leaderboard changes, ban dates. Read-only overlay vs auto-aim on separate accounts.
2. **No evidence, no launch:** never on any main account. Bans are permanent.
3. **Update playbook:** when 8BP updates (roughly every 2–3 weeks; 56.36.1 latest 2026-12-31): new decrypted IPA (verify `pool` sha256, libloader hash/profile) → re-run `verify_offsets.py` (`research/tools`) → diff offsets → update `Offsets.h` → host tests → device smoke → bump version fence. 1–3 days/update. Freeze on 56.36.1 by not updating the sideloaded copy; online play on an old build may stop working at any forced minimum-version bump.
4. **Decision review every 2 weeks:** Track B any warning/UADQ problem → Track A only. Track A meets Gate 8 → make it the default and Track B optional.
5. Keep signing assets/backups off the repo; rotate throwaway accounts/device profiles.

---

## Effort summary

| Phase | Time | Output |
|---|---|---|
| Track A (A0–A5) | 5–8 d | Working PC CV overlay on live mirror |
| 0 ground truth (0a–0e) | 2–3 d + 1 d wire | Proves shim launch + UADQ + server surface |
| 1 offsets/projection | 2–3 d | Live reads + dots on balls |
| 2 clean core + tests | 3–4 d | Own code, CI green |
| 3 read-only overlay | 3–4 d | T1 drawing with hide-on-capture |
| 4 physics | 2 d timebox | Geometry-only default; bridge optional |
| 5 T1 done | 2–3 d | Power/spin, guarded writes, HUD |
| 6 hardening/dist | 2–3 d | Signed, stripped IPA |
| 7 automation | optional | Single-write auto-aim only; AutoPlay cut |

Total to solid Track B T1: **~4–6 weeks** (was "3 weeks" in v1). Track A arrives in ~1 week and never stops being the fallback.

## Non-negotiable rules
- Track A is the product; Track B is a lab build gated on Gate 0b.
- Original libloader never stays in a re-signed build. Shim exports `b0` → `UIApplicationMain`.
- One signer; dylib/shim same team, no entitlements slot; never double-sign.
- Test account only. Never main.
- Read-only default; every write/automation toggle OFF unless deliberately enabled.
- No AutoPlay/AutoQueue. No invented jitter/win-rate numbers. No 100% deterministic solver.
- Any Miniclip warning → drop that account permanently; no appeal.
- Gate first, code second. If Gate 0b fails, Track A only — don't grind.
