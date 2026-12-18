# Chrome 2 (formerly Foxglove)

A personal web browser in one Python file, built on PyQt6 + Qt WebEngine (Chromium 140). The owner runs it on an
Apple Silicon Mac (macOS 26) **without an admin password**, so never suggest anything that needs `sudo`, Homebrew
or Xcode on their machine. They are new to GitHub and the terminal: give exact, copy-pasteable commands.

## Layout
- `foxglove.py` - the whole browser (~18k lines). The file name stays `foxglove.py` on purpose.
- `tests/` - pytest suite (~450 tests, ~20 min for a full run). Fixtures: `tests/conftest.py` (`fg` = the loaded
  module, `qapp`, `harness`, `window` = a real BrowserWindow), helpers in `tests/helpers.py`.
- `tools/install-engine.sh`, `tools/engine/` - build/install of the codec-enabled engine (see below).
- `.github/workflows/engine.yml` - GitHub Actions job that builds, tests and publishes that engine.
- `ci/dawn/`, `.github/workflows/engine-dawn*.yml` - the experiment that builds an engine with WebGPU (see below).

## Main parts of foxglove.py
- Branding: `APP_NAME = "Chrome 2"`, but internal names stay `Foxglove`/`foxglove`: `DATA_NAME` (data folder
  `~/Library/Application Support/Foxglove`), the `foxglove://` and `foxglove-ext://` schemes, class names.
  Don't rename these - it would orphan the user's data and break installed extensions.
- Extensions: `ExtensionsController`, `ExtensionBridge` (foxglove-ext:// API bridge), `EXTENSION_SHIM_JS`
  (chrome.* polyfill), `NetRules` (declarativeNetRequest engine). Extension script worlds start at
  `FIRST_EXTENSION_WORLD = 16`; `PAGE_WORLD` = 3 is Foxglove's one isolated world in web pages (autofill, Claude's
  helpers and the extension tab-id script share it: every extra world costs a V8 context per frame).
- Claude side panel (`Agent*` classes): Anthropic SDK, default model `claude-opus-5-5`, API key in the keychain via
  `SecretStore` (service "Chrome 2"). Passwords/card numbers are redacted from everything the agent sees.
- Autofill/password manager (`Autofill*`, `SecretStore`, keyring package).
- Tabs: pinned tabs and split view; `window.current_tab()` = focused side, `window.visible_tabs()`.
- The look is one look, black and grey (`P`, `QSS`): the owner asked for no colour, sleek, with round corners and
  motion. White is the accent (`P.ACCENT`), `P.FOCUS` the ring of the control with the keyboard; red and amber only
  say that something is wrong. There are no colour themes and no theme picker: don't add colour back. The logo is
  `LOGO_MONO_SVG` everywhere, the Dock icon and the installed app's icon too (the owner asked, 2026-12-17);
  `LOGO_SVG` (Chrome's colours) is only its source. A mark that lies on a web
  page (the frame of a tab that Claude controls, the split view's drop zone, the loading line) is a middle grey
  (`P.FOCUS`, `P.TEXT_3`): the accent's white does not show on a white page. With no hue, a state needs a second
  sign: a selected row is twice as light as a hovered one (`P.ACCENT_SOFT`), a white button with the keyboard has a
  grey ring, a link in Claude's answers has a line under it (`AgentPanel._underline_links`: Qt's Markdown gives
  links only the palette's Link colour, which is the text's white).
- New Tab page (`newtab_html`, `NEWTAB_HTML`): a greeting for the hour with the owner's name (`greeting`,
  `GREETINGS`) and the version in the bottom left corner. No shortcuts, no Google bar, no Customize Chrome: the owner
  asked for them to go. Behind them a canvas net of grey dots and lines drifts, follows the pointer and gives way to
  a click (the owner asked, 2026-12-18). It moves by itself too: each dot wanders, and about one dot in eight is a
  larger hub whose pull (with a sideways part, so the small dots circle it) rises and falls, so groups form and
  break up. No text on the page can be selected (`user-select: none` on the body).
  The address bar's suggestions drop down and fade in (`UrlBar._drop_in`; it tracks Qt's own place for the list from
  non-spontaneous moves only: a window system reports our own moves late). On this page the greeting, its light and
  the net's dark patch move down as far as the list reaches into the page (`MAKE_ROOM_JS`, the CSS variable `--drop`). Its one inline script has a new nonce on each load and the page's policy
  allows no network; it draws only white with alpha, batches lines by brightness, and stands still with Reduce Motion. The name is the setting `user_name` (Settings > Appearance); empty, it is
  the first name of the computer account (`account_first_name`). Never put the owner's name in the code.
  `Settings.__init__` deletes the `ntp_*` keys of earlier versions at start: they held addresses (shortcuts, sites
  taken off the page), and Clear Browsing Data no longer reaches them.
