// Self-contained test runner for dylib/include/AimGeometry.h and Offsets.h.
// No framework: prints PASS/FAIL lines, exits nonzero on any failure.
#include "AimGeometry.h"
#include "Offsets.h"

#include <cmath>
#include <cstdio>
#include <set>
#include <string>
#include <vector>

namespace {

int g_pass = 0;
int g_fail = 0;

void check(bool ok, const char* label, int line) {
    if (ok) {
        ++g_pass;
        std::printf("PASS %s (line %d)\n", label, line);
    } else {
        ++g_fail;
        std::printf("FAIL %s (line %d)\n", label, line);
    }
}

#define CHECK(cond, label) check((cond), (label), __LINE__)

constexpr double kR = 3.800475;
const aim::TableGeom kG;

aim::BallInfo ball(int number, double x, double y, double vx = 0.0, double vy = 0.0) {
    return aim::BallInfo{number, {x, y}, {vx, vy}, kR, 0, 0};
}

bool near(double a, double b, double eps = 1e-6) { return std::fabs(a - b) <= eps; }

bool nearPt(aim::Vec2 a, aim::Vec2 b, double eps = 1e-6) {
    return near(a.x, b.x, eps) && near(a.y, b.y, eps);
}

bool headingIs(const aim::ShotSolution& s, aim::Vec2 dir, double eps = 1e-6) {
    const double l = std::sqrt(dir.x * dir.x + dir.y * dir.y);
    if (l <= 0.0) return false;
    return near(std::cos(s.headingRad), dir.x / l, eps) && near(std::sin(s.headingRad), dir.y / l, eps);
}

aim::Vec2 norm(aim::Vec2 v) {
    const double l = std::sqrt(v.x * v.x + v.y * v.y);
    return {v.x / l, v.y / l};
}

aim::Vec2 sub(aim::Vec2 a, aim::Vec2 b) { return {a.x - b.x, a.y - b.y}; }
aim::Vec2 add(aim::Vec2 a, aim::Vec2 b) { return {a.x + b.x, a.y + b.y}; }
aim::Vec2 mul(aim::Vec2 a, double s) { return {a.x * s, a.y * s}; }
double dot(aim::Vec2 a, aim::Vec2 b) { return a.x * b.x + a.y * b.y; }
double crossv(aim::Vec2 a, aim::Vec2 b) { return a.x * b.y - a.y * b.x; }

// Independent point-to-ray distance for validating scratch geometry.
double pointRayDist(aim::Vec2 p, aim::Vec2 origin, aim::Vec2 dirUnit) {
    const aim::Vec2 v = sub(p, origin);
    const double t = dot(v, dirUnit);
    if (t <= 0.0) return 1e9;
    return std::fabs(crossv(v, dirUnit));
}

// ---------------------------------------------------------------------------

void testConstants() {
    CHECK(aim::kPocketCount == 6, "constants: kPocketCount == 6");
    CHECK(near(aim::kPockets[0].x, 0.0) && near(aim::kPockets[0].y, 0.0), "constants: TL pocket at (0,0)");
    CHECK(near(aim::kPockets[1].x, 127.0) && near(aim::kPockets[1].y, 0.0), "constants: TM pocket at (127,0)");
    CHECK(near(aim::kPockets[2].x, 254.0) && near(aim::kPockets[2].y, 0.0), "constants: TR pocket at (254,0)");
    CHECK(near(aim::kPockets[3].x, 0.0) && near(aim::kPockets[3].y, 127.0), "constants: BL pocket at (0,127)");
    CHECK(near(aim::kPockets[4].x, 127.0) && near(aim::kPockets[4].y, 127.0), "constants: BM pocket at (127,127)");
    CHECK(near(aim::kPockets[5].x, 254.0) && near(aim::kPockets[5].y, 127.0), "constants: BR pocket at (254,127)");
    CHECK(near(kG.w, 254.0) && near(kG.h, 127.0) && near(kG.ballRadius, kR) && near(kG.pocketRadius, 8.0),
          "constants: table geometry defaults");
    CHECK(near(aim::kRestitution, 0.79), "constants: restitution 0.79");
}

void testStraightPot() {
    // Cue (20,20), target 8 at (67,67), pocket BM (127,127): dead straight along the diagonal.
    const aim::Vec2 cue{20.0, 20.0};
    const aim::Vec2 target{67.0, 67.0};
    const std::vector<aim::BallInfo> balls = {ball(0, cue.x, cue.y), ball(8, target.x, target.y)};
    const aim::ShotSolution s = aim::SolveDirect(kG, cue, target, 4, balls);
    const aim::Vec2 expectedGhost = {67.0 - 2.0 * kR * 0.7071067811865476, 67.0 - 2.0 * kR * 0.7071067811865476};
    CHECK(s.status == aim::Status::Ok, "straight pot: status Ok");
    CHECK(s.Reason()[0] == '\0', "straight pot: Reason() empty for Ok");
    CHECK(s.target == 8 && s.pocketIndex == 4, "straight pot: target 8 into pocket BM");
    CHECK(near(s.cutDeg, 0.0, 1e-6), "straight pot: cut angle 0");
    CHECK(headingIs(s, {1.0, 1.0}), "straight pot: heading equals vector cue->ghost");
    CHECK(nearPt(s.ghost, expectedGhost), "straight pot: ghost at target - 2R*dir");
    CHECK(s.score > 0.8 && s.score <= 1.0, "straight pot: score in (0.8, 1]");
    CHECK(s.powerHint > 0.0f && s.powerHint <= 1.0f, "straight pot: powerHint in (0, 1]");
}

void testCutPot() {
    // Target (127,60) into TM (127,0): object dir is (0,-1). Cue at (97, 97.60095) gives a 45 deg cut.
    const aim::Vec2 cue{97.0, 60.0 + 2.0 * kR + 30.0};
    const aim::Vec2 target{127.0, 60.0};
    const std::vector<aim::BallInfo> balls = {ball(0, cue.x, cue.y), ball(9, target.x, target.y)};
    const aim::ShotSolution s = aim::SolveDirect(kG, cue, target, 1, balls);
    CHECK(s.status == aim::Status::Ok, "cut pot: status Ok");
    CHECK(near(s.cutDeg, 45.0, 1e-5), "cut pot: cut angle is 45 deg");
    CHECK(nearPt(s.ghost, {127.0, 60.0 + 2.0 * kR}), "cut pot: ghost directly behind target along -objDir");
    CHECK(headingIs(s, {1.0, -1.0}), "cut pot: heading points at ghost (45 deg up-right)");
    CHECK(dot({std::cos(s.headingRad), std::sin(s.headingRad)}, {0.0, -1.0}) > 0.0,
          "cut pot: cue heading has positive component toward pocket");
    CHECK(s.target == 9 && s.pocketIndex == 1, "cut pot: target 9, pocket TM");
}

void testCutNotForward() {
    const std::vector<aim::BallInfo> balls = {ball(0, 127.0, 40.0), ball(9, 127.0, 60.0)};
    const aim::ShotSolution behind = aim::SolveDirect(kG, {127.0, 40.0}, {127.0, 60.0}, 1, balls);
    CHECK(behind.status == aim::Status::CutNotForward, "cut not forward: cue behind ghost travelling away");
    CHECK(std::string(behind.Reason()) == "cut_not_forward", "cut not forward: Reason() key");
    CHECK(behind.score == 0.0 && behind.target == -1, "cut not forward: score 0, no target");

    // Perpendicular approach: dot == 0 is not forward either.
    const aim::Vec2 ghost{127.0, 60.0 + 2.0 * kR};
    const std::vector<aim::BallInfo> balls90 = {ball(0, ghost.x + 30.0, ghost.y), ball(9, 127.0, 60.0)};
    const aim::ShotSolution side = aim::SolveDirect(kG, {ghost.x + 30.0, ghost.y}, {127.0, 60.0}, 1, balls90);
    CHECK(side.status == aim::Status::CutNotForward, "cut not forward: 90 deg cut rejected");
}

void testCutTooSteep() {
    const aim::Vec2 target{127.0, 60.0};
    const aim::Vec2 ghost{127.0, 60.0 + 2.0 * kR};
    const double a = 85.0 * aim::kPi / 180.0;
    const aim::Vec2 dirCue{std::sin(a), -std::cos(a)};
    const aim::Vec2 cue = sub(ghost, mul(dirCue, 40.0));
    const std::vector<aim::BallInfo> balls = {ball(0, cue.x, cue.y), ball(9, target.x, target.y)};
    const aim::ShotSolution s = aim::SolveDirect(kG, cue, target, 1, balls);
    CHECK(s.status == aim::Status::CutTooSteep, "cut too steep: 85 deg cut rejected at default 80");
    CHECK(std::string(s.Reason()) == "cut_too_steep", "cut too steep: Reason() key");
    CHECK(s.score == 0.0, "cut too steep: score 0");
}

void testCuePathBlocked() {
    const aim::Vec2 cue{20.0, 20.0};
    const aim::Vec2 target{67.0, 67.0};
    std::vector<aim::BallInfo> balls = {ball(0, cue.x, cue.y), ball(8, target.x, target.y)};
    balls.push_back(ball(5, 40.0, 40.0));  // sits on cue -> ghost path
    const aim::ShotSolution blocked = aim::SolveDirect(kG, cue, target, 4, balls);
    CHECK(blocked.status == aim::Status::CuePathBlocked, "cue path blocked: blocker between cue and ghost");
    CHECK(std::string(blocked.Reason()) == "cue_path_blocked", "cue path blocked: Reason() key");
    balls.back() = ball(5, 220.0, 25.0);  // clear the path
    const aim::ShotSolution clear = aim::SolveDirect(kG, cue, target, 4, balls);
    CHECK(clear.status == aim::Status::Ok, "cue path blocked: unblocked path is Ok");
}

void testObjectPathBlocked() {
    const aim::Vec2 cue{20.0, 20.0};
    const aim::Vec2 target{67.0, 67.0};
    std::vector<aim::BallInfo> balls = {ball(0, cue.x, cue.y), ball(8, target.x, target.y)};
    balls.push_back(ball(6, 97.0, 97.0));  // sits on target -> BM path
    const aim::ShotSolution blocked = aim::SolveDirect(kG, cue, target, 4, balls);
    CHECK(blocked.status == aim::Status::ObjectPathBlocked, "object path blocked: blocker between target and pocket");
    CHECK(std::string(blocked.Reason()) == "object_path_blocked", "object path blocked: Reason() key");
    balls.back() = ball(6, 20.0, 110.0);
    const aim::ShotSolution clear = aim::SolveDirect(kG, cue, target, 4, balls);
    CHECK(clear.status == aim::Status::Ok, "object path blocked: unblocked path is Ok");
}

void testGhostOutside() {
    // Target near right cushion shooting across the table to TM: the ghost ball falls past x = w - R.
    const aim::Vec2 cue{100.0, 60.0};
    const aim::Vec2 target{250.0, 60.0};
    const std::vector<aim::BallInfo> balls = {ball(0, cue.x, cue.y), ball(4, target.x, target.y)};
    const aim::Vec2 objDir = norm(sub(aim::kPockets[1], target));
    const aim::Vec2 ghost = sub(target, mul(objDir, 2.0 * kR));
    CHECK(ghost.x > kG.w - kR, "ghost outside: test geometry puts ghost beyond right cushion");
    const aim::ShotSolution s = aim::SolveDirect(kG, cue, target, 1, balls);
    CHECK(s.status == aim::Status::GhostOutside, "ghost outside: status GhostOutside");
    CHECK(std::string(s.Reason()) == "ghost_outside_table", "ghost outside: Reason() key");
}

void testScratchRisk() {
    // Target (127,6) into TR (254,0). With a ~30 deg cut from the left, the cue's tangent
    // path leaves the ghost heading up-left and passes inside POCKET_R of TM (127,0).
    const aim::Vec2 target{127.0, 6.0};
    const aim::Vec2 pocket = aim::kPockets[2];
    const aim::Vec2 objDir = norm(sub(pocket, target));
    const aim::Vec2 ghost = sub(target, mul(objDir, 2.0 * kR));
    const aim::Vec2 perp{-objDir.y, objDir.x};
    const double cut = 30.0 * aim::kPi / 180.0;
    const aim::Vec2 dirCue = sub(mul(objDir, std::cos(cut)), mul(perp, std::sin(cut)));
    const aim::Vec2 cue = sub(ghost, mul(dirCue, 40.0));
    // Independent check that the tangent ray really hits POCKET_R of TM.
    const aim::Vec2 tangent = norm(sub(dirCue, mul(objDir, dot(dirCue, objDir))));
    CHECK(pointRayDist(aim::kPockets[1], ghost, tangent) <= kG.pocketRadius,
          "scratch risk: test geometry tangent passes within POCKET_R of TM");

    const std::vector<aim::BallInfo> balls = {ball(0, cue.x, cue.y), ball(11, target.x, target.y)};
    const aim::ShotSolution s = aim::SolveDirect(kG, cue, target, 2, balls);
    CHECK(s.status == aim::Status::ScratchRisk, "scratch risk: status ScratchRisk");
    CHECK(std::string(s.Reason()) == "scratch_risk", "scratch risk: Reason() key");
    CHECK(s.score == 0.0, "scratch risk: score 0");
}

void testBankMirror() {
    // Target (127,63.5) banked off the bottom cushion (y = h - R) into TR (254,0).
    const double R = kG.ballRadius;
    const aim::Vec2 target{127.0, 63.5};
    const aim::Vec2 tr = aim::kPockets[2];
    const aim::Vec2 mirror{tr.x, 2.0 * (kG.h - R) - tr.y};
    const aim::Vec2 dm = sub(mirror, target);
    const double t = ((kG.h - R) - target.y) / dm.y;
    const aim::Vec2 bounce = add(target, mul(dm, t));
    CHECK(near(bounce.y, kG.h - R), "bank mirror: bounce point lies on cushion y = h - R");
    CHECK(bounce.x > R && bounce.x < kG.w - R, "bank mirror: bounce point within cushion span");
    const aim::Vec2 inDir = norm(sub(bounce, target));
    const aim::Vec2 outDir = norm(sub(tr, bounce));
    CHECK(near(inDir.x, outDir.x) && near(-inDir.y, outDir.y), "bank mirror: reflection law holds at bounce");

    const aim::Vec2 ghost = sub(target, mul(inDir, 2.0 * R));
    const aim::Vec2 cue = sub(ghost, mul(inDir, 50.0));
    const std::vector<aim::BallInfo> balls = {ball(0, cue.x, cue.y), ball(7, target.x, target.y)};

    const aim::ShotSolution bank = aim::SolveBank(kG, cue, target, 2, 1, balls);
    CHECK(bank.status == aim::Status::Ok, "bank mirror: SolveBank status Ok");
    CHECK(bank.pocketIndex == 2 && bank.target == 7, "bank mirror: target 7 pocket TR");
    CHECK(near(bank.cutDeg, 0.0, 1e-5), "bank mirror: bank cut angle 0");
    CHECK(nearPt(bank.ghost, ghost, 1e-5), "bank mirror: ghost derived from mirrored bounce");
    CHECK(headingIs(bank, sub(ghost, cue), 1e-5), "bank mirror: heading points at ghost");
    CHECK(bank.score > 0.0 && bank.score <= aim::kBankScoreScale + 1e-9, "bank mirror: bank score discounted");
    CHECK(bank.powerHint > 0.0f && bank.powerHint <= 1.0f, "bank mirror: powerHint in (0, 1]");

    const aim::ShotSolution direct = aim::SolveDirect(kG, cue, target, 2, balls);
    CHECK(direct.status == aim::Status::CutNotForward || direct.status == aim::Status::CutTooSteep,
          "bank mirror: same shot has no valid direct pot");
    const aim::ShotSolution twoRail = aim::SolveBank(kG, cue, target, 2, 2, balls);
    CHECK(twoRail.status == aim::Status::NoSolution && twoRail.target == -1,
          "bank mirror: rails > 1 reported as NoSolution");
}

void testSolveBest() {
    // Straight direct BM pot with cue 0, ball 8.
    const aim::Vec2 cue{20.0, 20.0};
    const std::vector<aim::BallInfo> balls = {ball(0, cue.x, cue.y), ball(8, 67.0, 67.0)};
    const std::set<int> legal = {8};
    const aim::ShotSolution best = aim::SolveBest(kG, cue, balls, legal);
    CHECK(best.status == aim::Status::Ok, "SolveBest: straight direct status Ok");
    CHECK(best.target == 8 && best.pocketIndex == 4, "SolveBest: prefers straight direct BM over banks");
    CHECK(near(best.cutDeg, 0.0, 1e-6), "SolveBest: chosen shot is dead straight");
    CHECK(best.score > 0.85, "SolveBest: straight direct scores high");

    // Bank exists to TR but is discounted; direct BM must still win.
    const aim::ShotSolution bankTr = aim::SolveBank(kG, cue, {67.0, 67.0}, 2, 1, balls);
    if (bankTr.status == aim::Status::Ok) {
        CHECK(best.score > bankTr.score, "SolveBest: direct score beats valid bank score");
    } else {
        CHECK(true, "SolveBest: no competing bank to TR for this layout");
    }

    // Legal set without 8: ball 8 must be ignored.
    const std::set<int> legalOther = {3};
    const aim::ShotSolution none = aim::SolveBest(kG, cue, balls, legalOther);
    CHECK(none.status == aim::Status::NoTarget, "SolveBest: ball outside legal set is not targeted");
    CHECK(std::string(none.Reason()) == "target_not_found", "SolveBest: missing legal target Reason() key");
}

void testEmptyAndInvalid() {
    const aim::ShotSolution empty = aim::SolveBest(kG, {50.0, 63.5}, {}, {8});
    CHECK(empty.status == aim::Status::NoTarget && empty.target == -1, "empty list: SolveBest returns NoTarget");
    CHECK(std::string(empty.Reason()) == "target_not_found", "empty list: Reason() key");

    const std::vector<aim::BallInfo> noCue = {ball(8, 67.0, 67.0)};
    const aim::ShotSolution cueBad = aim::SolveBest(kG, {1.0, 1.0}, noCue, {8});
    CHECK(cueBad.status == aim::Status::NoCue, "invalid cue: cue outside playable bounds is NoCue");
    CHECK(std::string(cueBad.Reason()) == "cue_not_found", "invalid cue: Reason() key");

    const aim::ShotSolution badPocket = aim::SolveDirect(kG, {20.0, 20.0}, {67.0, 67.0}, 6, noCue);
    CHECK(badPocket.status == aim::Status::NoSolution, "invalid pocket index: NoSolution");

    const aim::ShotSolution nanCue = aim::SolveDirect(kG, {std::nan(""), 20.0}, {67.0, 67.0}, 4, noCue);
    CHECK(nanCue.status == aim::Status::NoCue, "non-finite cue: NoCue");

    CHECK(std::string(aim::StatusKey(aim::Status::Ok)) == "ok" &&
              std::string(aim::StatusKey(aim::Status::ScratchRisk)) == "scratch_risk" &&
              std::string(aim::StatusKey(aim::Status::NoSolution)) == "no_solution",
          "StatusKey: ok / scratch_risk / no_solution");
}

void testAimRay() {
    const std::vector<aim::BallInfo> cueOnly = {ball(0, 50.0, 63.5, 1.0, 0.0)};
    // maxRails = number of cushion reflections; the final leg ends at the next cushion.
    const std::vector<aim::Vec2> oneRail = aim::AimRay(kG, {50.0, 63.5}, cueOnly, 1);
    CHECK(oneRail.size() == 3, "AimRay straight: maxRails=1 -> cue, right cushion, left cushion");
    CHECK(oneRail.size() == 3 && nearPt(oneRail[0], {50.0, 63.5}), "AimRay straight: starts at cue");
    CHECK(oneRail.size() == 3 && near(oneRail[1].x, kG.w - kR) && near(oneRail[1].y, 63.5),
          "AimRay straight: first hit on right cushion x = w - R");
    CHECK(oneRail.size() == 3 && near(oneRail[2].x, kR) && near(oneRail[2].y, 63.5),
          "AimRay straight: one reflection ends on left cushion x = R");

    const std::vector<aim::Vec2> twoRail = aim::AimRay(kG, {50.0, 63.5}, cueOnly, 2);
    CHECK(twoRail.size() == 4, "AimRay straight: maxRails=2 gives 4 points");
    CHECK(twoRail.size() == 4 && near(twoRail[3].x, kG.w - kR) && near(twoRail[3].y, 63.5),
          "AimRay straight: second reflection ends back on right cushion");

    // Ball hit stops the ray before any cushion.
    const std::vector<aim::BallInfo> withBlocker = {ball(0, 50.0, 63.5, 1.0, 0.0), ball(9, 100.0, 63.5)};
    const std::vector<aim::Vec2> hit = aim::AimRay(kG, {50.0, 63.5}, withBlocker, 2);
    CHECK(hit.size() == 2, "AimRay ball-hit: stops at contact -> 2 points");
    CHECK(hit.size() == 2 && near(hit[1].x, 100.0 - 2.0 * kR) && near(hit[1].y, 63.5),
          "AimRay ball-hit: contact point 2R before blocker centre");

    // 45 deg down-right from (50,50): bottom cushion at (123.199525, 123.199525); the normal
    // component is scaled by restitution 0.79, so the flatter outgoing ray reaches the right
    // cushion at (250.199525, 22.869525), then the top cushion at (231.130475, 3.800475).
    // Expected vertices cross-checked against tracka.geometry.aim_ray.
    const std::vector<aim::BallInfo> diag = {ball(0, 50.0, 50.0, 1.0, 1.0)};
    const std::vector<aim::Vec2> refl1 = aim::AimRay(kG, {50.0, 50.0}, diag, 1);
    CHECK(refl1.size() == 3 && near(refl1[1].x, 123.199525) && near(refl1[1].y, kG.h - kR),
          "AimRay reflect: diagonal hits bottom cushion at mirrored coordinates");
    CHECK(refl1.size() == 3 && near(refl1[2].x, kG.w - kR, 1e-4) && near(refl1[2].y, 22.869525, 1e-4),
          "AimRay reflect: restitution-flattened ray reaches right cushion");
    const std::vector<aim::Vec2> refl2 = aim::AimRay(kG, {50.0, 50.0}, diag, 2);
    CHECK(refl2.size() == 4 && near(refl2[3].x, 231.130475, 1e-4) && near(refl2[3].y, kR, 1e-4),
          "AimRay reflect: second reflection ends on top cushion");

    // No cue velocity: polyline is just the cue point.
    const std::vector<aim::BallInfo> noVel = {ball(0, 50.0, 63.5)};
    const std::vector<aim::Vec2> still = aim::AimRay(kG, {50.0, 63.5}, noVel, 2);
    CHECK(still.size() == 1 && nearPt(still[0], {50.0, 63.5}), "AimRay: zero cue velocity returns {cue}");
    const std::vector<aim::Vec2> emptyBalls = aim::AimRay(kG, {50.0, 63.5}, {}, 2);
    CHECK(emptyBalls.size() == 1, "AimRay: empty ball list returns {cue}");
}

bool sameSolution(const aim::ShotSolution& x, const aim::ShotSolution& y) {
    return x.status == y.status && x.target == y.target && x.pocketIndex == y.pocketIndex &&
           x.headingRad == y.headingRad && x.cutDeg == y.cutDeg && x.powerHint == y.powerHint &&
           x.ghost.x == y.ghost.x && x.ghost.y == y.ghost.y && x.score == y.score;
}

void testDeterminism() {
    const std::vector<aim::BallInfo> rack = {
        ball(0, 60.0, 70.0),
        ball(3, 30.0, 100.0),
        ball(7, 127.0, 60.0),
        ball(12, 200.0, 40.0),
    };
    const std::set<int> legal = {3, 7, 12};
    const aim::ShotSolution a = aim::SolveBest(kG, {60.0, 70.0}, rack, legal);
    const aim::ShotSolution b = aim::SolveBest(kG, {60.0, 70.0}, rack, legal);
    const aim::ShotSolution c = aim::SolveBest(kG, {60.0, 70.0}, rack, legal);
    CHECK(sameSolution(a, b) && sameSolution(b, c), "determinism: SolveBest identical across 3 calls");
    CHECK(a.status == aim::Status::Ok && a.score > 0.0, "determinism: rack produces a valid shot");

    const std::vector<aim::BallInfo> bankBalls = {ball(0, 94.16, 16.17), ball(7, 127.0, 63.5)};
    const aim::ShotSolution b1 = aim::SolveBank(kG, {94.16, 16.17}, {127.0, 63.5}, 2, 1, bankBalls);
    const aim::ShotSolution b2 = aim::SolveBank(kG, {94.16, 16.17}, {127.0, 63.5}, 2, 1, bankBalls);
    CHECK(sameSolution(b1, b2), "determinism: SolveBank identical across calls");

    const std::vector<aim::BallInfo> rayBalls = {ball(0, 50.0, 50.0, 1.0, 0.3), ball(9, 150.0, 80.0)};
    const std::vector<aim::Vec2> r1 = aim::AimRay(kG, {50.0, 50.0}, rayBalls, 2);
    const std::vector<aim::Vec2> r2 = aim::AimRay(kG, {50.0, 50.0}, rayBalls, 2);
    bool sameRay = r1.size() == r2.size();
    for (size_t i = 0; sameRay && i < r1.size(); ++i) sameRay = nearPt(r1[i], r2[i], 0.0);
    CHECK(sameRay, "determinism: AimRay identical across calls");
}

void testOffsetsHeader() {
    CHECK(offsets::kGameManager_Table == 0x430 && offsets::kGameManager_StateManager == 0x550,
          "Offsets.h: GameManager table/state manager offsets");
    CHECK(offsets::kGameManager_CurrentShotId == 0x6b4 && offsets::kTable_Paused == 0x610 &&
              offsets::kGameManager_AimEventQueue == 0x6c8,
          "Offsets.h: supplemental verified offsets present");
    CHECK(offsets::kBallPhysics_PositionX == 0x20 && offsets::kBallPhysics_VelocityY == 0x38 &&
              offsets::kBallPhysics_Radius == 0x40 && offsets::kBallPhysics_Mass == 0x60,
          "Offsets.h: BallPhysicsProperties absolute offsets");
    CHECK(offsets::kVisualCue_AimEnabled == 0x405 && offsets::kVisualEnglishControl_SpinLevel == 0x468 &&
              offsets::kSize_GameManager == 0x9c8 && offsets::kSize_Ball == 0xbd,
          "Offsets.h: VisualCue / VisualEnglishControl / sizes");
    CHECK(std::string(GAMETOOLS_OFFSETS_VERSION) == "56.36.1", "Offsets.h: version guard macro 56.36.1");
}

}  // namespace

int main() {
    testConstants();
    testStraightPot();
    testCutPot();
    testCutNotForward();
    testCutTooSteep();
    testCuePathBlocked();
    testObjectPathBlocked();
    testGhostOutside();
    testScratchRisk();
    testBankMirror();
    testSolveBest();
    testEmptyAndInvalid();
    testAimRay();
    testDeterminism();
    testOffsetsHeader();
    std::printf("\n%d passed, %d failed, %d total\n", g_pass, g_fail, g_pass + g_fail);
    return g_fail == 0 ? 0 : 1;
}
