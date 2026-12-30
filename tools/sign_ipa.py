#!/usr/bin/env python3
"""Thin zsign wrapper for the packed 8 Ball Pool IPA.

Locates `tools/zsign/zsign.exe` (or --zsign), runs a preflight PR #391 marker
check (zsign >= build 1075760 / v1.1.1, e.g. v1.1.3), then invokes:

    zsign -k cert.p12 -p *** -m profile.mobileprovision -o out.ipa in.ipa

Secrets come from flags or environment (ZSIGN_CERT, ZSIGN_PASS, ZSIGN_PROFILE),
are masked in every printed command/output, and are never written to disk.

`--check` prints version output, checks the PR #391 marker and prints the
expected flags. Use one signer only: do not re-sign this output with another
tool, and never sign on-device.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

DEFAULT_ZSIGN = Path(__file__).resolve().parent / "zsign" / "zsign.exe"
# PR #391 added -L/--legacy_sha1 and made canonical DER + SHA256-only the default.
PR391_MARKER = b"legacy_sha1"
MIN_ZIGN_BUILD = 1_075_760
MIN_ZIGN_SEMVER = (1, 1, 1)
MASK = "********"
VERSION_TIMEOUT_SECONDS = 15
SIGN_TIMEOUT_SECONDS = 900
MAX_BINARY_SCAN_BYTES = 256 * 1024 * 1024

_VERSION_RE = re.compile(r"\bv?(\d+)\.(\d+)\.(\d+)\b")
_BUILD_RE = re.compile(r"\b(\d{6,})\b")


class SignError(Exception):
    """User-facing signing failure."""


def locate_zsign(zsign: str | os.PathLike | None = None) -> Path:
    path = Path(zsign) if zsign else DEFAULT_ZSIGN
    if not path.is_file():
        raise SignError(
            f"zsign binary not found: {str(path)!r}; place zsign.exe (>= build {MIN_ZIGN_BUILD}, "
            "e.g. v1.1.3) under tools/zsign/ or pass --zsign"
        )
    return path


def contains_pr391_marker(zsign_path: Path) -> bool:
    try:
        with zsign_path.open("rb") as handle:
            data = handle.read(MAX_BINARY_SCAN_BYTES)
    except OSError as exc:
        raise SignError(f"cannot read zsign binary {str(zsign_path)!r}: {exc}") from None
    return PR391_MARKER in data


def parse_zsign_version(output: str) -> dict:
    """Extract semver and/or a long build number from arbitrary zsign output."""
    semver: tuple[int, int, int] | None = None
    build: int | None = None
    match = _VERSION_RE.search(output or "")
    if match:
        semver = (int(match.group(1)), int(match.group(2)), int(match.group(3)))
    match = _BUILD_RE.search(output or "")
    if match:
        build = int(match.group(1))
    return {"semver": semver, "build": build}


def read_version_output(zsign_path: Path) -> tuple[int, str]:
    last_rc = 1
    last_text = ""
    for flag in ("-v", "--version"):
        try:
            proc = subprocess.run(
                [str(zsign_path), flag],
                capture_output=True,
                text=True,
                errors="replace",
                timeout=VERSION_TIMEOUT_SECONDS,
            )
        except subprocess.TimeoutExpired:
            raise SignError(f"zsign {flag} timed out after {VERSION_TIMEOUT_SECONDS}s") from None
        except (OSError, subprocess.SubprocessError) as exc:
            raise SignError(f"cannot run zsign {str(zsign_path)!r}: {exc}") from None
        text = ((proc.stdout or "") + (proc.stderr or "")).strip()
        last_rc = proc.returncode
        last_text = text
        if proc.returncode == 0 and text:
            return proc.returncode, text
    return last_rc, last_text


def mask_argv(argv: list[str], password: str | None) -> list[str]:
    masked = list(argv)
    for index, arg in enumerate(masked):
        if arg in ("-p", "--password"):
            if index + 1 < len(masked):
                masked[index + 1] = MASK
        elif password and arg == password:
            masked[index] = MASK
    return masked


def scrub_secret(text: str, password: str | None) -> str:
    if not password:
        return text
    return text.replace(password, MASK)


def build_sign_argv(
    zsign: str | os.PathLike,
    *,
    cert: str | os.PathLike,
    password: str,
    profile: str | os.PathLike,
    out: str | os.PathLike,
    inp: str | os.PathLike,
    debug: bool = False,
    force: bool = False,
    quiet: bool = False,
    zip_level: int | None = None,
) -> list[str]:
    if zip_level is not None and not (0 <= int(zip_level) <= 9):
        raise SignError(f"--zip-level must be 0..9, got {zip_level!r}")
    argv = [
        str(zsign),
        "-k",
        str(cert),
        "-p",
        password,
        "-m",
        str(profile),
        "-o",
        str(out),
    ]
    if debug:
        argv.append("-d")
    if force:
        argv.append("-f")
    if quiet:
        argv.append("-q")
    if zip_level is not None:
        argv.extend(["-z", str(int(zip_level))])
    argv.append(str(inp))
    return argv


def _print_expected_flags(out) -> None:
    print("expected flags:", file=out)
    print("  -k <cert.p12> -p <password> -m <profile.mobileprovision> -o <out.ipa> <in.ipa>", file=out)
    print("  optional passthrough: -d (--debug), -f (--force), -q (--quiet), -z 0..9 (--zip-level)", file=out)


def check_zsign(zsign_path: Path, stream=None) -> int:
    out = stream if stream is not None else sys.stdout
    print(f"zsign: {zsign_path}", file=out)
    try:
        rc, version_text = read_version_output(zsign_path)
    except SignError as exc:
        print(f"error: {exc}", file=out)
        _print_expected_flags(out)
        print("RESULT: FAIL (zsign not runnable)", file=out)
        return 1
    print(f"version output (rc={rc}): {version_text}", file=out)
    if rc != 0 or not version_text:
        print(f"FAIL: zsign version command failed (rc={rc}, output empty={not version_text})", file=out)
        _print_expected_flags(out)
        print("RESULT: FAIL", file=out)
        return 1

    try:
        marker_present = contains_pr391_marker(zsign_path)
    except SignError as exc:
        print(f"error: {exc}", file=out)
        print("RESULT: FAIL", file=out)
        return 1
    if marker_present:
        print(f"PR #391 marker: present ({PR391_MARKER.decode()!r} found in binary)", file=out)
    else:
        print(f"PR #391 marker: MISSING ({PR391_MARKER.decode()!r} not found in binary)", file=out)

    parsed = parse_zsign_version(version_text)
    if parsed["build"] is not None:
        desc = f"build {parsed['build']}"
        low: bool | None = parsed["build"] < MIN_ZIGN_BUILD
    elif parsed["semver"] is not None:
        desc = "v" + ".".join(str(part) for part in parsed["semver"])
        low = parsed["semver"] < MIN_ZIGN_SEMVER
    else:
        desc = "unknown"
        low = None

    if not marker_present:
        print(
            f"FAIL: refusing zsign without PR #391 marker; need zsign >= build {MIN_ZIGN_BUILD} "
            "(v1.1.1+, e.g. v1.1.3). Pre-#391 builds emit SHA1 primary CodeDirectory / "
            "non-canonical DER entitlements and are rejected on modern iOS.",
            file=out,
        )
        _print_expected_flags(out)
        print("RESULT: FAIL", file=out)
        return 1

    if low is None:
        print(
            f"WARNING: version output not recognized ({version_text!r}); cannot compare against "
            f"build {MIN_ZIGN_BUILD} / v1.1.1 numerically. Accepting on PR #391 marker alone.",
            file=out,
        )
    elif low:
        print(
            f"WARNING: printed version {desc} looks older than build {MIN_ZIGN_BUILD} / v1.1.1; "
            "PR #391 marker is present but upgrade zsign if possible.",
            file=out,
        )
    else:
        print(
            f"version: {desc} (minimum build {MIN_ZIGN_BUILD} / v{MIN_ZIGN_SEMVER[0]}.{MIN_ZIGN_SEMVER[1]}.{MIN_ZIGN_SEMVER[2]} satisfied)",
            file=out,
        )
    _print_expected_flags(out)
    print("RESULT: PASS", file=out)
    return 0


def run_sign(args: argparse.Namespace, zsign_path: Path, stream=None) -> int:
    out = stream if stream is not None else sys.stdout

    cert_arg = args.cert if args.cert is not None else os.environ.get("ZSIGN_CERT")
    profile_arg = args.profile if args.profile is not None else os.environ.get("ZSIGN_PROFILE")
    password = args.password if args.password is not None else os.environ.get("ZSIGN_PASS")

    if not args.input:
        raise SignError("input IPA is required (positional argument)")
    if not args.out:
        raise SignError("--out is required")
    inp_p = Path(args.input)
    out_p = Path(args.out)
    if not inp_p.is_file():
        raise SignError(f"input IPA not found: {str(inp_p)!r}")
    if out_p.resolve() == inp_p.resolve():
        raise SignError("--out must not overwrite the input IPA")
    if out_p.exists() and out_p.is_dir():
        raise SignError(f"--out is a directory: {str(out_p)!r}")
    if not cert_arg:
        raise SignError("missing certificate: pass --cert or set ZSIGN_CERT")
    cert_p = Path(cert_arg)
    if not cert_p.is_file():
        raise SignError(f"certificate not found: {str(cert_p)!r}")
    if not profile_arg:
        raise SignError("missing provisioning profile: pass --profile or set ZSIGN_PROFILE")
    profile_p = Path(profile_arg)
    if not profile_p.is_file():
        raise SignError(f"provisioning profile not found: {str(profile_p)!r}")
    if password is None:
        raise SignError("missing password: pass --password (may be empty) or set ZSIGN_PASS")

    if not contains_pr391_marker(zsign_path):
        raise SignError(
            f"refusing to sign with {str(zsign_path)!r}: PR #391 marker "
            f"{PR391_MARKER.decode()!r} not found in binary; need zsign >= build {MIN_ZIGN_BUILD} "
            "(v1.1.1+, e.g. v1.1.3). Run with --check for details."
        )

    argv = build_sign_argv(
        zsign_path,
        cert=cert_p,
        password=password,
        profile=profile_p,
        out=out_p,
        inp=inp_p,
        debug=args.debug,
        force=args.force,
        quiet=args.quiet,
        zip_level=args.zip_level,
    )
    masked = mask_argv(argv, password)
    print(f"$ {subprocess.list2cmdline(masked)}", file=out)

    out_p.parent.mkdir(parents=True, exist_ok=True)
    try:
        proc = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=SIGN_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        raise SignError(f"zsign timed out after {SIGN_TIMEOUT_SECONDS}s") from None
    except (OSError, subprocess.SubprocessError) as exc:
        raise SignError(f"failed to run zsign: {exc}") from None

    stdout_text = scrub_secret(proc.stdout or "", password)
    stderr_text = scrub_secret(proc.stderr or "", password)
    if stdout_text.strip():
        print(stdout_text.rstrip(), file=out)
    if stderr_text.strip():
        print(stderr_text.rstrip(), file=out)
    print(f"zsign exit code: {proc.returncode}", file=out)

    if proc.returncode != 0:
        print("RESULT: FAIL", file=out)
        return 1
    if not out_p.is_file():
        print(f"FAIL: zsign exited 0 but did not write {str(out_p)!r}", file=out)
        print("RESULT: FAIL", file=out)
        return 1
    print(f"output: {out_p} ({out_p.stat().st_size} bytes)", file=out)
    print("RESULT: PASS", file=out)
    return 0


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Thin zsign wrapper: sign a packed IPA with one pinned signer (zsign >= build 1075760).",
    )
    parser.add_argument("input", nargs="?", help="input IPA to sign")
    parser.add_argument("--zsign", default=None, help="path to zsign executable (default: tools/zsign/zsign.exe)")
    parser.add_argument("--cert", default=None, help="signing certificate .p12/.pem (env: ZSIGN_CERT)")
    parser.add_argument("--password", default=None, help="certificate password (env: ZSIGN_PASS); masked, never written to disk")
    parser.add_argument("--profile", default=None, help=".mobileprovision file (env: ZSIGN_PROFILE)")
    parser.add_argument("--out", default=None, help="output signed IPA path")
    parser.add_argument(
        "--check",
        action="store_true",
        help="print zsign version, check PR #391 marker, print expected flags (no signing)",
    )
    parser.add_argument("--debug", action="store_true", help="pass -d to zsign (.zsign_debug output)")
    parser.add_argument("--force", action="store_true", help="pass -f to zsign (ignore signature cache)")
    parser.add_argument("--quiet", action="store_true", help="pass -q to zsign")
    parser.add_argument(
        "--zip-level",
        type=int,
        choices=list(range(0, 10)),
        default=None,
        help="pass -z N to zsign (0..9)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    try:
        zsign_path = locate_zsign(args.zsign)
        if args.check:
            return check_zsign(zsign_path)
        return run_sign(args, zsign_path)
    except SignError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
