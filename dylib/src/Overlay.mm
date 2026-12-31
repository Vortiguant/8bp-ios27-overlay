// Overlay.mm - read-only in-game overlay for 8 Ball Pool 56.36.1.
// UIWindow at UIWindowLevelAlert - 1, passthrough hitTest, floating button + panel,
// CoreGraphics draw view using ProbeLatest() + aim::SolveBest/AimRay at <= 10 Hz.
// Everything runs on the main thread. Release builds: no logging, no file I/O.
#import <UIKit/UIKit.h>
#import <QuartzCore/QuartzCore.h>
#import <dispatch/dispatch.h>
#import <objc/message.h>
#import <objc/runtime.h>

#include <atomic>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <set>
#include <vector>

#include "AimGeometry.h"
#include "Overlay.h"
#include "Probe.h"
#include "VersionFence.h"

// ---------------------------------------------------------------------------
// Feature toggles (all OFF at launch, never persisted).

enum GTFeatureIndex : NSInteger {
    GTFeatureAimRay = 0,
    GTFeatureGhostBall = 1,
    GTFeaturePocketRings = 2,
    GTFeatureBestShot = 3,
    GTFeaturePowerSpin = 4,
    GTFeatureAutoAim = 5,
    GTFeatureCount = 6,
};

static std::atomic<uint32_t> gFeatureMask{0u};

static inline uint32_t GTMaskForIndex(NSInteger idx) {
    return (idx >= 0 && idx < GTFeatureCount) ? (1u << static_cast<uint32_t>(idx)) : 0u;
}

static inline bool GTFeatureOn(NSInteger idx) {
    return (gFeatureMask.load(std::memory_order_relaxed) & GTMaskForIndex(idx)) != 0u;
}

static constexpr CGFloat kPanelWidth = 250.0;
static constexpr CGFloat kPanelHeight = 310.0;
static constexpr double kFreshnessSeconds = 0.5;
static constexpr double kInstallTimeoutSeconds = 20.0;
static constexpr double kInstallRetrySeconds = 0.2;
static constexpr double kCapturePollSeconds = 0.25;
static constexpr double kRefreshSeconds = 0.1;
static constexpr double kScreenshotSuppressSeconds = 1.5;

// ---------------------------------------------------------------------------
// Projection: table units (254 x 127, origin top-left, y down) -> window points.

struct GTAffine {
    bool valid;
    double a, b, tx; // winX = a*x + b*y + tx
    double c, d, ty; // winY = c*x + d*y + ty
};

struct GTCalibEntry {
    char key[64];
    GTAffine m;
};

// Release builds only use exact per-resolution entries calibrated on real devices in
// GAMETOOLS_DEBUG builds. Never put a universal constant here.
static const GTCalibEntry kReleaseCalibrations[] = {
    {"", {false, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0}},
};

#ifdef GAMETOOLS_DEBUG
// Debug-only runtime calibrations (window points), keyed by resolution. Memory only.
static constexpr int kRuntimeCalibMax = 8;
static GTCalibEntry gRuntimeCalib[kRuntimeCalibMax];
static int gRuntimeCalibCount = 0;

// Least-squares affine from the 6 pocket taps (table coords = aim::kPockets[i]).
static bool GTFitAffine(const CGPoint *winPts, int n, GTAffine *out) {
    if (winPts == nullptr || out == nullptr || n != aim::kPocketCount) return false;
    double Sxx = 0, Sxy = 0, Sx = 0, Sy = 0, Syy = 0, N = 0;
    double Sxu = 0, Syu = 0, Su = 0, Sxv = 0, Syv = 0, Sv = 0;
    for (int i = 0; i < n; ++i) {
        const double x = aim::kPockets[i].x, y = aim::kPockets[i].y;
        const double u = static_cast<double>(winPts[i].x), v = static_cast<double>(winPts[i].y);
        Sxx += x * x; Sxy += x * y; Sx += x; Sy += y; Syy += y * y; N += 1.0;
        Sxu += x * u; Syu += y * u; Su += u;
        Sxv += x * v; Syv += y * v; Sv += v;
    }
    const double det = Sxx * (Syy * N - Sy * Sy) - Sxy * (Sxy * N - Sy * Sx) + Sx * (Sxy * Sy - Syy * Sx);
    if (!std::isfinite(det) || std::fabs(det) < 1.0e-9) return false;
    auto solve = [&](double r0, double r1, double r2, double *a, double *b, double *t) {
        const double dA = r0 * (Syy * N - Sy * Sy) - Sxy * (r1 * N - Sy * r2) + Sx * (r1 * Sy - Syy * r2);
        const double dB = Sxx * (r1 * N - Sy * r2) - r0 * (Sxy * N - Sy * Sx) + Sx * (Sxy * r2 - r1 * Sx);
        const double dT = Sxx * (Syy * r2 - r1 * Sy) - Sxy * (Sxy * r2 - r1 * Sx) + r0 * (Sxy * Sy - Syy * Sx);
        *a = dA / det;
        *b = dB / det;
        *t = dT / det;
    };
    GTAffine m{};
    solve(Sxu, Syu, Su, &m.a, &m.b, &m.tx);
    solve(Sxv, Syv, Sv, &m.c, &m.d, &m.ty);
    m.valid = std::isfinite(m.a) && std::isfinite(m.b) && std::isfinite(m.tx) &&
              std::isfinite(m.c) && std::isfinite(m.d) && std::isfinite(m.ty);
    if (!m.valid) return false;
    *out = m;
    return true;
}
#endif

static inline CGPoint GTMapPoint(const GTAffine &m, double x, double y) {
    return CGPointMake(static_cast<CGFloat>(m.a * x + m.b * y + m.tx),
                       static_cast<CGFloat>(m.c * x + m.d * y + m.ty));
}

static void GTScreenKey(char *out, size_t cap, UIWindow *window) {
    UIScreen *screen = window.screen != nil ? window.screen : UIScreen.mainScreen;
    CGRect nb = screen.nativeBounds;
    CGFloat scale = screen.nativeScale > 0.0 ? screen.nativeScale : screen.scale;
    CGSize b = window.bounds.size;
    std::snprintf(out, cap, "%ldx%ld@%.2f/%ldx%ld",
                  static_cast<long>(std::llround(static_cast<double>(nb.size.width))),
                  static_cast<long>(std::llround(static_cast<double>(nb.size.height))),
                  static_cast<double>(scale),
                  static_cast<long>(std::llround(static_cast<double>(b.width))),
                  static_cast<long>(std::llround(static_cast<double>(b.height))));
}

static bool GTAffineLookup(const char *key, GTAffine *out) {
    for (const GTCalibEntry &e : kReleaseCalibrations) {
        if (e.m.valid && std::strcmp(e.key, key) == 0) {
            *out = e.m;
            return true;
        }
    }
#ifdef GAMETOOLS_DEBUG
    for (const GTCalibEntry &e : gRuntimeCalib) {
        if (e.m.valid && std::strcmp(e.key, key) == 0) {
            *out = e.m;
            return true;
        }
    }
#endif
    (void)key;
    return false;
}

static UIView *GTFindViewByClassName(UIView *root, const char *name, int depth) {
    if (root == nil || depth > 24) return nil;
    const char *cn = object_getClassName(root);
    if (cn != nullptr && std::strcmp(cn, name) == 0) return root;
    for (UIView *sub in root.subviews) {
        UIView *hit = GTFindViewByClassName(sub, name, depth + 1);
        if (hit != nil) return hit;
    }
    return nil;
}

