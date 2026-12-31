#!/usr/bin/env python3
"""Pack GameTools.dylib and the libloader shim into the 8 Ball Pool IPA.

Pure Python 3.13 stdlib. The packer never rewrites Mach-O payloads: it inserts a
single LC_LOAD_DYLIB command into `Payload/pool.app/pool` at the end of the
existing load commands (inside the 0x4000-byte header, no byte shifting, file
size unchanged), adds the dylib under `Payload/pool.app/Frameworks/`, optionally
replaces the libloader framework binary with the shim, and rewrites the zip
deterministically. A JSON manifest is written next to the output IPA.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import struct
import sys
import zipfile
from collections import Counter
from pathlib import Path

EXPECTED_POOL_SHA256 = "f26e002233291b1405025866b634b7663f0a88834e25357665e36248cf644c90"
EXPECTED_POOL_SIZE = 82_954_064
ORIGINAL_LIBLOADER_SHA256 = "0ca763b2c4cceb611e850e930943557a1880331d9af85004387f1830afd81b37"

POOL_ENTRY = "Payload/pool.app/pool"
LIBLOADER_ENTRY = "Payload/pool.app/Frameworks/libloader.framework/libloader"
FRAMEWORKS_PREFIX = "Payload/pool.app/Frameworks/"
DEFAULT_DYLIB_NAME = "GameTools.dylib"

# Fixed timestamp for modified/new zip entries so repeated packs are byte-stable.
FIXED_DATE_TIME = (2026, 1, 1, 0, 0, 0)
# Frameworks in the source IPA are 0755; the injected dylib must match so the
# on-device signer/launchd does not see an unexecutable payload.
NEW_FILE_UNIX_ATTR = 0o100755 << 16

MH_MAGIC_64 = 0xFEEDFACF
CPU_TYPE_ARM64 = 0x0100000C
MH_EXECUTE = 2
MH_DYLIB = 6
MACH_HEADER_SIZE = 32
MAX_NCMDS = 10_000

LC_LOAD_DYLIB = 0x0C
LC_ID_DYLIB = 0x0D
LC_SEGMENT_64 = 0x19
DYLIB_CMD_HEADER_SIZE = 24
DYLIB_TIMESTAMP = 2
# Fallback only used by low-level helpers that are not given a dylib payload;
# pack_ipa always copies the versions from the payload's LC_ID_DYLIB.
DYLIB_VERSION = 0x00010000

DYLIB_COMMAND_NAMES = {
    0x0C: "LC_LOAD_DYLIB",
    0x80000018: "LC_LOAD_WEAK_DYLIB",
    0x8000001F: "LC_REEXPORT_DYLIB",
    0x80000023: "LC_LOAD_UPWARD_DYLIB",
    0x20: "LC_LAZY_LOAD_DYLIB",
}

_DYLIB_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*\.dylib$")
_MAX_DYLIB_PATH_BYTES = 4096


class PackError(Exception):
    """User-facing packaging failure."""


class MachOError(Exception):
    """Malformed or unsupported Mach-O image."""


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_dylib_name(name: str) -> str:
    if (
        not name
        or len(name) > 200
        or "/" in name
        or "\\" in name
        or "\x00" in name
        or ".." in name
        or not _DYLIB_NAME_RE.match(name)
    ):
        raise PackError(
            f"invalid --name {name!r}: expected a plain file name ending in .dylib "
            "(letters, digits, '.', '_', '-'; no path separators)"
        )
    return name


def parse_macho(data: bytes) -> dict:
    """Parse a thin little-endian 64-bit Mach-O header and its load commands."""
    if len(data) < MACH_HEADER_SIZE:
        raise MachOError(f"file too small for a 64-bit Mach-O header ({len(data)} bytes)")
    magic, cputype, cpusubtype, filetype, ncmds, sizeofcmds, flags, reserved = struct.unpack_from(
        "<IIIIIIII", data, 0
    )
    if magic != MH_MAGIC_64:
        raise MachOError(f"not a 64-bit little-endian Mach-O (magic 0x{magic:08x}, want 0x{MH_MAGIC_64:08x})")
    if ncmds >= MAX_NCMDS:
        raise MachOError(f"ncmds {ncmds} exceeds sanity bound {MAX_NCMDS}")
    if sizeofcmds > len(data) - MACH_HEADER_SIZE:
        raise MachOError(f"sizeofcmds {sizeofcmds} exceeds file size {len(data)}")

    end = MACH_HEADER_SIZE + sizeofcmds
    commands: list[dict] = []
    offset = MACH_HEADER_SIZE
    for index in range(ncmds):
        if offset + 8 > end:
            raise MachOError(f"load command {index} header at 0x{offset:x} crosses sizeofcmds end 0x{end:x}")
        cmd, cmdsize = struct.unpack_from("<II", data, offset)
        if cmdsize < 8:
            raise MachOError(f"load command {index} at 0x{offset:x} has invalid cmdsize {cmdsize}")
        if cmdsize % 4 != 0:
            raise MachOError(f"load command {index} at 0x{offset:x} has unaligned cmdsize {cmdsize}")
        if offset + cmdsize > end:
            raise MachOError(f"load command {index} at 0x{offset:x} overruns sizeofcmds end 0x{end:x}")
        entry = {
            "index": index,
            "cmd": cmd,
            "cmdsize": cmdsize,
            "offset": offset,
            "name": None,
            "timestamp": None,
            "current_version": None,
            "compatibility_version": None,
        }
        if cmd in DYLIB_COMMAND_NAMES or cmd == LC_ID_DYLIB:
            if cmdsize < DYLIB_CMD_HEADER_SIZE:
                raise MachOError(f"dylib command {index} at 0x{offset:x} is shorter than 24 bytes")
            nameoff, timestamp, current, compat = struct.unpack_from("<IIII", data, offset + 8)
            if nameoff < DYLIB_CMD_HEADER_SIZE or nameoff >= cmdsize:
                raise MachOError(f"dylib command {index} at 0x{offset:x} has invalid name offset {nameoff}")
            raw = data[offset + nameoff : offset + cmdsize]
            nul = raw.find(b"\x00")
            if nul < 0:
                raise MachOError(f"dylib command {index} at 0x{offset:x} has an unterminated name")
            entry["name"] = raw[:nul].decode("utf-8", errors="replace")
            entry["timestamp"] = timestamp
            entry["current_version"] = current
            entry["compatibility_version"] = compat
        commands.append(entry)
        offset += cmdsize

    if offset != end:
        raise MachOError(f"load commands end at 0x{offset:x} but sizeofcmds implies 0x{end:x}")

    return {
        "magic": magic,
        "cputype": cputype,
        "cpusubtype": cpusubtype,
        "filetype": filetype,
        "ncmds": ncmds,
        "sizeofcmds": sizeofcmds,
        "flags": flags,
        "reserved": reserved,
        "commands": commands,
        "commands_end": end,
    }


def first_section_offset(data: bytes, parsed: dict) -> int:
    """Smallest non-zero file offset of any section (or segment payload)."""
    candidates: list[int] = []
    for entry in parsed["commands"]:
        if entry["cmd"] != LC_SEGMENT_64:
            continue
        offset = entry["offset"]
        cmdsize = entry["cmdsize"]
        if cmdsize < 72:
            raise MachOError(f"LC_SEGMENT_64 at 0x{offset:x} is shorter than 72 bytes")
        fileoff, filesize = struct.unpack_from("<QQ", data, offset + 40)
        nsects = struct.unpack_from("<I", data, offset + 64)[0]
        if 72 + nsects * 80 > cmdsize:
            raise MachOError(f"LC_SEGMENT_64 at 0x{offset:x} declares {nsects} sections beyond cmdsize {cmdsize}")
        if filesize > 0 and fileoff > 0:
            candidates.append(fileoff)
        for sect_index in range(nsects):
            base = offset + 72 + sect_index * 80
            size = struct.unpack_from("<Q", data, base + 40)[0]
            sect_offset = struct.unpack_from("<I", data, base + 48)[0]
            if size > 0 and sect_offset > 0:
                candidates.append(sect_offset)
    if not candidates:
        raise MachOError("cannot locate the first section file offset (no LC_SEGMENT_64 sections)")
    return min(candidates)


def validate_arm64_macho(data: bytes, label: str = "payload") -> dict:
    try:
        parsed = parse_macho(data)
    except MachOError as exc:
        raise MachOError(f"{label}: {exc}") from None
    if parsed["cputype"] != CPU_TYPE_ARM64:
        raise MachOError(
            f"{label}: cputype 0x{parsed['cputype']:08x} is not arm64 (0x{CPU_TYPE_ARM64:08x})"
        )
    return parsed


def format_version(version: int) -> str:
    """Render a packed Mach-O dylib version (X.Y.Z) for logs/manifests."""
    major = (version >> 16) & 0xFFFF
    minor = (version >> 8) & 0xFF
    patch = version & 0xFF
    return f"{major}.{minor}.{patch}"


def parse_dylib_id(data: bytes, label: str = "dylib") -> dict:
    """Return the LC_ID_DYLIB fields of an arm64 MH_DYLIB payload.

    dyld refuses to load a client whose LC_LOAD_DYLIB compatibility_version is
    higher than the dylib's own LC_ID_DYLIB compatibility_version, so the load
    command we synthesize must copy these values from the real payload.
    """
    try:
        parsed = validate_arm64_macho(data, label)
    except MachOError:
        raise
    if parsed["filetype"] != MH_DYLIB:
        raise MachOError(
            f"{label}: filetype {parsed['filetype']} is not MH_DYLIB ({MH_DYLIB})"
        )
    ids = [cmd for cmd in parsed["commands"] if cmd["cmd"] == LC_ID_DYLIB]
    if not ids:
        raise MachOError(f"{label}: no LC_ID_DYLIB load command (cannot determine install name/version)")
    if len(ids) > 1:
        raise MachOError(f"{label}: {len(ids)} LC_ID_DYLIB load commands (expected exactly 1)")
    cmd = ids[0]
    if not cmd["name"]:
        raise MachOError(f"{label}: LC_ID_DYLIB has an empty install name")
    return {
        "name": cmd["name"],
        "timestamp": cmd["timestamp"],
        "current_version": cmd["current_version"],
        "compatibility_version": cmd["compatibility_version"],
    }


def build_load_dylib_command(
    path: str,
    *,
    current_version: int = DYLIB_VERSION,
    compatibility_version: int = DYLIB_VERSION,
) -> tuple[bytes, int]:
    try:
        raw = path.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise PackError(f"dylib path {path!r} is not valid UTF-8: {exc}") from None
    if b"\x00" in raw:
        raise PackError("dylib path contains a NUL byte")
    if len(raw) > _MAX_DYLIB_PATH_BYTES:
        raise PackError(f"dylib path is too long ({len(raw)} bytes)")
    for label, value in (
        ("current_version", current_version),
        ("compatibility_version", compatibility_version),
    ):
        if not isinstance(value, int) or value < 0 or value > 0xFFFFFFFF:
            raise PackError(f"invalid {label} {value!r} for LC_LOAD_DYLIB")
    cmdsize = DYLIB_CMD_HEADER_SIZE + ((len(raw) + 1 + 7) // 8) * 8
    header = struct.pack(
        "<IIIIII",
        LC_LOAD_DYLIB,
        cmdsize,
        DYLIB_CMD_HEADER_SIZE,
        DYLIB_TIMESTAMP,
        current_version,
        compatibility_version,
    )
    padding = b"\x00" * (cmdsize - DYLIB_CMD_HEADER_SIZE - len(raw))
    return header + raw + padding, cmdsize


def insert_load_dylib(
    pool: bytes,
    dylib_path: str,
    *,
    current_version: int = DYLIB_VERSION,
    compatibility_version: int = DYLIB_VERSION,
) -> tuple[bytes, dict]:
    """Return a copy of `pool` with LC_LOAD_DYLIB(dylib_path) appended in place."""
    parsed = validate_arm64_macho(pool, "pool")
    limit = first_section_offset(pool, parsed)
    old_end = MACH_HEADER_SIZE + parsed["sizeofcmds"]
    if old_end > limit:
        raise PackError(
            f"pool header is inconsistent: load commands end at 0x{old_end:x}, "
            f"past the first section at 0x{limit:x}"
        )

    existing = [cmd["name"] for cmd in parsed["commands"] if cmd["name"] is not None]
    if dylib_path in existing:
        raise PackError(f"pool already has a dylib load command for {dylib_path!r}; refusing duplicate")

    cmd_bytes, cmdsize = build_load_dylib_command(
        dylib_path,
        current_version=current_version,
        compatibility_version=compatibility_version,
    )
    slack = limit - old_end
    if cmdsize > slack:
        raise PackError(
            f"no room in pool header for LC_LOAD_DYLIB {dylib_path!r}: need {cmdsize} bytes, "
            f"slack is {slack} bytes ({slack:#x}) before first section at 0x{limit:x}"
        )

    new_ncmds = parsed["ncmds"] + 1
    new_sizeofcmds = parsed["sizeofcmds"] + cmdsize
    new_end = old_end + cmdsize

    buf = bytearray(pool)
    struct.pack_into("<II", buf, 16, new_ncmds, new_sizeofcmds)
    buf[old_end:new_end] = cmd_bytes
    buf[new_end:limit] = b"\x00" * (limit - new_end)
    new_pool = bytes(buf)

    info = {
        "old_ncmds": parsed["ncmds"],
        "new_ncmds": new_ncmds,
        "old_sizeofcmds": parsed["sizeofcmds"],
        "new_sizeofcmds": new_sizeofcmds,
        "command_offset": old_end,
        "cmdsize": cmdsize,
        "current_version": current_version,
        "compatibility_version": compatibility_version,
        "old_end": old_end,
        "new_end": new_end,
        "header_limit": limit,
        "slack_before": slack,
        "slack_after": limit - new_end,
    }
    return new_pool, info


def _read_entry(zin: zipfile.ZipFile, info: zipfile.ZipInfo) -> bytes:
    try:
        return zin.read(info)
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError) as exc:
        raise PackError(f"cannot read zip entry {info.filename!r}: {exc}") from None


def _copy_info(info: zipfile.ZipInfo) -> zipfile.ZipInfo:
    zi = zipfile.ZipInfo(filename=info.filename, date_time=info.date_time)
    zi.compress_type = info.compress_type
    zi.external_attr = info.external_attr
    zi.internal_attr = info.internal_attr
    zi.create_system = info.create_system
    zi.comment = info.comment
    return zi


def _modified_info(info: zipfile.ZipInfo) -> zipfile.ZipInfo:
    zi = zipfile.ZipInfo(filename=info.filename, date_time=FIXED_DATE_TIME)
    zi.compress_type = zipfile.ZIP_DEFLATED
    zi.external_attr = info.external_attr
    zi.internal_attr = info.internal_attr
    zi.create_system = info.create_system
    zi.comment = info.comment
    return zi


def _new_file_info(filename: str) -> zipfile.ZipInfo:
    zi = zipfile.ZipInfo(filename=filename, date_time=FIXED_DATE_TIME)
    zi.compress_type = zipfile.ZIP_DEFLATED
    zi.create_system = 3
    zi.external_attr = NEW_FILE_UNIX_ATTR
    return zi


def _load_dylib_bytes(path: Path, label: str) -> bytes:
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise PackError(f"cannot read {label} {str(path)!r}: {exc}") from None
    validate_arm64_macho(data, label)
    return data


def pack_ipa(
    *,
    ipa: os.PathLike | str,
    out: os.PathLike | str,
    dylib: os.PathLike | str | None = None,
    shim: os.PathLike | str | None = None,
    name: str = DEFAULT_DYLIB_NAME,
    no_dylib: bool = False,
    force: bool = False,
    quiet: bool = False,
) -> dict:
    ipa_p = Path(ipa)
    out_p = Path(out)
    manifest_p = Path(str(out_p) + ".manifest.json")

    if no_dylib and dylib is not None:
        raise PackError("--dylib and --no-dylib are mutually exclusive")
    if not no_dylib and dylib is None:
        raise PackError("--dylib is required unless --no-dylib is passed")
    if not ipa_p.is_file():
        raise PackError(f"input IPA not found: {str(ipa_p)!r}")

    ipa_real = ipa_p.resolve()
    out_real = out_p.resolve()
    if out_real == ipa_real or manifest_p.resolve() == ipa_real:
        raise PackError("--out must not be the input IPA (the source IPA is opened read-only)")
    if out_p.exists() and out_p.is_dir():
        raise PackError(f"--out is a directory: {str(out_p)!r}")

    dylib_p = Path(dylib) if dylib is not None else None
    shim_p = Path(shim) if shim is not None else None

    dylib_bytes: bytes | None = None
    dylib_entry: str | None = None
    new_dylib_path: str | None = None
    dylib_id: dict | None = None
    if dylib_p is not None:
        name = validate_dylib_name(name)
        dylib_bytes = _load_dylib_bytes(dylib_p, "dylib")
        new_dylib_path = "@rpath/" + name
        dylib_entry = FRAMEWORKS_PREFIX + name
        try:
            dylib_id = parse_dylib_id(dylib_bytes, "dylib")
        except MachOError as exc:
            raise PackError(str(exc)) from None
        if dylib_id["name"] != new_dylib_path:
            raise PackError(
                f"dylib LC_ID_DYLIB install name {dylib_id['name']!r} does not match "
                f"the injected path {new_dylib_path!r}; rebuild the dylib with "
                f"-install_name {new_dylib_path} or pick a matching --name"
            )

    shim_bytes: bytes | None = None
    if shim_p is not None:
        shim_bytes = _load_dylib_bytes(shim_p, "shim")

    try:
        zin_ctx = zipfile.ZipFile(ipa_p, "r")
    except (zipfile.BadZipFile, OSError) as exc:
        raise PackError(f"cannot open input IPA as zip: {exc}") from None

    with zin_ctx as zin:
        infos = zin.infolist()
        if not infos:
            raise PackError("input IPA has no entries")
        names = [info.filename for info in infos]
        counts = Counter(names)
        dupes = sorted(n for n, c in counts.items() if c > 1)
        if dupes:
            shown = ", ".join(repr(n) for n in dupes[:5])
            raise PackError(f"input IPA has duplicate zip entries ({len(dupes)}): {shown}")
        if POOL_ENTRY not in counts:
            raise PackError(f"input IPA is missing {POOL_ENTRY}")
        if LIBLOADER_ENTRY not in counts:
            raise PackError(f"input IPA is missing {LIBLOADER_ENTRY}")

        pool_info = zin.getinfo(POOL_ENTRY)
        libloader_info = zin.getinfo(LIBLOADER_ENTRY)
        original_pool = _read_entry(zin, pool_info)
        original_pool_sha = sha256_bytes(original_pool)

        if len(original_pool) != EXPECTED_POOL_SIZE or original_pool_sha != EXPECTED_POOL_SHA256:
            message = (
                f"pool sha256/size mismatch: got {original_pool_sha} ({len(original_pool)} bytes), "
                f"expected {EXPECTED_POOL_SHA256} ({EXPECTED_POOL_SIZE} bytes)"
            )
            if not force:
                raise PackError(message + "; pass --force to pack this IPA anyway")
            print(f"warning: {message}; --force given, continuing", file=sys.stderr)

        try:
            parsed_pool = validate_arm64_macho(original_pool, "pool")
        except MachOError as exc:
            raise PackError(str(exc)) from None
        if parsed_pool["filetype"] != MH_EXECUTE:
            print(
                f"warning: pool filetype is {parsed_pool['filetype']} (not MH_EXECUTE=2)",
                file=sys.stderr,
            )

        limit = first_section_offset(original_pool, parsed_pool)
        old_end = MACH_HEADER_SIZE + parsed_pool["sizeofcmds"]
        if old_end > limit:
            raise PackError(
                f"pool load commands end at 0x{old_end:x}, past first section at 0x{limit:x}"
            )

        original_libloader = _read_entry(zin, libloader_info)
        original_libloader_sha = sha256_bytes(original_libloader)
        replaced_libloader = shim_bytes is not None
        new_libloader_sha = sha256_bytes(shim_bytes) if shim_bytes is not None else original_libloader_sha

        lc_info: dict | None = None
        if dylib_bytes is not None and new_dylib_path is not None and dylib_id is not None:
            try:
                new_pool, lc_info = insert_load_dylib(
                    original_pool,
                    new_dylib_path,
                    current_version=dylib_id["current_version"],
                    compatibility_version=dylib_id["compatibility_version"],
                )
            except MachOError as exc:
                raise PackError(str(exc)) from None
        else:
            new_pool = original_pool
        new_pool_sha = sha256_bytes(new_pool)

        out_p.parent.mkdir(parents=True, exist_ok=True)
        tmp_p = out_p.with_name(out_p.name + f".tmp-{os.getpid()}")
        if tmp_p.exists():
            tmp_p.unlink()

        expected_count = len(infos) + (1 if dylib_entry is not None and dylib_entry not in counts else 0)
        wrote_dylib = False
        try:
            with zipfile.ZipFile(tmp_p, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as zout:
                for info in infos:
                    entry_name = info.filename
                    if entry_name == POOL_ENTRY:
                        zout.writestr(_modified_info(info), new_pool, compress_type=zipfile.ZIP_DEFLATED)
                    elif entry_name == LIBLOADER_ENTRY and shim_bytes is not None:
                        zout.writestr(_modified_info(info), shim_bytes, compress_type=zipfile.ZIP_DEFLATED)
                    elif dylib_bytes is not None and entry_name == dylib_entry:
                        zout.writestr(_modified_info(info), dylib_bytes, compress_type=zipfile.ZIP_DEFLATED)
                        wrote_dylib = True
                    else:
                        data = _read_entry(zin, info)
                        zout.writestr(_copy_info(info), data, compress_type=info.compress_type)
                if dylib_bytes is not None and dylib_entry is not None and not wrote_dylib:
                    zout.writestr(_new_file_info(dylib_entry), dylib_bytes, compress_type=zipfile.ZIP_DEFLATED)
                    wrote_dylib = True

            with zipfile.ZipFile(tmp_p, "r") as zcheck:
                check_infos = zcheck.infolist()
            check_names = [i.filename for i in check_infos]
            if len(check_infos) != expected_count or len(set(check_names)) != len(check_infos):
                raise PackError(
                    f"internal error: rewritten zip has {len(check_infos)} entries "
                    f"(expected {expected_count}) or duplicate names"
                )
            if dylib_entry is not None and dylib_entry not in check_names:
                raise PackError(f"internal error: {dylib_entry} missing from rewritten zip")
            os.replace(tmp_p, out_p)
        except (zipfile.BadZipFile, NotImplementedError, RuntimeError, OSError) as exc:
            raise PackError(f"failed while rewriting IPA zip: {exc}") from None
        finally:
            if tmp_p.exists():
                try:
                    tmp_p.unlink()
                except OSError:
                    pass

    manifest = {
        "tool": "tools/pack_ipa.py",
        "format_version": 1,
        "input_ipa": str(ipa_p),
        "output_ipa": str(out_p),
        "manifest_path": str(manifest_p),
        "source_entry_count": len(infos),
        "entry_count": expected_count,
        "pool_entry": POOL_ENTRY,
        "original_pool_sha256": original_pool_sha,
        "original_pool_size": len(original_pool),
        "new_pool_sha256": new_pool_sha,
        "new_pool_size": len(new_pool),
        "pool_size_unchanged": len(new_pool) == len(original_pool),
        "dylib_path": str(dylib_p) if dylib_p is not None else None,
        "dylib_sha256": sha256_bytes(dylib_bytes) if dylib_bytes is not None else None,
        "dylib_size": len(dylib_bytes) if dylib_bytes is not None else None,
        "shim_path": str(shim_p) if shim_p is not None else None,
        "shim_sha256": sha256_bytes(shim_bytes) if shim_bytes is not None else None,
        "shim_size": len(shim_bytes) if shim_bytes is not None else None,
        "new_dylib_path": new_dylib_path,
        "dylib_frameworks_entry": dylib_entry,
        "dylib_id_name": dylib_id["name"] if dylib_id is not None else None,
        "dylib_current_version": dylib_id["current_version"] if dylib_id is not None else None,
        "dylib_compatibility_version": dylib_id["compatibility_version"] if dylib_id is not None else None,
        "load_current_version": lc_info["current_version"] if lc_info else None,
        "load_compatibility_version": lc_info["compatibility_version"] if lc_info else None,
        "libloader_entry": LIBLOADER_ENTRY,
        "original_libloader_sha256": original_libloader_sha,
        "new_libloader_sha256": new_libloader_sha,
        "libloader_replaced": replaced_libloader,
        "old_load_command_count": parsed_pool["ncmds"],
        "new_load_command_count": lc_info["new_ncmds"] if lc_info else parsed_pool["ncmds"],
        "old_sizeofcmds": parsed_pool["sizeofcmds"],
        "new_sizeofcmds": lc_info["new_sizeofcmds"] if lc_info else parsed_pool["sizeofcmds"],
        "header_limit": limit,
        "slack_before": limit - old_end,
        "slack_after": lc_info["slack_after"] if lc_info else limit - old_end,
        "load_command_offset": lc_info["command_offset"] if lc_info else None,
        "load_command_size": lc_info["cmdsize"] if lc_info else None,
        "force_used": bool(force and original_pool_sha != EXPECTED_POOL_SHA256),
    }
    try:
        manifest_p.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    except OSError as exc:
        raise PackError(f"failed to write manifest {str(manifest_p)!r}: {exc}") from None

    if not quiet:
        _print_summary(manifest)
    return manifest


def _print_summary(manifest: dict) -> None:
    print(f"input:    {manifest['input_ipa']}")
    print(f"output:   {manifest['output_ipa']}")
    print(
        f"pool:     {manifest['new_pool_size']} bytes (unchanged: {manifest['pool_size_unchanged']}), "
        f"sha256 {manifest['new_pool_sha256']}"
    )
    print(
        f"load cmds: {manifest['old_load_command_count']} -> {manifest['new_load_command_count']}, "
        f"sizeofcmds {manifest['old_sizeofcmds']:#x} -> {manifest['new_sizeofcmds']:#x}, "
        f"header slack {manifest['slack_before']:#x} -> {manifest['slack_after']:#x}"
    )
    if manifest["new_dylib_path"]:
        print(
            f"lc:       + LC_LOAD_DYLIB {manifest['new_dylib_path']} "
            f"({manifest['load_command_size']} B at {manifest['load_command_offset']:#x}, "
            f"cur {format_version(manifest['load_current_version'])}, "
            f"compat {format_version(manifest['load_compatibility_version'])})"
        )
        print(
            f"dylib:    {manifest['dylib_frameworks_entry']} "
            f"({manifest['dylib_size']} B, sha256 {manifest['dylib_sha256']}, "
            f"id {manifest['dylib_id_name']}, "
            f"cur {format_version(manifest['dylib_current_version'])}, "
            f"compat {format_version(manifest['dylib_compatibility_version'])})"
        )
    else:
        print("dylib:    not injected (--no-dylib)")
    if manifest["libloader_replaced"]:
        print(
            f"shim:     {manifest['libloader_entry']} replaced "
            f"({manifest['shim_size']} B, sha256 {manifest['shim_sha256']})"
        )
    else:
        print("shim:     not provided; libloader left untouched")
    print(f"entries:  {manifest['source_entry_count']} -> {manifest['entry_count']}")
    print(f"manifest: {manifest['manifest_path']}")


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Insert LC_LOAD_DYLIB + dylib (and optional libloader shim) into the 8BP IPA.",
    )
    parser.add_argument("--ipa", required=True, help="input decrypted IPA (opened read-only)")
    parser.add_argument("--dylib", help="arm64 Mach-O dylib payload to install under Frameworks/")
    parser.add_argument("--shim", help="arm64 Mach-O payload replacing Frameworks/libloader.framework/libloader")
    parser.add_argument("--out", required=True, help="output IPA path")
    parser.add_argument("--name", default=DEFAULT_DYLIB_NAME, help="dylib file name in Frameworks/ (default: %(default)s)")
    parser.add_argument("--force", action="store_true", help="allow packing an IPA whose pool sha256 differs from the pinned one")
    parser.add_argument("--no-dylib", action="store_true", help="do not inject a dylib or load command (shim-only/inspection)")
    parser.add_argument("--quiet", action="store_true", help="suppress the summary")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    try:
        pack_ipa(
            ipa=args.ipa,
            out=args.out,
            dylib=args.dylib,
            shim=args.shim,
            name=args.name,
            no_dylib=args.no_dylib,
            force=args.force,
            quiet=args.quiet,
        )
    except (PackError, MachOError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
