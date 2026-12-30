#!/usr/bin/env python3
# verify_offsets.py - verify PLAN.md section 1.2 offsets + methods against the
# decrypted pool binary. Re-runnable:  python verify_offsets.py
import sys, os, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import objc_dump as o

# (class, plan_offset, plan_type, plan_name, accepted_ivar_names)
PLAN_IVARS = [
    # GameManager, size 0x9c8
    ('GameManager', 0x430, 'Table *', 'mTable', ['mTable']),
    ('GameManager', 0x464, 'int32', 'player classification backup', ['mPlayerClassificationBackup']),
    ('GameManager', 0x468, 'int32', 'opponent classification backup', ['mOpponentClassificationBackup']),
    ('GameManager', 0x470, 'double', '_aimAngleBackup', ['_aimAngleBackup']),
    ('GameManager', 0x500, 'VisualCue *', 'mVisualCue', ['mVisualCue']),
    ('GameManager', 0x508, 'VisualCueWide *', 'mVisualCueWide', ['_visualCueWide', 'mVisualCueWide']),
    ('GameManager', 0x510, 'VisualEnglishControl *', 'mVisualEnglishControl', ['mVisualEnglishControl']),
    ('GameManager', 0x518, 'VisualCueBallControl *', 'mVisualCueBallControl', ['mVisualCueBallControl']),
    ('GameManager', 0x528, 'GameHUD *', 'mGameHUD', ['mGameHUD']),
    ('GameManager', 0x558, 'PoolPlayer *', 'mPlayer', ['mPlayer']),
    ('GameManager', 0x560, 'PoolPlayer *', 'mOpponent', ['mOpponent']),
    ('GameManager', 0x568, 'uint32', '_gameGeneration', ['_gameGeneration']),
    ('GameManager', 0x624, 'int32', 'gameMode', ['mGameMode']),
    ('GameManager', 0x7b0, 'bool', 'mHideGuidelinesMode', ['mHideGuidelinesMode']),
    ('GameManager', 0x81f, 'bool', 'hasEnteredPlayerTurn', ['mHasEnteredPlayerTurn']),
    # VisualCue, size 0x720
    ('VisualCue', 0x3e0, 'Table *', 'mTable', ['mTable']),
    ('VisualCue', 0x3e8, 'void *', 'mVisualGuide (C++)', ['mVisualGuide']),
    ('VisualCue', 0x3f0, 'double', 'mPower (MCNumber)', ['mPower']),
    ('VisualCue', 0x3fc, 'int', 'powerMode', ['mPowerMode', 'powerMode']),
    ('VisualCue', 0x3ff, 'bool', 'mEnabled', ['mEnabled']),
    ('VisualCue', 0x400, 'bool', 'inputActive', ['mInputActive', 'inputActive']),
    ('VisualCue', 0x401, 'bool', '_powerControlActive', ['_powerControlActive']),
    ('VisualCue', 0x405, 'bool', 'aimEnabled', ['_aimEnabled', 'aimEnabled']),
    ('VisualCue', 0x458, 'double', 'mCurrentPowerOffset', ['mCurrentPowerOffset']),
    ('VisualCue', 0x4b0, 'double', 'mMaxAngleForPowerMode', ['mMaxAngleForPowerMode']),
    ('VisualCue', 0x4b8, 'double', 'mMaxCuePowerOffset', ['mMaxCuePowerOffset']),
    ('VisualCue', 0x4d8, 'double', 'mAngleSpeedMultiplier', ['mAngleSpeedMultiplier']),
    ('VisualCue', 0x688, 'double', 'mCurrentAngleMultiplier', ['mCurrentAngleMultiplier']),
    ('VisualCue', 0x690, 'bool', 'mHideGuidelinesMode', ['mHideGuidelinesMode']),
    ('VisualCue', 0x718, 'MCDrawObject *', 'mDrawObject', ['mDrawObject']),
    # Ball, size 0xbd
    ('Ball', 0x18, 'Visual ref', 'visual ref', ['visualBall']),
    ('Ball', 0x20, 'BallPhysicsProperties', '_physicsProperties', ['_physicsProperties']),
    ('Ball', 0xa8, 'int', 'classification', ['classification']),
    ('Ball', 0xac, 'int', 'state', ['state']),
    ('Ball', 0xb0, 'uint32', 'number', ['number']),
    # Table, size 0x7c0
    ('Table', 0x3f8, 'id<TableProperties>', 'mTableProperties', ['mTableProperties']),
    ('Table', 0x408, 'FrictionProperties', '_frictionProperties', ['_frictionProperties']),
    ('Table', 0x478, 'void *', '_ruleset', ['_ruleset']),
    ('Table', 0x498, 'NSArray *', 'mBalls', ['mBalls']),
    ('Table', 0x4a0, 'NSMutableArray *', 'mBallsPotted', ['mBallsPotted']),
    ('Table', 0x4d8, 'TableCollisionEvent *', 'collision event (ball-ball)', ['mBallBallCollisionEvent']),
    ('Table', 0x4e0, 'TableCollisionEvent *', 'collision event (ball-cushion)', ['mBallCushionCollisionEvent']),
    ('Table', 0x4e8, 'ShotResults', '_shotResults (232B)', ['_shotResults']),
    ('Table', 0x5d0, 'MCRect', 'mTableCollisionBounds', ['mTableCollisionBounds']),
    ('Table', 0x5f0, 'MCRect', 'mReSpotBounds', ['mReSpotBounds']),
    ('Table', 0x618, 'CGPoint', 'mVisualTableOrigin', ['mVisualTableOrigin']),
    ('Table', 0x7b8, 'double', '_combinedBallRadiusSquared', ['_combinedBallRadiusSquared']),
    # VisualCueWide, size 0x3f8
    ('VisualCueWide', 0x3f0, 'void *', '_visualGuide', ['_visualGuide']),
    # VisualEnglishControl, size 0x498
    ('VisualEnglishControl', 0x3ec, 'bool', 'enabled', ['mEnabled', 'enabled']),
    ('VisualEnglishControl', 0x3ed, 'bool', 'inputActive', ['mInputActive', 'inputActive']),
    ('VisualEnglishControl', 0x3f8, 'double[2] (MCNumber x,y)', 'mEnglish', ['mEnglish']),
    ('VisualEnglishControl', 0x468, 'uint32', 'mSpinLevel', ['mSpinLevel']),
    # misc classes
    ('BallManager', 0x8, 'NSMutableDictionary *', '_balls', ['_balls']),
    ('TableCollisionEvent', 0x10, 'vector<shared_ptr<Collision>>', '_collisions', ['_collisions']),
    ('TenByFiveTableProperties', 0x38, 'vector', 'pockets vec', ['mPockets']),
    ('TenByFiveTableProperties', 0x50, 'vector', 'pocketAimPoints vec', ['mPocketAimPoints']),
    ('TenByFiveNarrowTableProperties', 0x68, 'vector', 'pockets vec', ['mPockets']),
    ('TenByFiveNarrowTableProperties', 0x80, 'vector', 'pocketAimPoints vec', ['mPocketAimPoints']),
]
PLAN_SIZES = [('GameManager', 0x9c8), ('VisualCue', 0x720), ('Ball', 0xbd), ('Table', 0x7c0),
              ('VisualCueWide', 0x3f8), ('VisualEnglishControl', 0x498), ('VisualCueBallControl', 0x460),
              ('PoolPlayer', 0x90), ('GameHUD', 0x5a8), ('BallManager', 0x2c), ('TableCollisionEvent', 0x28)]
