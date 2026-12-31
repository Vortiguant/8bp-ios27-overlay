#!/usr/bin/env python3
"""Verify a packed 8 Ball Pool IPA against the packer's invariants.

Checks (bounded, pure stdlib):
  - no duplicate zip entries; pool and libloader framework binary present
  - pool is arm64 Mach-O; prints ncmds, sizeofcmds, header slack
  - lists every LC_LOAD_DYLIB entry; requires `@rpath/<dylib-name>`
  - Frameworks/<dylib-name> exists and is a valid arm64 Mach-O
  - libloader binary is no longer the original Appdome loader (unless allowed)
  - optional exact libloader sha256 match via --expect-libloader-sha256

Exit code 0 on pass, 1 on any failure.
"""

from __future__ import annotations

import argparse
import re
import sys
import zipfile
from collections import Counter
from pathlib import Path

try:
    from pack_ipa import (
        CPU_TYPE_ARM64,
        DYLIB_COMMAND_NAMES,
        EXPECTED_POOL_SHA256,
        FRAMEWORKS_PREFIX,
        LC_LOAD_DYLIB,
        LIBLOADER_ENTRY,
        MACH_HEADER_SIZE,
        ORIGINAL_LIBLOADER_SHA256,
        POOL_ENTRY,
        MachOError,
        first_section_offset,
        format_version,
        parse_dylib_id,
        parse_macho,
        sha256_bytes,
        validate_arm64_macho,
    )
except ImportError:  # imported as tools.verify_ipa
    from tools.pack_ipa import (
        CPU_TYPE_ARM64,
        DYLIB_COMMAND_NAMES,
        EXPECTED_POOL_SHA256,
        FRAMEWORKS_PREFIX,
        LC_LOAD_DYLIB,
        LIBLOADER_ENTRY,
        MACH_HEADER_SIZE,
        ORIGINAL_LIBLOADER_SHA256,
        POOL_ENTRY,
        MachOError,
        first_section_offset,
        format_version,
        parse_dylib_id,
        parse_macho,
        sha256_bytes,
        validate_arm64_macho,
    )

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_PLAIN_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*\.dylib$")


def _valid_dylib_name(name: str) -> bool:
    return bool(name) and len(name) <= 200 and ".." not in name and bool(_PLAIN_NAME_RE.match(name))


def _finish(errors: list[str], out) -> bool:
    for err in errors:
        print(f"FAIL: {err}", file=out)
    if errors:
        print(f"RESULT: FAIL ({len(errors)} problem(s))", file=out)
        return False
    print("RESULT: PASS", file=out)
    return True