static bool GTBuildProjection(UIWindow *overlayWindow, UIWindowScene *scene, GTAffine *out) {
    if (overlayWindow == nil || out == nullptr) return false;
    char key[64];
    GTScreenKey(key, sizeof(key), overlayWindow);
    if (GTAffineLookup(key, out)) return true;

    static __weak UIView *sCocosView = nil;
    UIView *cocos = sCocosView;
    if (cocos == nil || cocos.window == nil) {
        cocos = nil;
        if (scene != nil) {
            for (UIWindow *w in scene.windows) {
                UIView *hit = GTFindViewByClassName(w, "CCGLView_MCPlatform", 0);
                if (hit != nil) {
                    cocos = hit;
                    sCocosView = hit;
                    break;
                }
            }
        }
    }
    if (cocos == nil) return false;
    const CGRect vb = cocos.bounds;
    if (vb.size.width < 32.0 || vb.size.height < 32.0) return false;

    // Aspect-fit the 254 x 127 table into the GL view's points, y-down, then let the
    // view map its points to window space. Calibrated entries above override this.
    const aim::TableGeom geom{};
    const double tw = geom.w, th = geom.h;
    const double scale = std::fmin(static_cast<double>(vb.size.width) / tw, static_cast<double>(vb.size.height) / th);
    if (!(scale > 0.0) || !std::isfinite(scale)) return false;
    const double ox = static_cast<double>(vb.origin.x) + (static_cast<double>(vb.size.width) - tw * scale) * 0.5;
    const double oy = static_cast<double>(vb.origin.y) + (static_cast<double>(vb.size.height) - th * scale) * 0.5;

    const CGPoint p0 = CGPointMake(static_cast<CGFloat>(ox), static_cast<CGFloat>(oy));
    const CGPoint p1 = CGPointMake(static_cast<CGFloat>(ox + tw * scale), static_cast<CGFloat>(oy));
    const CGPoint p2 = CGPointMake(static_cast<CGFloat>(ox), static_cast<CGFloat>(oy + th * scale));
    CGPoint w0, w1, w2;
    const SEL toWin = NSSelectorFromString(@"convertToWindowSpace:");
    if ([cocos respondsToSelector:toWin]) {
        typedef CGPoint (*ConvertFn)(id, SEL, CGPoint);
        const ConvertFn fn = reinterpret_cast<ConvertFn>(objc_msgSend);
        w0 = fn(cocos, toWin, p0);
        w1 = fn(cocos, toWin, p1);
        w2 = fn(cocos, toWin, p2);
    } else {
        w0 = [cocos convertPoint:p0 toView:nil];
        w1 = [cocos convertPoint:p1 toView:nil];
        w2 = [cocos convertPoint:p2 toView:nil];
    }
    GTAffine m{};
    m.a = (static_cast<double>(w1.x) - static_cast<double>(w0.x)) / tw;
    m.b = (static_cast<double>(w2.x) - static_cast<double>(w0.x)) / th;
    m.tx = static_cast<double>(w0.x);
    m.c = (static_cast<double>(w1.y) - static_cast<double>(w0.y)) / tw;
    m.d = (static_cast<double>(w2.y) - static_cast<double>(w0.y)) / th;
    m.ty = static_cast<double>(w0.y);
    const double det = m.a * m.d - m.b * m.c;
    const bool ok = std::isfinite(m.a) && std::isfinite(m.b) && std::isfinite(m.tx) &&
                    std::isfinite(m.c) && std::isfinite(m.d) && std::isfinite(m.ty) &&
                    std::fabs(det) > 1.0e-6;
    if (!ok) return false;
    m.valid = true;
    *out = m;
    return true;
}

// ---------------------------------------------------------------------------
// Solver cache (main thread only, recomputed at most every 100 ms).

struct GTSolveState {
    bool valid;
    bool hasCue;
    double at;
    uint32_t generation;
    uint32_t shotId;
    aim::ShotSolution best;
    aim::TableGeom geom;
    aim::Vec2 cue;
    std::vector<aim::Vec2> ray;
};

static GTSolveState gSolve{};

static void GTComputeLegal(const Snapshot &s, const std::vector<aim::BallInfo> &balls, std::set<int> &legal) {
    legal.clear();
    bool onTable[16] = {false};
    for (const aim::BallInfo &b : balls) {
        if (b.number >= 0 && b.number <= 15 && b.state == 1) onTable[b.number] = true;
    }
    const int cls = s.playerClassification;
    if (cls == 1 || cls == 2) {
        const int lo = (cls == 1) ? 1 : 9;
        const int hi = (cls == 1) ? 7 : 15;
        bool anyMine = false;
        for (int n = lo; n <= hi; ++n) {
            if (onTable[n]) {
                legal.insert(n);
                anyMine = true;
            }
        }
        if (!anyMine && onTable[8]) legal.insert(8);
    } else {
        bool anyOther = false;
        for (int n = 1; n <= 15; ++n) {
            if (n == 8) continue;
            if (onTable[n]) {
                legal.insert(n);
                anyOther = true;
            }
        }
        if (!anyOther && onTable[8]) legal.insert(8);
    }
}

static const GTSolveState &GTEnsureSolve(const Snapshot &s, double now) {
    const bool keyChanged = !gSolve.valid || gSolve.generation != s.generation || gSolve.shotId != s.shotId;
    if (gSolve.valid && !keyChanged && (now - gSolve.at) < kRefreshSeconds) {
        return gSolve;
    }
    gSolve = GTSolveState{};
    gSolve.valid = true;
    gSolve.at = now;
    gSolve.generation = s.generation;
    gSolve.shotId = s.shotId;
    gSolve.geom = aim::TableGeom{};
    gSolve.best = aim::ShotSolution{};

    bool haveCue = false;
    std::vector<aim::BallInfo> balls;
    balls.reserve(static_cast<size_t>(s.ballCount));
    for (int32_t i = 0; i < s.ballCount && i < kSnapshotMaxBalls; ++i) {
        const BallSnapshot &b = s.balls[i];
        if (b.number < 0 || b.number > 15) continue;
        if (b.number == 0 && b.state == 1 && !haveCue) {
            haveCue = true;
            gSolve.cue = aim::Vec2{b.posX, b.posY};
        }
        // Keep the cue ball (number 0) in the list: AimRay reads its velocity to pick the
        // ray direction; SolveBest skips number 0 and segmentBlocked ignores it.
        // Pre-shot the cue is stationary, so the ray direction must come from the live
        // VisualGuide aim angle, not from the physical velocity.
        aim::BallInfo info{};
        info.number = b.number;
        info.pos = aim::Vec2{b.posX, b.posY};
        if (b.number == 0 && std::isfinite(s.aimRad)) {
            info.vel = aim::Vec2{std::cos(s.aimRad), std::sin(s.aimRad)};
        } else {
            info.vel = aim::Vec2{b.velX, b.velY};
        }
        info.radius = (b.radius > 0.0 && std::isfinite(b.radius)) ? b.radius : gSolve.geom.ballRadius;
        info.state = b.state;
        info.classification = b.classification;
        balls.push_back(info);
    }
    gSolve.hasCue = haveCue;
    if (!haveCue) return gSolve;

    std::set<int> legal;
    GTComputeLegal(s, balls, legal);
    gSolve.best = aim::SolveBest(gSolve.geom, gSolve.cue, balls, legal, 80.0);
    gSolve.ray = aim::AimRay(gSolve.geom, gSolve.cue, balls, 2);
    return gSolve;
}

