# 8 Ball Pool — iOS 27 Cheat: Master Build Plan (v2)

Status: revised 2026-12-31 after a six-agent verification pass (binary RE, offset check, blueprints, ecosystem, environment, external CV). Supersedes v1 (2026-12-30). Evidence per topic lives in `research/10_blueprint.md`, `20_libloader.md`, `30_offsets.md`, `40_critique.md`, `50_env.md`, `60_trackA.md`.
Target: Miniclip 8 Ball Pool, bundle `com.miniclip.8ballpoolmult`, iOS build **56.36.1 (5385)** (still latest on the App Store, 2026-12-31), arm64, min iOS 15.0, SDK 27.1.0.
Constraint: **no public jailbreak on iOS 27**. Sideloading works with a dev cert.

---

## 0. TL;DR — the decision (changed from v1)

**Track A (external CV assistant) is the product. Track B (in-app dylib) is a gated lab build that only proceeds if the shim survives launch on device.**

| | **Track A — External CV assistant (default)** | **Track B — Patched IPA + injected dylib (lab, read-only)** |
|---|---|---|
| Footprint on phone | None. Phone only mirrored. | `LC_LOAD_DYLIB` added to `pool`, new dylib in `Frameworks/`, `libloader` binary replaced with our shim, app re-signed with our team. |
| Works on iOS 27.3.1 | Yes, any device, no signing | Yes via Sideloadly / dev cert, subject to gates |
| Can do | Screen → CV → ghost ball / aim line / banks drawn on PC | Live `GameManager`/`VisualCue`/`Ball` reads, in-game overlay, optional guarded aim/power/spin writes |
| Accuracy | Pixel-limited (~90%+ ball recall target) | Exact engine values |
| Main risk | CV accuracy + capture latency; physical visibility of second screen | In-process UADQ (Unity Ads) integrity, re-sign mismatch, forced updates, account ban by behavior |
| Effort | 5–8 days | 2–3 days to Gate 0b; 4–6 weeks to full Tier 1 |

**Why flipped:** every remaining Track B risk (UADQ App Attest, keychain/team change, 7-day cert, forced update every ~2–3 weeks) is outside our control; Track A has none of them. Track B adds real value only when it launches.

**What changed vs v1 (all verified in `research/`):**

1. **The reference shim is broken as written.** Real `b0` at `0x390678` is a 16-byte no-op (`and/eor/mov xzr` + `ret`), preserving `x0`. `pool`'s `main` (`0x100050d54..0x1000512a8`) calls `b0(argc, argv, 0, cfstring)` through GOT slot `0x10440fa30` (import 1212) at `0x100051134` and returns its result. The real loader's init patches that GOT to UIKit's `UIApplicationMain` (Leeksov `app-side.md`). **Our shim's `b0` must forward `UIApplicationMain(argc, argv, principal, delegate)`.** A returning/no-op shim makes `main` return → app exits at launch.
2. **`pool` imports exactly one symbol from `libloader`: `b0`** (import 1212, ordinal 106, weak). No ObjC class/selector imports, no libloader class names in `pool` strings. A replacement dylib with one exported function is link-sufficient.
3. **`libloader` is not patchable** — 4.8 MB of flattened/obfuscated arm64, two constructors (`0x164b68`, `0x2ef1f0`), custom stub resolver `0x47156c→0x4723cc`, 335 decoy lazy imports, encrypted `__adi` blob. Replace the whole framework binary; never try to patch or keep it.
4. **Every PLAN §1.2 offset is correct: 66/66 checks verified against `pool`** (53 ivars, 11 sizes, 8 methods; 0 mismatches). Type/name fixes: `mPowerMode` at `+0x3fc` is a 1-byte bool, not int; `_visualCueWide`, `mInputActive`, `_aimEnabled`, `mGameMode`, `mHasEnteredPlayerTurn`.
5. **Handy extras found:** `Table.mPaused` at `+0x610` gates `Table update:`; `GameManager.mStateManager` at `+0x550` (`getCurrentStateId == 4` player turn, `7` opponent); `mCurrentShotId +0x6b4`; `mAimEventQueue +0x6c8`; `VisualGuide+0x30` byte flag read by `setAimAngle:`. The shared C++ numeric step is `0x100027c14(Table*, state*, int)` (x2=0 single-shot via `0x100027afc`, x2=1 frame via `0x100028488`).
6. **A second in-process integrity surface exists: Unity Ads UADQ inside `pool`** (`com.unity3d.ads.uadq.*`, `UADQAppAttestProvider`, `UADQJailbreakHeuristics`, `UADQInstrumentationDetector`, `DCAppAttestService`, `DeviceCheck.framework`). It is unrelated to `libloader` and survives the shim. Any team other than `HLSX4DMBX6` fails its App Attest. Consequence unknown; **probe, do not hook**.
7. **Bundle ID reality:** a free Apple ID cannot sign `com.miniclip.8ballpoolmult` (Sideloadly renames); a paid wildcard profile can keep the ID but loses Apple Sign-In, Game Center, push, app groups and App Attest; changing team changes the keychain group. Bind test accounts to throwaway email/Facebook. No `_MASReceipt` in the decrypted IPA — IAP paths fail; don't chase them.
8. **Signing is one signer, pinned:** zsign ≥ PR #391 (2026-07-05, build `1075760`; canonical DER, SHA-256-only CD) host-side, or Sideloadly 0.80 only. Never on-device zsign-then-load (SIGKILL). Dylib: same team, **no entitlements slot**. Never double-sign.
9. **Packaging is verified locally:** pure-Python in-place `LC_LOAD_DYLIB` insert into `pool`'s 0x7f8 header slack (52-byte diff, file identical elsewhere). Do **not** use `lief.add_library()` to write (it re-encodes chained fixups, shrinks the file 1.74 MB). `zsign` has `-l` injection too; either way, one tool does patch+sign.
10. **Cut from v1:** AutoPlay/AutoQueue, invented jitter/win-rate numbers, native-forecast on the critical path (2-day timebox only), "keep bundle ID with free cert", "no-Appdome older IPA", debugserver-before-shim, Gate 7 as written.
11. **Blueprint license:** `8bp-dumper` has no LICENSE and its docs contradict themselves about which loader is shipped. Clean-room rewrite: lift architecture and verified offsets only, no code.
12. **Local toolchain verified:** Python 3.13, MSVC 19.44 (host tests), capstone/lief/requests in temp venv, zsign v1.1.3 (signed the patched `pool` in 0.05 s), pure-Python patcher. **No clang/iOS SDK locally** — build dylib + shim on GitHub Actions `macos-14` (free on public repos). Theos-windows (`Leeksov/theos-windows`) is the offline fallback (space-free path required).

