#!/usr/bin/env python3
"""Cloudflare Turnstile in the Chrome 2 engine:  <venv>/bin/python3 turnstile_check.py --mode identity|bare [--url URL]

Loads a page with a Turnstile widget in a QWebEngineView (a real window) and prints one JSON line: the widget's token
or error code, every console message of the page and its frames, and what the page sees of WebGPU. Mode "identity"
gives the profile foxglove.py's apply_browser_identity, "bare" leaves Qt's defaults. Exit 0 token, 2 error, 3 no
answer in time, 1 the check broke.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
from pathlib import Path

DEMO = "https://peet.ws/turnstile-test/non-interactive.html"
DEMO_KEY = "0x4AAAAAAABS7vwvV6VFfMcD"
RENDER = """(() => { if (typeof turnstile !== 'object') return false; if (window.__ts) return true; window.__ts = {};
  const d = document.createElement('div'); document.body.append(d);
  turnstile.render(d, {sitekey: %r, callback: t => window.__ts.token = t.slice(0, 16),
    'error-callback': e => { window.__ts.error = String(e); return true; }}); return true; })()"""
PAGE_STATE = """(() => { const r = Object.assign({}, window.__ts || {});
  const input = document.querySelector('[name=cf-turnstile-response]'); if (input && input.value) r.input = input.value.slice(0, 16);
  const m = (document.body && document.body.innerText || '').match(/Captcha error[^\\n]*/); if (m) r.text = m[0];
  return JSON.stringify(r); })()"""
GPU = """(async () => { const r = {gpu: !!navigator.gpu, ua: navigator.userAgent, platform: navigator.platform};
  try { r.brands = navigator.userAgentData && navigator.userAgentData.brands.map(b => b.brand + ' ' + b.version); } catch (e) { r.brandsError = String(e); }
  try { const a = navigator.gpu && await navigator.gpu.requestAdapter(); r.adapter = a ? {vendor: a.info.vendor, architecture: a.info.architecture,
    description: a.info.description} : null; } catch (e) { r.adapterError = String(e); }
  window.__gpu = JSON.stringify(r); })(); 0"""


def load_foxglove(path: Path):
    spec = importlib.util.spec_from_file_location("foxglove", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["foxglove"] = module
    spec.loader.exec_module(module)
    return module


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--mode", choices=("identity", "bare"), default="identity")
    parser.add_argument("--url", default=DEMO)
    parser.add_argument("--foxglove", default=str(Path(__file__).resolve().parents[2] / "foxglove.py"))
    parser.add_argument("--timeout", type=float, default=90.0)
    args = parser.parse_args()
    fg = load_foxglove(Path(args.foxglove))
    from PyQt6.QtCore import QTimer, QUrl
    from PyQt6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, qWebEngineChromiumVersion
    from PyQt6.QtWebEngineWidgets import QWebEngineView
    from PyQt6.QtWidgets import QApplication
    app = QApplication([sys.argv[0]])
    profile = QWebEngineProfile(f"turnstile-{args.mode}-{os.getpid()}")
    if args.mode == "identity":
        fg.apply_browser_identity(profile)
    out = {"mode": args.mode, "url": args.url, "chromium": qWebEngineChromiumVersion(),
           "flags": os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", ""), "console": []}

    class Page(QWebEnginePage):
        def javaScriptConsoleMessage(self, level, message, line, source) -> None:
            if len(out["console"]) < 200:
                out["console"].append(f"{level.name} {source[:90]}:{line} {message[:300]}")

    view = QWebEngineView()
    page = Page(profile, view)
    view.setPage(page)
    view.resize(900, 700)
    view.show()
    state = {"ticks": 0, "status": 3}

    def got(result) -> None:
        state["result"] = result

    def tick() -> None:
        state["ticks"] += 1
        if args.url == DEMO:
            page.runJavaScript(RENDER % DEMO_KEY)
        if state["ticks"] == 10:
            page.runJavaScript(GPU)
        if state["ticks"] == 20:
            page.runJavaScript("window.__gpu || ''", lambda r: out.__setitem__("page", json.loads(r) if r else None))
        page.runJavaScript(PAGE_STATE, got)
        found = json.loads(state.get("result") or "{}")
        out["state"] = found
        if found.get("token") or found.get("input"):
            state["status"] = 0
        elif found.get("error") or found.get("text"):
            state["status"] = 2
        if (state["status"] != 3 and state["ticks"] > 25) or state["ticks"] * 0.5 > args.timeout:
            timer.stop()
            app.quit()

    timer = QTimer(interval=500, timeout=tick)
    page.load(QUrl(args.url))
    timer.start()
    app.exec()
    out["status"] = state["status"]
    print("TURNSTILE " + json.dumps(out))
    return state["status"]


if __name__ == "__main__":
    sys.exit(main())
