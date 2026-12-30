#pragma once

// Pure aim geometry for 8 Ball Pool style tables (header-only, C++20, host-testable).
// Coordinates: playing area 254 x 127 units, origin top-left, x right, y down.
// Angles: 0 = +x, positive toward +y. Ball centres stay inside [R, w-R] x [R, h-R].
// Same rules/constants as tracka/CONTRACT.md. No exceptions, no I/O, no allocation
// beyond std::vector.

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <limits>
#include <numbers>
#include <set>
#include <vector>

namespace aim {

struct Vec2 { double x, y; };

struct BallInfo {
    int number;
    Vec2 pos;
    Vec2 vel;
    double radius;
    int state;
    int classification;
};

struct TableGeom {
    double w = 254.0, h = 127.0, ballRadius = 3.800475, pocketRadius = 8.0;
};

constexpr double kRestitution = 0.79;
constexpr double kPi = 3.14159265358979323846;
constexpr int kPocketCount = 6;

// Order: TL, TM, TR, BL, BM, BR.
inline constexpr Vec2 kPockets[kPocketCount] = {
    {0.0, 0.0},      // 0 TL
    {127.0, 0.0},    // 1 TM
    {254.0, 0.0},    // 2 TR
    {0.0, 127.0},    // 3 BL
    {127.0, 127.0},  // 4 BM
    {254.0, 127.0},  // 5 BR
};

constexpr double kDefaultMaxCutDeg = 80.0;
constexpr double kBlockRadiusFactor = 0.98;  // shrink swept corridor against float jitter
constexpr double kBankScoreScale = 0.75;     // banks always rank below an equal direct shot
constexpr float kMinPowerHint = 0.05f;

enum class Status {
    Ok,
    NoCue,
    NoTarget,
    CutNotForward,
    CutTooSteep,
    CuePathBlocked,
    ObjectPathBlocked,
    GhostOutside,
    ScratchRisk,
    NoSolution,
};

struct ShotSolution {
    Status status = Status::NoSolution;
    int target = -1;        // ball number
    int pocketIndex = -1;   // index into kPockets
    double headingRad = 0;  // cue travel heading (radians, atan2(y, x))
    double cutDeg = 0;
    float powerHint = 0;
    Vec2 ghost{0.0, 0.0};
    double score = 0;       // 0..1
    const char* Reason() const;  // "" for Ok, else refusal key
};

inline const char* StatusKey(Status s) {
    switch (s) {
        case Status::Ok: return "ok";
        case Status::NoCue: return "cue_not_found";
        case Status::NoTarget: return "target_not_found";
        case Status::CutNotForward: return "cut_not_forward";
        case Status::CutTooSteep: return "cut_too_steep";
        case Status::CuePathBlocked: return "cue_path_blocked";
        case Status::ObjectPathBlocked: return "object_path_blocked";
        case Status::GhostOutside: return "ghost_outside_table";
        case Status::ScratchRisk: return "scratch_risk";
        case Status::NoSolution: return "no_solution";
    }
    return "no_solution";
}

inline const char* ShotSolution::Reason() const {
    return status == Status::Ok ? "" : StatusKey(status);
}

namespace detail {

constexpr double kEps = 1e-9;
constexpr double kBoundTol = 1e-7;
constexpr double kSamePointTol = 1e-6;

inline bool finite(double v) { return std::isfinite(v); }
inline bool finite(Vec2 v) { return std::isfinite(v.x) && std::isfinite(v.y); }
inline Vec2 add(Vec2 a, Vec2 b) { return {a.x + b.x, a.y + b.y}; }
inline Vec2 sub(Vec2 a, Vec2 b) { return {a.x - b.x, a.y - b.y}; }
inline Vec2 mul(Vec2 a, double s) { return {a.x * s, a.y * s}; }
inline double dot(Vec2 a, Vec2 b) { return a.x * b.x + a.y * b.y; }
inline double cross(Vec2 a, Vec2 b) { return a.x * b.y - a.y * b.x; }
inline double len2(Vec2 a) { return dot(a, a); }
inline double len(Vec2 a) { return std::sqrt(len2(a)); }
inline double dist(Vec2 a, Vec2 b) { return len(sub(a, b)); }
inline double clampd(double v, double lo, double hi) { return v < lo ? lo : (v > hi ? hi : v); }
inline double clamp01(double v) { return clampd(v, 0.0, 1.0); }

inline Vec2 normalize(Vec2 a) {
    const double l = len(a);
    return l > kEps ? mul(a, 1.0 / l) : Vec2{0.0, 0.0};
}

inline bool samePoint(Vec2 a, Vec2 b) { return dist(a, b) <= kSamePointTol; }

// First object-ball centre position within pocketRadius of the pocket while travelling
// along dirToPocket, clamped into the centre box (pocket mouths sit on the cushion line).
inline Vec2 potPoint(const TableGeom& g, Vec2 pocket, Vec2 dirToPocket) {
    const double x = clampd(pocket.x - dirToPocket.x * g.pocketRadius, g.ballRadius, g.w - g.ballRadius);
    const double y = clampd(pocket.y - dirToPocket.y * g.pocketRadius, g.ballRadius, g.h - g.ballRadius);
    return {x, y};
}

// Cue heading toward the ghost spot; a cue already sitting on the ghost spot is a
// dead straight push along objDir.
inline Vec2 headingToGhost(Vec2 cue, Vec2 ghost, Vec2 objDir) {
    const Vec2 toGhost = sub(ghost, cue);
    if (len(toGhost) <= kEps) return objDir;
    return normalize(toGhost);
}

inline bool inBounds(const TableGeom& g, Vec2 p) {
    return finite(p) && p.x >= g.ballRadius - kBoundTol && p.x <= g.w - g.ballRadius + kBoundTol &&
           p.y >= g.ballRadius - kBoundTol && p.y <= g.h - g.ballRadius + kBoundTol;
}

inline double ballRadiusOf(const BallInfo& b, const TableGeom& g) {
    return (std::isfinite(b.radius) && b.radius > 0.0) ? b.radius : g.ballRadius;
}

inline ShotSolution fail(Status s) {
    ShotSolution r;
    r.status = s;
    return r;
}

inline double cutDegFromDirs(Vec2 cueDir, Vec2 objDir) {
    const double c = clampd(dot(cueDir, objDir), -1.0, 1.0);
    return std::acos(c) * (180.0 / kPi);
}

// Distance from p to segment ab.
inline double pointSegmentDist(Vec2 p, Vec2 a, Vec2 b) {
    const Vec2 ab = sub(b, a);
    const double l2 = len2(ab);
    if (l2 <= kEps * kEps) return dist(p, a);
    const double t = clampd(dot(sub(p, a), ab) / l2, 0.0, 1.0);
    return dist(p, add(a, mul(ab, t)));
}

// Swept corridor: true when any ball other than the cue and the target comes within
// (R + r_blk) * 0.98 of segment ab. Cue and target are identified by position/number.
inline bool segmentBlocked(const TableGeom& g, Vec2 a, Vec2 b, const std::vector<BallInfo>& balls,
                           Vec2 cue, Vec2 target) {
    for (const BallInfo& blk : balls) {
        if (!finite(blk.pos)) continue;
        if (blk.number == 0) continue;
        if (samePoint(blk.pos, cue) || samePoint(blk.pos, target)) continue;
        const double rr = g.ballRadius + ballRadiusOf(blk, g);
        if (pointSegmentDist(blk.pos, a, b) < rr * kBlockRadiusFactor) return true;
    }
    return false;
}

// Cue's post-contact tangent ray: scratch when it passes within pocketRadius of a pocket.
inline bool scratchRisk(Vec2 ghost, Vec2 tangent, double pocketRadius) {
    const double tl = len(tangent);
    if (tl <= 1e-6) return false;
    const Vec2 d = mul(tangent, 1.0 / tl);
    for (int i = 0; i < kPocketCount; ++i) {
        const Vec2 v = sub(kPockets[i], ghost);
        const double t = dot(v, d);
        if (t <= 0.0) continue;
        if (std::fabs(cross(v, d)) <= pocketRadius) return true;
    }
    return false;
}

inline double baseScore(double cutDeg, double maxCutDeg) {
    return maxCutDeg > 0.0 ? clamp01(1.0 - cutDeg / maxCutDeg) : (cutDeg <= 0.0 ? 1.0 : 0.0);
}

inline double distanceScore(const TableGeom& g, double cueDist, double objDist) {
    const double diag = std::sqrt(g.w * g.w + g.h * g.h);
    if (!(diag > 0.0)) return 1.0;
    return 1.0 - clamp01((cueDist + objDist) / diag);
}

inline float powerHintFor(const TableGeom& g, double cueDist, double objDist) {
    const double diag = std::sqrt(g.w * g.w + g.h * g.h);
    if (!(diag > 0.0)) return kMinPowerHint;
    const double v = static_cast<double>(kMinPowerHint) + 1.45 * (cueDist + objDist) / diag;
    return static_cast<float>(clampd(v, static_cast<double>(kMinPowerHint), 1.0));
}

// Mirror a pocket across the cushion line the ball centre bounces on.
// rail: 0 = left (x = R), 1 = right (x = w-R), 2 = top (y = R), 3 = bottom (y = h-R).
inline Vec2 mirrorPoint(Vec2 p, int rail, const TableGeom& g) {
    const double r = g.ballRadius;
    switch (rail) {
        case 0: return {2.0 * r - p.x, p.y};
        case 1: return {2.0 * (g.w - r) - p.x, p.y};
        case 2: return {p.x, 2.0 * r - p.y};
        default: return {p.x, 2.0 * (g.h - r) - p.y};
    }
}

// Intersection of segment target->mirror(pocket) with the selected cushion line.
// Rejects intersections outside the rail segment or within a pocket mouth.
inline bool bankBounce(Vec2 target, Vec2 pocket, int rail, const TableGeom& g, Vec2& bounceOut) {
    const double r = g.ballRadius;
    const Vec2 m = mirrorPoint(pocket, rail, g);
    const Vec2 d = sub(m, target);
    double t = 0.0;
    if (rail == 0 || rail == 1) {
        if (std::fabs(d.x) <= kEps) return false;
        const double xb = (rail == 0) ? r : (g.w - r);
        t = (xb - target.x) / d.x;
    } else {
        if (std::fabs(d.y) <= kEps) return false;
        const double yb = (rail == 2) ? r : (g.h - r);
        t = (yb - target.y) / d.y;
    }
    if (!(t > kEps && t < 1.0 - kEps)) return false;
    const Vec2 b = add(target, mul(d, t));
    if (!inBounds(g, b)) return false;
    for (int i = 0; i < kPocketCount; ++i) {
        if (dist(b, kPockets[i]) < g.pocketRadius) return false;
    }
    bounceOut = b;
    return true;
}

}  // namespace detail

// Direct pot: cue -> ghost -> target -> pocket. walls: none.
inline ShotSolution SolveDirect(const TableGeom&, Vec2 cue, Vec2 target, int pocketIndex,
                                const std::vector<BallInfo>& balls);

// One-rail bank: object ball bounces once off a cushion, then drops in pocketIndex.
// rails < 1 behaves as SolveDirect; rails == 1 mirrors the pocket across each of the
// four cushions; rails > 1 returns NoSolution (not modelled).
inline ShotSolution SolveBank(const TableGeom&, Vec2 cue, Vec2 target, int pocketIndex, int rails,
                              const std::vector<BallInfo>& balls);

// Best shot over legal target numbers: direct first, then 1-rail banks. Banks are scored
// with kBankScoreScale so a direct shot wins ties. Empty legal / no matching ball -> NoTarget.
inline ShotSolution SolveBest(const TableGeom&, Vec2 cue, const std::vector<BallInfo>& balls,
                              const std::set<int>& legal, double maxCutDeg = 80.0);

// Polyline of cue-ball centres starting at cue. Direction is the velocity of the cue ball
// (BallInfo.number == 0); if absent/zero, returns {cue}. Reflects off the centre bounds
// [R, w-R] x [R, h-R] up to maxRails times; each reflection scales the cushion-normal
// component by kRestitution (0.79) and renormalises (same rule as tracka aim_ray);
// after the last reflection the ray runs on to the next ball contact (contact point added)
// or the next cushion (last point). maxRails = 0 runs straight to the first cushion/ball.
inline std::vector<Vec2> AimRay(const TableGeom&, Vec2 cue, const std::vector<BallInfo>& balls,
                                int maxRails = 2);

namespace detail {

inline int findTargetNumber(const std::vector<BallInfo>& balls, Vec2 target) {
    for (const BallInfo& b : balls) {
        if (b.number == 0 || !finite(b.pos)) continue;
        if (samePoint(b.pos, target)) return b.number;
    }
    return -1;
}

inline ShotSolution solveDirectImpl(const TableGeom& g, Vec2 cue, Vec2 target, int targetNumber, int pocketIndex,
                                    const std::vector<BallInfo>& balls, double maxCutDeg) {
    const double r = g.ballRadius;
    if (pocketIndex < 0 || pocketIndex >= kPocketCount) return fail(Status::NoSolution);
    if (!finite(cue) || !inBounds(g, cue)) return fail(Status::NoCue);
    if (!finite(target) || !inBounds(g, target) || samePoint(cue, target)) return fail(Status::NoTarget);

    const Vec2 pocket = kPockets[pocketIndex];
    const Vec2 objDir = normalize(sub(pocket, target));
    if (len2(objDir) == 0.0) return fail(Status::NoTarget);

    // Ghost ball: cue centre at contact, 2R behind target along the object travel line.
    const Vec2 ghost = sub(target, mul(objDir, 2.0 * r));
    if (!inBounds(g, ghost)) return fail(Status::GhostOutside);

    const Vec2 cueDir = headingToGhost(cue, ghost, objDir);
    const double forward = dot(cueDir, objDir);
    if (forward <= 1e-9) return fail(Status::CutNotForward);
    const double cutDeg = cutDegFromDirs(cueDir, objDir);
    if (cutDeg > maxCutDeg + 1e-9) return fail(Status::CutTooSteep);

    if (segmentBlocked(g, cue, ghost, balls, cue, target)) return fail(Status::CuePathBlocked);
    const Vec2 pot = potPoint(g, pocket, objDir);
    if (segmentBlocked(g, target, pot, balls, cue, target)) return fail(Status::ObjectPathBlocked);

    const Vec2 tangent = sub(cueDir, mul(objDir, forward));
    if (scratchRisk(ghost, tangent, g.pocketRadius)) return fail(Status::ScratchRisk);

    const double cueDist = dist(cue, ghost);
    const double objDist = dist(target, pot);
    ShotSolution out;
    out.status = Status::Ok;
    out.target = targetNumber;
    out.pocketIndex = pocketIndex;
    out.headingRad = std::atan2(cueDir.y, cueDir.x);
    out.cutDeg = cutDeg;
    out.ghost = ghost;
    out.powerHint = powerHintFor(g, cueDist, objDist);
    out.score = clamp01(0.75 * baseScore(cutDeg, maxCutDeg) + 0.25 * distanceScore(g, cueDist, objDist));
    return out;
}

inline ShotSolution solveBankImpl(const TableGeom& g, Vec2 cue, Vec2 target, int targetNumber, int pocketIndex,
                                  int rails, const std::vector<BallInfo>& balls, double maxCutDeg) {
    if (rails <= 0) return solveDirectImpl(g, cue, target, targetNumber, pocketIndex, balls, maxCutDeg);
    if (rails != 1) return fail(Status::NoSolution);

    const double r = g.ballRadius;
    if (pocketIndex < 0 || pocketIndex >= kPocketCount) return fail(Status::NoSolution);
    if (!finite(cue) || !inBounds(g, cue)) return fail(Status::NoCue);
    if (!finite(target) || !inBounds(g, target) || samePoint(cue, target)) return fail(Status::NoTarget);

    const Vec2 pocket = kPockets[pocketIndex];
    Status firstFail = Status::NoSolution;
    for (int rail = 0; rail < 4; ++rail) {
        Vec2 bounce;
        if (!bankBounce(target, pocket, rail, g, bounce)) continue;

        const Vec2 objDir = normalize(sub(bounce, target));
        if (len2(objDir) == 0.0) continue;
        const Vec2 ghost = sub(target, mul(objDir, 2.0 * r));

        Status s = Status::Ok;
        Vec2 cueDir{0.0, 0.0};
        double forward = 0.0;
        double cutDeg = 0.0;
        if (!inBounds(g, ghost)) {
            s = Status::GhostOutside;
        } else {
            cueDir = headingToGhost(cue, ghost, objDir);
            forward = dot(cueDir, objDir);
            if (forward <= 1e-9) {
                s = Status::CutNotForward;
            } else {
                cutDeg = cutDegFromDirs(cueDir, objDir);
                const Vec2 pot = potPoint(g, pocket, normalize(sub(pocket, bounce)));
                if (cutDeg > maxCutDeg + 1e-9) {
                    s = Status::CutTooSteep;
                } else if (segmentBlocked(g, cue, ghost, balls, cue, target)) {
                    s = Status::CuePathBlocked;
                } else if (segmentBlocked(g, target, bounce, balls, cue, target) ||
                           segmentBlocked(g, bounce, pot, balls, cue, target)) {
                    s = Status::ObjectPathBlocked;
                } else if (scratchRisk(ghost, sub(cueDir, mul(objDir, forward)), g.pocketRadius)) {
                    s = Status::ScratchRisk;
                }
            }
        }
        if (s != Status::Ok) {
            if (firstFail == Status::NoSolution) firstFail = s;
            continue;
        }

        const double cueDist = dist(cue, ghost);
        const double objDist = dist(target, bounce) + dist(bounce, potPoint(g, pocket, normalize(sub(pocket, bounce))));
        ShotSolution out;
        out.status = Status::Ok;
        out.target = targetNumber;
        out.pocketIndex = pocketIndex;
        out.headingRad = std::atan2(cueDir.y, cueDir.x);
        out.cutDeg = cutDeg;
        out.ghost = ghost;
        out.powerHint = powerHintFor(g, cueDist, objDist);
        out.score = clamp01(kBankScoreScale * (0.75 * baseScore(cutDeg, maxCutDeg) +
                                               0.25 * distanceScore(g, cueDist, objDist)));
        return out;
    }
    return fail(firstFail);
}

}  // namespace detail

inline ShotSolution SolveDirect(const TableGeom& g, Vec2 cue, Vec2 target, int pocketIndex,
                                const std::vector<BallInfo>& balls) {
    const int targetNumber = detail::findTargetNumber(balls, target);
    return detail::solveDirectImpl(g, cue, target, targetNumber, pocketIndex, balls, kDefaultMaxCutDeg);
}

inline ShotSolution SolveBank(const TableGeom& g, Vec2 cue, Vec2 target, int pocketIndex, int rails,
                              const std::vector<BallInfo>& balls) {
    const int targetNumber = detail::findTargetNumber(balls, target);
    return detail::solveBankImpl(g, cue, target, targetNumber, pocketIndex, rails, balls, kDefaultMaxCutDeg);
}

inline ShotSolution SolveBest(const TableGeom& g, Vec2 cue, const std::vector<BallInfo>& balls,
                              const std::set<int>& legal, double maxCutDeg) {
    if (!detail::finite(cue) || !detail::inBounds(g, cue)) return detail::fail(Status::NoCue);
    const double cutLimit = maxCutDeg > 0.0 ? maxCutDeg : 0.0;

    bool have = false;
    bool anyLegal = false;
    ShotSolution best;
    std::set<int> seen;
    for (const BallInfo& b : balls) {
        if (!detail::finite(b.pos)) continue;
        if (b.number == 0) continue;
        if (legal.find(b.number) == legal.end()) continue;
        if (!seen.insert(b.number).second) continue;
        anyLegal = true;
        if (detail::samePoint(b.pos, cue) || !detail::inBounds(g, b.pos)) continue;

        for (int p = 0; p < kPocketCount; ++p) {
            const ShotSolution direct =
                detail::solveDirectImpl(g, cue, b.pos, b.number, p, balls, cutLimit);
            const ShotSolution bank =
                detail::solveBankImpl(g, cue, b.pos, b.number, p, 1, balls, cutLimit);
            const ShotSolution candidates[2] = {direct, bank};
            for (const ShotSolution& cand : candidates) {
                if (cand.status != Status::Ok) continue;
                bool better = !have;
                if (have) {
                    constexpr double kTie = 1e-12;
                    if (cand.score > best.score + kTie) {
                        better = true;
                    } else if (std::fabs(cand.score - best.score) <= kTie) {
                        // Deterministic tie-break: lower target number, lower pocket index,
                        // then lower heading.
                        if (cand.target != best.target) {
                            better = cand.target < best.target;
                        } else if (cand.pocketIndex != best.pocketIndex) {
                            better = cand.pocketIndex < best.pocketIndex;
                        } else {
                            better = cand.headingRad < best.headingRad;
                        }
                    }
                }
                if (better) {
                    best = cand;
                    have = true;
                }
            }
        }
    }
    if (!have) return detail::fail(anyLegal ? Status::NoSolution : Status::NoTarget);
    return best;
}

inline std::vector<Vec2> AimRay(const TableGeom& g, Vec2 cue, const std::vector<BallInfo>& balls, int maxRails) {
    std::vector<Vec2> pts;
    const int maxBounces = std::max(0, maxRails);
    if (!detail::finite(cue)) return pts;
    pts.reserve(static_cast<size_t>(maxBounces) + 3u);
    pts.push_back(cue);

    // Initial direction: velocity of the cue ball entry, else of a ball sitting on cue.
    Vec2 dir{0.0, 0.0};
    for (const BallInfo& b : balls) {
        if (b.number != 0 || !detail::finite(b.vel)) continue;
        dir = detail::normalize(b.vel);
        if (detail::len2(dir) > 0.0) break;
    }
    if (detail::len2(dir) == 0.0) {
        for (const BallInfo& b : balls) {
            if (!detail::finite(b.pos) || !detail::finite(b.vel)) continue;
            if (!detail::samePoint(b.pos, cue)) continue;
            dir = detail::normalize(b.vel);
            if (detail::len2(dir) > 0.0) break;
        }
    }
    if (detail::len2(dir) == 0.0) return pts;

    using detail::add;
    using detail::dot;
    using detail::len2;
    using detail::mul;
    using detail::samePoint;
    using detail::sub;

    const double r = g.ballRadius;
    Vec2 p = cue;
    Vec2 d = dir;
    int lanes = 0;
    for (int iter = 0; iter < maxBounces + 2; ++iter) {
        // Nearest ball contact along the ray.
        double tBall = std::numeric_limits<double>::infinity();
        for (const BallInfo& b : balls) {
            if (!detail::finite(b.pos) || b.number == 0) continue;
            const double rr = r + detail::ballRadiusOf(b, g);
            const Vec2 f = sub(p, b.pos);
            const double cq = dot(f, f) - rr * rr;
            if (cq < 0.0) continue;  // origin already touching/inside this ball
            const double bq = dot(f, d);
            const double disc = bq * bq - cq;
            if (disc < 0.0) continue;
            const double t = -bq - std::sqrt(disc);
            if (t > detail::kEps && t < tBall) tBall = t;
        }

        // Nearest cushion (ball-centre bounds box).
        double tWall = std::numeric_limits<double>::infinity();
        int wallAxis = -1;
        if (d.x > detail::kEps) {
            const double t = (g.w - r - p.x) / d.x;
            if (t < tWall) { tWall = t; wallAxis = 0; }
        } else if (d.x < -detail::kEps) {
            const double t = (r - p.x) / d.x;
            if (t < tWall) { tWall = t; wallAxis = 0; }
        }
        if (d.y > detail::kEps) {
            const double t = (g.h - r - p.y) / d.y;
            if (t < tWall) { tWall = t; wallAxis = 1; }
        } else if (d.y < -detail::kEps) {
            const double t = (r - p.y) / d.y;
            if (t < tWall) { tWall = t; wallAxis = 1; }
        }
        if (tWall < 0.0) tWall = 0.0;

        if (tBall <= tWall) {
            pts.push_back(add(p, mul(d, tBall)));
            return pts;
        }
        if (wallAxis < 0 || !std::isfinite(tWall)) return pts;

        const Vec2 hit = add(p, mul(d, tWall));
        if (tWall > detail::kEps || pts.empty() || !samePoint(hit, pts.back())) pts.push_back(hit);
        if (lanes >= maxBounces) return pts;
        // Cushion reflection: normal component scaled by kRestitution, then renormalised.
        if (wallAxis == 0) {
            d = Vec2{-d.x * kRestitution, d.y};
        } else {
            d = Vec2{d.x, -d.y * kRestitution};
        }
        d = detail::normalize(d);
        if (detail::len2(d) == 0.0) return pts;
        p = hit;
        ++lanes;
    }
    return pts;
}

}  // namespace aim