---

## 1. Target reality (verified)

### 1.1 Game binary
- `ipa/8BallPool_56.36.1_decrypted.ipa`: 3,381 entries, 100,273,895 B, 193.7 MB unpacked, no `embedded.mobileprovision`, no `_MASReceipt`/`SC_Info`. Has `PlugIns/PooliMessage.appex`, 73 framework dirs.
- `Payload/pool.app/pool`: arm64 Mach-O, 82,954,064 B, `__TEXT` vmaddr `0x100000000`, minos 15.0, sdk 27.1.0, UUID `df09874412733d0cbf330d10d8f49434`.
  SHA-256 `f26e002233291b1405025866b634b7663f0a88834e25357665e36248cf644c90`.
  Decrypted: `LC_ENCRYPTION_INFO` (0x2c) present, `cryptid=0` (no 64-bit variant).
  `__objc_classlist` = 8,869 classes. `LC_DYLD_CHAINED_FIXUPS` header at `__LINKEDIT` 0x4ab0000; 4,260 imports.
- Signature: ident `com.miniclip.8ballpoolmult`, team `HLSX4DMBX6`, 8 entitlements (application-groups, aps-environment, game-center, apple-signin, associated-domains, declared-age-range, application-identifier, team-identifier).
- Framework: native ObjC++ + Cocos2d. Physics world 254 × 127, ball radius 3.800475, pocket radius 8.0, 6 pockets, 0.005 s tick. `pool` `main` is itself obfuscated (flat dispatch, dyld header/CRC32 checks on blob at 0x1042e3238).

### 1.2 Offsets — 56.36.1, verified 66/66 (`research/30_offsets.md`, `offsets_verified.json`)

**GameManager** (0x9c8; super CCLayer 0x3f8):

| off | type | field |
|---|---|---|
| `+0x3f8` | ptr | `_cacher` (read by `simulateShot:time:`) |
| `+0x430` | `Table *` | `mTable` |
| `+0x464/468` | int32 | `mPlayerClassificationBackup` / `mOpponentClassificationBackup` (0 open, 1 solids, 2 stripes) |
| `+0x470` | double | `_aimAngleBackup` |
| `+0x500` | `VisualCue *` | `mVisualCue` |
| `+0x508` | `VisualCueWide *` | `_visualCueWide` |
| `+0x510` | `VisualEnglishControl *` | `mVisualEnglishControl` |
| `+0x518` | `VisualCueBallControl *` | `mVisualCueBallControl` |
| `+0x528` | `GameHUD *` | `mGameHUD` |
| `+0x550` | `StateManager *` | `mStateManager` — `getCurrentStateId` 4 = player turn, 7 = opponent |
| `+0x558/560` | `PoolPlayer *` | `mPlayer` / `mOpponent` |
| `+0x568` | uint32 | `_gameGeneration` |
| `+0x624` | int32 | `mGameMode` (live modes 5 and 7 per repo — LIKELY) |
| `+0x6b4` | uint32 | `mCurrentShotId` |
| `+0x6c8` | NSMutableArray* | `mAimEventQueue` |
| `+0x7b0` | bool | `mHideGuidelinesMode` |
| `+0x81f` | bool | `mHasEnteredPlayerTurn` (set in `enterStatePlayerTurn`, cleared in opponent turn) |

**VisualCue** (0x720; CCNode 0x3e0):

| off | type | field |
|---|---|---|
| `+0x3e0` | `Table *` | `mTable` |
| `+0x3e8` | `void *` | `mVisualGuide` (C++) |
| `+0x3f0` | double | `mPower` (MCNumber) |
| `+0x3fc` | bool | `mPowerMode` (1-byte) |
| `+0x3ff` | bool | `mEnabled` |
| `+0x400` | bool | `mInputActive` |
| `+0x401` | bool | `_powerControlActive` |
| `+0x405` | bool | `_aimEnabled` |
| `+0x458` | double | `mCurrentPowerOffset` |
| `+0x4b0/4b8` | double | `mMaxAngleForPowerMode` / `mMaxCuePowerOffset` |
| `+0x4d8` | double | `mAngleSpeedMultiplier` |
| `+0x688` | double | `mCurrentAngleMultiplier` |
| `+0x690` | bool | `mHideGuidelinesMode` |
| `+0x718` | `MCDrawObject *` | `mDrawObject` |

**VisualGuide (C++)**: `+0x28` = `guideAimAngle` double (radians); `+0x30` = byte flag tested by `setAimAngle:` (if 1 → extra call). `-[VisualCue aimAngle]` = `guide+0x28`; `setAimAngle:` writes it. Writing `+0x28` once is the auto-aim mechanism (device-reported v7.0.1: launch followed within 0.0022°). Guideline shader uniform `u_guidelineLength` referenced at `0x1001aed38` (function prologue) and `0x100d71618`; **no hook exists in the blueprint** — treat as unsolved.

**Ball** (0xbd; `_physicsProperties` at `+0x20`, 80 B):
`+0x20/28` pos x/y, `+0x30/38` vel x/y, `+0x40` radius, `+0x48/50/58` spin x/y/z, `+0x60` mass, `+0x68` volume (all doubles); `+0xa8` classification (int), `+0xac` state (int; 1 on table, 2/4 potted/transitional), `+0xb0` number (uint32). Visual ref `visualBall` at `+0x18`.

**Table** (0x7c0; CCLayer 0x3f8):
`+0x3f8` `mTableProperties`, `+0x408` `_frictionProperties` (7 MCNumber doubles + `_table` ptr @+0x440), `+0x478` `_ruleset` (C++), `+0x498` `NSArray *mBalls`, `+0x4a0` `NSMutableArray *mBallsPotted`, `+0x4d8/4e0` ball-ball / ball-cushion collision events, `+0x4e8` `_shotResults` (232 B), `+0x5d0` `mTableCollisionBounds` (MCRect: 4 doubles), `+0x5f0` `mReSpotBounds`, `+0x618` `mVisualTableOrigin` (CGPoint x@0x618, y@0x620), **`+0x610` `mPaused` bool (early-return gate in `update:`)**, `+0x7b8` `_combinedBallRadiusSquared`.

