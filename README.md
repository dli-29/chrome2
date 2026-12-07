# Chrome 2

Chrome 2 (aka Foxglove) is a custom web browser. It has built-in proxy support and works much like Google Chrome.
The whole browser is one Python file, `foxglove.py`, built on PyQt6 and Qt WebEngine (Chromium).

Chrome 2 is a personal project. It is not made by or affiliated with Google.

## Features
- **Proxy / VPN panel**: route browsing through Tor, Cloudflare WARP or your own HTTP/SOCKS5 proxy, with WebRTC IP leak protection and a list of sites that connect directly.
- **Chrome extensions**: install and run extensions, including ad blockers.
- **Claude side panel**: ask Claude about the page you're on (needs an Anthropic API key).
- **Password manager and autofill**: secrets are kept in the system keychain.
- **Tabs**: pinned tabs and split view.
- **Notes panel**: a notepad next to the VPN button that saves as you type.
- **Chrome-style New Tab page**, privacy screen, site settings and cookie manager.
- **Video codecs** (H.264/AAC) for Instagram Reels and TikTok, with the codec engine below.

## Get the browser
Download [`foxglove.py`](https://raw.githubusercontent.com/dli-29/chrome2/claude/funny-sagan-lqal0n/foxglove.py)
and run the commands below from the folder you saved it in.

## Install (macOS, Apple Silicon)
Needs macOS 15 or newer and [Python 3.14 from python.org](https://www.python.org/downloads/macos/).
Install the codec engine (no admin password needed):
```
/bin/bash -c "$(curl -fsSL https://github.com/dli-29/chrome2/releases/download/engine-arm64/install-engine.sh)"
```
Then run the browser:
```
~/chrome2-env/bin/python3 foxglove.py
```

## Install (any platform, without video codecs)
```
python3 -m pip install --upgrade PyQt6 PyQt6-WebEngine
python3 -m pip install anthropic keyring   # optional: Claude panel and keychain storage
python3 foxglove.py
```

## Options
```
python3 foxglove.py [urls ...] [--profile NAME] [--verbose] [--install-app]
```
- `--profile NAME`: a separate profile with its own tabs, bookmarks and cookies.
- `--install-app` (macOS): adds a Chrome 2 app to `~/Applications` so you can start it from the Dock.

## Development
Tests live in `tests/` (pytest). Run one file at a time for small changes:
```
python3 -m pip install pytest
QT_QPA_PLATFORM=offscreen python3 -m pytest -q tests/test_tabs.py
```
