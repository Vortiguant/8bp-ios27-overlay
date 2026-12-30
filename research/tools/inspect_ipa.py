import zipfile, os, hashlib, struct, plistlib, sys

IPA = r'C:\Users\naira\Documents\Default Project\Stuff\pool cheat\ipa\8BallPool_56.36.1_decrypted.ipa'
OUT = r'C:\Users\naira\AppData\Local\Temp\opencode\poolinspect'
os.makedirs(OUT, exist_ok=True)

CPU = {0x0100000c: 'arm64', 0x01000007: 'x86_64'}
FILETYPE = {2: 'execute', 6: 'dylib', 8: 'bundle'}
LC = {0x19: 'LC_SEGMENT_64', 0x1d: 'LC_CODE_SIGNATURE', 0x1e: 'LC_SEGMENT_SPLIT_INFO',
      0x1f: 'LC_FUNCTION_STARTS', 0x1b: 'LC_UUID', 0x2a: 'LC_SOURCE_VERSION',
      0x22: 'LC_DYLD_INFO_ONLY', 0x80000022: 'LC_DYLD_INFO',
      0x80000023: 'LC_LINKER_OPTIMIZATION_HINT', 0x32: 'LC_BUILD_VERSION',
      0x24: 'LC_VERSION_MIN_IPHONEOS', 0x21: 'LC_ENCRYPTION_INFO_64',
      0x2c: 'LC_ENCRYPTION_INFO', 0x80000034: 'LC_DYLD_EXPORTS_TRIE',
      0x80000033: 'LC_DYLD_CHAINED_FIXUPS', 0xc: 'LC_LOAD_DYLIB',
      0x80000018: 'LC_LOAD_WEAK_DYLIB', 0x8000001f: 'LC_REEXPORT_DYLIB',
      0x20: 'LC_LAZY_LOAD_DYLIB', 0x23: 'LC_LOAD_UPWARD_DYLIB'}


def uleb(data, off):
    r = 0; s = 0
    while True:
        b = data[off]; off += 1
        r |= (b & 0x7f) << s
        if not (b & 0x80): break
        s += 7
    return r, off


