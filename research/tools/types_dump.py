import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import objc_dump as o

pairs = [
    ('Ball', '_physicsProperties'),
    ('Table', '_frictionProperties'),
    ('Table', '_shotResults'),
    ('Table', '_ruleset'),
    ('Table', 'mTableCollisionBounds'),
    ('Table', 'mReSpotBounds'),
    ('Table', 'mBallRunnerShape'),
    ('VisualEnglishControl', 'mEnglish'),
    ('GameManager', 'mTable'),
    ('GameManager', '_aimAngleBackup'),
    ('VisualCue', 'mPower'),
]
for cls, iv in pairs:
    c = o.get_class(cls)
    if not c:
        print('no class', cls); continue
    for x in c.ivars:
        if x['name'] == iv:
            print(f'--- {cls}.{iv} off={x["offset"]:#x} size={x["size"]} align={x["align"]}')
            print(x['type'])
            print()
