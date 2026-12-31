// Probe.mm - 60 Hz main-thread sampler for 8 Ball Pool 56.36.1.
// Reads game objects through verified offsets (Offsets.h) using objc_msgSend.
// No file I/O, no logging in release. All game reads on the main thread.
#import <Foundation/Foundation.h>
#import <QuartzCore/QuartzCore.h>
#import <dispatch/dispatch.h>
#import <objc/message.h>
#import <objc/runtime.h>

#include <atomic>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstring>

#include "AimGeometry.h"
#include "Offsets.h"
#include "Probe.h"
#include "VersionFence.h"

namespace {

// All offsets come from the generated Offsets.h. Hand-picked aliases used here:
//   kGameManager_StateManager, kGameManager_CurrentShotId, kGameManager_GameGeneration,
//   kGameManager_GameMode, kGameManager_HasEnteredPlayerTurn,
//   kVisualCue_VisualGuide, kVisualCue_Power, kVisualCue_PowerMode, kVisualCue_Enabled,
//   kVisualCue_InputActive, kVisualCue_AimEnabled, kVisualEnglishControl_English,
//   kTable_Balls, kTable_TableProperties, kTable_Paused, kTable_CollisionBounds,
//   kTenByFiveTableProperties_mPockets, kTenByFiveNarrowTableProperties_mPockets,
//   kBallPhysics_PositionX..Mass (absolute from Ball *), kVisualGuide_AimAngle.
constexpr double kSettleEps = 0.05; // table units / s

std::atomic<uint32_t> gSeq{0};
Snapshot gShared{};
[[maybe_unused]] NSTimer *gTimer = nil;

using SharedGMFn = void *(*)(id, SEL);
using GetStateIdFn = int (*)(id, SEL);
using SetPowerFn = void (*)(id, SEL, double);
using SetEnglishFn = void (*)(id, SEL, double, double);

IMP gPowerOrig = nullptr;
IMP gEnglishOrig = nullptr;

// Guard raw ivar pointers before dereferencing or messaging them. Not a
// guarantee against a stale but mapped object, but rejects null/garbage and
// misaligned pointers that would fault the process outright.
inline bool PlausiblePtr(const void *p) {
    const uintptr_t v = reinterpret_cast<uintptr_t>(p);
    if (v < 0x10000u) {
        return false;
    }
    if ((v & 0x7u) != 0u) {
        return false;
    }
    if (v >= static_cast<uintptr_t>(0x0000800000000000ULL)) {
        return false;
    }
    return true;
}

inline bool PlausibleObj(const void *p) {
    return PlausiblePtr(p);
}

template <typename T>
inline T ReadAt(const char *base, size_t off) {
    T value{};
    std::memcpy(&value, base + off, sizeof(T));
    return value;
}

inline const void *ReadPtrAt(const char *base, size_t off) {
    const void *p = nullptr;
    std::memcpy(&p, base + off, sizeof(p));
    return p;
}

inline const char *RawBytes(__unsafe_unretained id obj) {
    return reinterpret_cast<const char *>((__bridge const void *)obj);
}

inline id GetSharedGameManager(Class gmClass) {
    static SEL sShared = nullptr;
    if (sShared == nullptr) {
        sShared = sel_registerName("sharedGameManager");
    }
    void *raw = reinterpret_cast<SharedGMFn>(objc_msgSend)((id)gmClass, sShared);
    return (__bridge id)raw;
}

inline uint8_t ReadFlag(const char *base, size_t off) {
    return ReadAt<uint8_t>(base, off) != 0 ? 1 : 0;
}

void Publish(const Snapshot &s) {
    const uint32_t seq = gSeq.load(std::memory_order_relaxed);
    gSeq.store(seq + 1, std::memory_order_relaxed); // odd: write in progress
    std::atomic_thread_fence(std::memory_order_release);
    gShared = s;
    std::atomic_thread_fence(std::memory_order_release);
    gSeq.store(seq + 2, std::memory_order_release); // even: stable
}

void FillFallbackPockets(Snapshot &s) {
    for (int i = 0; i < kSnapshotMaxPockets && i < aim::kPocketCount; ++i) {
        s.pockets[i][0] = aim::kPockets[i].x;
        s.pockets[i][1] = aim::kPockets[i].y;
    }
    s.pocketCount = kSnapshotMaxPockets;
    s.pocketsFromTable = 0;
}

// Best-effort read of TableProperties.mPockets (vector<MCNumberPoint>, 16 B per point).
// Only touches known classes; caller wraps in @try/@catch and falls back on failure.
bool ReadPocketsFromTable(const char *table, Snapshot &s) {
    const void *propsPtr = ReadPtrAt(table, offsets::kTable_mTableProperties);
    if (!PlausibleObj(propsPtr)) {
        return false;
    }
    __unsafe_unretained id props = (__bridge id)propsPtr;
    Class cls = object_getClass(props);
    const char *cname = cls != nullptr ? class_getName(cls) : nullptr;
    if (cname == nullptr) {
        return false;
    }

    size_t pocketOff = 0;
    if (std::strcmp(cname, "TenByFiveTableProperties") == 0) {
        pocketOff = offsets::kTenByFiveTableProperties_mPockets;
    } else if (std::strcmp(cname, "TenByFiveNarrowTableProperties") == 0) {
        pocketOff = offsets::kTenByFiveNarrowTableProperties_mPockets;
    } else {
        return false;
    }

    const char *p = RawBytes(props);
    const char *begin = static_cast<const char *>(ReadPtrAt(p, pocketOff));
    const char *end = static_cast<const char *>(ReadPtrAt(p, pocketOff + sizeof(void *)));
    if (!PlausiblePtr(begin) || !PlausiblePtr(end)) {
        return false;
    }
    const uintptr_t beginAddr = reinterpret_cast<uintptr_t>(begin);
    const uintptr_t endAddr = reinterpret_cast<uintptr_t>(end);
    if (endAddr <= beginAddr) {
        return false;
    }
    const uintptr_t bytes = endAddr - beginAddr;
    if (bytes != static_cast<uintptr_t>(kSnapshotMaxPockets) * 16u) {
        return false;
    }
    double tmp[kSnapshotMaxPockets][2];
    for (int i = 0; i < kSnapshotMaxPockets; ++i) {
        const double x = ReadAt<double>(begin, static_cast<size_t>(i) * 16u + 0u);
        const double y = ReadAt<double>(begin, static_cast<size_t>(i) * 16u + 8u);
        if (!std::isfinite(x) || !std::isfinite(y)) {
            return false;
        }
        if (x < -64.0 || x > 320.0 || y < -64.0 || y > 192.0) {
            return false;
        }
        tmp[i][0] = x;
        tmp[i][1] = y;
    }
    for (int i = 0; i < kSnapshotMaxPockets; ++i) {
        s.pockets[i][0] = tmp[i][0];
        s.pockets[i][1] = tmp[i][1];
    }
    s.pocketCount = kSnapshotMaxPockets;
    s.pocketsFromTable = 1;
    return true;
}

void FillBalls(const char *table, Snapshot &s) {
    const void *ballsPtr = ReadPtrAt(table, offsets::kTable_mBalls);
    if (!PlausibleObj(ballsPtr)) {
        return;
    }
    __unsafe_unretained NSArray *balls = (__bridge NSArray *)ballsPtr;
    NSUInteger count = [balls count];
    if (count > static_cast<NSUInteger>(kSnapshotMaxBalls)) {
        count = static_cast<NSUInteger>(kSnapshotMaxBalls);
    }
    for (NSUInteger i = 0; i < count; ++i) {
        __unsafe_unretained id ball = [balls objectAtIndex:i];
        if (!PlausibleObj((__bridge const void *)ball)) {
            continue;
        }
        const char *b = RawBytes(ball);
        const double px = ReadAt<double>(b, offsets::kBallPhysics_PositionX);
        const double py = ReadAt<double>(b, offsets::kBallPhysics_PositionY);
        if (!std::isfinite(px) || !std::isfinite(py) || std::fabs(px) > 1.0e5 || std::fabs(py) > 1.0e5) {
            continue;
        }
        const uint32_t number = ReadAt<uint32_t>(b, offsets::kBall_number);
        if (number > 15u) {
            continue;
        }
        if (s.ballCount >= kSnapshotMaxBalls) {
            break;
        }
        BallSnapshot &out = s.balls[s.ballCount];
        out.number = static_cast<int32_t>(number);
        out.state = ReadAt<int32_t>(b, offsets::kBall_state);
        out.classification = ReadAt<int32_t>(b, offsets::kBall_classification);
        out.posX = px;
        out.posY = py;
        out.velX = ReadAt<double>(b, offsets::kBallPhysics_VelocityX);
        out.velY = ReadAt<double>(b, offsets::kBallPhysics_VelocityY);
        out.radius = ReadAt<double>(b, offsets::kBallPhysics_Radius);
        out.spinX = ReadAt<double>(b, offsets::kBallPhysics_SpinX);
        out.spinY = ReadAt<double>(b, offsets::kBallPhysics_SpinY);
        out.spinZ = ReadAt<double>(b, offsets::kBallPhysics_SpinZ);
        out.mass = ReadAt<double>(b, offsets::kBallPhysics_Mass);
        if (!std::isfinite(out.velX)) out.velX = 0.0;
        if (!std::isfinite(out.velY)) out.velY = 0.0;
        if (!std::isfinite(out.radius) || out.radius <= 0.0 || out.radius > 100.0) out.radius = aim::TableGeom{}.ballRadius;
        if (!std::isfinite(out.spinX)) out.spinX = 0.0;
        if (!std::isfinite(out.spinY)) out.spinY = 0.0;
        if (!std::isfinite(out.spinZ)) out.spinZ = 0.0;
        if (!std::isfinite(out.mass)) out.mass = 0.0;
        ++s.ballCount;
    }
}

void FillFromGame(Snapshot &s) {
    Class gmClass = objc_getClass("GameManager");
    if (gmClass == nullptr) {
        return;
    }
    __unsafe_unretained id gm = GetSharedGameManager(gmClass);
    if (gm == nil) {
        return;
    }
    const char *g = RawBytes(gm);

    s.generation = ReadAt<uint32_t>(g, offsets::kGameManager_gameGeneration);
    s.shotId = ReadAt<uint32_t>(g, offsets::kGameManager_CurrentShotId);
    s.gameMode = ReadAt<int32_t>(g, offsets::kGameManager_mGameMode);
    s.playerClassification = ReadAt<int32_t>(g, offsets::kGameManager_mPlayerClassificationBackup);
    s.hasEnteredPlayerTurn = ReadFlag(g, offsets::kGameManager_mHasEnteredPlayerTurn);

    const void *smPtr = ReadPtrAt(g, offsets::kGameManager_StateManager);
    if (PlausibleObj(smPtr)) {
        __unsafe_unretained id sm = (__bridge id)smPtr;
        static SEL sStateId = nullptr;
        if (sStateId == nullptr) {
            sStateId = sel_registerName("getCurrentStateId");
        }
        s.stateId = reinterpret_cast<GetStateIdFn>(objc_msgSend)(sm, sStateId);
    }

    const void *cuePtr = ReadPtrAt(g, offsets::kGameManager_mVisualCue);
    if (PlausibleObj(cuePtr)) {
        const char *c = static_cast<const char *>(cuePtr);
        s.cuePowerMode = ReadFlag(c, offsets::kVisualCue_mPowerMode);
        s.cueEnabled = ReadFlag(c, offsets::kVisualCue_mEnabled);
        s.cueInputActive = ReadFlag(c, offsets::kVisualCue_mInputActive);
        s.cueAimEnabled = ReadFlag(c, offsets::kVisualCue_aimEnabled);
        const double power = ReadAt<double>(c, offsets::kVisualCue_mPower);
        s.cuePower = std::isfinite(power) ? power : 0.0;
        const void *vg = ReadPtrAt(c, offsets::kVisualCue_mVisualGuide);
        if (PlausiblePtr(vg)) {
            const double aim = ReadAt<double>(static_cast<const char *>(vg), offsets::kVisualGuide_AimAngle);
            if (std::isfinite(aim)) {
                s.aimRad = aim;
                s.cueValid = 1;
            }
        }
    }

    const void *engPtr = ReadPtrAt(g, offsets::kGameManager_mVisualEnglishControl);
    if (PlausibleObj(engPtr)) {
        const char *e = static_cast<const char *>(engPtr);
        const double sx = ReadAt<double>(e, offsets::kVisualEnglishControl_mEnglish + 0u);
        const double sy = ReadAt<double>(e, offsets::kVisualEnglishControl_mEnglish + 8u);
        s.spinX = std::isfinite(sx) ? sx : 0.0;
        s.spinY = std::isfinite(sy) ? sy : 0.0;
    }

    const void *tablePtr = ReadPtrAt(g, offsets::kGameManager_mTable);
    if (!PlausibleObj(tablePtr)) {
        return;
    }
    const char *t = static_cast<const char *>(tablePtr);
    s.tableValid = 1;
    s.paused = ReadFlag(t, offsets::kTable_Paused);

    const size_t b = offsets::kTable_mTableCollisionBounds;
    const double ox = ReadAt<double>(t, b + 0u);
    const double oy = ReadAt<double>(t, b + 8u);
    const double w = ReadAt<double>(t, b + 16u);
    const double h = ReadAt<double>(t, b + 24u);
    if (std::isfinite(ox) && std::isfinite(oy) && std::isfinite(w) && std::isfinite(h) &&
        w > 1.0 && h > 1.0 && w < 2000.0 && h < 2000.0) {
        s.boundsMinX = ox;
        s.boundsMinY = oy;
        s.boundsMaxX = ox + w;
        s.boundsMaxY = oy + h;
    } else {
        s.boundsMinX = 0.0;
        s.boundsMinY = 0.0;
        s.boundsMaxX = 254.0;
        s.boundsMaxY = 127.0;
    }

    FillBalls(t, s);

    bool pocketsOk = false;
    @try {
        pocketsOk = ReadPocketsFromTable(t, s);
    } @catch (id exc) {
        (void)exc;
        pocketsOk = false;
        s.pocketCount = 0;
        s.pocketsFromTable = 0;
    }
    if (!pocketsOk) {
        FillFallbackPockets(s);
    }
}

void ProbeTick(void) {
    @autoreleasepool {
        Snapshot s{};
        const double now = CACurrentMediaTime();
        s.timestamp = now;
        @try {
            FillFromGame(s);
        } @catch (id exc) {
            (void)exc;
            s = Snapshot{};
            s.timestamp = now;
        }
        Publish(s);
    }
}

void ReplacementSetPower(__unsafe_unretained id self, SEL cmd, double value) {
    IMP orig = gPowerOrig;
    if (orig != nullptr) {
        reinterpret_cast<SetPowerFn>(orig)(self, cmd, value);
    }
}

void ReplacementSetEnglish(__unsafe_unretained id self, SEL cmd, double x, double y) {
    IMP orig = gEnglishOrig;
    if (orig != nullptr) {
        reinterpret_cast<SetEnglishFn>(orig)(self, cmd, x, y);
    }
}

bool WriteEnglish(double x, double y) {
    bool ok = false;
    @try {
        Class gmClass = objc_getClass("GameManager");
        if (gmClass == nullptr) return false;
        __unsafe_unretained id gm = GetSharedGameManager(gmClass);
        if (!PlausibleObj((__bridge const void *)gm)) return false;
        const void *engPtr = ReadPtrAt(RawBytes(gm), offsets::kGameManager_mVisualEnglishControl);
        if (!PlausibleObj(engPtr)) return false;
        __unsafe_unretained id eng = (__bridge id)engPtr;
        SEL sel = sel_registerName("setEnglish:");
        Method m = class_getInstanceMethod(object_getClass(eng), sel);
        if (m == nullptr) return false;
        IMP orig = method_getImplementation(m);
        if (orig == nullptr) return false;

        gEnglishOrig = orig;
        IMP replaced = method_setImplementation(m, reinterpret_cast<IMP>(&ReplacementSetEnglish));
        gEnglishOrig = replaced;
        @try {
            reinterpret_cast<SetEnglishFn>(replaced)(eng, sel, x, y);
            const char *e = RawBytes(eng);
            const double bx = ReadAt<double>(e, offsets::kVisualEnglishControl_mEnglish + 0u);
            const double by = ReadAt<double>(e, offsets::kVisualEnglishControl_mEnglish + 8u);
            ok = std::isfinite(bx) && std::isfinite(by) &&
                 std::fabs(bx - x) <= 1.0e-6 && std::fabs(by - y) <= 1.0e-6;
        } @catch (id exc) {
            (void)exc;
            ok = false;
        } @finally {
            method_setImplementation(m, replaced);
            gEnglishOrig = nullptr;
        }
    } @catch (id exc) {
        (void)exc;
        ok = false;
    }
    return ok;
}

} // namespace