// ---------------------------------------------------------------------------
// Drawing helpers.

static void GTDrawRing(CGContextRef ctx, CGPoint c, CGFloat r, UIColor *color, CGFloat width) {
    if (r <= 0.0) return;
    CGContextSetStrokeColorWithColor(ctx, color.CGColor);
    CGContextSetLineWidth(ctx, width);
    CGContextStrokeEllipseInRect(ctx, CGRectMake(c.x - r, c.y - r, r * 2.0, r * 2.0));
}

static NSDictionary<NSAttributedStringKey, id> *GTTextAttrs(CGFloat size, UIFontWeight weight, UIColor *color) {
    return @{NSFontAttributeName : [UIFont systemFontOfSize:size weight:weight],
             NSForegroundColorAttributeName : color};
}

@interface GTDrawView : UIView
@end

@implementation GTDrawView

- (instancetype)initWithFrame:(CGRect)frame {
    self = [super initWithFrame:frame];
    if (self != nil) {
        self.backgroundColor = [UIColor clearColor];
        self.opaque = NO;
        self.userInteractionEnabled = NO;
        self.contentMode = UIViewContentModeRedraw;
        self.clearsContextBeforeDrawing = YES;
    }
    return self;
}

- (void)drawRect:(CGRect)rect {
    (void)rect;
    CGContextRef ctx = UIGraphicsGetCurrentContext();
    if (ctx == NULL) return;
    CGContextClearRect(ctx, self.bounds);
    if (!fence_ok()) return;
    const uint32_t mask = gFeatureMask.load(std::memory_order_relaxed);
    if (mask == 0u) return;

    const Snapshot s = ProbeLatest();
    const double now = CACurrentMediaTime();
    if (!(s.timestamp > 0.0) || (now - s.timestamp) > kFreshnessSeconds || (s.timestamp - now) > 0.5) return;
    if (!ProbeIsMyTurn(s) || s.ballCount < 2 || s.tableValid == 0) return;

    UIWindow *win = self.window;
    if (win == nil) return;
    GTAffine aff{};
    if (!GTBuildProjection(win, win.windowScene, &aff)) return;

    const double pxPerUnit = 0.5 * (std::hypot(aff.a, aff.c) + std::hypot(aff.b, aff.d));
    if (!(pxPerUnit > 0.0) || !std::isfinite(pxPerUnit)) return;

    const bool wantRay = (mask & GTMaskForIndex(GTFeatureAimRay)) != 0u;
    const bool wantGhost = (mask & GTMaskForIndex(GTFeatureGhostBall)) != 0u;
    const bool wantRings = (mask & GTMaskForIndex(GTFeaturePocketRings)) != 0u;
    const bool wantBest = (mask & GTMaskForIndex(GTFeatureBestShot)) != 0u;
    const bool wantPower = (mask & GTMaskForIndex(GTFeaturePowerSpin)) != 0u;
    const GTSolveState &sol = GTEnsureSolve(s, now);

    if (wantRay && sol.hasCue && !sol.ray.empty()) {
        std::vector<CGPoint> pts;
        pts.reserve(sol.ray.size() + 1);
        pts.push_back(GTMapPoint(aff, sol.cue.x, sol.cue.y));
        for (size_t i = 0; i < sol.ray.size() && i < 64; ++i) {
            pts.push_back(GTMapPoint(aff, sol.ray[i].x, sol.ray[i].y));
        }
        if (pts.size() >= 2) {
            CGContextSetStrokeColorWithColor(ctx, [UIColor colorWithRed:0.95 green:0.95 blue:0.82 alpha:0.85].CGColor);
            CGContextSetLineWidth(ctx, 2.0);
            CGContextMoveToPoint(ctx, pts[0].x, pts[0].y);
            for (size_t i = 1; i < pts.size(); ++i) CGContextAddLineToPoint(ctx, pts[i].x, pts[i].y);
            CGContextStrokePath(ctx);
        }
    }

    if (wantGhost && sol.hasCue && sol.best.status == aim::Status::Ok) {
        const CGPoint cueP = GTMapPoint(aff, sol.cue.x, sol.cue.y);
        const CGPoint g = GTMapPoint(aff, sol.best.ghost.x, sol.best.ghost.y);
        const CGFloat bodyR = static_cast<CGFloat>(sol.geom.ballRadius * pxPerUnit);
        CGContextSetStrokeColorWithColor(ctx, [UIColor colorWithRed:0.35 green:0.85 blue:1.0 alpha:0.9].CGColor);
        CGContextSetLineWidth(ctx, 2.0);
        CGContextMoveToPoint(ctx, cueP.x, cueP.y);
        CGContextAddLineToPoint(ctx, g.x, g.y);
        CGContextStrokePath(ctx);
        GTDrawRing(ctx, g, bodyR, [UIColor colorWithWhite:1.0 alpha:0.9], 1.6);
        if (sol.best.target >= 0 && sol.best.target <= 15 &&
            sol.best.pocketIndex >= 0 && sol.best.pocketIndex < aim::kPocketCount) {
            for (int32_t i = 0; i < s.ballCount && i < kSnapshotMaxBalls; ++i) {
                const BallSnapshot &b = s.balls[i];
                if (b.number != sol.best.target || b.state != 1) continue;
                const CGPoint bp = GTMapPoint(aff, b.posX, b.posY);
                const aim::Vec2 pk = aim::kPockets[sol.best.pocketIndex];
                const CGPoint pp = GTMapPoint(aff, pk.x, pk.y);
                CGContextSetStrokeColorWithColor(ctx, [UIColor colorWithRed:1.0 green:0.82 blue:0.25 alpha:0.85].CGColor);
                CGContextSetLineWidth(ctx, 1.6);
                CGContextMoveToPoint(ctx, bp.x, bp.y);
                CGContextAddLineToPoint(ctx, pp.x, pp.y);
                CGContextStrokePath(ctx);
                GTDrawRing(ctx, bp, bodyR + 2.0, [UIColor colorWithRed:0.3 green:1.0 blue:0.45 alpha:0.9], 1.6);
                break;
            }
        }
    }

    if (wantRings) {
        const double pr = (sol.hasCue ? sol.geom.pocketRadius : 8.0) * pxPerUnit;
        for (int i = 0; i < aim::kPocketCount; ++i) {
            const aim::Vec2 pk = aim::kPockets[i];
            const CGPoint p = GTMapPoint(aff, pk.x, pk.y);
            const bool chosen = sol.hasCue && sol.best.status == aim::Status::Ok && sol.best.pocketIndex == i;
            UIColor *col = chosen ? [UIColor colorWithRed:0.25 green:1.0 blue:0.4 alpha:0.95]
                                  : [UIColor colorWithRed:1.0 green:0.3 blue:0.3 alpha:0.5];
            GTDrawRing(ctx, p, static_cast<CGFloat>(pr), col, chosen ? 2.4 : 1.4);
        }
    }

    if (wantBest && sol.hasCue) {
        NSString *text = nil;
        if (sol.best.status == aim::Status::Ok) {
            text = [NSString stringWithFormat:@"#%d  P%d  cut %.0f  score %.0f%%", sol.best.target,
                                              sol.best.pocketIndex, sol.best.cutDeg, sol.best.score * 100.0];
        } else {
            const char *key = aim::StatusKey(sol.best.status);
            if (key != nullptr && key[0] != '\0') text = [NSString stringWithUTF8String:key];
        }
        if (text != nil) {
            CGPoint at = GTMapPoint(aff, sol.cue.x, sol.cue.y);
            at.x += 14.0;
            at.y -= 24.0;
            at.x = static_cast<CGFloat>(std::fmax(4.0, std::fmin(static_cast<double>(at.x), static_cast<double>(self.bounds.size.width) - 200.0)));
            at.y = static_cast<CGFloat>(std::fmax(4.0, std::fmin(static_cast<double>(at.y), static_cast<double>(self.bounds.size.height) - 22.0)));
            [text drawAtPoint:at withAttributes:GTTextAttrs(12.0, UIFontWeightSemibold, [UIColor colorWithWhite:1.0 alpha:0.95])];
        }
        if (sol.best.status == aim::Status::ScratchRisk) {
            const CGPoint cp = GTMapPoint(aff, sol.cue.x, sol.cue.y);
            GTDrawRing(ctx, cp, static_cast<CGFloat>(12.0 * pxPerUnit), [UIColor colorWithRed:1.0 green:0.15 blue:0.15 alpha:0.95], 2.2);
        }
    }

    if (wantPower) {
        const CGFloat margin = 18.0;
        const CGFloat barW = 120.0, barH = 7.0;
        const CGFloat x = margin;
        const CGFloat y = self.bounds.size.height - margin - barH;
        double pwr = std::isfinite(s.cuePower) ? s.cuePower : 0.0;
        pwr = std::fmax(0.0, std::fmin(1.0, pwr));
        CGContextSetFillColorWithColor(ctx, [UIColor colorWithWhite:1.0 alpha:0.22].CGColor);
        CGContextFillRect(ctx, CGRectMake(x, y, barW, barH));
        CGContextSetFillColorWithColor(ctx, [UIColor colorWithRed:1.0 green:0.85 blue:0.3 alpha:0.95].CGColor);
        CGContextFillRect(ctx, CGRectMake(x, y, static_cast<CGFloat>(barW * pwr), barH));
        const CGFloat sr = 11.0;
        const CGPoint sc = CGPointMake(x + barW + 24.0 + sr, y + barH * 0.5 - sr);
        GTDrawRing(ctx, sc, sr, [UIColor colorWithWhite:1.0 alpha:0.55], 1.2);
        double sx = std::isfinite(s.spinX) ? s.spinX : 0.0;
        double sy = std::isfinite(s.spinY) ? s.spinY : 0.0;
        sx = std::fmax(-1.0, std::fmin(1.0, sx));
        sy = std::fmax(-1.0, std::fmin(1.0, sy));
        const CGPoint dot = CGPointMake(sc.x + static_cast<CGFloat>(sx * (sr - 2.0)),
                                        sc.y + static_cast<CGFloat>(sy * (sr - 2.0)));
        CGContextSetFillColorWithColor(ctx, [UIColor colorWithRed:0.4 green:0.9 blue:1.0 alpha:0.95].CGColor);
        CGContextFillEllipseInRect(ctx, CGRectMake(dot.x - 2.5, dot.y - 2.5, 5.0, 5.0));
        NSString *txt = [NSString stringWithFormat:@"PWR %.0f%%  SPIN %+.2f, %+.2f", pwr * 100.0, sx, sy];
        [txt drawAtPoint:CGPointMake(x, y - 18.0) withAttributes:GTTextAttrs(11.0, UIFontWeightMedium, [UIColor colorWithWhite:1.0 alpha:0.9])];
    }

#ifdef GAMETOOLS_DEBUG
    for (int32_t i = 0; i < s.ballCount && i < kSnapshotMaxBalls; ++i) {
        const BallSnapshot &b = s.balls[i];
        if (b.state != 1) continue;
        const CGPoint p = GTMapPoint(aff, b.posX, b.posY);
        CGContextSetStrokeColorWithColor(ctx, [UIColor colorWithRed:0.2 green:1.0 blue:1.0 alpha:0.9].CGColor);
        CGContextSetLineWidth(ctx, 1.0);
        CGContextMoveToPoint(ctx, p.x - 6.0, p.y);
        CGContextAddLineToPoint(ctx, p.x + 6.0, p.y);
        CGContextMoveToPoint(ctx, p.x, p.y - 6.0);
        CGContextAddLineToPoint(ctx, p.x, p.y + 6.0);
        CGContextStrokePath(ctx);
        NSString *n = [NSString stringWithFormat:@"%d", b.number];
        [n drawAtPoint:CGPointMake(p.x + 4.0, p.y - 14.0) withAttributes:GTTextAttrs(9.0, UIFontWeightRegular, [UIColor colorWithRed:0.3 green:1.0 blue:1.0 alpha:0.9])];
    }
#endif
}

