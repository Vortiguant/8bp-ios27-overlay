# Shared context for research agents (verified 2026-12-31)

Workspace: `C:\Users\naira\Documents\Default Project\Stuff\pool cheat`
Files: `PLAN.md`, `ROADMAP.md`, `ipa/8BallPool_56.36.1_decrypted.ipa`.
Extracted artifacts (already on disk, do not re-extract):
`C:\Users\naira\AppData\Local\Temp\opencode\poolinspect\pool` (82,954,064 B)
`...\poolinspect\libloader` (7,206,800 B)
`...\poolinspect\Info.plist`
Helper scripts already in that folder: `inspect_ipa.py`, `symlinks.py`, `fixups.py`, `strings_ctx.py`, `offsets_check.py`.

## Verified facts (do not redo, build on these)

- IPA: 3,381 entries, 100,273,895 bytes, 193.7 MB unpacked. No `embedded.mobileprovision`.
- `pool`: arm64 Mach-O, 82,954,064 B, `__TEXT` vmaddr 0x100000000, minos 15.0, sdk 27.1.0, UUID df09874412733d0cbf330d10d8f49434.
  No LC_ENCRYPTION_INFO_64 (decrypted). `__objc_classlist` size 0x11528 = 8,869 classes.
  Signed: ident `com.miniclip.8ballpoolmult`, team `HLSX4DMBX6`, 8 entitlements
  (application-groups, aps-environment, game-center, apple-signin, associated-domains,
  declared-age-range, application-identifier, team-identifier).
- `pool` imports exactly ONE symbol from libloader (last of 106 dylibs): `b0` (chained-fixup import ordinal 106).
  Imports count 4260, format 1. NOTE: fixups header found at file 0x4ab0000 even though
  LC_DYLD_CHAINED_FIXUPS.dataoff = 0x4ada1e8 — unresolved oddity.
- `libloader`: dylib, ident `com.appdome.libloader`, team HLSX4DMBX6, exports trie has exactly one symbol:
  `b0` at 0x390678. Sections `__adi` (addr 0x5f8a26 size 0x374), `__ad_fuse_const` (0x5f89c0 size 0x25).
  `__mod_init_func` size 0x10 = 2 constructors. `__text` 0x5600..0x499acc (0x4944cc bytes).
  Strings contain 'appdome' x3, 'Appdome' x2. No 'jailbreak'/'cydia'/'frida' plain strings in libloader.
- `pool` strings: zero 'appdome'/'ad_kill'/'P_TRACED'/'ptrace'. Contains Unity Ads UADQ anti-fraud:
  `com.unity3d.ads.uadq.appattest`, UADQAppAttestProvider, UADQJailbreakHeuristics,
  UADQInstrumentationDetector, `com.uads.libloader.queue`, ad_flow_config.json, DCAppAttestService class refs,
  DeviceCheck.framework linked. frida/cydia/jailbreak/substrate strings come from that SDK region.
- Selector strings present: simulateShot:time:, aimAngle, setAimAngle:, updateEnglish:, setEnglish:,
  setPower:, sharedGameManager, u_guidelineLength shader uniform/source.
- Spot code check: 0x100742ef8 and 0x100027c14 are function prologues; 0x1000c0afc is mid-function.
- Python 3.13 on this box with PIL+numpy only (no capstone/lief/requests installed; pip works, network works).
- PLAN.md and ROADMAP.md are the current plan (read them first). DO NOT EDIT them — only the orchestrator edits them.
- Write your report ONLY to your assigned file under `research/`. Keep it under ~250 lines, facts + citations.
- Mark every claim as VERIFIED (with how), LIKELY, or CLAIM (unverified).