Table properties dispatch: `TenByFiveTableProperties` pockets `+0x38` / aim points `+0x50`; `TenByFiveNarrowTableProperties` `+0x68` / `+0x80` (vectors of `MCNumberPoint`).

Other: `VisualCueWide._visualGuide +0x3f0`; `VisualEnglishControl`: `mEnglish` two doubles `+0x3f8` (+0x400 second), `mSpinLevel +0x468`, `mEnabled 0x3ec`, `mInputActive 0x3ed`; `VisualCueBallControl.mBall +0x3e8`; `BallManager._balls +0x8`; `TableCollisionEvent._collisions +0x10`; `GameHUD 0x5a8` (`mGameMode +0x3e0`); `PoolPlayer` 0x90. Full verified tables incl. struct layouts: `research/30_offsets.md`.

**Methods (IMP verified):**

| Method | IMP | Note |
|---|---|---|
| `-[GameManager simulateShot:time:]` | `0x100742ef8` | `x0=*(gm+0x3f8)` cacher call, `*(gm+0x430)`, then `0x100027afc(table, time)` → `0x100027c14(table, state, 0)` |
| `-[Table update:]` | `0x1000c0afc` | guards `mPaused` (`[x0+0x610]`) then prologue at +0x14; calls `0x100028488` → `0x100027c14(table, state, 1)` then `updateBallRunner:`, `updateVisuals`, `updateDebugInfo`, `flushCollisionEvents` |
| `-(C++) 0x100027c14` | — | shared numeric step `(Table* x0, void* state x1, int x2)`; x2=0 sim frame, x2=1 live frame |
| `+[GameManager sharedGameManager]` | `0x100130960` | lazy singleton cached at BSS `0x104a835f8` |
| `-[VisualCue aimAngle]` / `setAimAngle:` | `0x1001fa9b0` / `0x1001fa9c0` | reads/writes `guide+0x28` |
| `-[VisualEnglishControl updateEnglish:]` / `setEnglish:` | `0x100245de4` / `0x100245a9c` | writes two doubles at `+0x3f8` |
| `-[VisualCue setPower:]` | `0x1001faa08` | clamps (constants in zerofill, values unknown statically), stores `+0x3f0` |

### 1.3 iOS 27 state (verified 2026-12-31, see `research/40_critique.md`)
- **No public jailbreak.** Dopamine 3.0.13 (Nov 2026) ≤17.x; unofficial A13 27.0–27.2.1 forks only; Terminus kernel R/W 27.0–27.2.1, no PPL/SPTM bypass.
- **Sideloading works** on 27.3.1 with a dev cert: Sideloadly 0.80.0 (iOS 7–27+, auto-refresh daemon), paid cert 1 year, free ID 7 days / 3 apps. TrollStore dead at 17.0. LiveContainer 3.8.0 has iOS 27 dev-beta support (the "3.8.18" in v1 is unverified).
- **TXM**: every image needs an Apple-issued CMS signature; app + dylib must be signed by the **same team** (library validation). Ad-hoc/unsigned dylibs refused.
- **Frida** dead on 27 (Gadget crashes in dyld init; server needs kernel patches); the only attach path is jailed LLDB on a `get-task-allow` app — which is our build after the shim, never before.
- **zsign**: use a build with PR #391 (2026-07-05, build `1075760`): canonical DER entitlements, SHA-256-only primary CD, execSegFlags fix. Dylib signatures: **no entitlements slot**. Never on-device sign-then-load.
- **Capture state**: `UIScreen.isCaptured` deprecated 27.0 but still works; `UITraitCollection.sceneCaptureState` is the current API. Known glitch: both flip inactive while recording when a Live Activity is expanded. Poll both, OR them.