def verify_ipa(
    *,
    ipa: str | Path,
    dylib_name: str = "GameTools.dylib",
    expect_libloader_sha256: str | None = None,
    allow_original_libloader: bool = False,
    stream=None,
) -> bool:
    out = stream if stream is not None else sys.stdout
    errors: list[str] = []

    def say(message: str) -> None:
        print(message, file=out)

    if not _valid_dylib_name(dylib_name):
        errors.append(
            f"invalid --dylib-name {dylib_name!r}: expected a plain .dylib file name without path separators"
        )
        return _finish(errors, out)

    expect_sha: str | None = None
    if expect_libloader_sha256 is not None:
        expect_sha = expect_libloader_sha256.strip().lower()
        if not _SHA256_RE.match(expect_sha):
            errors.append("--expect-libloader-sha256 must be 64 hex characters")
            return _finish(errors, out)

    ipa_p = Path(ipa)
    if not ipa_p.is_file():
        errors.append(f"input IPA not found: {str(ipa_p)!r}")
        return _finish(errors, out)

    try:
        zin_ctx = zipfile.ZipFile(ipa_p, "r")
    except (zipfile.BadZipFile, OSError) as exc:
        errors.append(f"cannot open IPA as zip: {exc}")
        return _finish(errors, out)

    with zin_ctx as zin:
        infos = zin.infolist()
        names = [info.filename for info in infos]
        counts = Counter(names)
        dupes = sorted(n for n, c in counts.items() if c > 1)
        say(f"ipa: {str(ipa_p)}")
        say(f"entries: {len(infos)}")
        if dupes:
            shown = ", ".join(repr(n) for n in dupes[:5])
            errors.append(f"duplicate zip entries ({len(dupes)}): {shown}")

        def read(info: zipfile.ZipInfo) -> bytes | None:
            try:
                return zin.read(info)
            except (zipfile.BadZipFile, NotImplementedError, RuntimeError, OSError) as exc:
                errors.append(f"cannot read zip entry {info.filename!r}: {exc}")
                return None

        matched_load: dict | None = None
        if POOL_ENTRY not in counts:
            errors.append(f"missing {POOL_ENTRY}")
        else:
            pool_info = zin.getinfo(POOL_ENTRY)
            pool = read(pool_info)
            if pool is not None:
                pool_sha = sha256_bytes(pool)
                pin = (
                    "matches pinned 56.36.1 pool"
                    if pool_sha == EXPECTED_POOL_SHA256
                    else "differs from pinned 56.36.1 pool"
                )
                say(f"pool: {len(pool)} bytes sha256 {pool_sha} ({pin})")
                try:
                    parsed = parse_macho(pool)
                except MachOError as exc:
                    errors.append(f"pool Mach-O parse failed: {exc}")
                    parsed = None
                if parsed is not None:
                    is_arm64 = parsed["cputype"] == CPU_TYPE_ARM64
                    say(
                        f"arch: {'arm64' if is_arm64 else 'NOT arm64'} "
                        f"(magic 0x{parsed['magic']:08x}, cputype 0x{parsed['cputype']:08x}, "
                        f"filetype {parsed['filetype']})"
                    )
                    if not is_arm64:
                        errors.append(f"pool cputype 0x{parsed['cputype']:08x} is not arm64")
                    say(f"ncmds: {parsed['ncmds']}")
                    say(f"sizeofcmds: {parsed['sizeofcmds']} (0x{parsed['sizeofcmds']:x})")
                    commands_end = MACH_HEADER_SIZE + parsed["sizeofcmds"]
                    say(f"load commands end: 0x{commands_end:x}")
                    try:
                        limit = first_section_offset(pool, parsed)
                    except MachOError as exc:
                        errors.append(f"cannot determine first section offset: {exc}")
                        limit = None
                    if limit is not None:
                        slack = limit - commands_end
                        say(f"first section offset: 0x{limit:x}")
                        say(f"slack: {slack} bytes (0x{slack:x})" if slack >= 0 else f"slack: {slack} bytes")
                        if slack < 0:
                            errors.append(
                                f"load commands end at 0x{commands_end:x}, past first section at 0x{limit:x}"
                            )

                    dylibs = [c for c in parsed["commands"] if c["cmd"] == LC_LOAD_DYLIB]
                    others = [c for c in parsed["commands"] if c["name"] is not None and c["cmd"] != LC_LOAD_DYLIB]
                    say(f"LOAD_DYLIB commands: {len(dylibs)} (+{len(others)} other dylib load commands)")
                    for cmd in dylibs:
                        say(f"  [{cmd['index']:>3}] off=0x{cmd['offset']:x} size={cmd['cmdsize']} {cmd['name']}")
                    for cmd in others:
                        label = DYLIB_COMMAND_NAMES.get(cmd["cmd"], f"0x{cmd['cmd']:x}")
                        say(f"  [{cmd['index']:>3}] off=0x{cmd['offset']:x} size={cmd['cmdsize']} {label} {cmd['name']}")

                    expected_path = "@rpath/" + dylib_name
                    matches = [c for c in dylibs if c["name"] == expected_path]
                    if not matches:
                        errors.append(f"missing LC_LOAD_DYLIB {expected_path!r} in pool")
                        if any(c["name"] == expected_path for c in others):
                            errors.append(f"{expected_path!r} exists but is not an LC_LOAD_DYLIB command")
                    elif len(matches) > 1:
                        errors.append(f"duplicate LC_LOAD_DYLIB {expected_path!r} ({len(matches)} entries)")
                    else:
                        m = matches[0]
                        matched_load = m
                        say(
                            f"load command: {expected_path} present at 0x{m['offset']:x} "
                            f"(index {m['index']}, size {m['cmdsize']}, "
                            f"current {format_version(m['current_version'])}, "
                            f"compat {format_version(m['compatibility_version'])})"
                        )

        dylib_entry = FRAMEWORKS_PREFIX + dylib_name
        if dylib_entry not in counts:
            errors.append(f"missing {dylib_entry}")
        else:
            data = read(zin.getinfo(dylib_entry))
            if data is not None:
                try:
                    validate_arm64_macho(data, "dylib payload")
                    dylib_id = parse_dylib_id(data, "dylib payload")
                except MachOError as exc:
                    errors.append(f"{dylib_entry}: {exc}")
                else:
                    say(
                        f"dylib payload: {dylib_entry} arm64 ok, {len(data)} bytes, "
                        f"sha256 {sha256_bytes(data)}"
                    )
                    say(
                        f"dylib id: {dylib_id['name']} current {format_version(dylib_id['current_version'])}, "
                        f"compat {format_version(dylib_id['compatibility_version'])}"
                    )
                    expected_id = "@rpath/" + dylib_name
                    if dylib_id["name"] != expected_id:
                        errors.append(
                            f"dylib LC_ID_DYLIB name {dylib_id['name']!r} != expected {expected_id!r}"
                        )
                    if matched_load is not None:
                        versions_ok = True
                        if (matched_load["compatibility_version"] or 0) > dylib_id["compatibility_version"]:
                            versions_ok = False
                            errors.append(
                                "LC_LOAD_DYLIB requires compatibility "
                                f"{format_version(matched_load['compatibility_version'])}, but dylib "
                                f"provides {format_version(dylib_id['compatibility_version'])} "
                                "(dyld would refuse to load)"
                            )
                        if (matched_load["current_version"] or 0) > dylib_id["current_version"]:
                            versions_ok = False
                            errors.append(
                                "LC_LOAD_DYLIB requires current version "
                                f"{format_version(matched_load['current_version'])}, but dylib "
                                f"provides {format_version(dylib_id['current_version'])} "
                                "(dyld would refuse to load)"
                            )
                        if versions_ok:
                            say("versions: load command requirements satisfied by dylib LC_ID_DYLIB")

        if LIBLOADER_ENTRY not in counts:
            errors.append(f"missing {LIBLOADER_ENTRY}")
        else:
            lib = read(zin.getinfo(LIBLOADER_ENTRY))
            if lib is not None:
                lib_sha = sha256_bytes(lib)
                say(f"libloader: {len(lib)} bytes sha256 {lib_sha}")
                if lib_sha == ORIGINAL_LIBLOADER_SHA256:
                    if allow_original_libloader:
                        say("libloader: still original Appdome binary (allowed by --allow-original-libloader)")
                    else:
                        errors.append(
                            "libloader is still the original Appdome binary "
                            f"({ORIGINAL_LIBLOADER_SHA256}); replace it with --shim"
                        )
                else:
                    say(f"libloader: replaced (original was {ORIGINAL_LIBLOADER_SHA256})")
                if expect_sha is not None:
                    if lib_sha == expect_sha:
                        say("libloader: sha256 matches --expect-libloader-sha256")
                    else:
                        errors.append(f"libloader sha256 {lib_sha} != expected {expect_sha}")

    return _finish(errors, out)


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Verify a packed 8 Ball Pool IPA.")
    parser.add_argument("--ipa", required=True, help="IPA to verify")
    parser.add_argument(
        "--expect-libloader-sha256",
        default=None,
        help="exact sha256 expected for Frameworks/libloader.framework/libloader (the shim)",
    )
    parser.add_argument(
        "--dylib-name",
        default="GameTools.dylib",
        help="dylib file name expected under Frameworks/ and @rpath/ (default: %(default)s)",
    )
    parser.add_argument(
        "--allow-original-libloader",
        action="store_true",
        help="do not fail when libloader is still the original Appdome binary",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    ok = verify_ipa(
        ipa=args.ipa,
        dylib_name=args.dylib_name,
        expect_libloader_sha256=args.expect_libloader_sha256,
        allow_original_libloader=args.allow_original_libloader,
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