def parse_macho(path):
    d = open(path, 'rb').read()
    magic, cputype, cpusub, ftype, ncmds, sizeofcmds, flags, reserved = struct.unpack_from('<IIIIIIII', d, 0)
    assert magic == 0xfeedfacf, hex(magic)
    print(f'\n=== {os.path.basename(path)} size={len(d)} ({len(d)/1048576:.2f} MB) ===')
    print(f'magic fat64-le  cpu={CPU.get(cputype, hex(cputype))} subtype={cpusub} filetype={FILETYPE.get(ftype, ftype)} ncmds={ncmds} flags={hex(flags)}')
    off = 32
    cmds = []
    for _ in range(ncmds):
        cmd, cmdsize = struct.unpack_from('<II', d, off)
        cmds.append((cmd, off, cmdsize))
        name = LC.get(cmd, hex(cmd))
        if cmd in (0x19,):
            segname = d[off+8:off+24].split(b'\0')[0].decode()
            vmaddr, vmsize, fileoff, filesize = struct.unpack_from('<QQQQ', d, off+24)
            nsects = struct.unpack_from('<I', d, off+64)[0]
            if segname != '__LINKEDIT' or True:
                print(f'  {name:26} {segname:18} vm={vmaddr:#x}+{vmsize:#x} file={fileoff:#x}+{filesize:#x} sects={nsects}')
                so = off + 72
                for _s in range(nsects):
                    sn = d[so:so+16].split(b'\0')[0].decode()
                    saddr, ssize, foff, align, reloff, nreloc, sflags = struct.unpack_from('<QQIIIII', d, so+32)
                    if segname in ('__TEXT', '__DATA', '__DATA_CONST', '__AD_FUSE'):
                        print(f'      {sn:20} addr={saddr:#x} size={ssize:#x} off={foff:#x} flags={sflags:#x}')
                    so += 80
        elif cmd == 0x21:
            cryptoff, cryptsize, cryptid = struct.unpack_from('<III', d, off+8)
            print(f'  LC_ENCRYPTION_INFO_64    cryptoff={cryptoff:#x} cryptsize={cryptsize:#x} cryptid={cryptid}')
        elif cmd == 0x32:
            platform, minos, sdk, ntools = struct.unpack_from('<IIII', d, off+8)
            print(f'  LC_BUILD_VERSION         platform={platform} minos={minos>>16}.{(minos>>8)&0xff}.{minos&0xff} sdk={sdk>>16}.{(sdk>>8)&0xff}.{sdk&0xff} ntools={ntools}')
        elif cmd == 0x24:
            v, s = struct.unpack_from('<II', d, off+8)
            print(f'  LC_VERSION_MIN_IPHONEOS  version={v>>16}.{(v>>8)&0xff}.{v&0xff} sdk={s>>16}.{(s>>8)&0xff}.{s&0xff}')
        elif cmd in (0xc, 0x80000018, 0x8000001f, 0x20, 0x23):
            nm_off = struct.unpack_from('<I', d, off+8)[0]
            s = d[off+nm_off:off+cmdsize].split(b'\0')[0].decode(errors='replace')
            print(f'  {name:26} {s}')
        elif cmd == 0x1d:
            dataoff, datasize = struct.unpack_from('<II', d, off+8)
            print(f'  LC_CODE_SIGNATURE        dataoff={dataoff:#x} datasize={datasize:#x}')
        elif cmd == 0x22:
            print(f'  LC_DYLD_INFO_ONLY        (export/rebase/bind/chained fixups)')
        elif cmd == 0x80000033:
            print(f'  LC_DYLD_CHAINED_FIXUPS')
        elif cmd == 0x1b:
            print(f'  LC_UUID                  {d[off+8:off+24].hex()}')
        off += cmdsize
    # CodeSignature SuperBlob summary
    for cmd, off, cmdsize in cmds:
        if cmd == 0x1d:
            dataoff, datasize = struct.unpack_from('<II', d, off+8)
            blob = d[dataoff:dataoff+datasize]
            magic, length, count = struct.unpack_from('>III', blob, 0)
            print(f'  CodeSignature magic={magic:#x} length={length} count={count}')
            for i in range(count):
                btype, boff = struct.unpack_from('>II', blob, 12 + i*8)
                bmagic, blen = struct.unpack_from('>II', blob, boff)
                extra = ''
                if btype == 0:
                    # CodeDirectory
                    cd = blob[boff:boff+blen]
                    (cm, cl, ver, cflags, hash_off, ident_off, nspecial, ncode, codelimit, hashsize, htype, platform, pagesize, spare2) = struct.unpack_from('>IIIIIIIIIBBBBI', cd, 0)
                    ident = cd[ident_off:cd.index(b'\0', ident_off)].decode(errors='replace')
                    team = ''
                    # team offset in version >= 0x20200: after spare2 comes scatter, teamoff...
                    if ver >= 0x20200:
                        scatter, teamoff = struct.unpack_from('>II', cd, 44)
                        if teamoff:
                            team = cd[teamoff:cd.index(b'\0', teamoff)].decode(errors='replace')
                    extra = f' version={ver:#x} flags={cflags:#x} ident={ident!r} team={team!r} nspecial={nspecial} ncode={ncode} hashType={htype}'
                elif btype == 5:
                    ent = blob[boff+8:boff+blen]
                    try:
                        pl = plistlib.loads(ent)
                        extra = f' entitlements={list(pl.keys())}'
                    except Exception as e:
                        extra = f' (plist err {e}) len={len(ent)}'
                print(f'    slot type={btype} off={boff} len={blen} magic={bmagic:#x}{extra}')
    return d


d_pool = parse_macho(os.path.join(OUT, 'pool'))
d_ll = parse_macho(os.path.join(OUT, 'libloader'))

# quick string checks
def count_hits(d, needles):
    for n in needles:
        print(f'    {n!r}: {d.count(n)}')

print('\n--- pool string hits ---')
count_hits(d_pool, [b'appdome', b'Appdome', b'APPDOME', b'libloader', b'ad_kill_app', b'AD_', b'frida', b'cydia', b'jailbreak', b'substrate', b'GameManager', b'simulateShot', b'u_guidelineLength'])

print('\n--- libloader string hits ---')
count_hits(d_ll, [b'appdome', b'Appdome', b'ad_kill_app', b'_b0', b'jailbreak', b'cydia', b'frida', b'ptrace', b'get-task-allow', b'__TEXT', b'sysctl'])
try:
    names = []
    # export trie not parsed; just print printable strings containing b0
    import re
    for m in re.finditer(rb'[ -~]{4,}', d_ll):
        s = m.group().decode()
        if s in ('_b0', 'b0') or s.startswith('b0'):
            names.append(s)
    print('    b0-ish strings:', names[:10])
except Exception as e:
    print('err', e)

# Info.plist
pl = plistlib.loads(open(os.path.join(OUT, 'Info.plist'), 'rb').read())
print('\n--- Info.plist ---')
for k in ('CFBundleIdentifier', 'CFBundleShortVersionString', 'CFBundleVersion', 'MinimumOSVersion', 'CFBundleExecutable', 'DTPlatformName', 'DTSDKName'):
    print(f'  {k}: {pl.get(k)}')
print('  keys count:', len(pl))

# count ObjC classes from __objc_classlist if present
print('\n--- swift/objc markers ---')
print('  objc classlist marker:', d_pool.count(b'__objc_classlist'), 'selrefs:', d_pool.count(b'__objc_selrefs'))
print('  il2cpp:', d_pool.count(b'il2cpp'), 'UnityFramework:', d_pool.count(b'UnityFramework'))
