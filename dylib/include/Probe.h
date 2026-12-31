#pragma once
// Produce a read-only snapshot of the live 8 Ball Pool table state.
// Pure C++ interface (no Apple types). All functions are main-thread only.
#include <cstdint>

constexpr int kSnapshotMaxBalls = 16;
constexpr int kSnapshotMaxPockets = 6;

struct BallSnapshot {
    int32_t number;         // 0 = cue, 1..15
    int32_t state;          // 1 = on table, 2/4 = potted/transitional
    int32_t classification; // 0 open, 1 solids, 2 stripes
    int32_t reserved;
    double posX, posY;      // table units (254 x 127)
    double velX, velY;      // table units / s
    double spinX, spinY, spinZ;
    double radius;
    double mass;
};

// Trivially copyable POD; zero-initialize with Snapshot{}.
struct Snapshot {
    uint32_t generation;          // GameManager._gameGeneration
    uint32_t shotId;              // GameManager.mCurrentShotId
    int32_t stateId;              // StateManager getCurrentStateId: 4 = player turn
    int32_t gameMode;             // GameManager.mGameMode
    int32_t playerClassification; // GameManager.mPlayerClassificationBackup
    int32_t ballCount;            // valid entries in balls[]
    int32_t pocketCount;          // valid entries in pockets[] (0 if fallback)
    uint8_t hasEnteredPlayerTurn; // GameManager.mHasEnteredPlayerTurn
    uint8_t paused;               // Table.mPaused
    uint8_t tableValid;           // Table* non-nil
    uint8_t cueValid;             // VisualCue + VisualGuide non-nil, aimRad finite
    uint8_t cueEnabled;           // VisualCue.mEnabled
    uint8_t cueInputActive;       // VisualCue.mInputActive
    uint8_t cueAimEnabled;        // VisualCue._aimEnabled
    uint8_t cuePowerMode;         // VisualCue.mPowerMode
    uint8_t pocketsFromTable;     // 1 if pockets[][] came from Table.mTableProperties
    uint8_t reserved[7];
    double timestamp;             // CACurrentMediaTime( ) at sample time (0 = never sampled)
    double cuePower;              // VisualCue.mPower
    double aimRad;                // VisualGuide+0x28 (radians)
    double spinX, spinY;          // VisualEnglishControl.mEnglish (x, y)
    double boundsMinX, boundsMinY, boundsMaxX, boundsMaxY; // Table.mTableCollisionBounds (best effort)
    BallSnapshot balls[kSnapshotMaxBalls];
    double pockets[kSnapshotMaxPockets][2]; // table units, TL/TM/TR/BL/BM/BR order when from table
};

// Installs the 60 Hz main-runloop sampler. Idempotent; inert if fence_ok() is false.
// Safe to call from a constructor; must end up on the main thread.
void ProbeStart(void);

// Read the latest snapshot published by the main-runloop sampler (main thread only).
Snapshot ProbeLatest(void);

// Drawing gate: stateId == 4, player-turn mode, entered player turn, not paused,
// cue live and aim input enabled.
bool ProbeIsMyTurn(const Snapshot& s);

// True when no on-table ball moves faster than epsilon and none is mid-pocket.
bool ProbeIsSettled(const Snapshot& s);

// Guarded writers (main thread only, fail closed unless fence_ok()).
// Auto-aim: single store to VisualGuide+0x28 plus readback. No method swap.
bool ProbeWriteAimRad(double aimRad);
// One-shot IMP swap on -[VisualCue setPower:], call original once, readback, restore.
bool ProbeSetPower(double power);
// One-shot IMP swap on -[VisualEnglishControl setEnglish:], call original once, readback, restore.
bool ProbeSetEnglish(double spinX, double spinY);
