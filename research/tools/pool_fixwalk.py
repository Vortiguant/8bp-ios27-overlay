import struct, os, sys, collections, struct
from macho import MachO, OUT

m = MachO(os.path.join(OUT, 'pool')); d = m.d
FOFF = 0x4ab0000
ver, starts_off, imports_off, symbols_off, imports_count, imports_format, symbols_format = struct.unpack_from('<7I', d, FOFF)
assert ver == 0 and imports_format == 1
imports = []
for i in range(imports_count):
    v = struct.unpack_from('<I', d, FOFF + imports_off + i*4)[0]
    lib = v & 0xff; weak = (v >> 8) & 1; no = v >> 9
    s = FOFF + symbols_off + no
    imports.append((lib, weak, d[s:d.index(b'\0', s)].decode(errors='replace')))
seg_count = struct.unpack_from('<I', d, FOFF + starts_off)[0]
seg_info = struct.unpack_from('<%dI' % seg_count, d, FOFF + starts_off + 4)
print('seg_count', seg_count, 'seg_info_off', [hex(x) for x in seg_info])

segs = []
for cmd, o, cs in m.cmds:
    if cmd == 0x19:
        name = d[o+8:o+24].split(b'\0')[0].decode()
        vm, vs, fo, fs = struct.unpack_from('<QQQQ', d, o+24)
        segs.append((name, vm, vs, fo, fs))

all_binds = []  # (slot_addr, imp_index, addend)
rebase_cnt = 0
for si, off in enumerate(seg_info):
    name, vm, vs, fo, fs = segs[si]
    if off == 0: continue
    p = FOFF + starts_off + off
    size, page_size, pfmt, seg_off, maxvp, pc = struct.unpack_from('<IHHQIH', d, p)
    print('seg', name, 'size', hex(size), 'page_size', hex(page_size), 'fmt', pfmt, 'seg_off', hex(seg_off), 'maxv', maxvp, 'pages', pc)
    page_start = struct.unpack_from('<%dH' % pc, d, p + 22)
    for pg in range(pc):
        ps = page_start[pg]
        if ps == 0xFFFF: continue
        # page offset within segment = pg*page_size ; chain starts at ps*4
        cur = pg * page_size + ps * 4
        while True:
            va = vm + cur
            foff = m.addr2off(va)
            v = struct.unpack_from('<Q', d, foff)[0]
            nxt = (v >> 51) & 0xFFF
            is_bind = (v >> 63) & 1
            if is_bind:
                ordinal = v & 0xFFFFFF
                addend = (v >> 24) & 0xFF
                all_binds.append((va, ordinal, addend))
            else:
                rebase_cnt += 1
            if nxt == 0: break
            cur += nxt * 4
print('total binds', len(all_binds), 'rebases', rebase_cnt)

targets = [(va, o, add) for va, o, add in all_binds if o == 1212]
print('binds of b0 (import 1212):', [(hex(va), add) for va, o, add in targets])
# bind histogram by import
hist = collections.Counter(o for va, o, a in all_binds)
print('distinct imports bound:', len(hist), 'imports never bound:', imports_count - len(hist))
print('top bound:', [(imports[o][2], n) for o, n in hist.most_common(15)])
# save
import json
json.dump({'binds': [(hex(va), o, a, imports[o][0], imports[o][2]) for va, o, a in all_binds]}, open(os.path.join(OUT, 'pool_binds.json'), 'w'))
for va, o, a in targets:
    print('  b0 slot %#x (import %s from %s)' % (va, imports[o][2], m.dylibs[106-1]))
    # find section
    for cmd, oo, cs in m.cmds:
        if cmd == 0x19:
            nm = d[oo+8:oo+24].split(b'\0')[0].decode(); v0, vsz, f0, fsz = struct.unpack_from('<QQQQ', d, oo+24)
            ns = struct.unpack_from('<I', d, oo+64)[0]; so = oo + 72
            for _ in range(ns):
                sn = d[so:so+16].split(b'\0')[0].decode(); sa, sz, sf, *_ = struct.unpack_from('<QQIIIII', d, so+32)
                if sa <= va < sa + sz: print('   in section', nm + '.' + sn, 'offset in sect', hex(va - sa))
                so += 80
# export trie parse at 0x4ada1e8 (fixed)
def parse_trie(foff, size):
    out = []
    def uleb(p):
        r = 0; s = 0
        while True:
            b = d[p]; p += 1; r |= (b & 0x7f) << s; s += 7
            if not b & 0x80: break
        return r, p
    def go(o, prefix):
        p = foff + o
        tsize, p = uleb(p)
        endterm = p + tsize
        if tsize:
            flags, q = uleb(p)
            if flags & 0x08: out.append((prefix, 'reexport', flags, q))
            elif flags & 0x10: out.append((prefix, 'stub', flags, q))
            else:
                addr, q = uleb(q)
                out.append((prefix, addr, flags))
        p = endterm
        nchild = d[p]; p += 1
        for _ in range(nchild):
            e = d.index(b'\0', p); edge = d[p:e].decode(errors='replace'); p = e + 1
            child, p = uleb(p)
            go(child, prefix + edge)
    go(0, '')
    return out
ex = parse_trie(0x4ada1e8, 0x1a9c50)
print('exports:', len(ex))
byname = {e[0]: e for e in ex}
print('has _b0?', '_b0' in byname, 'has main?', [e for e in ex if 'main' in e[0].lower()][:5])
print('exports with appdome/b0:', [e for e in ex if 'b0' in e[0].lower() or 'appdome' in e[0].lower()][:10])
json.dump(ex, open(os.path.join(OUT, 'pool_exports.json'), 'w'))
print('first 15 exports:', [(e[0], hex(e[1]) if isinstance(e[1], int) else e[1]) for e in ex[:15]])

