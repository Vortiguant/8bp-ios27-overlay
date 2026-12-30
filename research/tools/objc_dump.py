#!/usr/bin/env python3
# objc_dump.py - Mach-O arm64 chained-fixup ObjC metadata parser for 8BP pool 56.36.1
# Usage:
#   python objc_dump.py list [pattern]
#   python objc_dump.py show ClassName [ClassName...] [--methods] [--supers]
#   python objc_dump.py json out.json
#   python objc_dump.py selrefs "selname" ...
import struct, os, sys, json

OUT = r'C:\Users\naira\AppData\Local\Temp\opencode\poolinspect'
POOL = os.path.join(OUT, 'pool')
BASE = 0x100000000
# NOTE: LC_DYLD_CHAINED_FIXUPS has dataoff=0x4ada1e8, datasize=0x1a9c50, but the real
# dyld_chained_fixups header lives at file 0x4ab0000 (start of __LINKEDIT).
# 0x4ab0000 + 0x2a1e8 == 0x4ada1e8, so the LC dataoff is relative to __LINKEDIT start.
FIX_OFF = 0x4ab0000

d = open(POOL, 'rb').read()

# ---------- segments / sections ----------
def parse_load_commands():
    ncmds = struct.unpack_from('<I', d, 16)[0]
    off = 32
    segs = []
    sects = {}
    for _ in range(ncmds):
        cmd, cmdsize = struct.unpack_from('<II', d, off)
        if cmd == 0x19:
            name = d[off+8:off+24].split(b'\0')[0].decode()
            vmaddr, vmsize, fileoff, filesize, maxprot, initprot, nsects, flags = struct.unpack_from('<QQQQiiII', d, off+24)
            segs.append((name, vmaddr, vmsize, fileoff, filesize, initprot, nsects))
            for i in range(nsects):
                so = off + 72 + i*80
                sname = d[so:so+16].split(b'\0')[0].decode()
                segname = d[so+16:so+32].split(b'\0')[0].decode()
                addr, size = struct.unpack_from('<QQ', d, so+32)
                foff, align = struct.unpack_from('<II', d, so+48)
                sects.setdefault(sname, []).append((segname, addr, size, foff))
        off += cmdsize
    return segs, sects

SEGS, SECTS = parse_load_commands()

def voff(va):
    """file offset for a vmaddr; fileoff == va - BASE for all mapped data here"""
    return va - BASE

def cstr(va):
    fo = voff(va)
    e = d.index(b'\0', fo)
    return d[fo:e].decode('utf-8', 'replace')

# ---------- chained fixups (DYLD_CHAINED_PTR_64 / ptr_format 6) ----------
def build_fixups():
    f = FIX_OFF
    ver, so, io, syo, ic, ifmt, sfmt = struct.unpack_from('<IIIIIII', d, f)
    assert ver == 0 and ifmt == 1 and sfmt == 0, (ver, ifmt, sfmt)
    import_names = []
    for i in range(ic):
        v = struct.unpack_from('<I', d, f+io+i*4)[0]
        no = v >> 9
        s = f + syo + no
        import_names.append(d[s:d.index(b'\0', s)].decode('utf-8', 'replace'))
    img = struct.unpack_from('<I', d, f+so)[0]
    seg_info_offs = struct.unpack_from(f'<{img}I', d, f+so+4)
    fix = {}
    for si, o2 in enumerate(seg_info_offs):
        if o2 == 0:
            continue
        p = f + so + o2
        size, page_size, ptr_fmt, seg_off, max_valid, page_count = struct.unpack_from('<IHHQIH', d, p)
        assert ptr_fmt == 6, f'seg {si}: ptr_fmt {ptr_fmt} unsupported'
        starts = struct.unpack_from(f'<{page_count}H', d, p+22)
        for pi, st in enumerate(starts):
            if st == 0xFFFF:
                continue
            if st & 0x8000:
                raise RuntimeError(f'multi-start page {pi} seg {si}: {st:#x}')
            base = seg_off + pi*page_size
            loc = base + st
            while True:
                v = struct.unpack_from('<Q', d, loc)[0]
                bind = v >> 63
                nxt = (v >> 51) & 0xfff
                if bind:
                    ordinal = v & 0xffffff
                    addend = (v >> 24) & 0xff
                    if addend & 0x80:
                        addend -= 0x100
                    fix[loc] = ('bind', import_names[ordinal], addend)
                else:
                    tgt = v & ((1 << 36) - 1)
                    high8 = (v >> 36) & 0xff
                    fix[loc] = ('rebase', BASE + tgt, high8)
                if nxt == 0:
                    break
                loc += nxt * 4
    return fix, import_names