@end

@interface GTPanelView : UIView
@end

@implementation GTPanelView
@end

#ifdef GAMETOOLS_DEBUG
@interface GTCalibView : UIView {
  @public
    CGPoint _pts[aim::kPocketCount];
    int _count;
    void (^_onComplete)(const CGPoint *, int);
}
@end

@implementation GTCalibView

- (void)touchesBegan:(NSSet<UITouch *> *)touches withEvent:(UIEvent *)event {
    (void)event;
    UITouch *t = touches.anyObject;
    if (t == nil || _count >= aim::kPocketCount) return;
    _pts[_count++] = [t locationInView:nil];
    if (_count >= aim::kPocketCount && _onComplete != nil) {
        _onComplete(_pts, _count);
    }
    [self setNeedsDisplay];
}

- (void)drawRect:(CGRect)rect {
    (void)rect;
    CGContextRef ctx = UIGraphicsGetCurrentContext();
    if (ctx == NULL) return;
    CGContextSetFillColorWithColor(ctx, [UIColor colorWithWhite:0.0 alpha:0.35].CGColor);
    CGContextFillRect(ctx, self.bounds);
    const char *msg = "CALIBRATE: tap pocket centers TL TM TR BL BM BR";
    NSString *s = [NSString stringWithUTF8String:msg];
    [s drawAtPoint:CGPointMake(24.0, 40.0) withAttributes:GTTextAttrs(16.0, UIFontWeightBold, [UIColor colorWithRed:1.0 green:0.9 blue:0.3 alpha:1.0])];
    for (int i = 0; i < _count; ++i) {
        const CGPoint p = [self convertPoint:_pts[i] fromView:nil];
        GTDrawRing(ctx, p, 14.0, [UIColor colorWithRed:0.3 green:1.0 blue:0.4 alpha:0.95], 2.0);
        NSString *n = [NSString stringWithFormat:@"%d", i + 1];
        [n drawAtPoint:CGPointMake(p.x + 16.0, p.y - 8.0) withAttributes:GTTextAttrs(14.0, UIFontWeightBold, [UIColor colorWithWhite:1.0 alpha:0.95])];
    }
}

@end
#endif

@class GTController;

@interface GTOverlayWindow : UIWindow
@property(nonatomic, weak) GTController *controller;
@end

