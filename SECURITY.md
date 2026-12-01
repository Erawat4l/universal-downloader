# Security policy

## Supported versions

| Version | Supported |
|---------|-----------|
| Latest release APK and `main` | ✅ |
| Older numbered builds (`ARC 1.apk` … ) | ❌ update to the latest |

## Reporting a vulnerability

Please **do not open a public issue** for security problems.

Use GitHub's private vulnerability reporting:
[Security → Report a vulnerability](../../security/advisories/new).

Include:

- what you found and why it matters,
- the ARC build (for example `ARC 31.apk`) or the git commit, and your platform (Android version, Termux, Linux, macOS, Windows),
- reproduction steps or a proof of concept,
- any mitigation you already know of.

You can expect an acknowledgement within **72 hours** and a status update within **7 days**. Once a fix is ready
we will coordinate a release date and credit you in the advisory, unless you prefer to stay anonymous.

## Scope

ARC and `dl` run a **local HTTP proxy** on `127.0.0.1` (port `8765`, then `8766`–`8768`) and handle your
cookies and Telegram session. Things we consider in scope:

- the local proxy being reachable from outside the device, or serving anything beyond the stream it was started for
- path traversal or unsafe file writes outside the download folder
- command injection through titles, URLs, filenames or headers
- leaking cookies, Telegram API values or string sessions (in logs, in the UI trace, in files)
- credentials or tokens committed to the repository or shipped inside an APK
- supply-chain problems in the build or release artefacts

Out of scope:

- vulnerabilities in `yt-dlp`, `aria2c`, Pyrogram, Chaquopy, VLC or the sites ARC downloads from
- a third-party site or CDN refusing, changing or blocking requests
- reports produced only by automated scanners without a working proof

## Design notes

- **No telemetry.** No analytics, no crash reporting, no accounts. ARC only contacts the sites you ask it to reach, and Telegram when you use it.
- **Loopback only.** The stream proxy binds to `127.0.0.1`, so other devices on your network cannot reach it.
- **Secrets stay local.** Telegram API ID, hash and session live in the app's private preferences, or in git-ignored files (`*.local.json`, `.env`, `*.session`) for the CLI.
- **Error text is sanitised.** The processing trace in the app hides internal backend details; real errors are shown as they are.

## Hardening checklist for users

- Treat a Telegram string session like a password. If it leaks, revoke it in Telegram under *Active sessions*.
- Install the APK only from this repository's **Releases** page.
- Grant the **all files** permission only if you want downloads in the public `Downloads` folder.
