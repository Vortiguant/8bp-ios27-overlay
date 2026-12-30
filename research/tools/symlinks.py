import struct, os

OUT = r'C:\Users\naira\AppData\Local\Temp\opencode\poolinspect'
DYLIB_CMDS = {0xc, 0x80000018, 0x8000001f, 0x20, 0x23}


def load_cmds(d):
    magic, cputype, cpusub, ftype, ncmds, sizeofcmds, flags, reserved = struct.unpack_from('<IIIIIIII', d, 0)
    off = 32
    cmds = []
    for _ in range(ncmds):
        cmd, cmdsize = struct.unpack_from('<II', d, off)
        cmds.append((cmd, off, cmdsize))
        off += cmdsize
    return cmds


def uleb(d, off):
    r = 0; s = 0
    while True:
        b = d[off]; off += 1
        r |= (b & 0x7f) << s
        if not (b & 0x80): break
        s += 7
    return r, off


def export_trie(d, base, size):
    out = []
    end = base + size

    def walk(off, prefix):
        p = base + off
        if p >= end: return
        tsize, p = uleb(d, p)
        if tsize:
            tend = p + tsize
            flags, q = uleb(d, p)
            if flags & 0x08:  # reexport
                ordinal, q = uleb(d, q)
                name = d[q:d.index(b'\0', q)].decode()
                out.append((prefix, flags, f'reexport ord={ordinal} {name}'))
            else:
                addr, q = uleb(d, q)
                out.append((prefix, flags, hex(addr)))
            p = tend
        if p >= end: return
        nchild = d[p]; p += 1
        for _ in range(nchild):
            e = d.index(b'\0', p)
            edge = d[p:e].decode(errors='replace')
            p = e + 1
            child, p = uleb(d, p)
            walk(child, prefix + edge)

    walk(0, '')
    return out


# ---------- libloader ----------
d = open(os.path.join(OUT, 'libloader'), 'rb').read()
cmds = load_cmds(d)
print('=== libloader exports ===')
for cmd, off, cmdsize in cmds:
    if cmd in (0x22, 0x80000022):
        vals = struct.unpack_from('<IIIIIIIIII', d, off+8)
        export_off, export_size = vals[8], vals[9]
        print(f'  LC_DYLD_INFO export_off={export_off:#x} size={export_size}')
        for name, flags, val in export_trie(d, export_off, export_size):
            print(f'    {name}  flags={flags:#x} {val}')
    elif cmd == 0x80000034:
        export_off, export_size = struct.unpack_from('<II', d, off+8)
        print(f'  LC_DYLD_EXPORTS_TRIE off={export_off:#x} size={export_size}')
        for name, flags, val in export_trie(d, export_off, export_size):
            print(f'    {name}  flags={flags:#x} {val}')
    elif cmd == 0x2:
        symoff, nsyms, stroff, strsize = struct.unpack_from('<IIII', d, off+8)
        ext = []
        for i in range(nsyms):
            n_strx, n_type, n_sect, n_desc, n_value = struct.unpack_from('<IBBHQ', d, symoff + i*16)
            e = d.index(b'\0', stroff + n_strx)
            nm = d[stroff + n_strx:e].decode(errors='replace')
            if (n_type & 0x0e) == 0x0e and (n_type & 1):
                ext.append(nm)
        print(f'  LC_SYMTAB nsyms={nsyms} ext_defined={len(ext)} sample={ext[:40]}')

# ---------- pool ----------
d = open(os.path.join(OUT, 'pool'), 'rb').read()
cmds = load_cmds(d)
dylibs = []
for cmd, off, cmdsize in cmds:
    if cmd in DYLIB_CMDS:
        nm_off = struct.unpack_from('<I', d, off+8)[0]
        dylibs.append(d[off+nm_off:off+cmdsize].split(b'\0')[0].decode(errors='replace'))
print(f'\n=== pool dylibs ({len(dylibs)}) last 3 ===')
for i in range(len(dylibs)-3, len(dylibs)):
    print(f'  ordinal {i+1}: {dylibs[i]}')
print('  libloader ordinal =', len(dylibs) if dylibs[-1].endswith('libloader') else None)

for cmd, off, cmdsize in cmds:
    if cmd == 0x80000033:
        foff, fsize = struct.unpack_from('<II', d, off+8)
        ver, starts_off, imports_off, symbols_off, imports_count, imports_format, symbols_format = struct.unpack_from('<IIIIIII', d, foff)
        print(f'chained fixups: ver={ver} imports_count={imports_count} fmt={imports_format} symfmt={symbols_format}')
        imports = []
        for i in range(imports_count):
            if imports_format == 1:
                v = struct.unpack_from('<I', d, foff + imports_off + i*4)[0]
                lib_ord = v & 0xff; weak = (v >> 8) & 1; name_off = v >> 9
            elif imports_format == 2:
                v1, v2 = struct.unpack_from('<II', d, foff + imports_off + i*8)
                lib_ord = v1 & 0xff; weak = (v1 >> 8) & 1; name_off = v1 >> 9
            elif imports_format == 3:
                v1, v2 = struct.unpack_from('<II', d, foff + imports_off + i*8)
                lib_ord = v1 & 0xffff; weak = (v1 >> 16) & 1; name_off = v1 >> 17
            else:
                break
            s = foff + symbols_off + name_off
            nm = d[s:d.index(b'\0', s)].decode(errors='replace')
            imports.append((lib_ord, nm, weak))
        ll = [nm for lo, nm, w in imports if dylibs[-1].endswith('libloader') and lo == len(dylibs)]
        print(f'imports from libloader: {len(ll)}')
        for nm in ll[:100]:
            print('   ', nm)
        hits = [nm for lo, nm, w in imports if 'appdome' in nm.lower() or nm.startswith('_ad_') or nm in ('_b0',)]
        print('appdome-ish imports anywhere:', hits[:40])
        # count imports per lib for context
        from collections import Counter
        c = Counter(lo for lo, nm, w in imports)
        print('top ordinals by import count:', [(o, dylibs[o-1].split('/')[-1] if 0 < o <= len(dylibs) else o, n) for o, n in c.most_common(8)])