FIXUPS, IMPORTS = build_fixups()

def ptr(va):
    """resolve a pointer-sized field at vmaddr va. returns int vmaddr, or ('bind', name, addend)"""
    fo = voff(va)
    if fo in FIXUPS:
        f = FIXUPS[fo]
        if f[0] == 'rebase':
            return f[1]
        return f
    v = struct.unpack_from('<Q', d, fo)[0]
    return v

def deref(va):
    """deref pointer at vmaddr va, returns int or None if bind/zero"""
    v = ptr(va)
    if isinstance(v, tuple) or v == 0:
        return None
    return v

def read_u32(va):
    return struct.unpack_from('<I', d, voff(va))[0]

def read_i32(va):
    return struct.unpack_from('<i', d, voff(va))[0]

def read_u64(va):
    return struct.unpack_from('<Q', d, voff(va))[0]

# ---------- ObjC metadata ----------
def parse_method_list(va):
    """returns list of (selname, types, imp_vmaddr)"""
    if not va:
        return []
    try:
        ef = read_u32(va)
        count = read_u32(va+4)
    except Exception:
        return []
    if count == 0 or count > 20000:
        return []
    out = []
    if ef & 0x80000000:
        # relative method list: 3 x int32 per entry
        esize = ef & 0xFFFF
        if esize < 12:
            esize = 12
        for i in range(count):
            e = va + 8 + i*esize
            try:
                name_rel = read_i32(e)
                types_rel = read_i32(e+4)
                imp_rel = read_i32(e+8)
                name_va = e + name_rel
                types_va = e + 4 + types_rel
                imp_va = e + 8 + imp_rel
                # name_va may point at a selref (pointer to methname cstr) or directly at cstr
                sel = None
                try:
                    p = ptr(name_va)
                    if isinstance(p, int) and not isinstance(p, tuple) and p >= BASE:
                        # selref -> points to methname cstr or to a sel struct
                        tgt = p
                        if 0x103c07f00 <= tgt < 0x103ed0b9a:
                            sel = cstr(tgt)
                        else:
                            sel = cstr(name_va) if False else cstr(tgt)
                    else:
                        sel = cstr(name_va)
                except Exception:
                    try:
                        sel = cstr(name_va)
                    except Exception:
                        sel = '?'
                # types: relative to the types field itself
                try:
                    t = ptr(types_va)
                    if isinstance(t, int) and 0x1038c0cd0 <= t < 0x103ee2000:
                        types = cstr(t)
                    else:
                        types = cstr(types_va)
                except Exception:
                    types = '?'
                out.append((sel, types, imp_va))
            except Exception as ex:
                out.append(('?', '?', 0))
    else:
        esize = ef & 0xFFFF
        if esize < 24:
            esize = 24
        for i in range(count):
            e = va + 8 + i*esize
            name_p = deref(e)
            types_p = deref(e+8)
            imp_p = deref(e+16)
            sel = '?'
            try:
                if name_p:
                    sel = cstr(name_p)
                else:
                    # maybe raw selref pointer is not fixed up
                    raw = read_u64(e)
                    if raw >= BASE:
                        sel = cstr(raw)
            except Exception:
                pass
            types = '?'
            try:
                if types_p:
                    types = cstr(types_p)
            except Exception:
                pass
            out.append((sel, types, imp_p or 0))
    return out

def parse_ivar_list(va):
    """returns list of dict(name, type, offset, size, align)"""
    if not va:
        return []
    try:
        ef = read_u32(va)
        count = read_u32(va+4)
    except Exception:
        return []
    if count == 0 or count > 5000:
        return []
    esize = ef & 0xFFFF
    if esize < 32:
        esize = 32
    out = []
    for i in range(count):
        e = va + 8 + i*esize
        try:
            off_ptr = deref(e)
            name_p = deref(e+8)
            type_p = deref(e+16)
            align_raw = read_u32(e+24)
            size = read_u32(e+28)
            name = cstr(name_p) if name_p else '?'
            typ = cstr(type_p) if type_p else '?'
            off = None
            if off_ptr:
                # __objc_ivar slot: uint32 offset (mask low flag bits if any)
                raw = read_u32(off_ptr)
                off = raw
            out.append({'name': name, 'type': typ, 'offset': off, 'size': size, 'align': align_raw})
        except Exception as ex:
            out.append({'name': '?', 'type': '?', 'offset': None, 'size': 0, 'align': 0, 'err': str(ex)})
    return out

