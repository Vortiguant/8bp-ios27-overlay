# Signing the packed IPA with KSign (on-device, iOS 27)

Runbook for installing `build/8BallPool_56.36.1_GameTools.ipa` on a spare iPhone (iOS 27.x) with **KSign**, for **Gate 0b**. KSign is the *only* signer on this path: do not pre-sign or post-sign with `tools/sign_ipa.py` / `zsign.exe` / Sideloadly.

Sources are listed at the end. Facts checked 2026-12-31; "uncertain" means not confirmed for iOS 27 / this device.

---

## 0. Do you need a paid Apple Developer account?

Short answer: **KSign itself does not require one, but Gate 0b realistically needs either the paid $99/yr account or a trusted third-party/shared certificate.** A free Apple ID cannot keep this app's bundle ID, expires in 7 days, and cannot grant its paid capabilities.

| Signing identity | Cost | Lifetime | Bundle ID | Capabilities | Verdict for Gate 0b |
|---|---|---|---|---|---|
| Free Apple ID (Personal Team) | $0 | 7 days (cert + profile) | **Must be renamed** (cannot sign `com.miniclip.8ballpoolmult`) | No Game Center, Sign in with Apple, Push, Associated Domains, App Attest; 3 apps/device; 10 App IDs/7 days; 3 devices/7 days | First smoke test only. Not a valid Gate 0b proof because the bundle ID differs from the shipped build. |
| Paid Apple Developer Program | $99/yr | 1 year (cert + profile); revocable | Wildcard App ID profile **can keep `com.miniclip.8ballpoolmult`** and covers the 4 app extensions + nested frameworks | Above capabilities still unavailable with a wildcard App ID (they need an explicit App ID; those IDs belong to Miniclip's team). App Groups allowed. Team/keychain group changes. | **Recommended by `ROADMAP.md`.** Keeps ID, lasts a year, no 3-app cap. |
| Third-party / shared cert for KSign | usually $0–$20/yr | seller-defined (often ~1 year); revocable at any time | Usually wildcard; can keep the original ID if profile allows | Depends on profile; usually wildcard only | Works without $99, but you trust the seller, your UDID is registered with them, and the cert can disappear or be revoked mid-test. |

Key points behind the table:

- **KSign never sees your Apple ID.** It is an on-device `p12` + `.mobileprovision` signer; there is no Apple ID login in the app or in its source. You import the three inputs (`.p12`, `.mobileprovision`, password).
- **Free profiles cannot keep an App Store bundle ID.** Sideloadly (and Apple's behavior on recent iOS) forces a unique bundle ID for free accounts; the App ID also belongs to Miniclip's team, so a free Personal Team cannot register it. Game Center does not recognise the renamed ID.
- **Paid paid profile caveat (uncertain):** whether a paid wildcard-signed app with the original App Store bundle ID passes Apple's PPQ check on iOS 27 is device-side and unverified. `PLAN.md`/`research/` treat it as working; `ROADMAP.md` Gate 0b is the actual test. If launch fails with "Unable to Verify App" / integrity error, see §5 and §8.
- **Third-party/shared certs** are the normal KSign ecosystem (KSign's README says it was built for Khoindvn to share certificates). They are not Apple-issued to you; revocation risk is real and not in your control.
- **Bottom line:** if you already have a shared/trusted KSign cert that includes your iPhone's UDID, you do not need to pay $99 for a lab test. If you are buying your own stable cert, the $99/yr paid account is the durable choice; do not buy both.

---

## 1. What KSign is (verified facts)

- Free, open-source on-device IPA signer/installer by Nyasami (`github.com/Nyasami/Ksign`), built from Feather's codebase. It uses the `khcrysalis/Zsign-Package` Zsign fork as its signing engine (submodule pinned at `6ffe703`). It is not an Apple tool.
- Latest releases on GitHub as of 2026-12-31: **v1.6** (2026-05-24) and **beta** (2026-10-22, v1.6.1, "default installation method to semi local"). Only GitHub releases are official; `ksignios.*`-style sites are not the project.
- **Inputs:** `.p12` certificate, its password, and the matching `.mobileprovision`. UI: `Settings → Certificates → +` → "Import Certificate File" / "Import Provisioning File" → password → Save. A profile without the iPhone's UDID will not install (development/ad hoc profiles are device-bound).
- **Signing:** Signing screen → Sign (or Sign & Install) calls Zsign with your cert/profile; Zsign walks the `.app` bundle (main executable, `Frameworks/`, `PlugIns/` app extensions). It does **not** inject anything unless you add files under Tweaks / Existing Dylibs / Advanced → Modify — leave those empty.
- **Automatic changes KSign makes by default:**
  - `Remove Supported Devices` is ON → strips `UISupportedDevices` from `Info.plist` (harmless; you can turn it off in signing Properties to keep the plist closer to stock).
  - On iOS 19+ it runs an arm64e slice fix-up over dylibs/frameworks before signing (source: `SigningHandler.swift`). Signing engine only; no action needed.
  - **PPQ Protection** is ON by default. If the imported profile has `PPQCheck = true`, KSign appends a random 6-character suffix to the app's bundle ID (e.g. `com.miniclip.8ballpoolmult.a1b2c3`). Check the Identifier on the signing screen before signing (see §3).
- **Install methods** (source `Ksign/Views/Settings/Installation/`):
  - `Server` + `Semi Local` — in-app Safari view hands the signed IPA to iOS. Default in v1.6.1 beta.
  - `Server` + `Fully Local` — local HTTPS server + `itms-services://`; **broken on v1.6** on iOS 27.0.1 (stalls at "Ready"; issue #159 — expired/missing `*.backloop.dev` cert, and Apple rejects TLS certs valid >825 days). An unofficial fork (RustedByte93/Ksign-iOS27-local-install) fixes this and reports a working install on one iPhone 27.0.1; other devices untested.
  - `idevice` — advanced: needs a computer, pairing file and a VPN/loopback tunnel helper; writes via AFC + `installd`.
- **Install package:** KSign's `Ksign.ipa` is itself distributed pre-signed (shared cert). Once installed it cannot update *itself* via the Server method (the app refuses to install over its own bundle ID); re-install KSign with another tool if it expires or you need a new version.

---

## 2. Preconditions and files

Have all of these on the PC / in the iPhone Files app before touching KSign:

1. **iPhone** on iOS 27.x, spare/test device, passcode set, **Developer Mode not required** (that is for debugger attach). Wi-Fi on (Server install modes use local networking).
2. **Packed IPA (the one and only artifact to sign):**
   - Path: `build\8BallPool_56.36.1_GameTools.ipa`
   - Size: `96,919,771` bytes
   - SHA-256: `88878D2CCBB60D03B46B135FB579BF072E187593737A0E6DC9A396E828FAA271`
   - Manifest: `build\8BallPool_56.36.1_GameTools.ipa.manifest.json` (3,382 entries; `GameTools.dylib` 107,056 bytes sha256 `894a41d4…5e1094`; `libloader` replaced, sha256 `e2d26381…3a4868`; one added `LC_LOAD_DYLIB @rpath/GameTools.dylib` with current/compat `0.0.0`, matching the dylib's own `LC_ID_DYLIB`).
   - Verify on PC before copying (read-only, takes a few seconds, expect `RESULT: PASS`):
     ```
     python tools\verify_ipa.py --ipa "build\8BallPool_56.36.1_GameTools.ipa"
     ```
   - Original source IPA `ipa\8BallPool_56.36.1_decrypted.ipa` (sha256 `D317DC3BB829EC2BD62F5DCBFA90768DB80F5AA3F57AECB4ED2161E2CD217BB0`) and the packed IPA **must never be modified**. KSign copies and produces a new signed archive; keep the packed file byte-identical for every refresh.
3. **Certificate pair** (one of: own paid account, trusted shared cert, or free-Apple-ID pair you generated elsewhere):
   - `something.p12` (certificate **with private key**) + password
   - matching `something.mobileprovision`
   - Profile checks: contains the iPhone's UDID; not expired; profile's `application-identifier` is either a wildcard (`TEAMID.*`) or exactly matches the identifier you intend to sign; the signer certificate in the profile matches the `.p12`; not revoked. KSign's cert info screen shows expiry, team, App ID, `PPQCheck`, and entitlements — screenshot it for the lab log.
4. **KSign installed on the phone** (v1.6.1 beta or the iOS 27 local-install fork). Getting KSign onto the phone is a separate signing problem: the official `Ksign.ipa` is pre-signed by a shared cert (can be revoked), or install it with Sideloadly/AltStore using your own cert/Apple ID. If KSign is installed with a 7-day free cert, it expires and locks you out on day 8 — one more reason to use the paid or shared cert.
5. **Console capture ready** for Gate 0b: macOS Console.app or `idevicesyslog` (libimobiledevice) on the PC.

---

## 3. Step-by-step KSign flow

> Tested KSign UI labels are from the v1.6 source tree; minor label drift between builds is possible.

1. **Copy files to the phone.** Put the packed IPA, `.p12`, and `.mobileprovision` into the Files app (iCloud Drive local copy, AirDrop, or USB via Apple Devices). Re-check `Get Info`/hash if you can. Don't rename the IPA extension.
2. **Pick the install transport before signing.**
   - Open KSign → `Settings → Installation`.
   - `Installation Type`: `Server` (recommended).
   - `Server & SSL → Installation Type`: try **`Semi Local`** first (the v1.6.1 beta default).
   - If you must use `Fully Local` on iOS 27, use the beta or the iOS 27 local-install fork; on v1.6 it is expected to hang at "Ready" (see §8). Changing the mode requires an app restart.
   - Leave `idevice` alone unless Semi Local is dead on your device and you are prepared to pair the phone with a PC.
3. **Import the certificate.** `Settings → Certificates → +`:
   - `Import Certificate File` → pick the `.p12`.
   - `Import Provisioning File` → pick the `.mobileprovision`.
   - Enter the p12 password; optional nickname → `Save`.
   - Open the cert (`Get Info` / info icon) and record: expiry date, TeamIdentifier, App ID, PPQCheck, ProvisionedDevices (confirm your UDID is listed). If the profile is expired or the password is wrong, stop here (KSign shows "Bad Password" / "Import Error").
4. **Import the IPA.** Bottom tab `Library` → `+` → `Import from Files` → pick `8BallPool_56.36.1_GameTools.ipa`. Wait for it to appear; do **not** download or modify anything inside KSign.
5. **Open signing for the app.** Tap the 8BP card → context menu `Sign` (or `Sign & Install` if you want step 8 immediately). On the signing screen check:
   - **Signing** section: your imported certificate is selected (tap to switch if you have several).
   - **Customization → Identifier:** must read exactly `com.miniclip.8ballpoolmult`. If it shows a random suffix (`com.miniclip.8ballpoolmult.xxxxxx`), PPQ Protection fired because the profile's `PPQCheck` is true — close, turn off **PPQ Protection** in the signing Properties, reopen, and confirm the original ID. Do **not** tap "Matching Certificate's App ID" on a wildcard profile (it fills `*`). If you are intentionally using a renamed free profile, write down the renamed ID; Gate 0b is no longer an exact-bundle-ID test.
   - **Name / Version:** leave unchanged.
   - **Advanced → Modify / Tweaks / Existing Dylibs:** all empty. Never add `GameTools.dylib` here — it is already packed into the IPA. Never enable `Only Modify` or ad-hoc signing.
   - Enable signing logs (`Settings → Signing` / Logs) if available; useful if signing fails.
6. **Sign.** Tap `Sign` and keep KSign in the foreground (~97 MB, a main binary plus 24 frameworks, GameTools, libloader shim and 4 app extensions to sign; slow is normal). On error, check the Logs tab; discard the partial output and retry from the pristine IPA.
7. **Install.** On the signed app tap `Install` / `Sign & Install`. Confirm the iOS "Install?" prompt (Semi Local opens an in-app Safari page; Fully Local opens `itms-services`). Keep KSign foreground. If it stalls, see §8.
   - On the Home Screen you should see the 8BP icon (and the same app name). Do not launch before trusting the developer.
8. **Trust the developer profile.** First launch shows "Untrusted Developer": `Settings → General → VPN & Device Management` → under Developer App tap your team/Apple ID → `Trust`. (Also shows the profile expiry date.)
9. **Launch 8BP** and start the Gate 0b observation (§4).

**Refresh / re-sign (free cert every 7 days, paid at expiry or after revocation):** repeat steps 4–8 with the **same packed IPA (same sha256)**, the **same certificate/profile** and the **same bundle ID**. Installing over the existing app preserves its local container only when bundle ID and signing identity are unchanged; changing team/cert requires uninstall and loses local guest data. Never re-pack; never re-sign a previously signed copy — always start from the pristine packed IPA.

---

## 4. Gate 0b: what to watch and pass/fail

From `ROADMAP.md` Phase 0 step 4 (the whole Track B gate). During launch and observation, capture Console output and filter for `8ballpool`, `Appdome`, `EQSA`, `ad_kill_app`, `SecureSignatureAppResigned`, `NotInstalledFromOfficialStore`, `UADQ`.

- **Gate 0b PASS (all of these):**
  - Menu within **60 s** of launch.
  - **One full match** played.
  - **30 min idle** (app stays alive).
  - **Cold start ×10** (kill and relaunch; all reach menu).
  - **Zero `ad_kill_app` / Appdome events** in Console.
  - **Ads still initialise**.
  - Shim verification: its only export is `b0` (trie parser check, host-side — not a KSign step).
- **Gate 0b FAIL / signals:**
  - Any `ad_kill_app`, Appdome `EQSA` alert/kill, or `NotInstalledFromOfficialStore` enforcement → fail; capture console, note timestamps and event IDs, do not re-sign repeatedly hoping for a different result.
  - Crash at launch, menu never appears in 60 s, watchdog kill on idle/cold start, ads fail to initialise → fail; record the exact symptom (it may be entitlement/signing related or Appdome; the Console tells you which).
  - A run on a **renamed** bundle ID is only a smoke test, not a Gate 0b pass — note the identifier used alongside every result.

**If Gate 0b fails, fallbacks in ROADMAP order:** (a) confirm the shim's `b0` isn't returning early (lab build with a log line); (b) switch to the constructor/GOT-patch alternative for `UIApplicationMain` while `b0` is a bare `ret`; (c) stop Track B and ship Track A only.

---

## 5. Entitlements: what the profile can and cannot grant

8BP's original App Store signature is team `HLSX4DMBX6` with 8 entitlements: application-groups (ad group), `aps-environment`, `com.apple.developer.game-center`, `com.apple.developer.applesignin`, `com.apple.developer.associated-domains`, declared age range, application-identifier, team-identifier. KSign/Zsign re-signs the app with **the entitlements allowed by your provisioning profile** (release KSign has no custom entitlements editor in the signing flow; it uses the profile). You cannot carry Miniclip's entitlements over.

Per Apple's capability table (checked 2026-12-31):

| Capability | Paid Developer Program | Free Apple ID |
|---|---|---|
| App Groups | yes | yes |
| App Attest | yes (explicit App ID) | no |
| Associated Domains | yes (explicit App ID) | no |
| Game Center | yes (explicit App ID) | no |
| Push Notifications | yes (explicit App ID) | no |
| Sign in with Apple | yes (explicit App ID) | no |

- On a **paid wildcard profile** (the only way to keep `com.miniclip.8ballpoolmult`, since the explicit App IDs belong to Miniclip), the capability-bearing entitlements above cannot be attached. **Expect Game Center and Sign in with Apple to fail, push not to arrive, App Attest to be unavailable.** App Groups work under your new team prefix; keychain group changes, so data from the App Store copy is unreadable. Use the throwaway 8BP account linked to email/Facebook, never Apple/Game Center.
- On a **free profile** it is worse: the profile is explicit-App-ID only and `Associated Domains`, Game Center, Apple sign-in, push, and App Attest are all unavailable. Renamed bundle ID breaks Apple/GC linking anyway.
- **What failure looks like:** usually the app installs and signs fine, and the missing capabilities fail silently at runtime (Game Center not signed in, "Sign in with Apple" not offered/erroring, no push). Because Zsign replaces the app's entitlements with the profile allowlist, the stripped ones should not cause an install failure. If launch crashes with an entitlement error (Console typically names the missing entitlement or shows `SecTaskCopyValueForEntitlement`/code-signing failure), that is a Gate 0b failure signal to record, not something to patch. Do not edit the IPA, add entitlements, or hook anything to work around it.
- **Do not claim these features work** in Gate 0b notes; `PLAN.md` already assumes they are gone. Whether 8BP's Unity startup touches them without a graceful fallback is unknown until the device test.

---

## 6. Free Apple ID with KSign: the actual options

**KSign cannot log in to a free Apple ID directly** (no such feature in source; the certificate import screen only accepts `.p12` + `.mobileprovision` + password). If you insist on a free Apple ID, a certificate pair must be produced elsewhere first. All of this is version-dependent; none of it was executed on this box.

1. **Mac + Xcode with a free Apple ID (cleanest free route):** create/choose a dummy Xcode project whose bundle ID is *not* `com.miniclip.8ballpoolmult` (e.g. `com.yourname.ksigntest`), sign it to the iPhone with your free Personal Team, then export the development certificate (with private key) from Keychain Access as `.p12` and copy the generated `.mobileprovision` (Xcode's managed profile, under `~/Library/MobileDevice/Provisioning Profiles` or `~/Library/Developer/Xcode/UserData/Provisioning Profiles`). Import both into KSign. Limit: the profile's App ID is the dummy app's ID, so KSign will sign 8BP under that renamed ID (or fail to install if you keep the original ID); it expires in 7 days; it is tied to that dummy App ID.
2. **Sideloadly / AltStore on Windows with a free Apple ID:** they sign **and install** with an Apple ID directly (Sideloadly 0.80: free = 7 days, 3 apps, auto bundle-ID rename; paid Apple ID = 1 year), but in their standard UI they do **not** export the `.p12` + `.mobileprovision` for use in another signer. Do not count on hidden cache files — treat this as unsupported/version-dependent and avoid third-party "mod" builds. These tools are an **alternative** to KSign (use one signer), not a cert source for KSign.
3. **Shared/third-party KSign certificate:** the realistic zero-$ option. Make sure the profile lists your iPhone UDID, import as in §3, confirm Identifier stays `com.miniclip.8ballpoolmult` and expiry is long enough. Risk: the seller/owner can lose, leak, or have the cert revoked at any time; Apple can revoke shared certs; you cannot re-sign until you get another cert.
4. **Paid Apple Developer Program ($99/yr):** generate your own cert/profile on Windows without a Mac (Feather wiki "Apple Developer Account Non-Mac": OpenSSL CSR/key → upload CSR in Certificates → download `.cer` → convert to `.p12`; add the iPhone UDID under Devices; create a **wildcard App ID** and a development provisioning profile; download `.mobileprovision`). Import the pair into KSign, keep the original ID. One year, no 3-app cap, no shared-cert seller risk. Note: a *development* profile adds `get-task-allow` (debuggable) as discussed in `PLAN.md`; an Ad Hoc distribution profile drops it but per `research/40_critique.md` needs an explicit App ID / bundle-ID change — only relevant if Gate 0c shows a `get-task-allow` problem.

If you use a free Apple ID, do not expect a Gate 0b pass: the bundle ID changes, the profile dies in 7 days, and the bundle is not what you would ship. It is a launch smoke test at best.

---

## 7. Hard rules for this signing route

- **One signer.** KSign only on this path. Do **not** run `tools/sign_ipa.py` / `zsign.exe` or Sideloadly on the same IPA first; KSign's Zsign output is the only signature. Double-signing produces AMFI rejects (`code signature invalid`, different team's CodeDirectory) or dylib-load failures (`research/40_critique.md`).
- **Same packed IPA every time**, sha256 `88878D2C…A271`. Do not edit it, re-zip it, or inject anything in KSign. If KSign signed output fails, return to this exact file.
- **Same cert/team/profile and same bundle ID every refresh** (local app data and account continuity depend on it; guest accounts can be lost otherwise).
- **Test phone + throwaway account only**; never your main Apple ID/account for shared certs or test builds.
- **Gate first, code second.** If Gate 0b fails, do not grind on Track B; fallbacks are in `ROADMAP.md`.

---

## 8. Known issues and uncertainty (state at 2026-12-31)

- **KSign on iOS 27 — install step is the weak point.** Issue #159 (open, 2026-12-13): KSign v1.6 on a physical iPhone 27.0.1 with its own dev cert + profile signed fine, but `Fully Local` install stayed at "Ready" (expired/404 `backloop.dev` cert, no timeout/error). The reporter extracted the signed `.ipa` from KSign's `Archive.ipa` and installed it over USB with `xcrun devicectl device install app` **without re-signing**; it installed and launched. The v1.6.1 beta merely defaults to `Semi Local`; no official iOS 27 support statement. The unofficial local-install fork fixes Fully Local with its own CA trust profile and reports one working install on iPhone 27.0.1 — one device, not a general guarantee. **Uncertain:** whether Semi Local succeeds on your iOS 27.x build without the fork; make the first test a short install-only smoke run.
- **PPQ / bundle ID on iOS 27.** `PPQCheck` is in the profile; if true and PPQ Protection stays ON, KSign renames the bundle ID (source). Turning PPQ Protection off keeps the original ID, but Apple's `ppq.apple.com` check on first launch (required for development/ad hoc profiles since 2021) may still reject an App Store bundle ID depending on account/profile — the "Unable to Verify App" symptom is reported for PPQ failures. Whether paid wildcard + original ID passes on iOS 27.0.x is **uncertain**; it is exactly what Gate 0b tests. Free account + original ID is expected to fail/install-rename per Sideloadly.
- **KSign cannot update itself** via Server install; keep an external installer path. If KSign was installed with a 7-day cert, you lose the tool when it expires.
- **Signing engine version:** source inspected at commit `c14dedc` (beta / v1.6.1, 2026-10-22); the stable v1.6 asset was built from tag `09a845f`. Behavior may differ slightly between stable and beta.
- **Entitlements:** exact runtime failures of stripped `game-center`, `applesignin`, `aps-environment`, `associated-domains` inside 8BP are **unknown** until tested; "fails silently" is the expectation, a crash is possible. Same for `UADQ`/App Attest (Gate 0c).
- **Third-party/shared certs:** reliability, revocation timing, and whether sellers put sticky profiles/capabilities in their profiles are **seller-dependent and unverified**.
- **Not tested here:** anything requiring the physical iPhone (install, trust, launch, Console events, PPQ outcome). This runbook is research + source inspection only.

---

## Sources

- KSign source (repo, README, releases, issue #159): https://github.com/Nyasami/Ksign , https://github.com/Nyasami/Ksign/releases , https://github.com/Nyasami/Ksign/issues/159 (source files inspected: `SigningHandler.swift`, `ZsignHandler.swift`, `SigningView.swift`, `OptionsManager.swift`, `CertificatesAddView.swift`, `InstallationView.swift`, `ServerView.swift`, `InstallPreviewView.swift`, `SigningPropertiesView.swift`)
- Zsign-Package (engine, pinned commit): https://github.com/khcrysalis/Zsign-Package/tree/6ffe703df73ef9069adacdbb19d571f11a69a801
- iOS 27 local-install fork: https://github.com/RustedByte93/Ksign-iOS27-local-install (`README.md`, `LOCAL_INSTALLER.md`)
- Sideloadly FAQ (free vs paid, Game Center/bundle ID, app limits): https://sideloadly.io/faq.html ; https://sideloadly.org/help/free-vs-paid-apple-id
- Apple Developer account overview (free Personal Team limits: 10 App IDs/7 days, 3 devices, 3 apps/device, 7-day profiles): https://developer.apple.com/help/account/basics/about-your-developer-account
- Apple Supported capabilities (iOS) table (App Attest/App Groups/Associated Domains/Game Center/Push/Sign in with Apple by membership): https://developer.apple.com/support/app-capabilities
- Apple Developer Program pricing ($99/yr): https://developer.apple.com/programs/whats-included/ ; https://developer.apple.com/help/account/membership/program-enrollment/
- Apple provisioning profile updates (PPQ check at first launch for memberships after 2021-06-06): https://developer.apple.com/help/account/provisioning-profiles/provisioning-profile-updates
- Feather PPQ protection commit (bundle-ID behavior): https://github.com/claration/Feather/commit/34d9b8ff5ace36ba6e6b1158288467c83a997d92 ; PPQ explanation: https://helpcenter.apptesters.org/en/articles/10693825-what-is-ppq-check ; https://cert.fish/guide/concepts/ppq-and-ppqless
- Feather wiki, Apple Developer Account without Mac (CSR/p12/profile steps): https://github.com/khcrysalis/Feather/wiki/Apple-Developer-Account-Non%E2%80%90Mac
- Local project: `ROADMAP.md` Gate 0b/fallbacks, `PLAN.md` §9 / signing facts, `research/40_critique.md`, `build/8BallPool_56.36.1_GameTools.ipa.manifest.json`, `tools/README.md`.