void ProbeStart(void) {
    if (!fence_ok()) {
        return;
    }
    if (![NSThread isMainThread]) {
        dispatch_async(dispatch_get_main_queue(), ^{
          ProbeStart();
        });
        return;
    }
    static bool started = false;
    if (started) {
        return;
    }
    started = true;
    NSTimer *timer = [NSTimer timerWithTimeInterval:(1.0 / 60.0)
                                            repeats:YES
                                              block:^(NSTimer *t) {
                                                (void)t;
                                                ProbeTick();
                                              }];
    timer.tolerance = 0.002;
    [[NSRunLoop mainRunLoop] addTimer:timer forMode:NSRunLoopCommonModes];
    gTimer = timer;
}

Snapshot ProbeLatest(void) {
    Snapshot out{};
    for (int attempt = 0; attempt < 16; ++attempt) {
        const uint32_t s0 = gSeq.load(std::memory_order_acquire);
        if ((s0 & 1u) != 0u) {
            continue;
        }
        std::memcpy(&out, &gShared, sizeof(out));
        std::atomic_thread_fence(std::memory_order_acquire);
        const uint32_t s1 = gSeq.load(std::memory_order_relaxed);
        if (s0 == s1) {
            return out;
        }
    }
    return Snapshot{};
}

bool ProbeIsMyTurn(const Snapshot &s) {
    return s.stateId == 4 && (s.gameMode == 5 || s.gameMode == 7) &&
           s.hasEnteredPlayerTurn != 0 && s.paused == 0 && s.cueValid != 0 &&
           s.cueEnabled != 0 && s.cueInputActive != 0 && s.cueAimEnabled != 0;
}