@interface GTController : NSObject {
    GTOverlayWindow *_window;
    GTDrawView *_drawView;
    UIButton *_button;
    GTPanelView *_panel;
    UIViewController *_rootVC;
    NSTimer *_installTimer;
    NSTimer *_refreshTimer;
    NSTimer *_captureTimer;
    double _installDeadline;
    BOOL _installed;
    BOOL _captureHidden;
    double _suppressUntil;
    BOOL _wasDrawing;
    BOOL _buttonDragged;
    NSMutableArray<UISwitch *> *_switches;
    UISlider *_powerSlider;
    UISlider *_spinXSlider;
    UISlider *_spinYSlider;
    UILabel *_powerValueLabel;
    UILabel *_spinValueLabel;
    UILabel *_statusLabel;
    UILabel *_readoutLabel;
    BOOL _autoAimDone;
    uint32_t _autoAimGen;
    uint32_t _autoAimShot;
    id _shotObserver;
    id _fgObserver;
#ifdef GAMETOOLS_DEBUG
    GTCalibView *_calibView;
#endif
}
+ (instancetype)shared;
- (void)beginInstall;
- (void)layoutOverlay;
@end

@interface GTController ()
- (BOOL)tryInstall;
- (void)installTick;
- (void)installIntoScene:(UIWindowScene *)scene;
- (UIWindowScene *)findActiveScene;
- (void)buildPanel;
- (void)clampCenter:(CGPoint *)center;
- (void)buttonTapped:(id)sender;
- (void)buttonPanned:(UIPanGestureRecognizer *)gr;
- (void)switchChanged:(UISwitch *)sw;
- (void)confirmAutoAim;
- (void)autoAimConfirmed;
- (void)powerChanged:(UISlider *)slider;
- (void)powerCommitted:(UISlider *)slider;
- (void)spinChanged:(UISlider *)slider;
- (void)spinCommitted:(UISlider *)slider;
- (void)setStatusText:(NSString *)text;
- (void)updateReadout:(const Snapshot &)s;
- (void)refreshTick;
- (void)autoAimTick:(const Snapshot &)s now:(double)now;
- (void)captureTick;
- (void)screenshotTaken;
- (void)foregrounded;
#ifdef GAMETOOLS_DEBUG
- (void)buttonLongPressed:(UILongPressGestureRecognizer *)gr;
- (void)beginCalibration;
- (void)finishCalibration:(const CGPoint *)pts count:(int)n;
#endif
@end

@implementation GTOverlayWindow

- (UIView *)hitTest:(CGPoint)point withEvent:(UIEvent *)event {
    UIView *hit = [super hitTest:point withEvent:event];
    if (hit == nil || hit == self) return nil;
    UIView *root = self.rootViewController.view;
    if (root != nil && hit == root) return nil;
    return hit;
}

- (void)layoutSubviews {
    [super layoutSubviews];
    GTController *c = self.controller;
    if (c != nil) [c layoutOverlay];
}

@end

static BOOL GTIsCaptured(UIWindow *window) {
    BOOL captured = NO;
    if (window != nil) {
        UITraitCollection *tc = window.traitCollection;
        const SEL sel = NSSelectorFromString(@"sceneCaptureState");
        if (tc != nil && [tc respondsToSelector:sel]) {
            typedef NSInteger (*TraitCaptureFn)(id, SEL);
            // UITraitSceneCaptureStateActive == 2 means the scene is being captured.
            const NSInteger st = reinterpret_cast<TraitCaptureFn>(objc_msgSend)(tc, sel);
            if (st >= 2) captured = YES;
        }
    }
    UIScreen *screen = UIScreen.mainScreen;
    const SEL isCap = NSSelectorFromString(@"isCaptured");
    if (screen != nil && [screen respondsToSelector:isCap]) {
        typedef BOOL (*ScreenCaptureFn)(id, SEL);
        if (reinterpret_cast<ScreenCaptureFn>(objc_msgSend)(screen, isCap)) captured = YES;
    }
    return captured;
}

@implementation GTController

+ (instancetype)shared {
    static GTController *sShared = nil;
    if (sShared == nil) {
        sShared = [[GTController alloc] init];
    }
    return sShared;
}

- (void)beginInstall {
    if (_installed || _installTimer != nil) return;
    // Called from a dylib constructor, before UIApplicationMain is up. Only schedule the
    // retry loop here; the first timer tick runs on the main runloop after the app starts.
    _installDeadline = CACurrentMediaTime() + kInstallTimeoutSeconds;
    __weak GTController *weakSelf = self;
    _installTimer = [NSTimer timerWithTimeInterval:kInstallRetrySeconds
                                            repeats:YES
                                              block:^(NSTimer *t) {
                                                (void)t;
                                                GTController *strong = weakSelf;
                                                if (strong != nil) [strong installTick];
                                              }];
    _installTimer.tolerance = 0.02;
    [[NSRunLoop mainRunLoop] addTimer:_installTimer forMode:NSRunLoopCommonModes];
}

- (UIWindowScene *)findActiveScene {
    for (UIScene *scene in UIApplication.sharedApplication.connectedScenes) {
        if (![scene isKindOfClass:[UIWindowScene class]]) continue;
        UIWindowScene *ws = (UIWindowScene *)scene;
        if (ws.activationState == UISceneActivationStateForegroundActive) return ws;
    }
    return nil;
}

- (BOOL)tryInstall {
    if (_installed) return YES;
    UIWindowScene *ws = [self findActiveScene];
    if (ws == nil) return NO;
    [self installIntoScene:ws];
    return _installed;
}

- (void)installTick {
    if (_installed || CACurrentMediaTime() >= _installDeadline) {
        [_installTimer invalidate];
        _installTimer = nil;
        return;
    }
    if ([self tryInstall]) {
        [_installTimer invalidate];
        _installTimer = nil;
    }
}