def parse_class_ro(va):
    """returns dict from class_ro_t"""
    flags = read_u32(va)
    instanceStart = read_u32(va+4)
    instanceSize = read_u32(va+8)
    reserved = read_u32(va+12)
    ivarLayout = deref(va+16)
    name_p = deref(va+24)
    baseMethods = deref(va+32)
    baseProtocols = deref(va+40)
    ivars = deref(va+48)
    weakIvarLayout = deref(va+56)
    baseProperties = deref(va+64)
    name = cstr(name_p) if name_p else '?'
    return {
        'ro_va': va, 'flags': flags, 'instanceStart': instanceStart, 'instanceSize': instanceSize,
        'name': name, 'baseMethods': baseMethods, 'baseProtocols': baseProtocols,
        'ivars': ivars, 'baseProperties': baseProperties, 'weakIvarLayout': weakIvarLayout,
        'ivarLayout': ivarLayout,
    }

class ClassInfo:
    __slots__ = ('va', 'name', 'super_va', 'super_name', 'meta_va', 'ro', 'is_meta', 'ivars', 'methods', 'class_methods', 'protocols_count', 'props_count', 'raw_isa', 'raw_data')
    def __repr__(self):
        return f'<ClassInfo {self.name} size={self.ro["instanceSize"]:#x}>'

def parse_class(cva, is_meta=False):
    ci = ClassInfo()
    ci.va = cva
    ci.is_meta = is_meta
    try:
        isa = deref(cva)
        super_p = deref(cva+8)
        data_p = deref(cva+32)
        ci.raw_isa = isa
        ci.raw_data = data_p
        ci.super_va = super_p
        ci.meta_va = isa
        if not data_p:
            raise ValueError('no data ptr')
        ro_va = data_p & ~7
        ci.ro = parse_class_ro(ro_va)
        ci.name = ci.ro['name']
        ci.ivars = parse_ivar_list(ci.ro['ivars']) if not is_meta else []
        ci.methods = parse_method_list(ci.ro['baseMethods']) if ci.ro['baseMethods'] else []
        ci.protocols_count = 0
        ci.props_count = 0
        if ci.ro['baseProperties']:
            try:
                ci.props_count = read_u32(ci.ro['baseProperties']+4)
            except Exception:
                pass
    except Exception as ex:
        ci.name = f'<err {cva:#x}: {ex}>'
        ci.ro = {'instanceSize': 0, 'instanceStart': 0, 'flags': 0, 'name': ci.name, 'ivars': 0, 'baseMethods': 0, 'baseProperties': 0, 'baseProtocols': 0, 'ro_va': 0}
        ci.ivars = []
        ci.methods = []
        ci.super_va = None
        ci.protocols_count = 0
        ci.props_count = 0
    return ci

_CLASSES = None
_BY_VA = None
_BY_NAME = None

def load_classes():
    global _CLASSES, _BY_VA, _BY_NAME
    if _CLASSES is not None:
        return _CLASSES
    cl_sec = SECTS['__objc_classlist'][0]
    start, size = cl_sec[1], cl_sec[2]
    n = size // 8
    classes = []
    by_va = {}
    by_name = {}
    for i in range(n):
        p = deref(start + i*8)
        if not p:
            continue
        ci = parse_class(p)
        classes.append(ci)
        by_va[p] = ci
        by_name.setdefault(ci.name, ci)
    # attach superclass names (parse superclass on demand if not in list e.g. external)
    for ci in classes:
        sv = ci.super_va
        if sv:
            sc = by_va.get(sv)
            if sc is None:
                sc = parse_class(sv)
                by_va[sv] = sc
            ci.super_name = sc.name
        else:
            ci.super_name = None
    _CLASSES, _BY_VA, _BY_NAME = classes, by_va, by_name
    return classes

def get_class(name):
    load_classes()
    return _BY_NAME.get(name)