- Settings page (`SettingsPage`, `SETTINGS_HTML`, foxglove://settings): only that page with its token can call its API.
- `InternalPages` gives both pages only to the browser's own load (no initiator) and to the pages themselves: an HTML
  file from the disk could read them with `fetch()` (to Chromium both are local). It refuses with an empty answer:
  after `job.fail()` the page's `fetch()` never ends. A page from `file://` can still read other files on the disk
  (Qt's default; settings.json has the same data). `LocalContentCanAccessFileUrls` off stops that, but it also stops
  the images, styles and scripts of a saved page (measured), so it stays on. Forced dark mode is off on these pages
  (`WebPage._own_pages_as_drawn`, a page setting): with a light website appearance Chromium darkened them, and no
  `color-scheme` declaration stops that.
- Privacy screen (`PrivacyScreen`), VPN/proxy panel (`VpnPanel`,
  applied at startup, changes restart the app), site settings + cookie manager (`CookieIndex`),
  Chrome identity for sites (`apply_browser_identity`).
- `apply_browser_identity` keeps `QtWebEngine/x` in the user agent. Without it, lichess.org's Cloudflare check
  (Turnstile 600010, an endless "Verify you are human") refused Chrome 2 in both engines. The owner tested this on
  2026-12-17 through their proxy: only the token mattered, and Google sign-in still asks for the password with it.
- VPN direct list (`vpn.bypass` in settings, sites that skip the proxy): Qt's application proxy has no exceptions, so
  with a list `main()` passes `--proxy-server`/`--proxy-bypass-list`. Qt WebEngine follows those only in
  system-configuration mode, which forgets the application proxy: every page then answers the proxy login itself
  (`WebPage.proxy_answer`; connect it on any new plain `QWebEnginePage` that loads from the web) and the extensions'
  downloader gets the proxy and the exceptions from `DirectList`. Without a list nothing changes. The saved login
  answers every time the proxy asks, as Qt does with an application proxy: a limit of our own (one answer for each
  address) made login dialogs and failed requests out of one stray refusal of a valid login.
- A proxy that refuses: Chromium reports every refusal of an HTTP proxy as ERR_TUNNEL_CONNECTION_FAILED (-111) and
  hides the status; a login that the proxy keeps refusing ends as ERR_TOO_MANY_RETRIES (-375) (`PROXY_REFUSAL_CODES`).
  `proxy_reply()` asks the proxy itself for the page's host and port (off the GUI thread,
  `ask_proxy`, one question per site) and gets the status and the provider's reason. Only a 403 (the proxy blocks
  that site) gives the "Connect Directly" offer; 402/407/429 are about the proxy account and give a warning, once
  per cause in a window (`_vpn_warned`); a 502 and an answer that comes too late give no bar; the failed Check
  Connection in the VPN panel shows the same answer. A 200 after a -111 there means the proxy is fine and the fault
  is in the browser (suspect the direct-list mode). With no saved login the question has none to send: its 407 says
  nothing, and the site gets the offer.
- `Backdrop` (the grey light behind the chrome) is still on purpose: animated, it repainted the whole chrome 25
  times a second (about 10% of a core at idle). Don't add always-on timers that repaint the chrome.
- Full screen: a window in full screen leaves it before it closes (`closeEvent`, `FULLSCREEN_EXIT_MS`; the session's
  `fullscreen` key opens the next window in it again). A process that ended or restarted (`os.execv`) inside a macOS
  full-screen Space left a dead black Space in Mission Control. The owner confirmed the fix on their Mac.
  A second request to close during that wait is ignored (`_leaving_fullscreen`), a pop-up window in full screen
  is waited for too, and the session takes the geometry from before the window left full screen.
  Ctrl+C and a closed terminal use `close_unasked()` (no download question, but full screen is left first);
  `close_now()` is only for the end of `main()`, when no event loop runs.
  `fullscreen_toolbar` (View > Always Show Toolbar in Full Screen) off: `_sync_toolbar` hides the chrome in full
  screen and `_watch_toolbar` shows it while the pointer is at the top edge.