bool ProbeIsSettled(const Snapshot &s) {
    for (int32_t i = 0; i < s.ballCount && i < kSnapshotMaxBalls; ++i) {
        const BallSnapshot &b = s.balls[i];
        if (b.state == 4) {
            return false; // pocket animation still running
        }
        if (b.state != 1) {
            continue; // 2 = potted and stays set; other states ignored
        }
        if (std::fabs(b.velX) > kSettleEps || std::fabs(b.velY) > kSettleEps) {
            return false;
        }
    }
    return true;
}

bool ProbeWriteAimRad(double aimRad) {
    if (!fence_ok() || !std::isfinite(aimRad)) {
        return false;
    }
    if (![NSThread isMainThread]) {
        return false;
    }
    bool ok = false;
    @autoreleasepool {
        @try {
            Class gmClass = objc_getClass("GameManager");
            if (gmClass == nullptr) return false;
            __unsafe_unretained id gm = GetSharedGameManager(gmClass);
            if (!PlausibleObj((__bridge const void *)gm)) return false;
            const void *cuePtr = ReadPtrAt(RawBytes(gm), offsets::kGameManager_mVisualCue);
            if (!PlausibleObj(cuePtr)) return false;
            const void *vg = ReadPtrAt(static_cast<const char *>(cuePtr), offsets::kVisualCue_mVisualGuide);
            if (!PlausiblePtr(vg)) return false;
            char *guide = const_cast<char *>(static_cast<const char *>(vg));
            volatile double *slot = reinterpret_cast<volatile double *>(guide + offsets::kVisualGuide_AimAngle);
            *slot = aimRad;
            const double back = *slot;
            ok = std::memcmp(&back, &aimRad, sizeof(double)) == 0;
        } @catch (id exc) {
            (void)exc;
            ok = false;
        }
    }
    return ok;
}