def inherited_ivars(ci):
    load_classes()
    chain = []
    cur = ci
    seen = set()
    while cur is not None and cur.va not in seen and cur.name and not cur.name.startswith('<err'):
        seen.add(cur.va)
        chain.append(cur)
        if not cur.super_va:
            break
        cur = _BY_VA.get(cur.super_va) or parse_class(cur.super_va)
    out = []
    for c in reversed(chain):
        for iv in c.ivars:
            d2 = dict(iv)
            d2['owner'] = c.name
            out.append(d2)
    return out

def all_methods(ci, class_methods=False, include_supers=True):
    load_classes()
    chain = []
    cur = ci
    seen = set()
    while cur is not None and cur.va not in seen and cur.name and not cur.name.startswith('<err'):
        seen.add(cur.va)
        chain.append(cur)
        if not include_supers or not cur.super_va:
            break
        cur = _BY_VA.get(cur.super_va) or parse_class(cur.super_va)
    out = []
    for c in chain:
        src = c.methods
        if class_methods:
            m = parse_class(c.meta_va, is_meta=True) if c.meta_va else None
            src = m.methods if m else []
        for sel, types, imp in src:
            out.append((sel, types, imp, c.name))
    return out

# ---------- CLI ----------
if __name__ == '__main__':
    args = sys.argv[1:]
    if not args or args[0] == 'list':
        pat = args[1].lower() if len(args) > 1 else ''
        load_classes()
        for c in sorted(_CLASSES, key=lambda x: x.name):
            if pat in c.name.lower():
                print(f'{c.name}\tsize={c.ro["instanceSize"]:#x}\tsuper={c.super_name}\tivars={len(c.ivars)}')
    elif args[0] == 'show':
        names = [a for a in args[1:] if not a.startswith('--')]
        flags = set(a for a in args[1:] if a.startswith('--'))
        load_classes()
        for nm in names:
            c = get_class(nm)
            if not c:
                print(f'!! class not found: {nm}')
                continue
            print(f'\n=== {c.name} === va={c.va:#x} ro={c.ro["ro_va"]:#x} super={c.super_name} instanceStart={c.ro["instanceStart"]:#x} instanceSize={c.ro["instanceSize"]:#x} flags={c.ro["flags"]:#x} props={c.props_count}')
            ivs = inherited_ivars(c) if '--noinherit' not in flags else [dict(iv, owner=c.name) for iv in c.ivars]
            tmax = 100000 if '--fulltypes' in flags else 70
            for iv in sorted(ivs, key=lambda x: (x['offset'] is None, x['offset'] or 0)):
                o = f'{iv["offset"]:#x}' if iv['offset'] is not None else '?'
                typ = iv['type'] if len(iv['type']) <= tmax else iv['type'][:tmax] + f'...[{len(iv["type"])}ch]'
                print(f'  ivar {o:>6s} size={iv["size"]:<3d} {iv["owner"]}.{iv["name"]} : {typ}')
            if '--methods' in flags:
                for sel, types, imp, owner in all_methods(c, include_supers=('--nosupers' not in flags)):
                    print(f'  meth -[{owner} {sel}] imp={imp:#x} types={types}')
                for sel, types, imp, owner in all_methods(c, class_methods=True, include_supers=False):
                    print(f'  cmeth +[{owner} {sel}] imp={imp:#x} types={types}')
    elif args[0] == 'json':
        load_classes()
        out = {}
        for c in _CLASSES:
            out[c.name] = {
                'va': c.va, 'super': c.super_name, 'instanceStart': c.ro['instanceStart'],
                'instanceSize': c.ro['instanceSize'], 'flags': c.ro['flags'], 'ro_va': c.ro['ro_va'],
                'ivars': c.ivars,
                'methods': [{'sel': s, 'types': t, 'imp': imp} for s, t, imp in c.methods],
            }
        json.dump(out, open(args[1], 'w'))
        print('wrote', args[1], len(out), 'classes')
    elif args[0] == 'selrefs':
        # search __objc_selrefs for exact selector name
        sec = SECTS['__objc_selrefs'][0]
        start, size = sec[1], sec[2]
        want = set(a.encode() for a in args[1:])
        for i in range(size // 8):
            va = start + i*8
            p = deref(va)
            if not p:
                continue
            try:
                s = cstr(p)
            except Exception:
                continue
            if not want or s.encode() in want:
                print(f'selref {va:#x} -> {p:#x} {s!r}')
    elif args[0] == 'selxref':
        # find selrefs (slots) whose target name matches, via relative name offset scan not needed
        pass