### 1.4 Appdome `libloader` in 8BP — what it is and the shim requirement (`research/20_libloader.md`)
- File: `Payload/pool.app/Frameworks/libloader.framework/libloader`, 7,206,800 B, sha256 `0ca763b2…` (matches Leeksov's sample), ident `com.appdome.libloader`, team `HLSX4DMBX6`, min iOS 11. dylib id `_______`.
- Sections: `__adi` 0x374 B (entropy 7.80, encrypted config), `__ad_fuse_const` 0x25 B (`u32 0xa5` + zeros), `__objc_ctorinfo` near-max entropy, `__objc_ctorlist`, 15 obfuscated ObjC classes (selectors `initAppdomeSecret:`, `start`, `handler`, `getWifiSSID`, `getLocation`, `depth`, `group`…), linked frameworks include Security, LocalAuthentication, CoreLocation, WebKit, SafariServices, Contacts, CoreTelephony.
- `__mod_init_func` = 2 ctors: `0x164b68` (flat dispatcher, 4 high-entropy 0x68c0xx blobs, calls custom stubs) and `0x2ef1f0` (registers `0x2ef4b0` with context `0x672d88`; walks `__objc_varlist`/`__objc_objrefs`). **All checks live in loader init**, not in `pool`.
- `__text` 4.8 MB, entropy 6.98, flattened control flow; 344 × 12-byte custom stubs → dispatcher `0x47156c` → XOR resolver `0x4723cc`; 335 of 339 lazy binds are random decoy names; only real ones `dlopen/dlsym/dlclose/voucher_mach_msg_set`.
- **Export trie: exactly one symbol, `b0` at `0x390678`.** Body 16 bytes: `and xzr,xzr,xzr; eor xzr,xzr,xzr; mov xzr,xzr; ret` — a no-op that preserves `x0`.
- **`pool` side (verified):** `pool` dylib ordinal 106 = libloader; only import from it is `b0` (import 1212, weak bit, GOT slot `0x10440fa30`, stub `0x1032293b8`). One call site in the binary, inside `main` at `0x100051134`:
  `ldr w0,[sp,#4]; ldr x1,[sp,#8]; mov x2,#0; x3=&cfstring@0x1042e3238; bl b0; mov x19,x0; … ret` → `main` returns `b0(argc, argv, 0, delegateName)`.
  With the genuine 16-byte `b0`, `main` would return `argc` — the real loader's ctor rewrites GOT `0x10440fa30` to UIKit `UIApplicationMain` at init (Leeksov `app-side.md` phase 7; LIKELY on this build).
- **Shim requirement:** replacement dylib at the same path, exporting only `b0`, which tail-calls `UIApplicationMain(argc, argv, principal, delegate)` (signature matches 4-arg call; x2=principal=nil, x3=delegate class name string). No constructors, no classes needed; `pool` has zero references to any libloader class.
- **What original libloader does to re-signed builds (Leeksov, static/emulated):** `I4` added-dylib/rpath command set → `EQSA` alert + kill; `I6/I7` team/bundle/profile (`23f1d705` NotInstalledFromOfficialStore) → kill on re-sign; `D1/D2/D4` debugger / `get-task-allow`; `I1` selrefs; `I3` `__TEXT` MD5; `J*` JB bits; `H1/H4` hook checks; `D10–D13` watchdogs. Reaction in 8BP: EnforceSE(`EQSA`) → alert → `ad_kill_app` → exit(-1). **Keeping the original loader + our dylib is a guaranteed kill.**
- **Appendix — blueprint discrepancy:** `8bp-dumper`'s `libloader_shim.c` (779 B source, built 51,440 B, sha `94fe8ead…`) returns its first arg and has no forwarding/no constructors → app exits at launch. Its docs disagree on whether IPAs carry the shim or the original 7.2 MB loader; CI never packages an IPA. Do not trust its packaging path.

### 1.5 In-process third-party integrity — Unity Ads UADQ (new)
- Inside `pool` (Unity Ads SDK statically linked), unrelated to libloader: `com.unity3d.ads.uadq.appattest`, `com.unity3d.ads.uadq.integrityReport…signals:%@`, `UADQAppAttestProvider`, `UADQJailbreakHeuristics`, `UADQInstrumentationDetector`, `UADQHardwareAuthenticityProvider`, `UADQResponseDecryptor`, `UADQ-v1-AEAD`, strings `Proxyman`, `cheatTools`, `researchTools`, `gamegem`, `speedhack`; `DCAppAttestService` class refs and `DeviceCheck.framework` linked.
- Consequence of a re-signed binary failing UADQ App Attest is unknown (likely ad-fraud telemetry scoring only). It is not part of Miniclip's server API as far as public evidence shows — **to be verified by probe (Gate 0c) and wire capture (Gate 0e)**.

---

## 2. What the server / anti-cheat can and cannot see

| Signal | Track A (external) | Track B (in-app, shim) |
|---|---|---|
| Added load command / new dylib / foreign Team ID | — | `libloader` removed, so Appdome I4/I6/I7 never execute; but **nothing checks** what our team replaced it with except UADQ + server |
| dyld image list, `__TEXT` hash, selector checks | — | checks lived in libloader → gone with the shim |
| Jailbreak / anti-debug | — | stock device, no JB; `get-task-allow` present from dev profile (debug build only) |
| Unity Ads UADQ App Attest / signals | — | present in-process; fails for our team; reports to Unity, not Miniclip (LIKELY) |
| Game-object memory writes | none | read-only overlay: none; aim/power/spin writes only when assist toggles enabled |
| Shot telemetry | human inputs | same inputs — server sees angle, power, spin, resting positions, outcome |
| Behavioral statistics | applies | applies |
| Notes | Phone is never modified | "Read-only" describes game objects only — the binary is modified, re-signed, and the loader removed |

**Miniclip enforcement (official, support.miniclip.com):** third-party mods/exploits = cheating; warning → leaderboard/coin suspension → **permanent ban**, never revoked; "monitoring systems to detect and track"; flagged accounts get leaderboard progress halted. Specific thresholds, delays, shadow pools are community CLAIM — treat as unverified; the enforcement ladder is real.

**Conclusion:** Track B is only viable with the loader replaced by our forwarding shim. What remains after that is (a) UADQ, (b) server behavior, (c) update pressure. Track A has none of these.

---

## 3. Track B — In-app dylib (lab build, gated on Gate 0b)

### 3.1 Pipeline
```
[56.36.1 decrypted IPA, pool sha256 f26e0022…]
        │  clean-room sources: Offsets.h (verified json) + core + overlay
        ▼
[GitHub Actions macos-14, Xcode 16.4 / iPhoneOS 18.5 SDK]
   host tests (clang++ -std=c++20 -Wall -Wextra -Werror)  →  dylib + shim build
   xcrun --sdk iphoneos clang++ -arch arm64 -miphoneos-version-min=15.0 -fobjc-arc -O2 -std=gnu++20 \
     -dynamiclib … -framework Foundation -framework UIKit -framework CoreGraphics \
     -install_name @rpath/GameTools.dylib -o GameTools.dylib
   (shim: -install_name @executable_path/Frameworks/libloader.framework/libloader -Wl,-exported_symbol,_b0)
        ▼  artifacts: GameTools.dylib, libloader_replacement.dylib
[localhost Windows packager: tools/pack_ipa.py]
   1. copy GameTools.dylib → Payload/pool.app/Frameworks/GameTools.dylib
   2. replace Payload/pool.app/Frameworks/libloader.framework/libloader with shim (keep framework Info.plist)
   3. insert LC_LOAD_DYLIB "@rpath/GameTools.dylib" into pool header slack (0x3808, 0x7f8 free; pure Python, no lief write)
   4. strip original entitlements not in our profile; zip IPA (zipfile, preserve perms) + manifest + hashes
        ▼
[sign: ONE signer — zsign ≥ 1075760 host-side with paid dev cert + wildcard profile, OR Sideloadly 0.80
       dylib + shim: same team, NO entitlements slot; app: profile entitlements only]
        ▼
[Sideloadly 0.80 → iPhone on 27.x → Gate 0a/0b/0c]
```

### 3.2 Phase 0 gates (detail in ROADMAP)
- **0a** naive baseline (original libloader + dylib + re-sign): expect Appdome alert/kill; record event IDs. Evidence only.
- **0b** shim build: launches to menu within 60 s, full match, 30 min idle, cold start ×10, zero Appdome events, ads still initialise.
- **0c** UADQ probe (debug dylib logs whether `DCAppAttestService` methods are invoked / errors; console for `UADQ`): decide harmlessness. Never hook UADQ in release.
- **0d** stock baseline + Track A capture setup in parallel.

### 3.3 Dylib core
Clean-room translation units (C++20/ObjC++):
- `Offsets.h` — generated from `research/tools/offsets_verified.json` (or re-run `research/tools/verify_offsets.py`); single source of truth; `kBuild = "56.36.1"`.
- `VersionFence.mm` — `CFBundleShortVersionString == 56.36.1` else stay inert (no logs).
- `Probe.mm` — `__attribute__((constructor))`; `NSTimer` 60 Hz on main runloop; reads POD `ProbeRecord` (balls: pos/vel/spin/state/classification/number; cue power/aim/flags; `mStateManager` state id; `mGameMode`; `_gameGeneration`; `Table.mPaused`; bounds/pockets). Lock-free SPSC ring; drain on serial queue to an **opt-in debug-only** trace file; release build keeps everything in memory.
- `AimGeometry.h` — pure ghost-ball solver, no I/O: `Solve(cue, target, aimPoint, balls, bounds) → headingRad, cutAngle, clearance, blockingBall, status`. Statuses: `InvalidTableGeometry, CueNotOnTable, TargetOutOfRange, TargetNotOnTable, CutNotForward, CuePathBlocked, ObjectPathBlocked, GhostOutsidePlayingArea, ScratchRisk…`
- `Solver.h/.cpp` — best-shot over legal targets × 6 pockets (cut, distance, blockers, simple cue-leave); bank mirror for 1–2 rails.
- `Overlay.mm` — UIWindow, panel, drawing, writes behind guards.
- `Forecast.h` — fitted rollout (below), optional.
- `NativeForecastBridge.mm` — optional, timeboxed, default-off.

Threading rule: **all game reads, UI and writes on the main thread**; pure compute is cheap (rollout bounded ≤ 36,000 steps at 1/2400 s; 10 Hz pre-shot max, never continuous).

State gate for drawing (documented values; read-only): `mStateManager.stateId == 4` (player turn) ∧ `mHasEnteredPlayerTurn` (`+0x81f`) ∧ `mVisualCue != nil` ∧ `mEnabled (+0x3ff)` ∧ `_aimEnabled (+0x405)` ∧ `mInputActive (+0x400)` ∧ `!mPaused (+0x610)` ∧ `mGameMode ∈ {5,7}` (LIKELY) ∧ settled (no state 2/4 balls, no non-zero velocity above epsilon). `mPowerMode` is **not** required (bool, default off in ordinary aiming).

Read example (verified offsets):
```objc
id gm = ((id(*)(id,SEL))objc_msgSend)((id)objc_getClass("GameManager"), sel_registerName("sharedGameManager"));
Table *table = *(Table **)((char *)gm + 0x430);
NSArray *balls = *(NSArray **)((char *)table + 0x498);
VisualCue *cue = *(VisualCue **)((char *)gm + 0x500);
void *vg = *(void **)((char *)cue + 0x3e8);
double aimRad = *(double *)((char *)vg + 0x28);
double power  = *(double *)((char *)cue + 0x3f0);
```

Guarded writers (only if writes enabled — default OFF): never leave swizzles installed. For a write: `method_getImplementation` + `method_setImplementation` on `setPower:` / `setEnglish:` / `setAimAngle:` for exactly one store, verify via read-back, restore immediately. Aim write = single `*(double*)(vg+0x28)` + read-back; no auto-fire.

### 3.4 Overlay
- `UIWindow` subclass at `UIWindowLevelAlert - 1`, clear, `opaque = NO`, passthrough `hitTest:` except controls; 48-pt draggable button; panel (UISwitch/UIButton). Install retries 0.1 s (≤ 20 s) until a foreground-active `UIWindowScene` exists.
- Full-screen `UIView` `drawRect:` with CoreGraphics; `setNeedsDisplay` on UI cadence; freshness timer: > 0.5 s since last live sample → drop structs + hide.
- Projection: locate `CCGLView_MCPlatform` in `UIWindowScene.windows` subviews → Cocos `convertToWindowSpace:` / bounds conversion; fallback: per-resolution affine fit from ≥ 6 known live ball centers → pixels (blueprint's `x' = 0.776651x + 5.709, y' = 0.777078y + 97.120` at 3× is single-device — never ship as a constant). Validate on ≥ 3 devices/resolutions with a debug crosshair.
- Styling: identity colors, filled cue/solids, outline stripes; pocket legality rings green/red.
- **Streamproof = hide-on-capture only**: poll `sceneCaptureState` (0.25 s) OR `UIScreen.isCaptured`; also hide on `userDidTakeScreenshotNotification`; re-read on foreground; handle Live Activity glitch. No per-view capture exclusion exists on iOS 27.

### 3.5 Physics / forecast
Fitted model (blueprint, fitted to traces): `launchSpeed = 663.06 * (1 - sqrt(1 - power))`, slide decel 193.0, roll 10.9, spin transfer 2.5, ball restitution 0.97 (or 0.85 early), cushion normal 0.79, tangent gain ~0.166, cushion friction 0.09, roll inertia 6.0, spin coupling −0.533, spin retention 0.958, pocket radius 8.5, horizon 15 s, step 1/2400 s, 16 bodies, 128 points/path. Blueprint's own status: misses real rests/pots on held-out shots (mean 60.6 units, p90 155 in-sample); bank-shot pots miss. **Good for a short direct line + ghost ball; not for full rollout.**

Native rollout: the shared numeric step `0x100027c14(Table* x0, void* state x1, int x2)` is the exact engine tick (x2=0 single-shot from `0x100027afc`, x2=1 frame from `0x100028488`). Blueprint v8.9.0 tries a synthetic `Table` clone (`NativeForecastBridge`, delta `0x98EE8`, `native_experimental_device_unvalidated`). Unverified. **Timebox 2 days; default outcome is geometry-only shipping (direct pot + 1–2 rails + exact ghost ball).** Never let forecast block Gate 4.

### 3.6 Features (prioritized)

**Tier 1 — read-only draw (ship):**
1. Extended aim ray from `VisualGuide+0x28` + cue position; 2 rails max; exact first-cushion reflection, fitted restitution for second.
2. Ghost ball + object-ball direction to best pocket (cut ≤ ~80°, path clear).
3. Legal target / pocket rings + scratch warning using `mPlayerClassificationBackup` (0 open, 1 solids, 2 stripes); 8-ball legal only after own 7 potted.
4. Best-shot solver (all legal targets × 6 pockets), score by cut/distance/blockers/leave; ring top solution.
5. Power/spin readout + optional guarded set (default OFF): power slider ±, spin pad, 10% grid inside unit disk.
6. Bank-shot solver (1–2 rails).
7. HUD: ball numbers, groups, turn (state id), mode, solver readout; hidden unless panel open.

**Tier 2 — writes/automation (off by default, on throwaway accounts only):**
8. Auto-aim direct pot: arm + first power-pull edge → compute heading → write `*(double*)(vg+0x28)` once → read back → verify launch direction; human pulls power/releases. Single clean write; no auto-fire; no made-up jitter constants.
9. Combination / carom chains (draw only).
10. Kick/snooker solver (draw only; rollout where trustworthy).
11. Position-play preview (draw only).
12. Golden Shot / Lucky Shot solver (draw only).

**Cut:**
- AutoPlay / AutoQueue / auto-fire — highest risk, least verified. Gone from the plan.
- Economy / coin / level edits — server-authoritative.
- OS-level streamproof — impossible on iOS 27; hide-on-capture only.
- "No-Appdome older IPA" — does not exist for 56.x.

### 3.7 Shim source (clean-room)
```objc
// libloader_replacement.m — install_name @executable_path/Frameworks/libloader.framework/libloader
// Exports only `_b0`. `pool` main calls b0(argc, argv, 0, delegateName); forward to UIApplicationMain.
#import <UIKit/UIKit.h>
extern int UIApplicationMain(int argc, char *argv[], NSString *principalClassName, NSString *delegateClassName);
int b0(int argc, char *argv[], NSString *principal, NSString *delegate) {
    return UIApplicationMain(argc, argv, principal, delegate);
}
```
Build: `xcrun --sdk iphoneos clang -arch arm64 -miphoneos-version-min=11.0 -dynamiclib -fobjc-arc -O2 -install_name @executable_path/Frameworks/libloader.framework/libloader -Wl,-exported_symbol,_b0 -framework UIKit -o libloader libloader_replacement.m`. The exported trie symbol is `b0` (leading underscore stripped). Verify with the export-trie parser (`research` tools) that the only export is `b0`. Note: the libloader framework's own Info.plist can stay; only the binary is replaced.

### 3.8 Packaging & signing rules
- Patch tool: `tools/pack_ipa.py` — pure Python, in-place header slack insert (verified: 52-byte diff); validates entry count, CRC, `LC_LOAD_DYLIB` count, no `libloader` original; produces manifest with sha256 of every modified file. Never `lief` write path.
- Dylib install name: `@rpath/GameTools.dylib`, load command `@rpath/GameTools.dylib` (`pool` already has `LC_RPATH @executable_path/Frameworks` + `/usr/lib/swift`); dylib placed at `Payload/pool.app/Frameworks/GameTools.dylib`.
- Signing: ONE signer. Preferred: Sideloadly 0.80 with paid Apple ID and explicit entitlement/profile setup; alternative: host-side zsign ≥ `1075760` with paid dev cert + wildcard profile. Dylib and shim signed with the same team, **no entitlements slot**; app entitlements only what the profile allows. Never pre-sign then re-sign with another team/tool.
- Entitlements reality: strip `com.apple.security.application-groups` (`ad_notify`), `aps-environment`, `com.apple.developer.applesignin`, `com.apple.developer.associated-domains`, `com.apple.developer.game-center` when using a wildcard/non-explicit App ID. Expect Apple Sign-In and Game Center to fail; keychain data from the App Store copy is unreadable (different team). Bind the throwaway 8BP account to email/Facebook.
- Bundle ID: paid wildcard dev profile → keep `com.miniclip.8ballpoolmult`; free Apple ID → Sideloadly must rename it (Apple/GC linking breaks). Never claim "keep bundle ID with free cert".
- No `_MASReceipt`/`SC_Info` in the decrypted IPA — receipt paths fail; ignore IAP.
- Re-sign every 7 days (free) / 1 year (paid); same team every time or guest accounts are lost.

### 3.9 Build & test
- **CI:** GitHub Actions `macos-14` (Xcode 16.4, iPhoneOS 18.5 SDK). Host test suites with `clang++ -std=c++20 -Wall -Wextra -Werror` (plus MSVC locally: `cl /std:c++20 /EHsc /W4 /WX`). Dylib compile as in §3.1. Artifacts: `GameTools.dylib`, `libloader` shim, host test log. Public repo = free minutes. Note: iOS 27-only selectors (`sceneCaptureState`) are not in the 18.5 SDK headers — call via `objc_msgSend` / runtime selector.
- **Local:** Python 3.13 + stdlib/zipfile for packaging; `capstone` (analysis in temp venv); zsign v1.1.3 binary (already run here) or Sideloadly 0.80 installer (`https://sideloadly.io/SideloadlySetup64.exe`, needs Apple Mobile Device Support); `gh` optional.
- **Offline fallback compiler:** Theos-windows (`Leeksov/theos-windows`, ~480 MB into `%USERPROFILE%\.theos`, iPhoneOS 16.5 SDK, build from a space-free path like `C:\dev\8bp`). Not a blocker.
- **Tests:** host: aim geometry all refusal statuses, solver determinism, rollout determinism, trace replay; device: read-only sampler 30 min, projection crosshair on known balls, 20 direct shots reach pot / launch-heading error < 0.01°, writes only when toggle on.

### 3.10 Version policy
iOS cadence ≈ 20 releases / 12 months; 56.36.1 released 2026-11-30 and is still latest 2026-12-31; a 56.37 update can force a rebuild any day. Freeze on 56.36.1 by not updating; per update budget 1–3 days: new decrypted IPA (verify `pool` sha256 and libloader hash/profile), re-run `research/tools/verify_offsets.py`, diff offsets, bump `VersionFence`, rebuild CI, repack, re-sign, smoke test. Pin `Offsets.h` to `CFBundleShortVersionString == "56.36.1"`.

---

## 4. Track A — External CV assistant (primary product)

Zero device footprint; works on any iOS 27 device; no signing, no Appdome, no UADQ.

```
[iPhone 8BP] → mirror → [PC capture] → [CV] → [overlay on mirrored view / second monitor]
```

**Capture (lowest latency first):**
1. iPhone 15+ USB-C DP Alt Mode → USB-C→HDMI → MS2130/MS2131 UVC card → PC. `cv2.VideoCapture(idx, CAP_DSHOW)` MJPG 1080p60. ~50–90 ms total budget.
2. AirPlay to PC: Mirlow (`franciscogfsm/mirlow`, UxPlay fork; proprietary ≥1.17, GPL ≤1.16.2; 28 ms is vendor benchmark) or UxPlay (GPL-3.0, via MSYS2/GStreamer). Capture its window via Windows Graphics Capture (`windows-capture`). Expect 100–200 ms+ jittery — measure (Gate 8).
3. File source for development/CI.

**Stack (all buildable here today with a file source):** Python 3.13 + `opencv-python-headless`, `numpy`, `scipy`, `onnxruntime` (DirectML or smaller YOLO11 variant), `ctypes` Win32 layered window (`WS_EX_LAYERED | WS_EX_TRANSPARENT`, `UpdateLayeredWindow`) or PySide6. Measured on this box: classical scan 9.5 ms at 540×960, 38.6 ms at 1080p; YOLO11m-seg CPU 160.7 ms → GPU/DirectML or reduce model/size.

**Pipeline:**
1. Table calibration: felt color mode mask → playing rectangle; or one-time 4-corner click; homography to 254×127.
2. Balls: v1 classical — threshold/deblur, connected components, area/aspect/fill, whitest blob = cue, stripe-vs-solid via white band, 8 dark; v2 YOLOv11-seg ONNX 7 classes (Ball/Hole/Guideline/Force/Spin/Play_Area/White; Prince508's 89.6 MB ONNX is genuine YOLO11m-seg, AGPL-3.0 metadata). Track across frames (Hungarian + Kalman).
3. Guideline extraction: white HSV mask → Canny → Hough → RANSAC line anchored at cue, inlier verification (kaigiii algorithm; macOS-only reference, port the logic).
4. Geometry: port AimGeometry to Python; direct pots, ghost ball, 1–2 rail banks; later reuse C++ solver headers via pybind11; rollout capped at first contact + 1 rail.
5. Overlay: click-through layered window over the mirrored video drawing ray, ghost ball, target line, pocket rings, best-shot label.
6. **Human only** for touch/aim/power/spin; no phone interaction; no auto-shoot (cueline's auto-shoot loop is not ported).

**Limits:** mirroring itself (AirPlay/UVC) changes phone-side state only as a projection; whether iOS 27 shows capture/recording indicators while mirrored is untested — check on device. `pool` has zero `isCaptured`/`sceneCaptureState`/ReplayKit selectors (byte scan), so game-side capture detection is absent.

**Files/modules:** `tracka/capture.py`, `calibrate.py`, `detect.py`, `guideline.py`, `geometry.py`, `overlay.py`, `main.py`, `assets/yolo11n-seg.onnx` (later), `tools/latency_probe.py`.

**Gate 8:** 20-shot test on 1080p60: ball recall ≥ 90%, cue < 5 px, guideline ≤ 1°, end-to-end phone→PC→screen < 100 ms wired / < 150 ms AirPlay, and every drawn line matches where the ball actually went. **5–8 days P0–P5.**

---

## 5. Detection-evasion playbook

Priority order: (1) don't be detectable at all (Track A); (2) if Track B, remove the detector (loader shim) and minimize artifacts; (3) behave human.

### 5.1 In-process hygiene (Track B)
- Replace libloader binary with the forwarding shim; verify `otool -L pool` has only the libloader load command (our shim at that path), no extra framework; `strings` shows no `com.appdome`/`appdome` runtime strings; Console shows zero Appdome event IDs over 30 min.
- Dylib name plausible (`GameTools.dylib` / `AppSupport.dylib`); strip symbols (`strip -x`), `-fvisibility=hidden`, no `MSHook`/Substrate/Theos strings, no `%ctor` logs, no `NSLog`/`os_log` in release, no sandbox files by default, no telemetry JSONL in release.
- Don't add fields to Info.plist; keep bundle ID (paid wildcard); only add one `LC_LOAD_DYLIB`.
- UADQ: do not hook it; the probe build only observes. `get-task-allow` debug-profile builds are for lab only.
- Single write paths, off unless the user flips assist; auto-aim = one clean double + readback; no continuous writes.

### 5.2 Behavioral (both tracks)
Keep the **principles**, drop the invented numbers from v1 (win-rate targets, jitter degrees, delays were unsupported):
- A read-only overlay changes nothing the server sees. Writes/auto-aim change inputs — use sparingly, on throwaway accounts, never AFK/auto-play.
- Human execution stays human: variable think time as a natural consequence of a person playing; no 24/7 sessions; no scripted identical shots; don't chase 100% accuracy.
- Don't talk about the tool in game chat; don't stream/record with visible overlay lines; don't play in front of viewers if avoidable.
- Never share an Apple ID/device account graph between 8BP accounts; don't transfer coins between them; don't dump coins.
- Separate throwaway account + device profile for Track B; stock device for Track A.
- Any Miniclip warning popup → stop that account permanently (no appeal; assumes ban).

### 5.3 What we cannot beat
- UADQ App Attest / server-side attestation: a binary signed by another team cannot produce Miniclip's or Unity's attestation. UADQ consequences unknown; Miniclip server-side App Attest unproven in public record.
- Screenshots can't be prevented on iOS 27; capture state only lets us hide in time.
- Device fingerprints (IDFV, IP) persist; community claims shared-device chain bans.
- Forced update: 56.36.1 will eventually be refused; rebuild or stop.

---

## 6. Feature matrix (updated)

| # | Feature | Tier | Status / evidence |
|---|---|---|---|
| 1 | Extended aim ray + 1–2 rail rebound | T1 | geometry; no repo hook for shader |
| 2 | Ghost ball + object-ball line | T1 | blueprint host-tested; offsets verified |
| 3 | Legal target/pocket rings + scratch warning | T1 | blueprint v8.8.x host-tested |
| 4 | Best-shot solver | T1 | blueprint v7 |
| 5 | Bank-shot solver | T1 | geometry |
| 6 | Power/spin read + guarded sliders | T1 | blueprint v8.2/8.3 device-reported; offsets verified |
| 7 | HUD | T1 | blueprint |
| 8 | Auto-aim single write | T2 | blueprint v7.0.1 device-reported (3/3 pots); verify | 
| 9 | Combination/carom chains | T2 | draw only |
| 10 | Kick/snooker solver | T2 | draw only |
| 11 | Position play | T2 | draw only |
| 12 | Golden Shot / Lucky Shot | T2 | draw only |
| 13 | AutoQueue/AutoPlay | — | **CUT** |
| — | Coin/cash edits | — | server-authoritative, useless |
| — | Streamproof across OS | — | impossible; hide-on-capture only |
| — | Android/PC port | future | 5.8.0 layouts differ; don't mix offsets |

---

## 7. Reference implementations (verification notes)

| Repo | Status | Use |
|---|---|---|
| `BasedBased2020/8bp-dumper` | HEAD 2026-12-28, no LICENSE, CI builds dylib+shim only, no IPA; shim returns arg (broken); v8.7+ never device-tested | Architecture + offsets only; clean-room rewrite |
| `Leeksov/ios-appdome-research` | Appdome 6.27.1 checks/events; GOT patch at init | Map of what is removed by shim |
| `Leeksov/theos-windows` | toolchain ~480 MB, iOS 16.5 SDK; space-free path | Offline fallback compiler |
| `zhlynn/zsign` | PR #391 merged 2026-07-05; v1.1.3 windows binary ran here | Host signer only if ≥ 1075760 |
| `abdulmanan69/cueline` | 54.6 KB `main.cpp` + 90 KB exe, no license | Track A blobs/banks/overlay ideas; no auto-shoot |
| `kaigiii/8-Ball-Pool-Aim-Assist-for-macOS` | macOS-only guideline extraction | Port algorithm |
| `Prince508/ChetoAI-8-ball-pool` | 89.6 MB YOLO11m-seg ONNX 7-class, AGPL metadata | Track A detector (license check before shipping) |
| `KOJORICH01/ChetoAI-8-ball-pool` | 404 | dead |
| `UxPlay`, `franciscogfsm/mirlow` | GPL-3.0; Mirlow proprietary ≥1.17 | AirPlay fallback capture |
| `localhost8083/…`, `OiwexO/PoolPredictor` | 5.8.0 PC/Android layouts | Physics constants cross-check only |
| `wanglingDev/crystal-guideline` | fake/slop | ignore |
| iOSGods/Fluorite/Cheto IPAs | third-party binaries, unknown contents | black-box feature oracle only; don't install on test device |

---

## 8. Timeline & effort (one developer)

- **Track A** (start day 1): 5–8 days to Gate 8.
- **Track B Gate 0** (parallel, needs spare iPhone + paid Apple ID + CI repo): 2–3 days to 0b, +1–2 days 0c/UADQ probe.
- **Track B Tier 1**: Gate 1 (2–3 d) → Gate 2 host core (3–4 d) → Gate 3 read-only overlay (3–4 d) → Gate 4 physics (2 d timebox, default geometry-only) → Gate 5 writes/polish (2–3 d) → Gate 6 hardening (2–3 d) → Gate 0e wire capture (1 d). **≈ 4–6 weeks** realistic, including signer/UADQ/update friction.
- Every update: 1–3 days; cadence ~2–3 weeks.

---

## 9. Open questions / risk register
1. Does the forwarding shim survive launch on 27.3.1 (Gate 0b)? If not, Track B is dead unless the `b0`→`UIApplicationMain` GOT route works; Track A continues.
2. Does `pool`'s obfuscated `main` prelude (dyld header/CRC32 checks) pass with our modified binary? (Gate 0b)
3. UADQ App Attest failure on re-signed builds: harmless ad telemetry or flagged? (Gate 0c + 0e wire test)
4. Does the server check Team ID / App Attest / receipt? Wire capture only.
5. Projection accuracy on iOS 27: `CCGLView_MCPlatform` route; fallback calibration.
6. Forecast accuracy: native bridge unverified; default geometry-only.
7. Ban timeline on a test account: measure read-only vs auto-aim; never on main.
8. Forced update to 56.37+: version fence + rebuild runbook.
9. Signer: paid Apple ID required for keep-IDs; free ID only for first smoke test.

---

## 10. Source index
- Evidence files: `research/00_context.md`, `10_blueprint.md`, `20_libloader.md`, `30_offsets.md`, `40_critique.md`, `50_env.md`, `60_trackA.md`; `research/tools/offsets_verified.json`; tools copied to `research/tools/` (`objc_dump.py`, `verify_offsets.py`, `pool_b0.py`, `pool_trie.py`, `pool_fixwalk.py`, `inspect_ipa.py`, `symlinks.py`, `types_dump.py`); extracted binaries and full script set remain in `C:\Users\naira\AppData\Local\Temp\opencode\poolinspect\`.
- GitHub: BasedBased2020/8bp-dumper; Leeksov/ios-appdome-research; Leeksov/theos-windows; zhlynn/zsign (PR #391); Abdulmanan69/cueline; kaigiii/8-Ball-Pool-Aim-Assist-for-macOS; Prince508/ChetoAI-8-ball-pool; franciscogfsm/mirlow; Frida issues #3799/gum #1126; LiveContainer releases.
- Apple: App Attest server validation; TN3125 (provisioning profiles); QA1726 (bundle ID wildcard); `UIScreen.isCaptured`; `UITraitCollection.sceneCaptureState`.
- Miniclip support: 360008920154, 24490218186257, 4407948154129, 4404769492497.
- Local: IPA sha256 `f26e0022…`; libloader sha256 `0ca763b2…`; pool UUID `df098744…`.