bool ProbeSetPower(double power) {
    if (!fence_ok() || !std::isfinite(power)) {
        return false;
    }
    if (power < 0.0) power = 0.0;
    if (power > 1.0) power = 1.0;
    if (![NSThread isMainThread]) {
        return false;
    }
    bool ok = false;
    @autoreleasepool {
        @try {
            Class gmClass = objc_getClass("GameManager");
            if (gmClass == nullptr) return false;
            __unsafe_unretained id gm = GetSharedGameManager(gmClass);
            if (!PlausibleObj((__bridge const void *)gm)) return false;
            const void *cuePtr = ReadPtrAt(RawBytes(gm), offsets::kGameManager_mVisualCue);
            if (!PlausibleObj(cuePtr)) return false;
            __unsafe_unretained id cue = (__bridge id)cuePtr;
            SEL sel = sel_registerName("setPower:");
            Method m = class_getInstanceMethod(object_getClass(cue), sel);
            if (m == nullptr) return false;
            IMP orig = method_getImplementation(m);
            if (orig == nullptr) return false;

            gPowerOrig = orig;
            IMP replaced = method_setImplementation(m, reinterpret_cast<IMP>(&ReplacementSetPower));
            gPowerOrig = replaced;
            @try {
                reinterpret_cast<SetPowerFn>(replaced)(cue, sel, power);
                const double back = ReadAt<double>(RawBytes(cue), offsets::kVisualCue_mPower);
                ok = std::isfinite(back) && std::fabs(back - power) <= 1.0e-6;
            } @catch (id exc) {
                (void)exc;
                ok = false;
            } @finally {
                method_setImplementation(m, replaced);
                gPowerOrig = nullptr;
            }
        } @catch (id exc) {
            (void)exc;
            ok = false;
        }
    }
    return ok;
}

bool ProbeSetEnglish(double spinX, double spinY) {
    if (!fence_ok() || !std::isfinite(spinX) || !std::isfinite(spinY)) {
        return false;
    }
    if (spinX < -1.0) spinX = -1.0;
    if (spinX > 1.0) spinX = 1.0;
    if (spinY < -1.0) spinY = -1.0;
    if (spinY > 1.0) spinY = 1.0;
    if (![NSThread isMainThread]) {
        return false;
    }
    @autoreleasepool {
        return WriteEnglish(spinX, spinY);
    }
}

__attribute__((constructor)) static void ProbeCtor(void) {
    ProbeStart();
}
