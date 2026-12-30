#!/usr/bin/env python3
"""Generate dylib/include/Offsets.h from research/tools/offsets_verified.json.

Usage:
  python tools/gen_offsets.py          # write dylib/include/Offsets.h
  python tools/gen_offsets.py --check  # exit 1 if on-disk header differs (no rewrite)

Python 3.13 stdlib only.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

VERSION = "56.36.1"
ROOT = Path(__file__).resolve().parent.parent
JSON_PATH = ROOT / "research" / "tools" / "offsets_verified.json"
OUT_PATH = ROOT / "dylib" / "include" / "Offsets.h"

# Hand-picked aliases used by device code: (class, actual ivar name, alias suffix).
# Resolved against offsets_verified.json first, then SUPPLEMENTAL.
ALIASES: list[tuple[str, str, str]] = [
    # GameManager
    ("GameManager", "mTable", "Table"),
    ("GameManager", "mVisualCue", "VisualCue"),
    ("GameManager", "_visualCueWide", "VisualCueWide"),
    ("GameManager", "mVisualEnglishControl", "VisualEnglishControl"),
    ("GameManager", "mVisualCueBallControl", "VisualCueBallControl"),
    ("GameManager", "mGameHUD", "GameHUD"),
    ("GameManager", "mStateManager", "StateManager"),
    ("GameManager", "mPlayer", "Player"),
    ("GameManager", "mOpponent", "Opponent"),
    ("GameManager", "_gameGeneration", "GameGeneration"),
    ("GameManager", "mGameMode", "GameMode"),
    ("GameManager", "mHasEnteredPlayerTurn", "HasEnteredPlayerTurn"),
    ("GameManager", "mCurrentShotId", "CurrentShotId"),
    ("GameManager", "mAimEventQueue", "AimEventQueue"),
    ("GameManager", "mHideGuidelinesMode", "HideGuidelinesMode"),
    # VisualCue
    ("VisualCue", "mTable", "Table"),
    ("VisualCue", "mVisualGuide", "VisualGuide"),
    ("VisualCue", "mPower", "Power"),
    ("VisualCue", "mPowerMode", "PowerMode"),
    ("VisualCue", "mEnabled", "Enabled"),
    ("VisualCue", "mInputActive", "InputActive"),
    ("VisualCue", "_aimEnabled", "AimEnabled"),
    ("VisualCue", "mDrawObject", "DrawObject"),
    ("VisualCue", "mHideGuidelinesMode", "HideGuidelinesMode"),
    # Table
    ("Table", "mBalls", "Balls"),
    ("Table", "mBallsPotted", "BallsPotted"),
    ("Table", "mPaused", "Paused"),
    ("Table", "mTableProperties", "TableProperties"),
    ("Table", "mTableCollisionBounds", "CollisionBounds"),
    ("Table", "mReSpotBounds", "ReSpotBounds"),
    ("Table", "mVisualTableOrigin", "VisualTableOrigin"),
    ("Table", "_combinedBallRadiusSquared", "CombinedBallRadiusSquared"),
    # Ball
    ("Ball", "visualBall", "VisualBall"),
    ("Ball", "_physicsProperties", "PhysicsProperties"),
    ("Ball", "classification", "Classification"),
    ("Ball", "state", "State"),
    ("Ball", "number", "Number"),
    # VisualEnglishControl
    ("VisualEnglishControl", "mEnglish", "English"),
    ("VisualEnglishControl", "mSpinLevel", "SpinLevel"),
    ("VisualEnglishControl", "mEnabled", "Enabled"),
    ("VisualEnglishControl", "mInputActive", "InputActive"),
    # VisualCueWide
    ("VisualCueWide", "_visualGuide", "VisualGuide"),
]

# Verified in research/30_offsets.md (disassembly + ivar list) but absent from
# offsets_verified.json, which only codifies the PLAN table.
SUPPLEMENTAL: dict[tuple[str, str], tuple[int, str]] = {
    ("GameManager", "mStateManager"): (
        0x550,
        "StateManager *; isPlayerTurn/isOpponentTurn compare getCurrentStateId (doc section 4)",
    ),
    ("GameManager", "mCurrentShotId"): (0x6B4, "uint32 (I); doc section 5"),
    ("GameManager", "mAimEventQueue"): (0x6C8, "NSMutableArray *; doc section 5"),
    ("Table", "mPaused"): (0x610, "bool (B); Table update: early-return gate (doc section 4)"),
}

# C++ VisualGuide layout (not an ObjC ivar; verified by disassembly, doc section 4).
VISUAL_GUIDE_LAYOUT: list[tuple[str, int, str]] = [
    ("AimAngle", 0x28, "double; read/written by -[VisualCue aimAngle] / setAimAngle:"),
    ("Flag", 0x30, "uint8; when 1 setAimAngle: calls 0x1001ad78c"),
]

TYPE_COMMENT_LIMIT = 110


def clean_comment(text: object, limit: int = 0) -> str:
    s = " ".join(str(text).split()).replace("*/", "* /")
    if limit and len(s) > limit:
        s = s[: limit - 3].rstrip() + "..."
    return s


def hexlit(value: int) -> str:
    return f"0x{int(value):x}"


def ball_alias_suffix(field: str) -> str:
    parts = [p for p in field.replace(".", "_").split("_") if p]
    return "".join(p[:1].upper() + p[1:] for p in parts)


def generate(data: dict) -> str:
    ivars = [i for i in data.get("ivars", []) if i.get("status") == "VERIFIED"]
    ivar_map: dict[tuple[str, str], dict] = {}
    for i in ivars:
        ivar_map[(i["class"], i["actual"]["name"])] = i

    lines: list[str] = []
    a = lines.append
    a("// GENERATED FILE - do not edit by hand.")
    a(f"// Source: research/tools/offsets_verified.json (8 Ball Pool {VERSION}).")
    a("// Regenerate: python tools/gen_offsets.py    Check: python tools/gen_offsets.py --check")
    a("//")
    a("// Naming: k<Class>_<Field> strips the leading '_' from the real ivar name.")
    a("// Aliases k<Class>_<PlanName> map the PLAN wording onto the verified real ivar;")
    a("// where plan and actual differ, the mapping is spelled out on the alias line.")
    a("#pragma once")
    a("")
    a("#include <cstddef>")
    a("")
    a(f'#define GAMETOOLS_OFFSETS_VERSION "{VERSION}"')
    a("")
    a("namespace offsets {")
    a("")

    # ---- verified ivars ----
    a(f"// ---- verified ObjC ivars ({len(ivars)}) ----")
    used: dict[str, int] = {}

    def unique(name: str) -> str:
        n = used.get(name, 0) + 1
        used[name] = n
        return name if n == 1 else f"{name}_{n}"

    for i in ivars:
        cls = i["class"]
        act = i["actual"]
        field = str(act["name"]).removeprefix("_")
        name = unique(f"k{cls}_{field}")
        tcomment = clean_comment(act.get("type", ""), TYPE_COMMENT_LIMIT)
        pcomment = clean_comment(i.get("plan_name", ""))
        a(
            f"inline constexpr size_t {name} = {hexlit(act['offset'])};"
            f"  // real type: {tcomment}; plan: {pcomment}"
        )
    a("")

    # ---- plan/actual name mismatches ----
    mismatches: list[str] = []
    for i in ivars:
        cls = i["class"]
        actual = str(i["actual"]["name"])
        plan_raw = str(i.get("plan_name", ""))
        plan = plan_raw.split(" (")[0].strip()
        if plan.lstrip("_").lower() != actual.lstrip("_").lower():
            mismatches.append(f"//   {cls}.{plan} -> {actual}")
    if mismatches:
        a("// Name mappings where the PLAN wording differs from the actual ivar:")
        lines.extend(mismatches)
        a("")

    # ---- sizes ----
    sizes = list(data.get("sizes", []))
    a(f"// ---- class sizes ({len(sizes)}) ----")
    for s in sizes:
        cls = s["class"]
        actual = int(s["actual"])
        sup = s.get("super") or "none"
        note = f"super: {clean_comment(sup)}"
        if "plan" in s and int(s["plan"]) != actual:
            note += f"; PLAN said {hexlit(s['plan'])} MISMATCH"
        a(f"inline constexpr size_t kSize_{cls} = {hexlit(actual)};  // {note}")
    a("")

    # ---- aliases ----
    a("// ---- hand-picked aliases (device code API) ----")
    missing: list[str] = []
    used_alias: set[str] = set()
    for cls, ivar_name, suffix in ALIASES:
        alias = f"k{cls}_{suffix}"
        if alias in used_alias:
            raise SystemExit(f"duplicate alias name: {alias}")
        used_alias.add(alias)
        rec = ivar_map.get((cls, ivar_name))
        if rec is not None:
            act = rec["actual"]
            plan = clean_comment(rec.get("plan_name", ""))
            tcomment = clean_comment(act.get("type", ""), 60)
            mapping = ""
            plan_base = plan.split(" (")[0].strip().lstrip("_").lower()
            if str(act["name"]).lstrip("_").lower() != plan_base:
                mapping = f'; maps plan "{plan}" -> actual "{act["name"]}"'
            a(
                f"inline constexpr size_t {alias} = {hexlit(act['offset'])};"
                f"  // {cls}::{act['name']} ({tcomment}){mapping}"
            )
            continue
        sup = SUPPLEMENTAL.get((cls, ivar_name))
        if sup is not None:
            a(
                f"inline constexpr size_t {alias} = {hexlit(sup[0])};"
                f"  // {cls}::{ivar_name}; {clean_comment(sup[1])}"
            )
            continue
        missing.append(f"{cls}::{ivar_name} (for {alias})")
    if missing:
        raise SystemExit("unresolved aliases (not in JSON or SUPPLEMENTAL): " + "; ".join(missing))
    a("")

    # ---- ball physics struct ----
    ball = data.get("ball_struct", {})
    fields = [f for f in ball.get("fields", []) if f.get("status") == "VERIFIED"]
    base = int(ball.get("ivar_off", 0))
    a("// ---- BallPhysicsProperties (Ball::_physicsProperties at "
      f"{hexlit(ivar_map[('Ball', '_physicsProperties')]['actual']['offset'])}; "
      "offsets below are ABSOLUTE from Ball *) ----")
    for f in fields:
        off = int(f["ball_off"])
        suffix = ball_alias_suffix(str(f["field"]))
        rel = off - base
        a(
            f"inline constexpr size_t kBallPhysics_{suffix} = {hexlit(off)};"
            f"  // field {f['field']} (rel {hexlit(rel)} from _physicsProperties)"
        )
    a("")

    # ---- VisualGuide C++ layout ----
    a("// ---- VisualGuide C++ layout (verified by disassembly, research/30_offsets.md) ----")
    for suffix, off, note in VISUAL_GUIDE_LAYOUT:
        a(f"inline constexpr size_t kVisualGuide_{suffix} = {hexlit(off)};  // {clean_comment(note)}")
    a("")
    a("}  // namespace offsets")
    a("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="exit 1 if on-disk file differs; do not write")
    parser.add_argument("--json", type=Path, default=JSON_PATH, help="source offsets_verified.json")
    parser.add_argument("--out", type=Path, default=OUT_PATH, help="output header path")
    args = parser.parse_args(argv)

    data = json.loads(args.json.read_text(encoding="utf-8"))
    generated = generate(data)

    if args.check:
        try:
            current = args.out.read_text(encoding="utf-8")
        except FileNotFoundError:
            print(f"CHECK FAILED: {args.out} does not exist", file=sys.stderr)
            return 1
        if current.replace("\r\n", "\n") != generated:
            print(f"CHECK FAILED: {args.out} is out of date; run python tools/gen_offsets.py", file=sys.stderr)
            return 1
        print(f"OK {args.out} matches generated output ({len(generated.splitlines())} lines)")
        return 0

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(generated)
    print(f"wrote {args.out} ({len(generated.splitlines())} lines)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