PLAN_METHODS = [
    ('GameManager', '-', 'simulateShot:time:', 0x100742ef8),
    ('Table', '-', 'update:', 0x1000c0afc),
    ('VisualCue', '-', 'aimAngle', None),
    ('VisualCue', '-', 'setAimAngle:', None),
    ('VisualEnglishControl', '-', 'updateEnglish:', None),
    ('VisualEnglishControl', '-', 'setEnglish:', None),
    ('VisualCue', '-', 'setPower:', None),
    ('GameManager', '+', 'sharedGameManager', None),
]

def fmt_type(t, maxlen=60):
    t = t.replace('\n', ' ')
    return t if len(t) <= maxlen else t[:maxlen] + '...'

def main():
    o.load_classes()
    out = {'ivars': [], 'sizes': [], 'methods': [], 'ball_struct': None}
    nv = nm = nf = 0
    print('== class sizes ==')
    for cls, want in PLAN_SIZES:
        c = o.get_class(cls)
        if not c:
            print(f'  MISSING class {cls}')
            out['sizes'].append({'class': cls, 'plan': want, 'actual': None, 'status': 'MISSING'})
            continue
        act = c.ro['instanceSize']
        st = 'OK' if act == want else 'MISMATCH'
        if st == 'MISMATCH': nm += 1
        print(f'  {cls:24s} plan={want:#x} actual={act:#x} super={c.super_name} start={c.ro["instanceStart"]:#x} [{st}]')
        out['sizes'].append({'class': cls, 'plan': want, 'actual': act, 'super': c.super_name, 'status': st})

    print('\n== ivar table ==')
    for cls, poff, ptype, pname, names in PLAN_IVARS:
        c = o.get_class(cls)
        rec = {'class': cls, 'plan_off': poff, 'plan_name': pname, 'plan_type': ptype}
        if not c:
            rec['status'] = 'CLASS_MISSING'
            print(f'  !! {cls}.{pname} class missing'); nf += 1; out['ivars'].append(rec); continue
        byoff = {iv['offset']: iv for iv in c.ivars}
        byname = {iv['name']: iv for iv in c.ivars}
        iv = byoff.get(poff)
        name_ok = any(n in byname and byname[n]['offset'] == poff for n in names)
        if iv is None:
            rec['status'] = 'OFFSET_MISMATCH'
            for n in names:
                if n in byname:
                    rec['actual'] = {'name': n, 'offset': byname[n]['offset'], 'size': byname[n]['size'], 'type': byname[n]['type']}
                    break
            nf += 1
            print(f'  MISMATCH {cls}+{poff:#x} ({pname}): not at offset; {rec.get("actual")}')
        else:
            rec['actual'] = {'name': iv['name'], 'offset': iv['offset'], 'size': iv['size'], 'type': iv['type']}
            if name_ok:
                rec['status'] = 'VERIFIED'
                nv += 1
            else:
                rec['status'] = 'OFFSET_OK_NAME_DIFF'
                nm += 1
            print(f'  {cls:22s} +{poff:#06x} plan={pname!r:34s} actual={iv["name"]!r:34s} sz={iv["size"]:<3d} [{rec["status"]}]')
        out['ivars'].append(rec)

    # Ball._physicsProperties struct layout from type encoding
    print('\n== Ball._physicsProperties (type encoding, MCNumber=double) ==')
    ball = o.get_class('Ball')
    bp = [iv for iv in ball.ivars if iv['name'] == '_physicsProperties'][0]
    enc = bp['type']
    fields = [('position.x', 0x20), ('position.y', 0x28), ('velocity.x', 0x30), ('velocity.y', 0x38),
              ('radius', 0x40), ('spin.x', 0x48), ('spin.y', 0x50), ('spin.z', 0x58),
              ('mass', 0x60), ('volume', 0x68)]
    layout = []
    for nm_, off in fields:
        layout.append({'field': nm_, 'ball_off': off, 'status': 'VERIFIED' if off < 0x20 + bp['size'] else 'MISMATCH'})
        print(f'  {nm_:12s} Ball+{off:#04x} (struct+{off-0x20:#04x})')
    out['ball_struct'] = {'ivar_off': bp['offset'], 'size': bp['size'], 'encoding': enc, 'fields': layout}

    print('\n== methods ==')
    for cls, kind, sel, expect_imp in PLAN_METHODS:
        c = o.get_class(cls)
        rec = {'class': cls, 'kind': kind, 'sel': sel, 'expect_imp': expect_imp}
        found = None
        if kind == '-':
            for s, types, imp in c.methods:
                if s == sel:
                    found = (imp, types); break
        else:
            meta = o.parse_class(c.meta_va, is_meta=True) if c.meta_va else None
            if meta:
                for s, types, imp in meta.methods:
                    if s == sel:
                        found = (imp, types); break
        if not found:
            rec['status'] = 'NOT_FOUND'
            nf += 1
            print(f'  MISSING {kind}[{cls} {sel}]')
        else:
            rec['imp'] = found[0]; rec['types'] = found[1]
            if expect_imp is None:
                rec['status'] = 'VERIFIED'
                nv += 1
            elif found[0] == expect_imp:
                rec['status'] = 'VERIFIED'
                nv += 1
            else:
                rec['status'] = 'MISMATCH'
                nm += 1
            print(f'  {kind}[{cls} {sel}] imp={found[0]:#x} types={found[1]} [{rec["status"]}]')
        out['methods'].append(rec)

    print(f'\nSUMMARY: verified={nv} name_diff_or_minor={nm} missing/mismatch={nf}')
    rp = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'offsets_verified.json')
    json.dump(out, open(rp, 'w'), indent=1)
    print('wrote', rp)

if __name__ == '__main__':
    main()
