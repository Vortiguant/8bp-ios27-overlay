// GENERATED FILE - do not edit by hand.
// Source: research/tools/offsets_verified.json (8 Ball Pool 56.36.1).
// Regenerate: python tools/gen_offsets.py    Check: python tools/gen_offsets.py --check
//
// Naming: k<Class>_<Field> strips the leading '_' from the real ivar name.
// Aliases k<Class>_<PlanName> map the PLAN wording onto the verified real ivar;
// where plan and actual differ, the mapping is spelled out on the alias line.
#pragma once

#include <cstddef>

#define GAMETOOLS_OFFSETS_VERSION "56.36.1"

namespace offsets {

// ---- verified ObjC ivars (58) ----
inline constexpr size_t kGameManager_mTable = 0x430;  // real type: @"Table"; plan: mTable
inline constexpr size_t kGameManager_mPlayerClassificationBackup = 0x464;  // real type: i; plan: player classification backup
inline constexpr size_t kGameManager_mOpponentClassificationBackup = 0x468;  // real type: i; plan: opponent classification backup
inline constexpr size_t kGameManager_aimAngleBackup = 0x470;  // real type: {MCNumber="mValue"d}; plan: _aimAngleBackup
inline constexpr size_t kGameManager_mVisualCue = 0x500;  // real type: @"VisualCue"; plan: mVisualCue
inline constexpr size_t kGameManager_visualCueWide = 0x508;  // real type: @"VisualCueWide"; plan: mVisualCueWide
inline constexpr size_t kGameManager_mVisualEnglishControl = 0x510;  // real type: @"VisualEnglishControl"; plan: mVisualEnglishControl
inline constexpr size_t kGameManager_mVisualCueBallControl = 0x518;  // real type: @"VisualCueBallControl"; plan: mVisualCueBallControl
inline constexpr size_t kGameManager_mGameHUD = 0x528;  // real type: @"GameHUD"; plan: mGameHUD
inline constexpr size_t kGameManager_mPlayer = 0x558;  // real type: @"PoolPlayer"; plan: mPlayer
inline constexpr size_t kGameManager_mOpponent = 0x560;  // real type: @"PoolPlayer"; plan: mOpponent
inline constexpr size_t kGameManager_gameGeneration = 0x568;  // real type: I; plan: _gameGeneration
inline constexpr size_t kGameManager_mGameMode = 0x624;  // real type: i; plan: gameMode
inline constexpr size_t kGameManager_mHideGuidelinesMode = 0x7b0;  // real type: B; plan: mHideGuidelinesMode
inline constexpr size_t kGameManager_mHasEnteredPlayerTurn = 0x81f;  // real type: B; plan: hasEnteredPlayerTurn
inline constexpr size_t kVisualCue_mTable = 0x3e0;  // real type: @"Table"; plan: mTable
inline constexpr size_t kVisualCue_mVisualGuide = 0x3e8;  // real type: ^v; plan: mVisualGuide (C++)
inline constexpr size_t kVisualCue_mPower = 0x3f0;  // real type: {MCNumber="mValue"d}; plan: mPower (MCNumber)
inline constexpr size_t kVisualCue_mPowerMode = 0x3fc;  // real type: B; plan: powerMode
inline constexpr size_t kVisualCue_mEnabled = 0x3ff;  // real type: B; plan: mEnabled
inline constexpr size_t kVisualCue_mInputActive = 0x400;  // real type: B; plan: inputActive
inline constexpr size_t kVisualCue_powerControlActive = 0x401;  // real type: B; plan: _powerControlActive
inline constexpr size_t kVisualCue_aimEnabled = 0x405;  // real type: B; plan: aimEnabled
inline constexpr size_t kVisualCue_mCurrentPowerOffset = 0x458;  // real type: {MCNumber="mValue"d}; plan: mCurrentPowerOffset
inline constexpr size_t kVisualCue_mMaxAngleForPowerMode = 0x4b0;  // real type: {MCNumber="mValue"d}; plan: mMaxAngleForPowerMode
inline constexpr size_t kVisualCue_mMaxCuePowerOffset = 0x4b8;  // real type: {MCNumber="mValue"d}; plan: mMaxCuePowerOffset
inline constexpr size_t kVisualCue_mAngleSpeedMultiplier = 0x4d8;  // real type: {MCNumber="mValue"d}; plan: mAngleSpeedMultiplier
inline constexpr size_t kVisualCue_mCurrentAngleMultiplier = 0x688;  // real type: {MCNumber="mValue"d}; plan: mCurrentAngleMultiplier
inline constexpr size_t kVisualCue_mHideGuidelinesMode = 0x690;  // real type: B; plan: mHideGuidelinesMode
inline constexpr size_t kVisualCue_mDrawObject = 0x718;  // real type: @"MCDrawObject"; plan: mDrawObject
inline constexpr size_t kBall_visualBall = 0x18;  // real type: @"ProjectedSphere"; plan: visual ref
inline constexpr size_t kBall_physicsProperties = 0x20;  // real type: {BallPhysicsProperties="position"{?="x"{MCNumber="mValue"d}"y"{MCNumber="mValue"d}}"velocity"{?="x"{MCNumbe...; plan: _physicsProperties
inline constexpr size_t kBall_classification = 0xa8;  // real type: i; plan: classification
inline constexpr size_t kBall_state = 0xac;  // real type: i; plan: state
inline constexpr size_t kBall_number = 0xb0;  // real type: I; plan: number
inline constexpr size_t kTable_mTableProperties = 0x3f8;  // real type: @"<TableProperties>"; plan: mTableProperties
inline constexpr size_t kTable_frictionProperties = 0x408;  // real type: {FrictionProperties="_coefficientOfSlidingFriction"{MCNumber="mValue"d}"_coefficientOfRollingFriction"{MCNu...; plan: _frictionProperties
inline constexpr size_t kTable_ruleset = 0x478;  // real type: ^v; plan: _ruleset
inline constexpr size_t kTable_mBalls = 0x498;  // real type: @"NSArray"; plan: mBalls
inline constexpr size_t kTable_mBallsPotted = 0x4a0;  // real type: @"NSMutableArray"; plan: mBallsPotted
inline constexpr size_t kTable_mBallBallCollisionEvent = 0x4d8;  // real type: @"TableCollisionEvent"; plan: collision event (ball-ball)
inline constexpr size_t kTable_mBallCushionCollisionEvent = 0x4e0;  // real type: @"TableCollisionEvent"; plan: collision event (ball-cushion)
inline constexpr size_t kTable_shotResults = 0x4e8;  // real type: {ShotResults="_pocketCollisions"{vector<std::shared_ptr<BallPocketCollision>, std::allocator<std::shared_pt...; plan: _shotResults (232B)
inline constexpr size_t kTable_mTableCollisionBounds = 0x5d0;  // real type: {MCRect="origin"{?="x"{MCNumber="mValue"d}"y"{MCNumber="mValue"d}}"size"{?="width"{MCNumber="mValue"d}"heig...; plan: mTableCollisionBounds
inline constexpr size_t kTable_mReSpotBounds = 0x5f0;  // real type: {MCRect="origin"{?="x"{MCNumber="mValue"d}"y"{MCNumber="mValue"d}}"size"{?="width"{MCNumber="mValue"d}"heig...; plan: mReSpotBounds
inline constexpr size_t kTable_mVisualTableOrigin = 0x618;  // real type: {CGPoint="x"d"y"d}; plan: mVisualTableOrigin
inline constexpr size_t kTable_combinedBallRadiusSquared = 0x7b8;  // real type: {MCNumber="mValue"d}; plan: _combinedBallRadiusSquared
inline constexpr size_t kVisualCueWide_visualGuide = 0x3f0;  // real type: ^v; plan: _visualGuide
inline constexpr size_t kVisualEnglishControl_mEnabled = 0x3ec;  // real type: B; plan: enabled
inline constexpr size_t kVisualEnglishControl_mInputActive = 0x3ed;  // real type: B; plan: inputActive
inline constexpr size_t kVisualEnglishControl_mEnglish = 0x3f8;  // real type: {?="x"{MCNumber="mValue"d}"y"{MCNumber="mValue"d}}; plan: mEnglish
inline constexpr size_t kVisualEnglishControl_mSpinLevel = 0x468;  // real type: I; plan: mSpinLevel
inline constexpr size_t kBallManager_balls = 0x8;  // real type: @"NSMutableDictionary"; plan: _balls
inline constexpr size_t kTableCollisionEvent_collisions = 0x10;  // real type: {vector<std::shared_ptr<Collision>, std::allocator<std::shared_ptr<Collision>>>="__begin_"^v"__end_"^v""{?=...; plan: _collisions
inline constexpr size_t kTenByFiveTableProperties_mPockets = 0x38;  // real type: {vector<MCNumberPoint, std::allocator<MCNumberPoint>>="__begin_"^{?}"__end_"^{?}""{?="__cap_"^{?}}}; plan: pockets vec
inline constexpr size_t kTenByFiveTableProperties_mPocketAimPoints = 0x50;  // real type: {vector<MCNumberPoint, std::allocator<MCNumberPoint>>="__begin_"^{?}"__end_"^{?}""{?="__cap_"^{?}}}; plan: pocketAimPoints vec
inline constexpr size_t kTenByFiveNarrowTableProperties_mPockets = 0x68;  // real type: {vector<MCNumberPoint, std::allocator<MCNumberPoint>>="__begin_"^{?}"__end_"^{?}""{?="__cap_"^{?}}}; plan: pockets vec
inline constexpr size_t kTenByFiveNarrowTableProperties_mPocketAimPoints = 0x80;  // real type: {vector<MCNumberPoint, std::allocator<MCNumberPoint>>="__begin_"^{?}"__end_"^{?}""{?="__cap_"^{?}}}; plan: pocketAimPoints vec

// Name mappings where the PLAN wording differs from the actual ivar:
//   GameManager.player classification backup -> mPlayerClassificationBackup
//   GameManager.opponent classification backup -> mOpponentClassificationBackup
//   GameManager.mVisualCueWide -> _visualCueWide
//   GameManager.gameMode -> mGameMode
//   GameManager.hasEnteredPlayerTurn -> mHasEnteredPlayerTurn
//   VisualCue.powerMode -> mPowerMode
//   VisualCue.inputActive -> mInputActive
//   Ball.visual ref -> visualBall
//   Table.collision event -> mBallBallCollisionEvent
//   Table.collision event -> mBallCushionCollisionEvent
//   VisualEnglishControl.enabled -> mEnabled
//   VisualEnglishControl.inputActive -> mInputActive
//   TenByFiveTableProperties.pockets vec -> mPockets
//   TenByFiveTableProperties.pocketAimPoints vec -> mPocketAimPoints
//   TenByFiveNarrowTableProperties.pockets vec -> mPockets
//   TenByFiveNarrowTableProperties.pocketAimPoints vec -> mPocketAimPoints

// ---- class sizes (11) ----
inline constexpr size_t kSize_GameManager = 0x9c8;  // super: CCLayer
inline constexpr size_t kSize_VisualCue = 0x720;  // super: CCNode
inline constexpr size_t kSize_Ball = 0xbd;  // super: none
inline constexpr size_t kSize_Table = 0x7c0;  // super: CCLayer
inline constexpr size_t kSize_VisualCueWide = 0x3f8;  // super: CCNodeRGBA
inline constexpr size_t kSize_VisualEnglishControl = 0x498;  // super: CCNodeRGBA
inline constexpr size_t kSize_VisualCueBallControl = 0x460;  // super: CCNode
inline constexpr size_t kSize_PoolPlayer = 0x90;  // super: none
inline constexpr size_t kSize_GameHUD = 0x5a8;  // super: CCNode
inline constexpr size_t kSize_BallManager = 0x2c;  // super: none
inline constexpr size_t kSize_TableCollisionEvent = 0x28;  // super: Event

// ---- hand-picked aliases (device code API) ----
inline constexpr size_t kGameManager_Table = 0x430;  // GameManager::mTable (@"Table")
inline constexpr size_t kGameManager_VisualCue = 0x500;  // GameManager::mVisualCue (@"VisualCue")
inline constexpr size_t kGameManager_VisualCueWide = 0x508;  // GameManager::_visualCueWide (@"VisualCueWide"); maps plan "mVisualCueWide" -> actual "_visualCueWide"
inline constexpr size_t kGameManager_VisualEnglishControl = 0x510;  // GameManager::mVisualEnglishControl (@"VisualEnglishControl")
inline constexpr size_t kGameManager_VisualCueBallControl = 0x518;  // GameManager::mVisualCueBallControl (@"VisualCueBallControl")
inline constexpr size_t kGameManager_GameHUD = 0x528;  // GameManager::mGameHUD (@"GameHUD")
inline constexpr size_t kGameManager_StateManager = 0x550;  // GameManager::mStateManager; StateManager *; isPlayerTurn/isOpponentTurn compare getCurrentStateId (doc section 4)
inline constexpr size_t kGameManager_Player = 0x558;  // GameManager::mPlayer (@"PoolPlayer")
inline constexpr size_t kGameManager_Opponent = 0x560;  // GameManager::mOpponent (@"PoolPlayer")
inline constexpr size_t kGameManager_GameGeneration = 0x568;  // GameManager::_gameGeneration (I)
inline constexpr size_t kGameManager_GameMode = 0x624;  // GameManager::mGameMode (i); maps plan "gameMode" -> actual "mGameMode"
inline constexpr size_t kGameManager_HasEnteredPlayerTurn = 0x81f;  // GameManager::mHasEnteredPlayerTurn (B); maps plan "hasEnteredPlayerTurn" -> actual "mHasEnteredPlayerTurn"
inline constexpr size_t kGameManager_CurrentShotId = 0x6b4;  // GameManager::mCurrentShotId; uint32 (I); doc section 5
inline constexpr size_t kGameManager_AimEventQueue = 0x6c8;  // GameManager::mAimEventQueue; NSMutableArray *; doc section 5
inline constexpr size_t kGameManager_HideGuidelinesMode = 0x7b0;  // GameManager::mHideGuidelinesMode (B)
inline constexpr size_t kVisualCue_Table = 0x3e0;  // VisualCue::mTable (@"Table")
inline constexpr size_t kVisualCue_VisualGuide = 0x3e8;  // VisualCue::mVisualGuide (^v)
inline constexpr size_t kVisualCue_Power = 0x3f0;  // VisualCue::mPower ({MCNumber="mValue"d})
inline constexpr size_t kVisualCue_PowerMode = 0x3fc;  // VisualCue::mPowerMode (B); maps plan "powerMode" -> actual "mPowerMode"
inline constexpr size_t kVisualCue_Enabled = 0x3ff;  // VisualCue::mEnabled (B)
inline constexpr size_t kVisualCue_InputActive = 0x400;  // VisualCue::mInputActive (B); maps plan "inputActive" -> actual "mInputActive"
inline constexpr size_t kVisualCue_AimEnabled = 0x405;  // VisualCue::_aimEnabled (B)
inline constexpr size_t kVisualCue_DrawObject = 0x718;  // VisualCue::mDrawObject (@"MCDrawObject")
inline constexpr size_t kVisualCue_HideGuidelinesMode = 0x690;  // VisualCue::mHideGuidelinesMode (B)
inline constexpr size_t kTable_Balls = 0x498;  // Table::mBalls (@"NSArray")
inline constexpr size_t kTable_BallsPotted = 0x4a0;  // Table::mBallsPotted (@"NSMutableArray")
inline constexpr size_t kTable_Paused = 0x610;  // Table::mPaused; bool (B); Table update: early-return gate (doc section 4)
inline constexpr size_t kTable_TableProperties = 0x3f8;  // Table::mTableProperties (@"<TableProperties>")
inline constexpr size_t kTable_CollisionBounds = 0x5d0;  // Table::mTableCollisionBounds ({MCRect="origin"{?="x"{MCNumber="mValue"d}"y"{MCNumber="m...)
inline constexpr size_t kTable_ReSpotBounds = 0x5f0;  // Table::mReSpotBounds ({MCRect="origin"{?="x"{MCNumber="mValue"d}"y"{MCNumber="m...)
inline constexpr size_t kTable_VisualTableOrigin = 0x618;  // Table::mVisualTableOrigin ({CGPoint="x"d"y"d})
inline constexpr size_t kTable_CombinedBallRadiusSquared = 0x7b8;  // Table::_combinedBallRadiusSquared ({MCNumber="mValue"d})
inline constexpr size_t kBall_VisualBall = 0x18;  // Ball::visualBall (@"ProjectedSphere"); maps plan "visual ref" -> actual "visualBall"
inline constexpr size_t kBall_PhysicsProperties = 0x20;  // Ball::_physicsProperties ({BallPhysicsProperties="position"{?="x"{MCNumber="mValue"...)
inline constexpr size_t kBall_Classification = 0xa8;  // Ball::classification (i)
inline constexpr size_t kBall_State = 0xac;  // Ball::state (i)
inline constexpr size_t kBall_Number = 0xb0;  // Ball::number (I)
inline constexpr size_t kVisualEnglishControl_English = 0x3f8;  // VisualEnglishControl::mEnglish ({?="x"{MCNumber="mValue"d}"y"{MCNumber="mValue"d}})
inline constexpr size_t kVisualEnglishControl_SpinLevel = 0x468;  // VisualEnglishControl::mSpinLevel (I)
inline constexpr size_t kVisualEnglishControl_Enabled = 0x3ec;  // VisualEnglishControl::mEnabled (B); maps plan "enabled" -> actual "mEnabled"
inline constexpr size_t kVisualEnglishControl_InputActive = 0x3ed;  // VisualEnglishControl::mInputActive (B); maps plan "inputActive" -> actual "mInputActive"
inline constexpr size_t kVisualCueWide_VisualGuide = 0x3f0;  // VisualCueWide::_visualGuide (^v)

// ---- BallPhysicsProperties (Ball::_physicsProperties at 0x20; offsets below are ABSOLUTE from Ball *) ----
inline constexpr size_t kBallPhysics_PositionX = 0x20;  // field position.x (rel 0x0 from _physicsProperties)
inline constexpr size_t kBallPhysics_PositionY = 0x28;  // field position.y (rel 0x8 from _physicsProperties)
inline constexpr size_t kBallPhysics_VelocityX = 0x30;  // field velocity.x (rel 0x10 from _physicsProperties)
inline constexpr size_t kBallPhysics_VelocityY = 0x38;  // field velocity.y (rel 0x18 from _physicsProperties)
inline constexpr size_t kBallPhysics_Radius = 0x40;  // field radius (rel 0x20 from _physicsProperties)
inline constexpr size_t kBallPhysics_SpinX = 0x48;  // field spin.x (rel 0x28 from _physicsProperties)
inline constexpr size_t kBallPhysics_SpinY = 0x50;  // field spin.y (rel 0x30 from _physicsProperties)
inline constexpr size_t kBallPhysics_SpinZ = 0x58;  // field spin.z (rel 0x38 from _physicsProperties)
inline constexpr size_t kBallPhysics_Mass = 0x60;  // field mass (rel 0x40 from _physicsProperties)
inline constexpr size_t kBallPhysics_Volume = 0x68;  // field volume (rel 0x48 from _physicsProperties)

// ---- VisualGuide C++ layout (verified by disassembly, research/30_offsets.md) ----
inline constexpr size_t kVisualGuide_AimAngle = 0x28;  // double; read/written by -[VisualCue aimAngle] / setAimAngle:
inline constexpr size_t kVisualGuide_Flag = 0x30;  // uint8; when 1 setAimAngle: calls 0x1001ad78c

}  // namespace offsets
