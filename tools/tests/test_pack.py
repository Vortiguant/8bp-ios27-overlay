"""Tests for the IPA packaging tools.

Runs against the real workspace IPA (opened read-only) and writes all outputs
under %TEMP%\\opencode\\packtests. Run from the workspace root:

    python -m unittest discover -s tools/tests -t .
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from tools import pack_ipa, sign_ipa, verify_ipa

ROOT = Path(__file__).resolve().parents[2]
IPA = ROOT / "ipa" / "8BallPool_56.36.1_decrypted.ipa"
TOOLS = ROOT / "tools"
TEMP_ROOT = Path(os.environ.get("TEMP") or tempfile.gettempdir()) / "opencode" / "packtests"
DYLIB_NAME = "GameTools.dylib"
DYLIB_ENTRY = pack_ipa.FRAMEWORKS_PREFIX + DYLIB_NAME


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def make_arm64_dylib(
    tag: bytes = b"GameTools test payload",
    size: int = 4096,
    *,
    id_name: str | None = "@rpath/GameTools.dylib",
    current_version: int = 0x00010000,
    compat_version: int = 0x00010000,
) -> bytes:
    """Tiny hand-built arm64 MH_DYLIB, optionally with one LC_ID_DYLIB command."""
    cmds = b""
    ncmds = 0
    if id_name is not None:
        raw_name = id_name.encode("utf-8")
        cmdsize = pack_ipa.DYLIB_CMD_HEADER_SIZE + ((len(raw_name) + 1 + 7) // 8) * 8
        cmds = struct.pack(
            "<IIIIII",
            pack_ipa.LC_ID_DYLIB,
            cmdsize,
            pack_ipa.DYLIB_CMD_HEADER_SIZE,
            1,
            current_version,
            compat_version,
        ) + raw_name + b"\x00" * (cmdsize - pack_ipa.DYLIB_CMD_HEADER_SIZE - len(raw_name))
        ncmds = 1
    header = struct.pack(
        "<IIIIIIII",
        pack_ipa.MH_MAGIC_64,
        pack_ipa.CPU_TYPE_ARM64,
        0,  # cpusubtype
        pack_ipa.MH_DYLIB,
        ncmds,
        len(cmds),
        0,  # flags
        0,  # reserved
    )
    body = header + cmds + tag
    if len(body) > size:
        raise ValueError("tag too large for requested dylib size")
    return body + b"\x00" * (size - len(body))


def make_arm64_x86_dylib() -> bytes:
    """Wrong cputype (x86_64) with valid magic."""
    header = struct.pack(
        "<IIIIIIII",
        pack_ipa.MH_MAGIC_64,
        0x01000007,
        3,
        6,
        0,
        0,
        0,
        0,
    )
    return header + b"\x00" * 64


def make_synthetic_pool(section_offset: int = 0x1000, section_size: int = 16) -> bytes:
    """Minimal arm64 MH_EXECUTE with one __TEXT,__text section at section_offset."""
    segname = b"__TEXT".ljust(16, b"\x00")
    sectname = b"__text".ljust(16, b"\x00")
    seg_size = 72 + 80
    header = struct.pack(
        "<IIIIIIII",
        pack_ipa.MH_MAGIC_64,
        pack_ipa.CPU_TYPE_ARM64,
        0,
        2,  # MH_EXECUTE
        1,  # ncmds
        seg_size,
        0,
        0,
    )
    seg = struct.pack(
        "<II16sQQQQIIII",
        pack_ipa.LC_SEGMENT_64,
        seg_size,
        segname,
        0x100000000,
        section_offset + section_size,
        0,
        section_offset + section_size,
        5,
        5,
        1,
        0,
    )
    sect = struct.pack(
        "<16s16sQQIIIIIIII",
        sectname,
        segname,
        0x100000000,
        section_size,
        section_offset,
        2,
        0,
        0,
        0x80000400,
        0,
        0,
        0,
    )
    head = header + seg + sect
    if len(head) > section_offset:
        raise ValueError("section offset leaves no room for header")
    body = b"\x90" * section_size
    return head + b"\x00" * (section_offset - len(head)) + body


class PackRealIpaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not IPA.is_file():
            raise AssertionError(f"workspace IPA missing: {IPA}")
        TEMP_ROOT.mkdir(parents=True, exist_ok=True)
        cls.tmpdir = Path(tempfile.mkdtemp(prefix="packtest-", dir=str(TEMP_ROOT)))
        cls.orig_ipa_sha = pack_ipa.sha256_file(IPA)
        cls.orig_ipa_size = IPA.stat().st_size

        with zipfile.ZipFile(IPA, "r") as zin:
            cls.src_infos = zin.infolist()
            cls.src_names = [info.filename for info in cls.src_infos]
            cls.src_by_name = {info.filename: info for info in cls.src_infos}
            cls.orig_pool = zin.read(pack_ipa.POOL_ENTRY)
            cls.orig_libloader = zin.read(pack_ipa.LIBLOADER_ENTRY)

        cls.orig_parsed = pack_ipa.parse_macho(cls.orig_pool)
        cls.orig_end = pack_ipa.MACH_HEADER_SIZE + cls.orig_parsed["sizeofcmds"]
        # Synthetic dylib whose current/compat versions differ from 1.0.0 so the
        # test proves the packer copies LC_ID_DYLIB versions instead of hardcoding.
        cls.dylib_current = 0x00020304
        cls.dylib_compat = 0x00010002
        cls.dylib_payload = make_arm64_dylib(
            b"GameTools test payload",
            id_name="@rpath/GameTools.dylib",
            current_version=cls.dylib_current,
            compat_version=cls.dylib_compat,
        )
        cls.shim_payload = make_arm64_dylib(b"libloader shim test payload", id_name=None)

        cls.dylib_file = cls.tmpdir / "GameTools.dylib"
        cls.shim_file = cls.tmpdir / "libloader_shim"
        cls.dylib_file.write_bytes(cls.dylib_payload)
        cls.shim_file.write_bytes(cls.shim_payload)
        cls.out_ipa = cls.tmpdir / "packed.ipa"
        cls.manifest_path = Path(str(cls.out_ipa) + ".manifest.json")

        stdout_buf = io.StringIO()
        stderr_buf = io.StringIO()
        with contextlib.redirect_stdout(stdout_buf), contextlib.redirect_stderr(stderr_buf):
            cls.pack_rc = pack_ipa.main(
                [
                    "--ipa",
                    str(IPA),
                    "--dylib",
                    str(cls.dylib_file),
                    "--shim",
                    str(cls.shim_file),
                    "--out",
                    str(cls.out_ipa),
                ]
            )
        cls.pack_stdout = stdout_buf.getvalue()
        cls.pack_stderr = stderr_buf.getvalue()
        if cls.pack_rc != 0:
            raise AssertionError(f"pack_ipa failed rc={cls.pack_rc}: {cls.pack_stderr}\n{cls.pack_stdout}")
        cls.manifest = json.loads(cls.manifest_path.read_text(encoding="utf-8"))

        with zipfile.ZipFile(cls.out_ipa, "r") as zout:
            cls.out_infos = zout.infolist()
            cls.out_names = [info.filename for info in cls.out_infos]
            cls.out_by_name = {info.filename: info for info in cls.out_infos}
            cls.new_pool = zout.read(pack_ipa.POOL_ENTRY)
            cls.new_libloader = zout.read(pack_ipa.LIBLOADER_ENTRY)
            cls.new_dylib = zout.read(DYLIB_ENTRY)

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmpdir, ignore_errors=True)

    def test_01_pack_exit_summary_and_original_untouched(self) -> None:
        self.assertEqual(self.pack_rc, 0)
        self.assertIn("LC_LOAD_DYLIB @rpath/GameTools.dylib", self.pack_stdout)
        self.assertIn(f"entries:  {len(self.src_infos)} -> {len(self.src_infos) + 1}", self.pack_stdout)
        self.assertIn("manifest:", self.pack_stdout)
        self.assertEqual(self.pack_stderr, "")
        # Source IPA is strictly read-only for the packer.
        self.assertEqual(pack_ipa.sha256_file(IPA), self.orig_ipa_sha)
        self.assertEqual(IPA.stat().st_size, self.orig_ipa_size)

    def test_02_zip_entry_count_payloads_and_metadata(self) -> None:
        self.assertEqual(len(self.out_infos), len(self.src_infos) + 1)
        self.assertEqual(len(set(self.out_names)), len(self.out_names))
        self.assertIn(DYLIB_ENTRY, self.out_by_name)
        self.assertTrue(set(self.src_names) <= set(self.out_names))
        self.assertEqual(self.new_dylib, self.dylib_payload)
        self.assertEqual(self.new_libloader, self.shim_payload)

        new_info = self.out_by_name[DYLIB_ENTRY]
        self.assertEqual(new_info.date_time, pack_ipa.FIXED_DATE_TIME)
        self.assertEqual(new_info.compress_type, zipfile.ZIP_DEFLATED)
        self.assertEqual(new_info.external_attr, 0o100755 << 16)
        self.assertEqual(new_info.create_system, 3)

        for name in (pack_ipa.POOL_ENTRY, pack_ipa.LIBLOADER_ENTRY):
            info = self.out_by_name[name]
            self.assertEqual(info.date_time, pack_ipa.FIXED_DATE_TIME, name)
            self.assertEqual(info.compress_type, zipfile.ZIP_DEFLATED, name)
            self.assertEqual(info.external_attr, self.src_by_name[name].external_attr, name)

    def test_03_copied_entries_preserved(self) -> None:
        changed = {pack_ipa.POOL_ENTRY, pack_ipa.LIBLOADER_ENTRY}
        for name, src in self.src_by_name.items():
            if name in changed:
                continue
            dst = self.out_by_name[name]
            self.assertEqual(dst.filename, src.filename)
            self.assertEqual(dst.compress_type, src.compress_type, name)
            self.assertEqual(dst.date_time, src.date_time, name)
            self.assertEqual(dst.external_attr, src.external_attr, name)
            self.assertEqual(dst.CRC, src.CRC, name)
            self.assertEqual(dst.file_size, src.file_size, name)

        sample_candidates = [
            self.src_infos[0].filename,
            "Payload/pool.app/Info.plist",
            "Payload/pool.app/Frameworks/libloader.framework/Info.plist",
            self.src_infos[len(self.src_infos) // 2].filename,
            self.src_infos[-1].filename,
        ]
        samples = [name for name in dict.fromkeys(sample_candidates) if name in self.src_by_name and name not in changed]
        self.assertGreaterEqual(len(samples), 3)
        with zipfile.ZipFile(IPA, "r") as zin, zipfile.ZipFile(self.out_ipa, "r") as zout:
            for name in samples:
                self.assertEqual(zout.read(name), zin.read(name), name)

    def test_04_pool_load_command_and_bytes(self) -> None:
        self.assertEqual(len(self.new_pool), len(self.orig_pool))
        self.assertEqual(len(self.new_pool), pack_ipa.EXPECTED_POOL_SIZE)
        parsed = pack_ipa.parse_macho(self.new_pool)
        self.assertEqual(parsed["cputype"], pack_ipa.CPU_TYPE_ARM64)
        self.assertEqual(parsed["ncmds"], self.orig_parsed["ncmds"] + 1)
        self.assertEqual(parsed["ncmds"], 128)
        self.assertEqual(parsed["sizeofcmds"], self.orig_parsed["sizeofcmds"] + 48)
        self.assertEqual(parsed["filetype"], self.orig_parsed["filetype"])

        limit = pack_ipa.first_section_offset(self.new_pool, parsed)
        self.assertEqual(limit, 0x4000)
        self.assertEqual(pack_ipa.first_section_offset(self.orig_pool, self.orig_parsed), 0x4000)
        new_end = pack_ipa.MACH_HEADER_SIZE + parsed["sizeofcmds"]
        self.assertLessEqual(new_end, 0x4000)
        slack_after = 0x4000 - new_end
        self.assertEqual(slack_after, 0x7F8 - 48)

        last = parsed["commands"][-1]
        self.assertEqual(last["cmd"], pack_ipa.LC_LOAD_DYLIB)
        self.assertEqual(last["cmdsize"], 48)
        self.assertEqual(last["offset"], self.orig_end)
        self.assertEqual(last["name"], "@rpath/GameTools.dylib")
        raw = self.new_pool[last["offset"] : last["offset"] + last["cmdsize"]]
        cmd, cmdsize, nameoff, timestamp, cur, compat = struct.unpack_from("<IIIIII", raw, 0)
        self.assertEqual(cmd, 0x0C)
        self.assertEqual(cmdsize, 48)
        self.assertEqual(nameoff, 24)
        self.assertEqual(timestamp, 2)
        self.assertEqual(cur, self.dylib_current)
        self.assertEqual(compat, self.dylib_compat)
        self.assertEqual(len("@rpath/GameTools.dylib"), 22)
        self.assertEqual(raw[24:46], b"@rpath/GameTools.dylib")
        self.assertEqual(raw[46:], b"\x00\x00")  # NUL + alignment padding

        # No duplicates; original commands preserved byte-for-byte.
        all_dylib_names = [c["name"] for c in parsed["commands"] if c["name"] is not None]
        self.assertEqual(all_dylib_names.count("@rpath/GameTools.dylib"), 1)
        self.assertIn(
            "@executable_path/Frameworks/libloader.framework/libloader",
            [c["name"] for c in parsed["commands"] if c["cmd"] == pack_ipa.LC_LOAD_DYLIB],
        )
        self.assertEqual(self.new_pool[32 : self.orig_end], self.orig_pool[32 : self.orig_end])
        self.assertEqual(self.new_pool[:16], self.orig_pool[:16])
        self.assertEqual(self.new_pool[24:32], self.orig_pool[24:32])
        self.assertEqual(self.new_pool[new_end:0x4000], b"\x00" * slack_after)

        # No byte shifting: everything from 0x4000 (__TEXT content) to EOF is identical.
        self.assertEqual(self.new_pool[0x4000:], self.orig_pool[0x4000:])

        diff_offsets = [i for i in range(0x4000) if self.new_pool[i] != self.orig_pool[i]]
        self.assertTrue(diff_offsets)
        allowed = set()  # nothing outside the ncmds/sizeofcmds header fields or the new command
        allowed.update(range(16, 24))
        allowed.update(range(self.orig_end, self.orig_end + 48))
        self.assertTrue(set(diff_offsets) <= allowed)
        self.assertTrue(all(offset < 0x4000 for offset in diff_offsets))
        self.assertTrue({16, 20, 21} <= set(diff_offsets))
        self.assertTrue(any(self.orig_end <= offset < self.orig_end + 48 for offset in diff_offsets))

    def test_05_manifest_matches_recomputed_hashes(self) -> None:
        m = self.manifest
        self.assertEqual(m["input_ipa"], str(IPA))
        self.assertEqual(m["output_ipa"], str(self.out_ipa))
        self.assertEqual(m["manifest_path"], str(self.manifest_path))
        self.assertEqual(m["original_pool_sha256"], pack_ipa.EXPECTED_POOL_SHA256)
        self.assertEqual(m["original_pool_sha256"], _sha256(self.orig_pool))
        self.assertEqual(m["new_pool_sha256"], _sha256(self.new_pool))
        self.assertNotEqual(m["new_pool_sha256"], m["original_pool_sha256"])
        self.assertEqual(m["original_pool_size"], len(self.orig_pool))
        self.assertEqual(m["new_pool_size"], len(self.new_pool))
        self.assertTrue(m["pool_size_unchanged"])
        self.assertEqual(m["dylib_path"], str(self.dylib_file))
        self.assertEqual(m["dylib_sha256"], _sha256(self.dylib_payload))
        self.assertEqual(m["dylib_size"], len(self.dylib_payload))
        self.assertEqual(m["shim_path"], str(self.shim_file))
        self.assertEqual(m["shim_sha256"], _sha256(self.shim_payload))
        self.assertEqual(m["shim_size"], len(self.shim_payload))
        self.assertEqual(m["original_libloader_sha256"], pack_ipa.ORIGINAL_LIBLOADER_SHA256)
        self.assertEqual(m["new_libloader_sha256"], _sha256(self.shim_payload))
        self.assertTrue(m["libloader_replaced"])
        self.assertEqual(m["source_entry_count"], len(self.src_infos))
        self.assertEqual(m["entry_count"], len(self.out_infos))
        self.assertEqual(m["entry_count"], len(self.src_infos) + 1)
        self.assertEqual(m["old_load_command_count"], 127)
        self.assertEqual(m["new_load_command_count"], 128)
        self.assertEqual(m["old_sizeofcmds"], 0x37E8)
        self.assertEqual(m["new_sizeofcmds"], 0x37E8 + 48)
        self.assertEqual(m["new_dylib_path"], "@rpath/GameTools.dylib")
        self.assertEqual(m["dylib_frameworks_entry"], DYLIB_ENTRY)
        self.assertEqual(m["dylib_id_name"], "@rpath/GameTools.dylib")
        self.assertEqual(m["dylib_current_version"], self.dylib_current)
        self.assertEqual(m["dylib_compatibility_version"], self.dylib_compat)
        self.assertEqual(m["load_current_version"], self.dylib_current)
        self.assertEqual(m["load_compatibility_version"], self.dylib_compat)
        self.assertEqual(m["header_limit"], 0x4000)
        self.assertEqual(m["slack_before"], 0x7F8)
        self.assertEqual(m["slack_after"], 0x7F8 - 48)
        self.assertEqual(m["load_command_offset"], self.orig_end)
        self.assertEqual(m["load_command_size"], 48)
        self.assertFalse(m["force_used"])

    def test_06_verify_script_passes_packed_and_fails_original(self) -> None:
        verify_script = str(TOOLS / "verify_ipa.py")
        packed = subprocess.run(
            [
                sys.executable,
                verify_script,
                "--ipa",
                str(self.out_ipa),
                "--expect-libloader-sha256",
                _sha256(self.shim_payload),
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=180,
        )
        self.assertEqual(packed.returncode, 0, packed.stdout + packed.stderr)
        self.assertIn("RESULT: PASS", packed.stdout)
        self.assertIn("arm64", packed.stdout)
        self.assertIn("ncmds: 128", packed.stdout)
        self.assertIn("LOAD_DYLIB commands:", packed.stdout)
        self.assertIn("@rpath/GameTools.dylib", packed.stdout)
        self.assertIn("slack:", packed.stdout)
        self.assertIn("libloader: replaced", packed.stdout)
        self.assertIn("sha256 matches --expect-libloader-sha256", packed.stdout)

        original = subprocess.run(
            [sys.executable, verify_script, "--ipa", str(IPA)],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=180,
        )
        self.assertEqual(original.returncode, 1, original.stdout + original.stderr)
        self.assertIn("RESULT: FAIL", original.stdout)
        self.assertIn("missing LC_LOAD_DYLIB '@rpath/GameTools.dylib'", original.stdout)
        self.assertIn("original Appdome binary", original.stdout)

        wrong_hash = subprocess.run(
            [
                sys.executable,
                verify_script,
                "--ipa",
                str(self.out_ipa),
                "--expect-libloader-sha256",
                "0" * 64,
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=180,
        )
        self.assertEqual(wrong_hash.returncode, 1, wrong_hash.stdout + wrong_hash.stderr)
        self.assertIn("!= expected", wrong_hash.stdout)

    def test_07_verify_api_stream_and_dylib_name(self) -> None:
        buf = io.StringIO()
        ok = verify_ipa.verify_ipa(ipa=self.out_ipa, dylib_name=DYLIB_NAME, stream=buf)
        self.assertTrue(ok, buf.getvalue())
        buf = io.StringIO()
        bad_name = verify_ipa.verify_ipa(ipa=self.out_ipa, dylib_name="Other.dylib", stream=buf)
        self.assertFalse(bad_name)
        self.assertIn("missing LC_LOAD_DYLIB '@rpath/Other.dylib'", buf.getvalue())

    def test_08_pack_rejects_bad_payloads_names_and_overwrite(self) -> None:
        bad_dylib = self.tmpdir / "bad_x86.dylib"
        bad_dylib.write_bytes(make_arm64_x86_dylib())
        out_bad = self.tmpdir / "bad_out.ipa"
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr), contextlib.redirect_stdout(io.StringIO()):
            rc = pack_ipa.main(
                ["--ipa", str(IPA), "--dylib", str(bad_dylib), "--out", str(out_bad)]
            )
        self.assertEqual(rc, 1)
        self.assertIn("not arm64", stderr.getvalue())
        self.assertFalse(out_bad.exists())

        bad_shim = self.tmpdir / "bad_shim"
        bad_shim.write_bytes(make_arm64_x86_dylib())
        out_bad2 = self.tmpdir / "bad_out2.ipa"
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr), contextlib.redirect_stdout(io.StringIO()):
            rc = pack_ipa.main(
                [
                    "--ipa",
                    str(IPA),
                    "--dylib",
                    str(self.dylib_file),
                    "--shim",
                    str(bad_shim),
                    "--out",
                    str(out_bad2),
                ]
            )
        self.assertEqual(rc, 1)
        self.assertIn("shim", stderr.getvalue())
        self.assertIn("not arm64", stderr.getvalue())
        self.assertFalse(out_bad2.exists())

        out_bad3 = self.tmpdir / "bad_out3.ipa"
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr), contextlib.redirect_stdout(io.StringIO()):
            rc = pack_ipa.main(
                [
                    "--ipa",
                    str(IPA),
                    "--dylib",
                    str(self.dylib_file),
                    "--name",
                    "../GameTools.dylib",
                    "--out",
                    str(out_bad3),
                ]
            )
        self.assertEqual(rc, 1)
        self.assertIn("invalid --name", stderr.getvalue())
        self.assertFalse(out_bad3.exists())

        # Refuse to overwrite the source IPA.
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr), contextlib.redirect_stdout(io.StringIO()):
            rc = pack_ipa.main(["--ipa", str(IPA), "--dylib", str(self.dylib_file), "--out", str(IPA)])
        self.assertEqual(rc, 1)
        self.assertIn("must not be the input IPA", stderr.getvalue())
        self.assertEqual(pack_ipa.sha256_file(IPA), self.orig_ipa_sha)

        # --dylib and --no-dylib are mutually exclusive; one of them is required.
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr), contextlib.redirect_stdout(io.StringIO()):
            rc = pack_ipa.main(["--ipa", str(IPA), "--out", str(out_bad3), "--no-dylib", "--dylib", str(self.dylib_file)])
        self.assertEqual(rc, 1)
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr), contextlib.redirect_stdout(io.StringIO()):
            rc = pack_ipa.main(["--ipa", str(IPA), "--out", str(out_bad3)])
        self.assertEqual(rc, 1)

        # Non-Mach-O payload rejected.
        junk = self.tmpdir / "junk.dylib"
        junk.write_bytes(b"not a mach-o" * 8)
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr), contextlib.redirect_stdout(io.StringIO()):
            rc = pack_ipa.main(["--ipa", str(IPA), "--dylib", str(junk), "--out", str(out_bad3)])
        self.assertEqual(rc, 1)
        self.assertIn("magic", stderr.getvalue())

    def test_09_synthetic_insert_refuses_duplicate_and_small_slack(self) -> None:
        pool = make_synthetic_pool(section_offset=0x1000)
        self.assertEqual(pack_ipa.first_section_offset(pool, pack_ipa.parse_macho(pool)), 0x1000)
        new_pool, info = pack_ipa.insert_load_dylib(pool, "@rpath/GameTools.dylib")
        self.assertEqual(len(new_pool), len(pool))
        self.assertEqual(info["old_ncmds"], 1)
        self.assertEqual(info["new_ncmds"], 2)
        self.assertEqual(info["command_offset"], 32 + 152)
        self.assertEqual(info["cmdsize"], 48)
        self.assertEqual(info["slack_after"], 0x1000 - (32 + 152 + 48))
        self.assertEqual(new_pool[0x1000:], pool[0x1000:])
        parsed = pack_ipa.parse_macho(new_pool)
        self.assertEqual(parsed["commands"][-1]["name"], "@rpath/GameTools.dylib")
        with self.assertRaisesRegex(pack_ipa.PackError, "duplicate"):
            pack_ipa.insert_load_dylib(new_pool, "@rpath/GameTools.dylib")

        tight = make_synthetic_pool(section_offset=0xC0)
        with self.assertRaisesRegex(pack_ipa.PackError, "no room in pool header"):
            pack_ipa.insert_load_dylib(tight, "@rpath/GameTools.dylib")

    def test_10_synthetic_no_dylib_shim_only_pack(self) -> None:
        synth_dir = self.tmpdir / "synth"
        synth_dir.mkdir()
        synth_pool = make_synthetic_pool(section_offset=0x1000)
        synth_ipa = synth_dir / "synth.ipa"
        with zipfile.ZipFile(synth_ipa, "w", compression=zipfile.ZIP_DEFLATED) as z:
            z.writestr("Payload/pool.app/pool", synth_pool)
            z.writestr(pack_ipa.LIBLOADER_ENTRY, b"original-loader-bytes")
            z.writestr("Payload/pool.app/Info.plist", b"<plist/>")
        synth_out = synth_dir / "synth-out.ipa"
        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            rc = pack_ipa.main(
                [
                    "--ipa",
                    str(synth_ipa),
                    "--shim",
                    str(self.shim_file),
                    "--no-dylib",
                    "--force",
                    "--out",
                    str(synth_out),
                ]
            )
        self.assertEqual(rc, 0, stderr.getvalue())
        self.assertIn("warning: pool sha256/size mismatch", stderr.getvalue())
        self.assertIn("dylib:    not injected (--no-dylib)", stdout.getvalue())
        self.assertIn("shim:", stdout.getvalue())
        with zipfile.ZipFile(synth_out, "r") as z:
            names = z.namelist()
            self.assertEqual(len(names), 3)
            self.assertEqual(len(set(names)), 3)
            self.assertEqual(z.read("Payload/pool.app/pool"), synth_pool)
            self.assertEqual(z.read(pack_ipa.LIBLOADER_ENTRY), self.shim_payload)
            self.assertEqual(z.read("Payload/pool.app/Info.plist"), b"<plist/>")
            lib_info = z.getinfo(pack_ipa.LIBLOADER_ENTRY)
            self.assertEqual(lib_info.date_time, pack_ipa.FIXED_DATE_TIME)
        manifest = json.loads(Path(str(synth_out) + ".manifest.json").read_text(encoding="utf-8"))
        self.assertIsNone(manifest["new_dylib_path"])
        self.assertIsNone(manifest["dylib_sha256"])
        self.assertEqual(manifest["new_load_command_count"], 1)
        self.assertEqual(manifest["old_load_command_count"], 1)
        self.assertEqual(manifest["entry_count"], 3)
        self.assertEqual(manifest["source_entry_count"], 3)
        self.assertTrue(manifest["libloader_replaced"])
        self.assertTrue(manifest["force_used"])
        self.assertEqual(manifest["new_pool_sha256"], _sha256(synth_pool))

    def test_11_synthetic_dylib_only_pack_keeps_libloader(self) -> None:
        synth_dir = self.tmpdir / "synth-dylib"
        synth_dir.mkdir()
        synth_pool = make_synthetic_pool(section_offset=0x1000)
        synth_ipa = synth_dir / "synth.ipa"
        with zipfile.ZipFile(synth_ipa, "w", compression=zipfile.ZIP_DEFLATED) as z:
            z.writestr("Payload/pool.app/pool", synth_pool)
            z.writestr(pack_ipa.LIBLOADER_ENTRY, b"original-loader-bytes")
        with zipfile.ZipFile(synth_ipa, "r") as z:
            synth_orig_lib_date_time = z.getinfo(pack_ipa.LIBLOADER_ENTRY).date_time
        synth_out = synth_dir / "synth-out.ipa"
        payload = make_arm64_dylib(b"custom name payload", id_name="@rpath/CustomTools.dylib")
        payload_file = synth_dir / "custom.bin"
        payload_file.write_bytes(payload)
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr), contextlib.redirect_stdout(io.StringIO()):
            rc = pack_ipa.main(
                [
                    "--ipa",
                    str(synth_ipa),
                    "--dylib",
                    str(payload_file),
                    "--name",
                    "CustomTools.dylib",
                    "--force",
                    "--quiet",
                    "--out",
                    str(synth_out),
                ]
            )
        self.assertEqual(rc, 0, stderr.getvalue())
        with zipfile.ZipFile(synth_out, "r") as z:
            names = z.namelist()
            self.assertEqual(len(names), 3)
            self.assertIn("Payload/pool.app/Frameworks/CustomTools.dylib", names)
            self.assertEqual(z.read("Payload/pool.app/Frameworks/CustomTools.dylib"), payload)
            self.assertEqual(z.read(pack_ipa.LIBLOADER_ENTRY), b"original-loader-bytes")
            lib_info = z.getinfo(pack_ipa.LIBLOADER_ENTRY)
            self.assertEqual(lib_info.date_time, synth_orig_lib_date_time)
            new_pool = z.read("Payload/pool.app/pool")
        parsed = pack_ipa.parse_macho(new_pool)
        self.assertEqual(parsed["commands"][-1]["name"], "@rpath/CustomTools.dylib")
        manifest = json.loads(Path(str(synth_out) + ".manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["new_dylib_path"], "@rpath/CustomTools.dylib")
        self.assertEqual(manifest["dylib_frameworks_entry"], "Payload/pool.app/Frameworks/CustomTools.dylib")
        self.assertFalse(manifest["libloader_replaced"])
        self.assertIsNone(manifest["shim_sha256"])
        self.assertEqual(manifest["new_libloader_sha256"], manifest["original_libloader_sha256"])
        buf = io.StringIO()
        ok = verify_ipa.verify_ipa(
            ipa=synth_out,
            dylib_name="CustomTools.dylib",
            allow_original_libloader=True,
            stream=buf,
        )
        # libloader in the synthetic zip is not the real Appdome hash, so it counts as replaced.
        self.assertTrue(ok, buf.getvalue())
        self.assertIn("RESULT: PASS", buf.getvalue())

    def test_13_dylib_version_and_id_gates(self) -> None:
        # Regression for the P0 dyld failure: a dylib built without
        # -compatibility_version reports 0.0.0 in LC_ID_DYLIB. The packer must
        # copy 0.0.0 into the pool's LC_LOAD_DYLIB, never hardcode 1.0.0.
        zero_dylib = make_arm64_dylib(
            b"zero version dylib",
            id_name="@rpath/GameTools.dylib",
            current_version=0,
            compat_version=0,
        )
        zero_file = self.tmpdir / "zero_version.dylib"
        zero_file.write_bytes(zero_dylib)
        zero_out = self.tmpdir / "zero-version.ipa"
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            rc = pack_ipa.main(
                [
                    "--ipa",
                    str(IPA),
                    "--dylib",
                    str(zero_file),
                    "--shim",
                    str(self.shim_file),
                    "--out",
                    str(zero_out),
                ]
            )
        self.assertEqual(rc, 0)
        with zipfile.ZipFile(zero_out, "r") as z:
            pool = z.read(pack_ipa.POOL_ENTRY)
        parsed = pack_ipa.parse_macho(pool)
        load_cmd = [c for c in parsed["commands"] if c["name"] == "@rpath/GameTools.dylib"][0]
        self.assertEqual(load_cmd["current_version"], 0)
        self.assertEqual(load_cmd["compatibility_version"], 0)
        manifest = json.loads(Path(str(zero_out) + ".manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["dylib_current_version"], 0)
        self.assertEqual(manifest["dylib_compatibility_version"], 0)
        self.assertEqual(manifest["load_current_version"], 0)
        self.assertEqual(manifest["load_compatibility_version"], 0)
        buf = io.StringIO()
        self.assertTrue(
            verify_ipa.verify_ipa(
                ipa=zero_out,
                expect_libloader_sha256=_sha256(self.shim_payload),
                stream=buf,
            ),
            buf.getvalue(),
        )
        self.assertIn("current 0.0.0, compat 0.0.0", buf.getvalue())
        self.assertIn("versions: load command requirements satisfied", buf.getvalue())

        # verify must reject a pool that requires a newer dylib than provided.
        tampered = self.tmpdir / "tampered-version.ipa"
        with zipfile.ZipFile(self.out_ipa, "r") as zin, zipfile.ZipFile(
            tampered, "w", compression=zipfile.ZIP_DEFLATED
        ) as zout:
            for info in zin.infolist():
                if info.filename == DYLIB_ENTRY:
                    zout.writestr(info, zero_dylib)
                else:
                    zout.writestr(info, zin.read(info))
        buf = io.StringIO()
        self.assertFalse(verify_ipa.verify_ipa(ipa=tampered, stream=buf))
        self.assertIn("dyld would refuse to load", buf.getvalue())

        # Dylib with a mismatched install name is rejected at pack time.
        wrong_id = self.tmpdir / "wrong_id.dylib"
        wrong_id.write_bytes(make_arm64_dylib(b"x", id_name="@rpath/Other.dylib"))
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr), contextlib.redirect_stdout(io.StringIO()):
            rc = pack_ipa.main(
                ["--ipa", str(IPA), "--dylib", str(wrong_id), "--out", str(self.tmpdir / "wrong-id.ipa")]
            )
        self.assertEqual(rc, 1)
        self.assertIn("does not match", stderr.getvalue())

        # Dylib with no LC_ID_DYLIB cannot be version-checked and is rejected.
        no_id = self.tmpdir / "no_id.dylib"
        no_id.write_bytes(make_arm64_dylib(b"x", id_name=None))
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr), contextlib.redirect_stdout(io.StringIO()):
            rc = pack_ipa.main(
                ["--ipa", str(IPA), "--dylib", str(no_id), "--out", str(self.tmpdir / "no-id.ipa")]
            )
        self.assertEqual(rc, 1)
        self.assertIn("LC_ID_DYLIB", stderr.getvalue())

        # verify rejects a dylib whose LC_ID_DYLIB lost its @rpath name.
        wrong_name_ipa = self.tmpdir / "wrong-name.ipa"
        other_dylib = make_arm64_dylib(b"other id", id_name="@rpath/Other.dylib")
        with zipfile.ZipFile(self.out_ipa, "r") as zin, zipfile.ZipFile(
            wrong_name_ipa, "w", compression=zipfile.ZIP_DEFLATED
        ) as zout:
            for info in zin.infolist():
                if info.filename == DYLIB_ENTRY:
                    zout.writestr(info, other_dylib)
                else:
                    zout.writestr(info, zin.read(info))
        buf = io.StringIO()
        self.assertFalse(verify_ipa.verify_ipa(ipa=wrong_name_ipa, stream=buf))
        self.assertIn("LC_ID_DYLIB name", buf.getvalue())

    def test_12_sign_helpers_mask_secrets(self) -> None:
        argv = sign_ipa.build_sign_argv(
            "zsign.exe",
            cert="cert.p12",
            password="s3cr3t-P@ss",
            profile="dev.mobileprovision",
            out="out.ipa",
            inp="in.ipa",
            debug=True,
            force=True,
            quiet=True,
            zip_level=9,
        )
        self.assertEqual(
            argv,
            [
                "zsign.exe",
                "-k",
                "cert.p12",
                "-p",
                "s3cr3t-P@ss",
                "-m",
                "dev.mobileprovision",
                "-o",
                "out.ipa",
                "-d",
                "-f",
                "-q",
                "-z",
                "9",
                "in.ipa",
            ],
        )
        masked = sign_ipa.mask_argv(argv, "s3cr3t-P@ss")
        self.assertNotIn("s3cr3t-P@ss", masked)
        self.assertEqual(masked[masked.index("-p") + 1], sign_ipa.MASK)
        self.assertNotIn("s3cr3t-P@ss", subprocess.list2cmdline(masked))
        self.assertEqual(
            sign_ipa.mask_argv(["z", "-k", "x", "-p", "pw", "other", "pw"], "pw"),
            ["z", "-k", "x", "-p", sign_ipa.MASK, "other", sign_ipa.MASK],
        )
        self.assertEqual(sign_ipa.scrub_secret("token pw here", "pw"), "token ******** here")
        with self.assertRaises(sign_ipa.SignError):
            sign_ipa.build_sign_argv(
                "zsign.exe", cert="c", password="p", profile="m", out="o", inp="i", zip_level=10
            )

        parsed = sign_ipa.parse_zsign_version("version: 1.1.3\n")
        self.assertEqual(parsed["semver"], (1, 1, 3))
        self.assertIsNone(parsed["build"])
        parsed = sign_ipa.parse_zsign_version("zsign v1.1.3 (build 1075760)")
        self.assertEqual(parsed["semver"], (1, 1, 3))
        self.assertEqual(parsed["build"], 1075760)
        parsed = sign_ipa.parse_zsign_version("zsign build 1075760")
        self.assertIsNone(parsed["semver"])
        self.assertEqual(parsed["build"], 1075760)
        self.assertEqual(sign_ipa.parse_zsign_version("garbage"), {"semver": None, "build": None})

        marked = self.tmpdir / "marked_zsign.bin"
        marked.write_bytes(b"MZ fake" + sign_ipa.PR391_MARKER + b"tail")
        unmarked = self.tmpdir / "unmarked_zsign.bin"
        unmarked.write_bytes(b"MZ fake no marker here")
        self.assertTrue(sign_ipa.contains_pr391_marker(marked))
        self.assertFalse(sign_ipa.contains_pr391_marker(unmarked))

    def test_13_sign_check_and_refusals(self) -> None:
        missing = self.tmpdir / "no-such-zsign.exe"
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr), contextlib.redirect_stdout(io.StringIO()):
            rc = sign_ipa.main(["--check", "--zsign", str(missing)])
        self.assertEqual(rc, 1)
        self.assertIn("zsign binary not found", stderr.getvalue())

        unmarked = self.tmpdir / "unmarked_zsign.bin"
        unmarked.write_bytes(b"MZ fake no marker here")
        out = io.StringIO()
        rc = sign_ipa.check_zsign(unmarked, stream=out)
        self.assertEqual(rc, 1)
        text = out.getvalue()
        self.assertIn("RESULT: FAIL", text)
        self.assertIn("not runnable", text)
        self.assertIn("expected flags", text)

        marked = self.tmpdir / "marked_zsign.bin"
        marked.write_bytes(b"MZ fake" + sign_ipa.PR391_MARKER)
        out = io.StringIO()
        rc = sign_ipa.check_zsign(marked, stream=out)
        self.assertEqual(rc, 1)
        self.assertIn("expected flags", out.getvalue())

        # Signing refuses an unmarked zsign, does not leak the password, writes nothing.
        dummy_input = self.tmpdir / "dummy.ipa"
        dummy_input.write_bytes(b"PK\x05\x06" + b"\x00" * 18)
        cert = self.tmpdir / "cert.p12"
        cert.write_bytes(b"dummy cert")
        profile = self.tmpdir / "dev.mobileprovision"
        profile.write_bytes(b"dummy profile")
        signed_out = self.tmpdir / "signed-should-not-exist.ipa"
        stdout = io.StringIO()
        stderr = io.StringIO()
        secret = "TOPSECRET-sign-pass-42"
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            rc = sign_ipa.main(
                [
                    str(dummy_input),
                    "--out",
                    str(signed_out),
                    "--zsign",
                    str(unmarked),
                    "--cert",
                    str(cert),
                    "--password",
                    secret,
                    "--profile",
                    str(profile),
                ]
            )
        self.assertEqual(rc, 1)
        self.assertIn("refusing to sign", stderr.getvalue())
        self.assertNotIn(secret, stdout.getvalue() + stderr.getvalue())
        self.assertFalse(signed_out.exists())

    def test_14_signcheck_real_zsign_if_present(self) -> None:
        zsign = TOOLS / "zsign" / "zsign.exe"
        if not zsign.is_file():
            self.skipTest("tools/zsign/zsign.exe not installed in workspace")
        buf = io.StringIO()
        rc = sign_ipa.check_zsign(zsign, stream=buf)
        text = buf.getvalue()
        self.assertEqual(rc, 0, text)
        self.assertIn("RESULT: PASS", text)
        self.assertIn("PR #391 marker: present", text)
        self.assertIn("expected flags", text)
        self.assertIn("-o <out.ipa> <in.ipa>", text)


if __name__ == "__main__":
    unittest.main()