- (void)installIntoScene:(UIWindowScene *)scene {
    _rootVC = [[UIViewController alloc] init];
    _rootVC.view.backgroundColor = [UIColor clearColor];
    _rootVC.view.opaque = NO;

    GTOverlayWindow *win = [[GTOverlayWindow alloc] initWithWindowScene:scene];
    win.controller = self;
    win.frame = scene.coordinateSpace.bounds;
    win.backgroundColor = [UIColor clearColor];
    win.opaque = NO;
    win.rootViewController = _rootVC;
    win.windowLevel = UIWindowLevelAlert - 1.0;
    win.hidden = NO;
    _window = win;

    UIView *root = _rootVC.view;
    root.frame = win.bounds;
    root.autoresizingMask = UIViewAutoresizingFlexibleWidth | UIViewAutoresizingFlexibleHeight;

    _drawView = [[GTDrawView alloc] initWithFrame:root.bounds];
    _drawView.autoresizingMask = UIViewAutoresizingFlexibleWidth | UIViewAutoresizingFlexibleHeight;
    [root addSubview:_drawView];

    _button = [UIButton buttonWithType:UIButtonTypeCustom];
    _button.frame = CGRectMake(0.0, 0.0, 48.0, 48.0);
    _button.backgroundColor = [UIColor colorWithWhite:0.05 alpha:0.72];
    _button.layer.cornerRadius = 24.0;
    _button.layer.borderWidth = 1.0;
    _button.layer.borderColor = [UIColor colorWithWhite:1.0 alpha:0.35].CGColor;
    [_button setTitle:@"8" forState:UIControlStateNormal];
    [_button setTitleColor:[UIColor colorWithWhite:1.0 alpha:0.9] forState:UIControlStateNormal];
    _button.titleLabel.font = [UIFont systemFontOfSize:20.0 weight:UIFontWeightBold];
    [_button addTarget:self action:@selector(buttonTapped:) forControlEvents:UIControlEventTouchUpInside];
    [_button addGestureRecognizer:[[UIPanGestureRecognizer alloc] initWithTarget:self action:@selector(buttonPanned:)]];
#ifdef GAMETOOLS_DEBUG
    UILongPressGestureRecognizer *press = [[UILongPressGestureRecognizer alloc] initWithTarget:self action:@selector(buttonLongPressed:)];
    press.minimumPressDuration = 1.2;
    [_button addGestureRecognizer:press];
#endif
    [root addSubview:_button];

    [self buildPanel];
    [root addSubview:_panel];
    _panel.hidden = YES;
    [self layoutOverlay];

    __weak GTController *weakSelf = self;
    _shotObserver = [[NSNotificationCenter defaultCenter]
        addObserverForName:UIApplicationUserDidTakeScreenshotNotification
                    object:nil
                     queue:[NSOperationQueue mainQueue]
                usingBlock:^(NSNotification *note) {
                  (void)note;
                  GTController *s = weakSelf;
                  if (s != nil) [s screenshotTaken];
                }];
    _fgObserver = [[NSNotificationCenter defaultCenter]
        addObserverForName:UIApplicationWillEnterForegroundNotification
                    object:nil
                     queue:[NSOperationQueue mainQueue]
                usingBlock:^(NSNotification *note) {
                  (void)note;
                  GTController *s = weakSelf;
                  if (s != nil) [s foregrounded];
                }];

    _refreshTimer = [NSTimer timerWithTimeInterval:kRefreshSeconds
                                           repeats:YES
                                             block:^(NSTimer *t) {
                                               (void)t;
                                               GTController *s = weakSelf;
                                               if (s != nil) [s refreshTick];
                                             }];
    _refreshTimer.tolerance = 0.004;
    [[NSRunLoop mainRunLoop] addTimer:_refreshTimer forMode:NSRunLoopCommonModes];

    _captureTimer = [NSTimer timerWithTimeInterval:kCapturePollSeconds
                                           repeats:YES
                                             block:^(NSTimer *t) {
                                               (void)t;
                                               GTController *s = weakSelf;
                                               if (s != nil) [s captureTick];
                                             }];
    _captureTimer.tolerance = 0.02;
    [[NSRunLoop mainRunLoop] addTimer:_captureTimer forMode:NSRunLoopCommonModes];

    _installed = YES;
}

- (void)buildPanel {
    GTPanelView *panel = [[GTPanelView alloc] initWithFrame:CGRectMake(0.0, 0.0, kPanelWidth, kPanelHeight)];
    panel.backgroundColor = [UIColor colorWithWhite:0.05 alpha:0.86];
    panel.layer.cornerRadius = 12.0;
    panel.layer.borderWidth = 1.0;
    panel.layer.borderColor = [UIColor colorWithWhite:1.0 alpha:0.22].CGColor;
    panel.clipsToBounds = YES;

    _readoutLabel = [[UILabel alloc] initWithFrame:CGRectMake(12.0, 6.0, kPanelWidth - 24.0, 15.0)];
    _readoutLabel.text = @"GameTools";
    _readoutLabel.font = [UIFont monospacedDigitSystemFontOfSize:11.0 weight:UIFontWeightSemibold];
    _readoutLabel.textColor = [UIColor colorWithWhite:1.0 alpha:0.85];
    [panel addSubview:_readoutLabel];

    NSArray<NSString *> *names = @[
        @"Aim Ray", @"Ghost Ball", @"Pocket Rings", @"Best Shot", @"Power / Spin", @"Auto-Aim (guard)"
    ];
    _switches = [NSMutableArray arrayWithCapacity:names.count];
    for (NSUInteger i = 0; i < names.count; ++i) {
        const CGFloat y = 22.0 + static_cast<CGFloat>(i) * 31.0;
        UILabel *lab = [[UILabel alloc] initWithFrame:CGRectMake(12.0, y + 7.0, 160.0, 16.0)];
        lab.text = names[i];
        lab.font = [UIFont systemFontOfSize:13.0];
        lab.textColor = [UIColor colorWithWhite:0.96 alpha:0.94];
        [panel addSubview:lab];
        UISwitch *sw = [[UISwitch alloc] initWithFrame:CGRectMake(kPanelWidth - 8.0 - 51.0, y, 51.0, 31.0)];
        sw.on = NO;
        sw.tag = static_cast<NSInteger>(i);
        sw.onTintColor = [UIColor colorWithRed:0.2 green:0.75 blue:0.45 alpha:1.0];
        [sw addTarget:self action:@selector(switchChanged:) forControlEvents:UIControlEventValueChanged];
        [panel addSubview:sw];
        [_switches addObject:sw];
    }

    UILabel *pLab = [[UILabel alloc] initWithFrame:CGRectMake(12.0, 216.0, 44.0, 16.0)];
    pLab.text = @"Power";
    pLab.font = [UIFont systemFontOfSize:12.0];
    pLab.textColor = [UIColor colorWithWhite:0.96 alpha:0.94];
    [panel addSubview:pLab];
    _powerSlider = [[UISlider alloc] initWithFrame:CGRectMake(56.0, 212.0, 136.0, 24.0)];
    _powerSlider.minimumValue = 0.0f;
    _powerSlider.maximumValue = 1.0f;
    _powerSlider.value = 0.0f;
    _powerSlider.continuous = YES;
    [_powerSlider addTarget:self action:@selector(powerChanged:) forControlEvents:UIControlEventValueChanged];
    [_powerSlider addTarget:self action:@selector(powerCommitted:) forControlEvents:UIControlEventTouchUpInside | UIControlEventTouchUpOutside | UIControlEventTouchCancel];
    [panel addSubview:_powerSlider];
    _powerValueLabel = [[UILabel alloc] initWithFrame:CGRectMake(194.0, 216.0, 48.0, 16.0)];
    _powerValueLabel.text = @"0%";
    _powerValueLabel.font = [UIFont monospacedDigitSystemFontOfSize:11.0 weight:UIFontWeightMedium];
    _powerValueLabel.textColor = [UIColor colorWithWhite:0.96 alpha:0.94];
    _powerValueLabel.textAlignment = NSTextAlignmentRight;
    [panel addSubview:_powerValueLabel];

    UILabel *xLab = [[UILabel alloc] initWithFrame:CGRectMake(12.0, 240.0, 44.0, 16.0)];
    xLab.text = @"Spin X";
    xLab.font = [UIFont systemFontOfSize:12.0];
    xLab.textColor = [UIColor colorWithWhite:0.96 alpha:0.94];
    [panel addSubview:xLab];
    _spinXSlider = [[UISlider alloc] initWithFrame:CGRectMake(56.0, 237.0, 136.0, 22.0)];
    _spinXSlider.minimumValue = -1.0f;
    _spinXSlider.maximumValue = 1.0f;
    _spinXSlider.value = 0.0f;
    [_spinXSlider addTarget:self action:@selector(spinChanged:) forControlEvents:UIControlEventValueChanged];
    [_spinXSlider addTarget:self action:@selector(spinCommitted:) forControlEvents:UIControlEventTouchUpInside | UIControlEventTouchUpOutside | UIControlEventTouchCancel];
    [panel addSubview:_spinXSlider];

    UILabel *yLab = [[UILabel alloc] initWithFrame:CGRectMake(12.0, 263.0, 44.0, 16.0)];
    yLab.text = @"Spin Y";
    yLab.font = [UIFont systemFontOfSize:12.0];
    yLab.textColor = [UIColor colorWithWhite:0.96 alpha:0.94];
    [panel addSubview:yLab];
    _spinYSlider = [[UISlider alloc] initWithFrame:CGRectMake(56.0, 260.0, 136.0, 22.0)];
    _spinYSlider.minimumValue = -1.0f;
    _spinYSlider.maximumValue = 1.0f;
    _spinYSlider.value = 0.0f;
    [_spinYSlider addTarget:self action:@selector(spinChanged:) forControlEvents:UIControlEventValueChanged];
    [_spinYSlider addTarget:self action:@selector(spinCommitted:) forControlEvents:UIControlEventTouchUpInside | UIControlEventTouchUpOutside | UIControlEventTouchCancel];
    [panel addSubview:_spinYSlider];
    _spinValueLabel = [[UILabel alloc] initWithFrame:CGRectMake(194.0, 251.0, 48.0, 16.0)];
    _spinValueLabel.text = @"+0.00,+0.00";
    _spinValueLabel.font = [UIFont monospacedDigitSystemFontOfSize:9.0 weight:UIFontWeightMedium];
    _spinValueLabel.textColor = [UIColor colorWithWhite:0.96 alpha:0.94];
    _spinValueLabel.textAlignment = NSTextAlignmentRight;
    _spinValueLabel.adjustsFontSizeToFitWidth = YES;
    [panel addSubview:_spinValueLabel];

    _statusLabel = [[UILabel alloc] initWithFrame:CGRectMake(12.0, 288.0, kPanelWidth - 24.0, 14.0)];
    _statusLabel.text = @"read-only";
    _statusLabel.font = [UIFont systemFontOfSize:10.0];
    _statusLabel.textColor = [UIColor colorWithWhite:0.85 alpha:0.75];
    [panel addSubview:_statusLabel];

    _panel = panel;
}