- Downloads (`DownloadsPanel`, `DownloadRow`, `DownloadItem`): the toolbar button is always there. The panel is a
  pinned `Panel` inside the window, and it stays open until a press somewhere else (an application event filter, by
  position, and only `spontaneous()` presses: Claude's clicks in a page come from `sendEvent`). It was a pop-up
  window that went away by itself. A download opens it and leaves the keyboard where it is; the button and the menu
  item give it the keyboard, and a pinned panel that holds the keyboard gives it to the page before it hides or
  closes (`Panel.hand_back_focus`: a hidden panel gave it to the address bar, a disabled one to no widget). In
  full screen with the toolbar hidden, the toolbar shows for as long as the panel is open. A finished row
  drags out as a file (`_drag_out`, a `QDrag` with the file's URL): the panel hides during the drag, so the page
  under it can take the drop. The drag starts when the pointer leaves the panel: started on the row, a click with a
  small move dropped the file on the page under the hidden panel. `QDrag.exec` on a Mac reports a drop in another
  app (Finder) as ignored (QTBUG-128279), so the panel comes back after it, as after a drop nowhere. The files of
  the latest finished downloads (`RECENT_DOWNLOADS`) are kept in the setting `recent_downloads` for the next
  session (a `DownloadItem` with no request), one item for each path; startup takes out files that are gone, Clear
  List and cleared history empty it. A row added to a visible panel must be shown before `adjustSize()`: a layout
  shows a new child later, and until then the child has no height. A short window gets the latest rows that fit
  (`fill`).
- `anthropic` and `keyring` are optional imports: the browser must still start without them.

## Running and testing (in this Linux sandbox)
```
QT_QPA_PLATFORM=offscreen QTWEBENGINE_CHROMIUM_FLAGS=--no-sandbox timeout 2400 \
  python3 -m pytest -q -p no:cacheprovider tests            # full suite
... python3 -m pytest -q -p no:cacheprovider tests/test_tabs.py   # one file - prefer this for small changes
```
Use a fresh `XDG_DATA_HOME` temp dir for manual runs. Smoke-launch: `timeout 20 python3 foxglove.py` with the same env
vars. Ignore GL/Vulkan/dbus noise. Many sites (Google sign-in pages, Chrome Web Store, Instagram, Discord, hCaptcha)
are blocked from this sandbox, so those can't be tested here.

## The codec engine (H.264/AAC for Instagram Reels / TikTok)
pip's PyQt6-WebEngine has no H.264/AAC. Homebrew's Qt WebEngine does, but the user can't install Homebrew. So
`engine.yml` installs Homebrew's `pyqt` on a GitHub macOS arm64 runner, `tools/engine/build_bundle.py` repackages it
into a relocatable bundle, CI tests it with Homebrew hidden on macOS 15 and 26 with python.org Python 3.14, then
publishes it as the GitHub Release `engine-arm64`. The user installs it with no admin rights:
```
/bin/bash -c "$(curl -fsSL https://github.com/dli-29/chrome2/releases/download/engine-arm64/install-engine.sh)"
```
and runs `~/chrome2-env/bin/python3 ~/Claude/Projects/Foxglove/foxglove.py`. The repo must be public for the free macOS runners
and anonymous downloads.

## The WebGPU engine (experiment, the prerelease `engine-webgpu-arm64`)
Qt WebEngine has no WebGPU: every version builds Chromium with `use_dawn=false`, so `navigator.gpu` is there but
`requestAdapter()` gives null, and no switch can change that (the Dawn code is not in the binary). Sites that need
WebGPU (the chess site Take Take Take) show "your browser can't use the graphics card". The experiment builds
QtWebEngineCore from the 6.11.3 source (security patches up to Chromium 155) with `use_dawn=true` on GitHub's free macOS runners and swaps only
`QtWebEngineCore.framework` into the published 6.11.2 engine.
- `engine-dawn.yml` chains six jobs of `engine-dawn-stage.yml` (a job ends after 6 hours; the build needs more).
  Each job unpacks the newest `dawn-state-<KEY>-*` artifact to `/Users/runner/work/dawn`, runs `ci/dawn/stage.sh`
  and packs the folder again. Ninja goes on only if paths and mtimes are equal, so: the same Xcode (26.3), the same
  Python (3.13.17), `tar --format pax`. Each job gives Xcode's headers one fixed mtime: runner images install Xcode at
  different times, and clang refuses a precompiled header whose headers' mtimes changed (2026-12-17, two images). Change `KEY` in the stage workflow to start from nothing; it also names the built
  `dawn-engine-core-<KEY>-*` artifact, and `CORE` in the pack workflow must match it (a push to the pack workflow
  packs at once: with an old prefix it would publish the old build under the new `VERSION`).
- The source (`SRC_VERSION` in `stage.sh`) can be newer than the Qt it builds against (`VERSION`, 6.11.2): the
  library takes its version from the installed Qt, so it stays 6.11.2 and fits the engine's other frameworks.
- The Qt that it builds against is the published engine's own: Homebrew's 6.11.2 bottles by digest
  (`relocate_qt.py`) and the engine bundle's `lib/`. Homebrew itself is at a later Qt now.
- `ci/dawn/patches` (all `-p1` from the qtwebengine root): `use_dawn=true` on macOS; Dawn without Skia Graphite
  (Qt keeps `skia_use_dawn=false`). 6.11.3 has the fix of Dawn's toggle table order itself. `apply_patches.sh` runs in
  every job: a new patch recompiles only what it touches. A push during a build waits for the run to end. A
  cancelled job saves nothing (the state is packed at a job's end, up to 5 hours of compiling): cancel only in a
  job's first minutes. A job that gets no runner ("was not acquired by Runner") ends the chain: re-run the failed
  jobs, the state is safe.
- `webgpu_check.py` is the test (adapter, device, triangle read back, canvas in the grabbed view), with real
  Chromes as the control; `engine-dawn-probe.yml` runs it with the published engine.
- `engine-dawn-pack.yml` is the last job of the chain when the build is done, and it runs alone on a push to
  `repack.py`, `webgpu_check.py` or itself (it takes the newest `dawn-engine-core-*` artifact, so a repack fix
  costs minutes, not a build). `repack.py` puts the new framework into the 6.11.2-b6 tarball and gives each new
  binary the load commands of the published one; it imports `tools/engine/build_bundle.py` and never changes it.
  It also writes the release's `install-engine.sh`: `tools/install-engine.sh` with other defaults (the engine
  folder `Chrome2 Engine WebGPU`, the environment `~/chrome2-webgpu-env`), so the one-line command and
  `--uninstall` leave the normal engine as it is. The test installs the normal engine and then the WebGPU engine
  with that installer, passes only if `webgpu_check.py` ends with 0 in a real window, and then removes the WebGPU
  engine again. Repack and test run on macOS 26, the owner's version: GitHub often has no free `macos-15` runner
  for hours, and the owner does not need macOS 15 (the same framework passed this test on `macos-15` once, run
  49754554240).
- The `publish` job of that workflow (the owner approved it) makes the prerelease `engine-webgpu-arm64` after
  the test passed. A version is published once: a new build needs a new `VERSION` in the workflow. The owner
  starts Chrome 2 on it with `~/chrome2-webgpu-env/bin/python3 ~/Claude/Projects/Foxglove/foxglove.py`; `~/chrome2-env` stays
  the normal engine.
- The workflows run only on pushes to the experiment branch (`claude/gallant-rubin-41cga4`). Nothing of this may go under `tools/**` or into
  `engine.yml`: a push there on the default branch builds and publishes `engine-arm64` from today's Homebrew.
- Qt calls WebGPU unsupported, and this Chromium pin lacks later Dawn security fixes: a result must be a separate
  opt-in release, never `engine-arm64`.

## User's machine (for instructions)
- `foxglove.py` lives at `~/Claude/Projects/Foxglove/foxglove.py` (the owner showed the folder on 2026-12-17; it
  also holds a folder `chrome2-env`). `~/Desktop/temp` is gone: the installers still print that path (the default
  in `tools/install-engine.sh`), so give the owner the full command with the real path. They don't use git: after
  a change, send them the updated file directly (SendUserFile) and tell them to replace that copy.
- Environments: `~/chrome2-env` (codec engine, preferred), `~/chrome2-webgpu-env` (the WebGPU experiment),
  `~/foxglove-env` (old pip PyQt6, fallback).
- They use a paid residential HTTP proxy in the browser's VPN panel and can't browse without it.

## Conventions
- Repo: github.com/dli-29/chrome2 (renamed from foxglove), single branch `claude/funny-sagan-lqal0n`.
- Match the dense, typed, short-comment style of foxglove.py. Add a regression test for every bug fix.
- Keep cost down: work solo unless asked for agents/workflows, run only the related test files for small changes.
- Bump `APP_VERSION` with every pull request (`1.<pull request number>`): Settings > About shows it, and the owner
  uses it to tell which copy of the file runs. Each later file sent from the same pull request adds `.1`, `.2`.
- The "Chrome 2" name and Google Chrome logo are for personal use only; don't help publish/distribute it as Chrome.
