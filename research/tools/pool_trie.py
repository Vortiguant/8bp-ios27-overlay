import struct, os, sys
from macho import MachO, OUT, uleb

m = MachO(os.path.join(OUT, 'pool')); d = m.d

def parse_export_trie(foff, size, verbose=True):
    out = []
    def go(o, prefix):
        p = foff + o
        tsize, p = uleb(d, p)
        if tsize:
            flags, p2 = uleb(d, p)
            if flags & 0x08:
                out.append((prefix, 'reexport', flags))
            elif flags & 0x10:
                out.append((prefix, 'stub', flags))
            else:
                addr, p2 = uleb(d, p2)
                out.append((prefix, addr, flags))
        if p - foff >= size: return
        nchild = d[p]; p += 1
        for _ in range(nchild):
            e = d.index(b'\0', p)
            edge = d[p:e].decode(errors='replace'); p = e + 1
            child, p = uleb(d, p)
            if child == 0 or child >= size:
                raise ValueError('bad child %#x at %#x' % (child, p))
            go(child, prefix + edge)
    try:
        go(0, '')
    except Exception as ex:
        if verbose: print('  trie parse stopped: %r; exports so far %d' % (ex, len(out)))
    return out

for name, foff, size in (('0x4ab0000 (LC exports trie)', 0x4ab0000, 0x2a1e8), ('0x4ada1e8 (LC chained fixups)', 0x4ada1e8, 0x1a9c50)):
    ex = parse_export_trie(foff, size)
    print(name, '-> exports parsed:', len(ex))
    for e in ex[:12]:
        print('   ', e if isinstance(e[1], str) else (e[0], hex(e[1]), e[2]))
    if len(ex) > 12:
        print('    ... last:', ex[-3:])