- (void)clampCenter:(CGPoint *)center {
    if (_window == nil || center == NULL) return;
    const CGRect b = _window.bounds;
    const UIEdgeInsets safe = _window.safeAreaInsets;
    const CGFloat r = 24.0;
    center->x = static_cast<CGFloat>(std::fmax(static_cast<double>(safe.left + r + 2.0),
                                               std::fmin(static_cast<double>(center->x), static_cast<double>(b.size.width - safe.right - r - 2.0))));
    center->y = static_cast<CGFloat>(std::fmax(static_cast<double>(safe.top + r + 2.0),
                                               std::fmin(static_cast<double>(center->y), static_cast<double>(b.size.height - safe.bottom - r - 2.0))));
}

- (void)layoutOverlay {
    if (_window == nil || _button == nil) return;
    const CGRect b = _window.bounds;
    const UIEdgeInsets safe = _window.safeAreaInsets;
    if (_buttonDragged) {
        CGPoint c = _button.center;
        [self clampCenter:&c];
        _button.center = c;
    } else {
        _button.center = CGPointMake(b.size.width - safe.right - 12.0 - 24.0, safe.top + 12.0 + 24.0);
    }
    // Panel dock side follows the button: button on the right -> panel on the left.
    if (_panel != nil) {
        CGFloat x;
        if (_button.center.x > b.size.width * 0.5) x = safe.left + 8.0;
        else x = b.size.width - safe.right - 8.0 - kPanelWidth;
        if (x < 4.0) x = 4.0;
        CGFloat y = safe.top + 8.0;
        if (y + kPanelHeight > b.size.height - 4.0) y = static_cast<CGFloat>(std::fmax(4.0, static_cast<double>(b.size.height) - 4.0 - kPanelHeight));
        _panel.frame = CGRectMake(static_cast<CGFloat>(std::round(x)), static_cast<CGFloat>(std::round(y)), kPanelWidth, kPanelHeight);
    }
    if (_drawView != nil && _window != nil) {
        _drawView.frame = _window.bounds;
    }
}

- (void)buttonTapped:(id)sender {
    (void)sender;
    if (_panel == nil) return;
    _panel.hidden = !_panel.hidden;
    if (!_panel.hidden) [self updateReadout:ProbeLatest()];
}

- (void)buttonPanned:(UIPanGestureRecognizer *)gr {
    if (_window == nil || _button == nil) return;
    const CGPoint t = [gr translationInView:_window];
    [gr setTranslation:CGPointZero inView:_window];
    CGPoint c = _button.center;
    c.x += t.x;
    c.y += t.y;
    [self clampCenter:&c];
    _button.center = c;
    if (gr.state == UIGestureRecognizerStateEnded || gr.state == UIGestureRecognizerStateCancelled) {
        _buttonDragged = YES;
        [self layoutOverlay];
    }
}

- (void)setStatusText:(NSString *)text {
    if (_statusLabel != nil) _statusLabel.text = text;
}

- (void)switchChanged:(UISwitch *)sw {
    const NSInteger idx = sw.tag;
    if (idx < 0 || idx >= GTFeatureCount) return;
    if (idx == GTFeatureAutoAim) {
        if (sw.isOn) {
            sw.on = NO; // remains off until the operator confirms
            [self confirmAutoAim];
        } else {
            gFeatureMask.fetch_and(~GTMaskForIndex(idx), std::memory_order_relaxed);
            [self setStatusText:@"auto-aim off"];
        }
        return;
    }
    if (sw.isOn) gFeatureMask.fetch_or(GTMaskForIndex(idx), std::memory_order_relaxed);
    else gFeatureMask.fetch_and(~GTMaskForIndex(idx), std::memory_order_relaxed);
    if (_drawView != nil) [_drawView setNeedsDisplay];
}

- (void)confirmAutoAim {
    if (_rootVC == nil || _rootVC.presentedViewController != nil) return;
    __weak GTController *weakSelf = self;
    UIAlertController *alert = [UIAlertController
        alertControllerWithTitle:@"Enable Auto-Aim?"
                         message:@"Writes the cue aim angle once per shot (VisualGuide+0x28) when settled on your turn. You still pull and release power. No auto-fire."
                  preferredStyle:UIAlertControllerStyleAlert];
    [alert addAction:[UIAlertAction actionWithTitle:@"Cancel" style:UIAlertActionStyleCancel handler:nil]];
    [alert addAction:[UIAlertAction actionWithTitle:@"Enable"
                                              style:UIAlertActionStyleDestructive
                                            handler:^(UIAlertAction *a) {
                                              (void)a;
                                              GTController *s = weakSelf;
                                              if (s != nil) [s autoAimConfirmed];
                                            }]];
    [_rootVC presentViewController:alert animated:YES completion:nil];
}

