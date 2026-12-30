import struct, os, sys, collections
from macho import MachO, OUT

m = MachO(os.path.join(OUT, 'pool')); d = m.d
print('size', len(d), 'uuid', m.info.get('uuid'))
cf = m.info['chained_fixups']; print('chained_fixups LC:', [hex(x) for x in cf])
ex = m.info['exports_trie']; print('exports trie LC:', [hex(x) for x in ex])
print('symtab', [hex(x) for x in m.info.get('symtab', ())])
print('dylibs count', len(m.dylibs), 'last 3', m.dylibs[-3:])
# sections containing the dataoff and candidate
for off, label in ((cf[0], 'LC dataoff'), (0x4ab0000, 'found hdr')):
    off2 = m.addr2off(m.off2addr(off) or 0)
    print(label, hex(off), '-> vmaddr', hex(m.off2addr(off) or 0))
    print('  bytes:', d[off:off+40].hex())
    v = struct.unpack_from('<IIIIIII', d, off)
    print('  u32s:', [hex(x) for x in v])

# search for a valid header in the neighborhood of LC dataoff
dataoff, datasize = cf
print('dataoff region ends', hex(dataoff+datasize))
# check what's at LC dataoff
for cand in (dataoff, 0x4ab0000):
    ver, so, io, syo, ic, ifmt, sfmt = struct.unpack_from('<IIIIIII', d, cand)
    print('cand %#x: ver %#x starts_off %#x imports_off %#x syms_off %#x imports_count %d fmt %d symfmt %d' % (cand, ver, so, io, syo, ic, ifmt, sfmt))
    # symbols
    if 0 < ic < 100000 and ver == 0:
        syms = []
        for i in range(ic):
            if ifmt == 1:
                v = struct.unpack_from('<I', d, cand + io + i*4)[0]
                lib = v & 0xff; weak = (v >> 8) & 1; no = v >> 9
            elif ifmt == 2:
                v1, v2 = struct.unpack_from('<II', d, cand + io + i*8)
                lib = v1 & 0xff; weak = (v1 >> 8) & 1; no = v1 >> 9
            else:
                v1, v2 = struct.unpack_from('<II', d, cand + io + i*8)
                lib = v1 & 0xffff; weak = (v1 >> 16) & 1; no = v1 >> 17
            s = cand + syo + no
            nm = d[s:d.index(b'\0', s)]
            syms.append((lib, weak, nm))
        print('  imports parsed:', len(syms))
        hits = [(i, l, w, nm) for i, (l, w, nm) in enumerate(syms) if l == 106 or nm == b'b0']
        print('  b0/libloader hits:', hits[:10])
        # libs ordinal counts
        c = collections.Counter(l for l, w, nm in syms)
        print('  ord 106 count', c.get(106))
        print('  last 8 syms:', [(l, nm.decode(errors='replace')) for l, w, nm in syms[-8:]])
