# Contributing to ARC

Thanks for helping. Bug reports, fixes and ideas are all welcome.

## Before you start

- Search existing issues and the **Roadmap** in the [README](README.md).
- For security problems, do **not** open an issue. See [SECURITY.md](SECURITY.md).
- Be kind. See the [Code of conduct](CODE_OF_CONDUCT.md).

## Where things live

| Change | Edit |
|---|---|
| Download / resolve / stream logic | the **root** `dl.py` (or `igl.py`). Never edit `android-app/app/src/main/python/dl.py`, it is overwritten on every build |
| Android UI | `android-app/app/src/main/java/com/erawat/arc/MainActivity.kt` |
| Download service and queue | `DownloadService.kt`, `DownloadManager.kt` |
| Desktop app | `desktop-app/` |
| Docs and screenshots | `README.md`, `docs/assets/` |

## Build and test

```bash
python tests/test_desktop_core.py                 # engine and desktop-core tests
cd android-app && python3 tools/build_android.py   # builds the debug APK
cd desktop-app && build.bat                        # Windows, builds dist\ARC.exe
```

## Design rules

- **Monochrome UI.** Black, white and grey only: `ArcBlack #050505`, `ArcSurface #111111`, `ArcRaised #191919`, `ArcWhite #F7F7F7`, `ArcMuted #B0B0B0`. No accent colours.
- **Real data only.** No fake progress, fake results or placeholder titles. Show the real error when something fails.
- **No telemetry** and no new network calls beyond what a feature needs.
- **Secrets never go in the repo.** No API IDs, hashes, sessions, cookies or tokens in code, logs or screenshots.

## Pull requests

1. Fork, then branch from `main`.
2. Keep each PR to one change. Small is easier to review.
3. Test on a real device when you touch the app, and add screenshots for visual changes.
4. Fill in the PR template and link the issue (`Closes #123`).