- (void)autoAimConfirmed {
    if (_switches != nil && _switches.count > static_cast<NSUInteger>(GTFeatureAutoAim)) {
        id item = [_switches objectAtIndex:static_cast<NSUInteger>(GTFeatureAutoAim)];
        if ([item isKindOfClass:[UISwitch class]]) {
            UISwitch *sw = (UISwitch *)item;
            sw.on = YES;
        }
    }
    gFeatureMask.fetch_or(GTMaskForIndex(GTFeatureAutoAim), std::memory_order_relaxed);
    _autoAimDone = NO;
    [self setStatusText:@"auto-aim armed"];
    if (_drawView != nil) [_drawView setNeedsDisplay];
}

- (void)powerChanged:(UISlider *)slider {
    (void)slider;
    _powerValueLabel.text = [NSString stringWithFormat:@"%.0f%%", static_cast<double>(_powerSlider.value) * 100.0];
}

- (void)powerCommitted:(UISlider *)slider {
    (void)slider;
    if (!GTFeatureOn(GTFeaturePowerSpin)) {
        [self setStatusText:@"power/spin toggle off"];
        return;
    }
    const Snapshot s = ProbeLatest();
    if (!ProbeIsMyTurn(s) || !ProbeIsSettled(s)) {
        [self setStatusText:@"power: not ready"];
        return;
    }
    const bool ok = ProbeSetPower(static_cast<double>(_powerSlider.value));
    [self setStatusText:ok ? @"power: set ok" : @"power: set failed"];
}

- (void)spinChanged:(UISlider *)slider {
    (void)slider;
    _spinValueLabel.text = [NSString stringWithFormat:@"%+.2f,%+.2f", static_cast<double>(_spinXSlider.value), static_cast<double>(_spinYSlider.value)];
}

- (void)spinCommitted:(UISlider *)slider {
    (void)slider;
    if (!GTFeatureOn(GTFeaturePowerSpin)) {
        [self setStatusText:@"power/spin toggle off"];
        return;
    }
    const Snapshot s = ProbeLatest();
    if (!ProbeIsMyTurn(s) || !ProbeIsSettled(s)) {
        [self setStatusText:@"spin: not ready"];
        return;
    }
    const bool ok = ProbeSetEnglish(static_cast<double>(_spinXSlider.value), static_cast<double>(_spinYSlider.value));
    [self setStatusText:ok ? @"spin: set ok" : @"spin: set failed"];
}

- (void)updateReadout:(const Snapshot &)s {
    if (_readoutLabel == nil) return;
    const double pwr = std::isfinite(s.cuePower) ? s.cuePower : 0.0;
    _readoutLabel.text = [NSString stringWithFormat:@"st%d mode%d  pwr%.0f%%  spin%+.2f,%+.2f", s.stateId, s.gameMode,
                                                    pwr * 100.0, s.spinX, s.spinY];
}

- (void)autoAimTick:(const Snapshot &)s now:(double)now {
    if (_autoAimDone && _autoAimGen == s.generation && _autoAimShot == s.shotId) return;
    _autoAimDone = YES;
    _autoAimGen = s.generation;
    _autoAimShot = s.shotId;
    const GTSolveState &sol = GTEnsureSolve(s, now);
    if (!sol.hasCue || sol.best.status != aim::Status::Ok) {
        [self setStatusText:@"auto-aim: no shot"];
        return;
    }
    const bool ok = ProbeWriteAimRad(sol.best.headingRad);
    [self setStatusText:ok ? @"auto-aim: wrote aim" : @"auto-aim: write failed"];
}

- (void)refreshTick {
    if (!_installed || _window == nil || _window.hidden) return;
    const Snapshot s = ProbeLatest();
    const double now = CACurrentMediaTime();
    const bool fresh = s.timestamp > 0.0 && (now - s.timestamp) <= kFreshnessSeconds && (s.timestamp - now) <= 0.5;
    const uint32_t mask = gFeatureMask.load(std::memory_order_relaxed);
    const bool drawable = fresh && ProbeIsMyTurn(s) && s.ballCount >= 2 && s.tableValid != 0;
    if (drawable && mask != 0u) {
        if ((mask & GTMaskForIndex(GTFeatureAutoAim)) != 0u && ProbeIsSettled(s)) {
            [self autoAimTick:s now:now];
        }
        if (_drawView != nil) [_drawView setNeedsDisplay];
        _wasDrawing = YES;
    } else if (_wasDrawing) {
        if (_drawView != nil) [_drawView setNeedsDisplay];
        _wasDrawing = NO;
    }
    if (_panel != nil && !_panel.hidden) [self updateReadout:s];
}

- (void)captureTick {
    if (!_installed || _window == nil) return;
    const BOOL hide = GTIsCaptured(_window) || CACurrentMediaTime() < _suppressUntil;
    _captureHidden = hide;
    if (_window.hidden != hide) {
        _window.hidden = hide;
        if (!hide && _drawView != nil) [_drawView setNeedsDisplay];
    }
}

- (void)screenshotTaken {
    _suppressUntil = CACurrentMediaTime() + kScreenshotSuppressSeconds;
    [self captureTick];
}

- (void)foregrounded {
    _suppressUntil = 0.0;
    [self captureTick];
    if (_drawView != nil) [_drawView setNeedsDisplay];
    if (_panel != nil && !_panel.hidden) [self updateReadout:ProbeLatest()];
}

#ifdef GAMETOOLS_DEBUG
- (void)buttonLongPressed:(UILongPressGestureRecognizer *)gr {
    if (gr.state == UIGestureRecognizerStateBegan) [self beginCalibration];
}

- (void)beginCalibration {
    if (_rootVC == nil || _calibView != nil) return;
    GTCalibView *cv = [[GTCalibView alloc] initWithFrame:_rootVC.view.bounds];
    cv.autoresizingMask = UIViewAutoresizingFlexibleWidth | UIViewAutoresizingFlexibleHeight;
    cv.backgroundColor = [UIColor clearColor];
    cv.opaque = NO;
    __weak GTController *weakSelf = self;
    cv->_onComplete = ^(const CGPoint *pts, int n) {
      GTController *s = weakSelf;
      if (s != nil) [s finishCalibration:pts count:n];
    };
    _calibView = cv;
    [_rootVC.view addSubview:cv];
}

- (void)finishCalibration:(const CGPoint *)pts count:(int)n {
    GTAffine fit{};
    const bool ok = (n == aim::kPocketCount) && GTFitAffine(pts, n, &fit);
    if (ok) {
        char key[64];
        GTScreenKey(key, sizeof(key), _window);
        const int slot = gRuntimeCalibCount < kRuntimeCalibMax ? gRuntimeCalibCount : 0;
        GTCalibEntry &e = gRuntimeCalib[slot];
        std::memset(&e, 0, sizeof(e));
        std::snprintf(e.key, sizeof(e.key), "%s", key);
        e.m = fit;
        if (gRuntimeCalibCount < kRuntimeCalibMax) ++gRuntimeCalibCount;
        [self setStatusText:@"calibration saved"];
    } else {
        [self setStatusText:@"calibration failed"];
    }
    [_calibView removeFromSuperview];
    _calibView = nil;
    if (_drawView != nil) [_drawView setNeedsDisplay];
}
#endif

@end

void OverlayStart(void) {
    if (!fence_ok()) return;
    if (![NSThread isMainThread]) {
        dispatch_async(dispatch_get_main_queue(), ^{
          OverlayStart();
        });
        return;
    }
    static bool started = false;
    if (started) return;
    started = true;
    [[GTController shared] beginInstall];
}

__attribute__((constructor)) static void OverlayCtor(void) {
    OverlayStart();
}
