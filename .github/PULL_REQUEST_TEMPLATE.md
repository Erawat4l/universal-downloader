## What does this PR do?

<!-- One paragraph. Link the issue: Closes #123 -->

## Type of change

- [ ] `feat`: new behaviour
- [ ] `fix`: bug fix
- [ ] `ui`: visual change in the app or desktop app
- [ ] `perf`: faster, same behaviour
- [ ] `refactor`: internal cleanup, same behaviour
- [ ] `docs`: documentation only
- [ ] `build` / `ci` / `chore`

## How was it tested?

<!-- Commands you ran, devices and Android versions you used, what you checked by hand. -->

```bash
python tests/test_desktop_core.py
```

## Screenshots (visual changes only)

<!-- Drag images or a short screen recording here. -->

## Checklist

- [ ] I edited the **root** `dl.py` / `igl.py`, not the copy under `android-app/app/src/main/python/`
- [ ] `python tests/test_desktop_core.py` passes
- [ ] The UI stays monochrome (no accent colours) and shows real data only
- [ ] No secrets, tokens, cookies, Telegram sessions or personal links in the diff
- [ ] Docs or README updated if behaviour changed
