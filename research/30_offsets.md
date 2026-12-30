# 30 — PLAN §1.2 offset table vs decrypted `pool` (VERIFIED 2026-12-31)

Binary: `C:\Users\naira\AppData\Local\Temp\opencode\poolinspect\pool`, 82,954,064 B, arm64 Mach-O, base `0x100000000`
(fileoff = vmaddr − base for every segment), 8,869 ObjC classes in `__objc_classlist` (0x1043f2eb8, 0x11528 B).
Tooling (all in `poolinspect\`, re-runnable with Python 3.13; `capstone` installed for disasm scripts):
- `objc_dump.py` — chained-fixup + ObjC parser (`list`, `show CLS [--methods] [--fulltypes]`, `json`, `selrefs`)
- `verify_offsets.py` — codified PLAN §1.2 table, writes `offsets_verified.json` (66 VERIFIED, 0 mismatch)
- `types_dump.py`, `own_ivars.py`, `slots_check.py`, `disasm_check.py`, `callgraph_check.py`, `stub_check.py`,
  `extra_check.py`, `extra_check2.py`, `method_check.py`, `extra_methods.py`
- Evidence classes: `chain_test.py`, `chain_test2.py`, `macho_probe.py`

Chain-fixup facts (needed to re-run): `LC_DYLD_CHAINED_FIXUPS` has dataoff 0x4ada1e8, but the real
`dyld_chained_fixups_header` is at file **0x4ab0000** (= start of `__LINKEDIT`; 0x4ab0000 + 0x2a1e8 = 0x4ada1e8,
so the LC dataoff is relative to `__LINKEDIT`). `pointer_format = 6` (DYLD_CHAINED_PTR_64): target bits 0–35
= **image-relative offset** (rebased value = BASE + target), high8 36–43, next 44–62 (12 bits, stride next*4),
bind bit 63. `page_start[]` is a **direct byte offset** in the 0x4000 page (`page_start` itself, not ×4);
`__DATA_CONST` has 228,133 fixups, `__DATA` (seg 3) has 409 pages. Method lists are relative (`entsize 0x8000000c`);
ivar-offset pointers resolve into `__objc_ivar` (uint32 slots).

## 1. Class sizes — all VERIFIED (actual == PLAN)

| Class | PLAN size | Actual | Super (instanceStart) |
|---|---|---|---|
| GameManager | 0x9c8 | 0x9c8 | CCLayer (0x3f8) |
| VisualCue | 0x720 | 0x720 | CCNode (0x3e0) |
| Ball | 0xbd | 0xbd | none (0x8) |
| Table | 0x7c0 | 0x7c0 | CCLayer (0x3f8) |
| VisualCueWide | 0x3f8 | 0x3f8 | CCNodeRGBA (0x3f0) |
| VisualEnglishControl | 0x498 | 0x498 | CCNodeRGBA (0x3ec) |
| VisualCueBallControl | 0x460 | 0x460 | CCNode (0x3e0) |
| PoolPlayer | 0x90 | 0x90 | none (0x8) |
| GameHUD | 0x5a8 | 0x5a8 | CCNode (0x3e0) |
| BallManager | 0x2c | 0x2c | none (0x8) |
| TableCollisionEvent | 0x28 | 0x28 | Event (0x10) |
| TenByFiveTableProperties | — | 0x80 | none (0x8) |
| TenByFiveNarrowTableProperties | — | 0xe0 | none (0x8) |
| StateManager | — | 0x20 | none (0x8) |

## 2. PLAN §1.2 ivar table — 0 mismatches, 0 unresolved

Legend: `[=]` exact offset + same name; `[n]` offset exact, ivar name differs from PLAN wording; `[t]` type nuance.
Every "actual" value below was read from `class_ro_t.ivars` (ivar_list_t) and cross-checked where noted.

| Class | PLAN field | PLAN off | Actual ivar | Actual off | Size / enc | Status |
|---|---|---|---|---|---|---|
| GameManager | mTable | 0x430 | mTable | 0x430 | 8 `@"Table"` | [=] slot 0x104820e50=0x430 |
| GameManager | player classification backup | 0x464 | mPlayerClassificationBackup | 0x464 | 4 `i` | [=] |
| GameManager | opponent classification backup | 0x468 | mOpponentClassificationBackup | 0x468 | 4 `i` | [=] |
| GameManager | _aimAngleBackup | 0x470 | _aimAngleBackup | 0x470 | 8 `{MCNumber=d}` | [=] |
| GameManager | mVisualCue | 0x500 | mVisualCue | 0x500 | 8 `@"VisualCue"` | [=] |
| GameManager | mVisualCueWide | 0x508 | `_visualCueWide` | 0x508 | 8 `@"VisualCueWide"` | [n] |
| GameManager | mVisualEnglishControl | 0x510 | mVisualEnglishControl | 0x510 | 8 | [=] |
| GameManager | mVisualCueBallControl | 0x518 | mVisualCueBallControl | 0x518 | 8 | [=] |
| GameManager | mGameHUD | 0x528 | mGameHUD | 0x528 | 8 `@"GameHUD"` | [=] |
| GameManager | mPlayer | 0x558 | mPlayer | 0x558 | 8 `@"PoolPlayer"` | [=] |
| GameManager | mOpponent | 0x560 | mOpponent | 0x560 | 8 `@"PoolPlayer"` | [=] |
| GameManager | _gameGeneration | 0x568 | _gameGeneration | 0x568 | 4 `I` | [=] |
| GameManager | gameMode | 0x624 | `mGameMode` | 0x624 | 4 `i` | [n] getter slot 0x104820d90=0x624 |
| GameManager | mHideGuidelinesMode | 0x7b0 | mHideGuidelinesMode | 0x7b0 | 1 `B` | [=] getter slot 0x104820edc=0x7b0 |
| GameManager | hasEnteredPlayerTurn | 0x81f | `mHasEnteredPlayerTurn` | 0x81f | 1 `B` | [n] written in enterStatePlayerTurn |
| VisualCue | mTable | 0x3e0 | mTable | 0x3e0 | 8 `@"Table"` | [=] |
| VisualCue | mVisualGuide | 0x3e8 | mVisualGuide | 0x3e8 | 8 `^v` | [=] slot 0x104821630=0x3e8 |
| VisualCue | mPower | 0x3f0 | mPower | 0x3f0 | 8 `{MCNumber=d}` | [=] slot 0x104821634=0x3f0 |
| VisualCue | powerMode (int) | 0x3fc | `mPowerMode` | 0x3fc | **1 `B`** | [t] bool, not int |
| VisualCue | mEnabled | 0x3ff | mEnabled | 0x3ff | 1 `B` | [=] slot 0x104821644=0x3ff |
| VisualCue | inputActive | 0x400 | `mInputActive` | 0x400 | 1 `B` | [n] slot 0x104821648=0x400 |
| VisualCue | _powerControlActive | 0x401 | _powerControlActive | 0x401 | 1 `B` | [=] |
| VisualCue | aimEnabled | 0x405 | `_aimEnabled` | 0x405 | 1 `B` | [n] slot 0x104821654=0x405 |
| VisualCue | mCurrentPowerOffset | 0x458 | mCurrentPowerOffset | 0x458 | 8 `{MCNumber=d}` | [=] |
| VisualCue | mMaxAngleForPowerMode | 0x4b0 | mMaxAngleForPowerMode | 0x4b0 | 8 `{MCNumber=d}` | [=] |
| VisualCue | mMaxCuePowerOffset | 0x4b8 | mMaxCuePowerOffset | 0x4b8 | 8 `{MCNumber=d}` | [=] |
| VisualCue | mAngleSpeedMultiplier | 0x4d8 | mAngleSpeedMultiplier | 0x4d8 | 8 `{MCNumber=d}` | [=] |
| VisualCue | mCurrentAngleMultiplier | 0x688 | mCurrentAngleMultiplier | 0x688 | 8 `{MCNumber=d}` | [=] |
| VisualCue | mHideGuidelinesMode | 0x690 | mHideGuidelinesMode | 0x690 | 1 `B` | [=] |
| VisualCue | mDrawObject | 0x718 | mDrawObject | 0x718 | 8 `@"MCDrawObject"` | [=] |
| Ball | visual ref | 0x18 | `visualBall` | 0x18 | 8 `@"ProjectedSphere"` | [=] |
| Ball | _physicsProperties | 0x20 | _physicsProperties | 0x20 | 80 `{BallPhysicsProperties}` | [=] see §3 |
| Ball | classification | 0xa8 | classification | 0xa8 | 4 `i` | [=] |
| Ball | state | 0xac | state | 0xac | 4 `i` | [=] |
| Ball | number | 0xb0 | number | 0xb0 | 4 `I` | [=] |
| Table | mTableProperties | 0x3f8 | mTableProperties | 0x3f8 | 8 `@"<TableProperties>"` | [=] |
| Table | _frictionProperties | 0x408 | _frictionProperties | 0x408 | 64 `{FrictionProperties}` | [=] see §3 |
| Table | _ruleset | 0x478 | _ruleset | 0x478 | 8 `^v` (C++ ptr) | [=] opaque |
| Table | mBalls | 0x498 | mBalls | 0x498 | 8 `@"NSArray"` | [=] getter slot 0x104820810=0x498 |
| Table | mBallsPotted | 0x4a0 | mBallsPotted | 0x4a0 | 8 `@"NSMutableArray"` | [=] |
| Table | collision events (2) | 0x4d8 / 0x4e0 | mBallBallCollisionEvent / mBallCushionCollisionEvent | 0x4d8 / 0x4e0 | 8 `@"TableCollisionEvent"` each | [=] |
| Table | _shotResults | 0x4e8 | _shotResults | 0x4e8 | 232 `{ShotResults}` (ends 0x5d0) | [=] |
| Table | mTableCollisionBounds | 0x5d0 | mTableCollisionBounds | 0x5d0 | 32 `{MCRect}` | [=] see §3 |
| Table | mReSpotBounds | 0x5f0 | mReSpotBounds | 0x5f0 | 32 `{MCRect}` | [=] see §3 |
| Table | mVisualTableOrigin | 0x618 | mVisualTableOrigin | 0x618 | 16 `{CGPoint=dd}` | [=] |
| Table | _combinedBallRadiusSquared | 0x7b8 | _combinedBallRadiusSquared | 0x7b8 | 8 `{MCNumber=d}` | [=] |
| VisualCueWide | _visualGuide | 0x3f0 | _visualGuide | 0x3f0 | 8 `^v` | [=] getter slot 0x10482840c=0x3f0 |
| VisualEnglishControl | enabled | 0x3ec | `mEnabled` | 0x3ec | 1 `B` | [n] |
| VisualEnglishControl | inputActive | 0x3ed | `mInputActive` | 0x3ed | 1 `B` | [n] |
| VisualEnglishControl | mEnglish | 0x3f8 | mEnglish | 0x3f8 | 16 `{?={MCNumber=d}{MCNumber=d}}` | [=] x@0x3f8, y@0x400 |
| VisualEnglishControl | mSpinLevel | 0x468 | mSpinLevel | 0x468 | 4 `I` | [=] |
| BallManager | _balls | 0x8 | _balls | 0x8 | 8 `@"NSMutableDictionary"` | [=] |
| TableCollisionEvent | _collisions | 0x10 | _collisions | 0x10 | 24 `vector<shared_ptr<Collision>>` | [=] |
| TenByFiveTableProperties | pockets / aim points | 0x38 / 0x50 | mPockets / mPocketAimPoints | 0x38 / 0x50 | 24 each `vector<MCNumberPoint>` | [=] |
| TenByFiveNarrowTableProperties | pockets / aim points | 0x68 / 0x80 | mPockets / mPocketAimPoints | 0x68 / 0x80 | 24 each `vector<MCNumberPoint>` | [=] |

## 3. Embedded struct layouts (decoded from ObjC type encodings — MCNumber = `{double mValue}` 8 B)

- `BallPhysicsProperties` @ Ball+0x20 (80 B): position.x +0x20, position.y +0x28, velocity.x +0x30, velocity.y +0x38,
  radius +0x40, spin.x +0x48, spin.y +0x50, spin.z +0x58, mass +0x60, volume +0x68. All doubles (matches PLAN).
- `FrictionProperties` @ Table+0x408 (64 B): 7 MCNumber doubles at 0x408, 0x410, 0x418, 0x420, 0x428, 0x430, 0x438
  (`_coefficientOfSlidingFriction`, `_coefficientOfRollingFriction`, `_coefficientOfSpinningFriction`,
  `_timeOfequilibriumFactor`, `_velocityReductionSlidingFactor`, `_velocityReductionRollingFactor`, `_deltaSpinFactor`),
  then `_table` (`@"Table"`) pointer at **Table+0x440**.
- `MCRect` (mTableCollisionBounds 0x5d0, mReSpotBounds 0x5f0): origin.x @ +0x00, origin.y @ +0x08, size.width @ +0x10,
  size.height @ +0x18 — each MCNumber double (so bounds doubles at 0x5d0/0x5d8/0x5e0/0x5e8 and 0x5f0/0x5f8/0x600/0x608).
- `ShotResults` @ 0x4e8 (232 B): starts with 4 std::vector<shared_ptr<...>> (`_pocketCollisions`, `_cushionCollisions`, …).
- `mVisualTableOrigin` CGPoint: x @ 0x618, y @ 0x620 (raw doubles, not MCNumber).

## 4. Methods — all exist, IMPs VERIFIED from relative method lists

| Method | IMP | Types | Match |
|---|---|---|---|
| `-[GameManager simulateShot:time:]` | 0x100742ef8 | `v28@0:8r^v16f24` | PLAN 0x100742ef8 ✓ |
| `-[Table update:]` | 0x1000c0afc | `v24@0:8d16` | PLAN 0x1000c0afc ✓ |
| `-[VisualCue aimAngle]` | 0x1001fa9b0 | `{MCNumber=d}16@0:8` (sret x8) | exists ✓ |
| `-[VisualCue setAimAngle:]` | 0x1001fa9c0 | `v24@0:8{MCNumber=d}16` | exists ✓ |
| `-[VisualEnglishControl updateEnglish:]` | 0x100245de4 | `v32@0:8{?=dd}16` | exists ✓ |
| `-[VisualEnglishControl setEnglish:]` | 0x100245a9c | `v32@0:8{?=dd}16` | exists ✓ |
| `-[VisualCue setPower:]` | 0x1001faa08 | `v24@0:8{MCNumber=d}16` | exists ✓ |
| `+[GameManager sharedGameManager]` | 0x100130960 | `@16@0:8` | exists ✓ |

Disassembly cross-checks (capstone; `ldrsw` of `__objc_ivar` slot then `ldr/str [self, slot]`):
- `-[VisualCue aimAngle]` loads slot 0x104821630 (=0x3e8) → `x0 = *(self+0x3e8)`, tail-branches 0x1001ad204:
  `ldr d0,[x0,#0x28]; str d0,[x8]; ret` → **VisualGuide+0x28 = aimAngle (double)**. (indirect sret result).
- `-[VisualCue setAimAngle:]` loads slot 0x104821630 (=0x3e8) and calls 0x1001ad210: `ldr d0,[x1]; str d0,[x0,#0x28]`,
  then `ldrb w8,[x0,#0x30]; cmp w8,#1; b.ne skip; bl 0x1001ad78c` → **VisualGuide+0x30 = byte flag** (if 1, extra call).
- `-[VisualCue setPower:]` clamps arg between two doubles at 0x104a88420/0x104a88428 (zerofill, not in file) then
  `str d0,[x0,x9]` with slot 0x104821634 = **0x3f0**; `-[VisualCue power]` 0x1001fd9b0 reads 0x3f0 into sret x8.
- `-[VisualCue setEnabled:]` 0x1001faa7c writes byte slot 0x104821644 = **0x3ff**; `-[VisualCue powerMode]` 0x1001fde3c
  reads byte slot 0x104821638 = **0x3fc** (mPowerMode).
- `-[VisualEnglishControl setEnglish:]` 0x100245a9c: slot 0x104821a20 = **0x3f8**, stores both doubles at +0/+8;
  `-[VisualEnglishControl setEnabled:]` 0x100245abc writes byte slot 0x104821a24 = **0x3ec** (mEnabled).
- `-[GameManager gameMode]` 0x1001515e4 reads slot 0x104820d90 = 0x624; `-[GameManager hideGuidelinesMode]`
  0x100151694 reads slot 0x104820edc = 0x7b0 (ldrb).
- `+[GameManager sharedGameManager]` 0x100130960: lazy singleton cached at BSS `0x104a835f8`; if null calls
  `_objc_alloc_init` (GOT stub 0x10322aa20 → 0x10440fff8) with classref 0x1048089d0 → GameManager (va 0x1048461f0).
- `-[GameManager isPlayerTurn]` 0x100143e7c: `[[*(gm+0x550) getCurrentStateId] == 4]`; `-[GameManager isOpponentTurn]`
  0x100143ea4: `== 7`. Slot 0x104820d48 = **0x550** (`mStateManager`, class StateManager); `getCurrentStateId`
  IMP 0x10154debc (0x1032b31e0 stub → selref 0x10479d6d8).

Call-graph findings (PLAN's "0x100027c14 numeric frame path" clarified):
- `-[Table update:]` 0x1000c0afc **is the real IMP** (00_context's "0x1000c0afc is mid-function" is wrong; the
  function starts with a shrink-wrapped guard: `ldrb w8,[x0, slot 0x104820854]` where slot = **0x610 = mPaused**;
  `tbz w8,#0,+0x10` else `ret`; prologue at 0x1000c0b10). Body: `bl 0x100028488` (time, d0) →
  `bl updateBallRunner:` (0x1033ed180 → sel 0x1047ebee0) → `bl updateVisuals` (0x1033f54e0 → 0x1047edfb8) →
  `bl updateDebugInfo` (0x1033eed80 → 0x1047ec5e0) → tail `b flushCollisionEvents` (0x1032a8220 → 0x10479aae8).
- `0x100028488` (called only from Table update:): gets state via 0x100028ddc, `d0=[state+0x20]; fadd time; str`,
  then `add x1, state, #0x18; w2=1; bl 0x100027c14` (Table* still x0).
- `-[GameManager simulateShot:time:]` 0x100742ef8: `x0=*(gm+0x3f8)` (_cacher GameManagerCacher*) `bl 0x100d66be0`;
  `x0=*(gm+0x430)` (mTable), `v0=time` → `bl 0x100027afc`; then `bl 0x103229940` (stub, GOT 0x104410540 =
  `std::chrono::system_clock::now()`), then magic-multiply div (ms → frame).
- `0x100027afc` (Table, float time): gets state, if state byte [x1+0x18]==1: `[x0+0x20] = (double)time; w2=0;
  bl 0x100027c14`. So 0x100027afc is the single-shot simulate wrapper; `0x100027c14(Table* x0, void* x1, int x2)`
  is a standalone C++ numeric step reached from **both** Table update: (via 0x100028488, x2=1) and simulateShot
  (via 0x100027afc, x2=0). Callers of 0x100027c14: 0x100027b68, 0x100027bf4, 0x1000284ec (numpy BL scan; 0 direct
  BL callers of 0x1000c0afc / 0x100742ef8 because they are ObjC-dispatched).
- `0x1001aed38` (PLAN u_guidelineLength ref) is a function **prologue**, not mid-function; its body contains an
  adrp+add xref at 0x1001aef4c to the literal `"u_guidelineLength"` at 0x103790ae0 (one other xref at 0x100d71618).
  Callers of 0x1001aed38: 0x1001ae910, 0x1001ae95c, 0x1001ae9c0. (Literal reference VERIFIED; uniform semantics LIKELY.)

## 5. Extra high-value ivars discovered (all from parsed ivar lists; own ivars only)

GameManager (turn / settled / input gating):
- 0x3f8 `_cacher` GameManagerCacher* (used at top of simulateShot) · 0x418 `_stateManager` MCMenuStateManager*
- 0x428 `_rules` ^v · 0x460 `mBallInHandStateBackup` B · 0x46c `mRuleStateBackup` i · 0x538 `_previousState` i
- 0x550 `mStateManager` StateManager* ← isPlayerTurn/isOpponentTurn (state 4 = player, 7 = opponent)
- 0x590 `_inARowPottedBalls` I · 0x594 `_pottedState` i · 0x598 `_numberOfpottedBalls` I · 0x59c `mStartAim` B · 0x5a0 `mPreviousAngle` d
- 0x608 `mVisualCueInputWasActive` B · 0x609 `mVisualEnglishControlIsActive` B · 0x60a `mVisualCueBallControlInputWasActive` B
  · 0x60b `mVisualCueBallControlInputIsActive` B · 0x60c `mWasAnimatingCueBall` B · 0x60d `mBallInHandFirstDeactivation` B
- 0x610 `mQuickFirePreviousState` i · 0x654 `mPlayerWins` I · 0x658 `mOpponentWins` I · 0x680 `mCurrentTurnDuration` d
- 0x688 `_turnStartServerTimestamp` q · 0x690 `_playerGameTime` {q,d} · 0x6a0 `_opponentGameTime` {q,d}
- 0x6b0 `mPlayerTurnTimeFinished` B · 0x6b4 `mCurrentShotId` I · 0x6b8 `mAnimationDoneSent` B · 0x6b9 `_changedTurn` B
- 0x6c0 `mAimEventQueueFlushTimeAccum` d · 0x6c8 `mAimEventQueue` NSMutableArray* · 0x738 `mLastPlayer` PoolPlayer*
- 0x740 `mPlayersTurnNumber` I · 0x744 `mOpponentTurnNumber` I · 0x748 `_numMatchesPlayed` I · 0x780 `mLoaded` B · 0x790 `mIsChallenge` B
- 0x81e `mLostTurnWhileShowingPopup` B · 0x898 `_forceTableState` i · 0x8a4 `_shouldShowWrongAim` B · 0x8a8 `_wrongAimTime` f
- 0x934 `_isAddingBall` B · 0x935 `_spectatorMode` B · 0x9b8 `_spectatorShotStartTimestamp` q
- Method IMPs: `-[GameManager update:]` 0x100141ff8 · `enterStatePlayerTurn` 0x100142a28 · `enterStateOpponentTurn` 0x1001431e8
  · `updatePlayerBallsHighlightOnTurnStart:` 0x10013dffc · `updateCueStatsAndVisualGuide` 0x100134ecc · `resetAim` 0x1001403ec
  · `aimChangedCallback:` 0x100138d20 · `powerChangedCallback:` 0x100138da4 · `englishChangedCallback:` 0x100138e28
  · `isOnStateOpponentTurnOrJustLeftIt` 0x100143ecc (reads byte slot 0x81f, returns !byte)
- Writes to 0x81f (`mHasEnteredPlayerTurn`) found in `enterStatePlayerTurn` (0x100142aa0) and `enterStateOpponentTurn` (0x1001432c8).

Table extras: 0x400 `mBallProperties` (`@"<BallProperties>"`) · 0x448 `_physicsAreas` vector<shared_ptr<PhysicsArea>>
(24 B) · 0x4a8 `mTableShape` / 0x4c0 `mTightTableShape` vector<MCNumberPoint> (24 B each) · **0x610 `mPaused` B**
(update: early-return gate) · 0x611 `mShowReSpotBounds` B · 0x6a3 `_showBallRail` B · 0x6a4 `_usesSideBallRunner` B
· 0x740 `mBallRunnerDistance` d · 0x748 `mBallRunnerDistanceUsed` d · 0x758 `mBallRunnerSide` i
· 0x778 `mBallPottedCallback` Callback* · 0x798 `_tablePockets` NSMutableArray* · 0x7a0 `_tableCushions` NSArray*
· 0x7a8 `_tableCushionsActive` B · 0x7b0 `mDrawObject` MCDrawObject*.
Table method IMPs: updateBallRunner: 0x1000c0e5c · updateVisuals 0x1000c0840 · updateDebugInfo 0x1000c2c14 ·
flushCollisionEvents 0x1000c003c · updateInfoShotAimAngle: 0x1000c2c20 · getLogicalFrameTime 0x1000c32b4.

VisualCue extras: 0x3f8 `_touchesWith0AngleDistance` i · 0x3fd `mAngleSliderLeftMode` B · 0x3fe `mAngleSliderRightMode` B
· 0x402 `mGhostMode` B · 0x403 `mPowerSliderCancelEnabled` B · 0x404 `mInputStart` B · 0x406 `_firstTouchMoveDelayed` B
· 0x407 `mFirstTouchMove` B · 0x409 `mWaitingForMode` B · 0x4a8 `mControlMode` i · 0x548 `_cueWidget` CueWidget*
· 0x550 `_powerBarView` · 0x5c0 `mDirectionOfBallVector` {d,d} · 0x620 `mAimAngleChangedCallback` Callback*
· 0x628 `mPowerChangedCallback` Callback* · 0x640 `mAnimateAimAngleTarget` d · 0x658 `mAnimatePowerTarget` d
· 0x660 `mUserSensitivity` d · 0x670 `mWaitingForTapToAim` B · 0x694 `mMouseEventId` I · 0x698 `_visiblePosition` CGPoint.
VisualCue method IMPs: update: 0x1001fc248 · updateCue 0x1001fa674 · setHideGuidelinesMode: 0x1001fab08 · lockAim 0x1001fd890
· unlockAim 0x1001fd8c4 · setEnabled: 0x1001faa7c · enabled 0x1001fd9c4 · inputActive 0x1001fda04 · aimEnabled 0x1001fd9f4
· powerMode 0x1001fde3c · hideGuidelinesMode 0x1001fab1c.

VisualEnglishControl extras: 0x3ee `mGhostMode` B · 0x3ef `mInputStart` B · 0x3f0 `mEnteredInputArea` B ·
0x408 `mInputRadius` d · 0x410 `mDefaultInputRadius` d · 0x418 `mReducedInputRadius` d · 0x420 `mCueBallSize` CGSize
(0x420/0x428 doubles) · 0x460 `mEnglishChangedCallback` Callback* · 0x46c `mCueCollectionRank` I ·
0x470 `mAnimateEnglishTime` d · 0x478 `mAnimateEnglishSpeed` {d,d} · 0x488 `mAnimateEnglishTarget` {d,d}.
Method IMPs: update: 0x100245cf8 · english 0x1002462f0 · updateEnglishFromTouchPoint: 0x100245e74 ·
setInputActive: 0x100246324 · setEnabled: 0x100245abc.

VisualCueBallControl extras: 0x3e0 `mTable` · 0x3e8 `mBall` · 0x3f0 `_lastBigBallNumber` I · 0x3f4 `mEnabled` B ·
0x3f5 `mInputActive` B · 0x3f6 `mInputStart` B · 0x3f7 `mGhostMode` B · 0x418 `mCueBallPositionChangedCallback` Callback*
· 0x420 `mCueBallPositionFinishedAnimationCallback` Callback* · 0x450 `mCurrentCueBallAnimationPosition` {d,d}.

Ball extras: 0x8 `mVisualTableOrigin` CGPoint (0x8/0x10 doubles) · 0x70 `_shaderInplayTimeElapsed` d ·
0x78 `_ballShine` CCSprite* · 0x88 `_ballHighlight` CCSprite* · 0x94–0x96 highlight bools ·
0xb4 `ballSpriteNumber` I · 0xb8 `modified` B · 0xb9 `movable` B · 0xba `hasHighlight` B · 0xbb `hasShadow` B ·
0xbc `shouldGoOnRailWhenPocketed` B. BallManager: 0x10 `_ballActionQueue`, 0x18 `_ballActionsToRemove`,
0x28 `_winnerBallNumber` I. VisualCueWide IMPs: initWithVisualGuide: 0x100b883c0, draw 0x100b88428, visualGuide 0x100b88488.
GameHUD: 0x3e0 `mGameMode` i, 0x458 `mTurnTime` d, 0x530 `_gameControls`, 0x558 `mGameModePrize` I, 0x55c/0x560 win counts.
PoolPlayer: 0x8 mId, 0x10 mName, 0x18 mRating, 0x1c mLeague, 0x28 _cueCollectionRank.

## 6. Unresolved / caveats

- No PLAN §1.2 offset failed to resolve: 66 checks VERIFIED, 0 mismatches, 0 missing. Only name/type wording
  differs: `_visualCueWide` (PLAN mVisualCueWide), `mPowerMode` is bool (PLAN "int powerMode"), `mInputActive`,
  `_aimEnabled`, `mGameMode`, `mHasEnteredPlayerTurn`, `mEnabled`/`mInputActive` on VisualEnglishControl.
- VisualGuide is a C++ type (no ObjC class, no RTTI string in binary): only **+0x28 = aimAngle (double)** and
  **+0x30 = byte flag** (read in setAimAngle:; if 1 → bl 0x1001ad78c, which touches [guide+0], [+8], [+0x18])
  are verified statically; rest of its layout needs targeted disassembly (not an ObjC ivar).
- `Table._ruleset` is a raw C++ pointer (`^v`); `_shotResults`/`_physicsAreas`/`mTableShape` internals are C++ STL
  layouts, not individually named in ObjC metadata (vector = 3 pointers, 24 B, standard libc++).
- `-[VisualCue setPower:]` clamp constants at 0x104a88420/0x104a88428 sit in zerofill (not in file), so their
  numeric values cannot be read from the static binary.
- Named offsets in §2 not individually re-derived from disassembly are still verified twice: from the parsed
  ivar_list_t (offset slot + name/type string) and, for the key fields, from the `__objc_ivar` slot value used by
  the getters/setters listed in §4 (slot values 0x3e8, 0x3f0, 0x3fc, 0x3ff, 0x400, 0x405, 0x3ec, 0x3f8, 0x430,
  0x498, 0x610, 0x624, 0x7b0, 0x3f0, 0x550 all matched the ivar list exactly).
