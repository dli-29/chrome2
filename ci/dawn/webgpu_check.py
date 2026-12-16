#!/usr/bin/env python3
"""WebGPU check for the Chrome 2 engine:  <venv>/bin/python3 webgpu_check.py --out DIR [--platform cocoa]

Serves one page on http://127.0.0.1 (a secure context) and loads it in a QWebEngineView. The page
  1. asks for adapters: requestAdapter({featureLevel:"compatibility"}), requestAdapter(), low-power,
     forceFallbackAdapter - and reports vendor / architecture / device / isFallbackAdapter of each
  2. makes a device, draws a red triangle on blue into a texture and reads two pixels back (copyTextureToBuffer):
     Dawn renders
  3. draws the same triangle into a <canvas> (context "webgpu") every frame and copies that canvas into a 2D
     canvas (drawImage + getImageData): the canvas' image reaches the renderer
Then Python grabs the view and looks for the red triangle where the WebGPU canvas is: the canvas is composited.
A 2D canvas with a green triangle next to it is the control: if the grab doesn't show THAT, the grab proves
nothing on this machine (exit 6), whatever WebGPU does. Last, chrome://gpu's text (feature status, Dawn's own
adapter list) is saved - evidence that doesn't depend on the page.

Exit status: 0 all proven | 3 no adapter (on a virtual Mac: says nothing about a real one) | 4 adapter, but
device / rendering / read-back failed | 5 Dawn renders, but the canvas failed (lost device, an error, or not in
the grab: not composited) | 6 the grab control failed | 1 the check itself broke. The copy of the canvas in the
page (drawImage) is only reported: it is another path in Chromium than the one that shows the canvas.
--chrome PATH (any number of times) runs the same page in a real Chrome first, headless and then with a window:
the control for "this machine has no usable GPU".
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SIZE = 256
RED, GREEN, BLUE = "red", "green", "blue"

PAGE = r"""<!doctype html><meta charset="utf-8"><title>webgpu-check</title>
<style>html,body{margin:0;background:#202020;overflow:hidden}canvas{position:absolute;top:0;width:%(S)dpx;height:%(S)dpx}
#c2d{left:0}#gpu{left:%(S)dpx}</style>
<canvas id="c2d" width="%(S)d" height="%(S)d"></canvas><canvas id="gpu" width="%(S)d" height="%(S)d"></canvas>
<script>
const S = %(S)d, who = new URLSearchParams(location.search).get('who') || 'qt';
const r = window.__wg = {who, secure: isSecureContext, hasGpu: !!navigator.gpu, userAgent: navigator.userAgent,
                         adapters: {}, adapterErrors: [], errors: [], frames: 0, rafs: 0, visibility: document.visibilityState,
                         done: false};
const raf = () => { r.rafs++; requestAnimationFrame(raf); }; raf();
const report = () => fetch('/report?who=' + who, {method: 'POST', body: JSON.stringify(r)}).catch(() => {});
const fail = (step, e) => { r.errors.push(step + ': ' + (e && e.message || e)); };
const g = document.getElementById('c2d').getContext('2d');
g.fillStyle = '#00f'; g.fillRect(0, 0, S, S); g.fillStyle = '#0f0';
g.beginPath(); g.moveTo(S / 2, S * 0.1); g.lineTo(S * 0.1, S * 0.9); g.lineTo(S * 0.9, S * 0.9); g.fill();
const describe = (a) => {
  if (!a) return null;
  const i = a.info || {};
  return {vendor: i.vendor, architecture: i.architecture, device: i.device, description: i.description,
          isFallbackAdapter: i.isFallbackAdapter !== undefined ? i.isFallbackAdapter : a.isFallbackAdapter,
          subgroupMinSize: i.subgroupMinSize, features: [...a.features].sort(),
          coreFeaturesAndLimits: a.features.has('core-features-and-limits'),
          maxTextureDimension2D: a.limits.maxTextureDimension2D, maxBufferSize: a.limits.maxBufferSize};
};
const WGSL = `
@vertex fn vs(@builtin(vertex_index) i: u32) -> @builtin(position) vec4f {
  var p = array<vec2f, 3>(vec2f(0.0, 0.8), vec2f(-0.8, -0.8), vec2f(0.8, -0.8));
  return vec4f(p[i], 0.0, 1.0);
}
@fragment fn fs() -> @location(0) vec4f { return vec4f(1.0, 0.0, 0.0, 1.0); }`;
setTimeout(() => { if (!r.done) { fail('page', 'a promise did not settle in 45 s'); report(); } }, 45000);
(async () => {
  if (!navigator.gpu) return;
  r.preferredCanvasFormat = navigator.gpu.getPreferredCanvasFormat();
  const asks = {compatibility: {featureLevel: 'compatibility'}, default: undefined,
                lowPower: {powerPreference: 'low-power'}, fallback: {forceFallbackAdapter: true}};
  const got = {};
  for (const [name, options] of Object.entries(asks)) {
    try { got[name] = await navigator.gpu.requestAdapter(options); r.adapters[name] = describe(got[name]); }
    catch (e) { r.adapters[name] = null; r.adapterErrors.push(name + ': ' + (e && e.message || e)); }
  }
  const pick = ['default', 'compatibility', 'lowPower'].find(n => got[n]);
  if (!pick) return;
  r.used = pick;
  const device = await got[pick].requestDevice();
  r.device = true;
  device.lost.then(i => { r.lost = i.reason + ': ' + i.message; });
  device.addEventListener('uncapturederror', e => fail('uncaptured', e.error));
  device.pushErrorScope('validation');
  const module = device.createShaderModule({code: WGSL});
  const info = await module.getCompilationInfo();
  r.shaderMessages = info.messages.map(m => m.type + ': ' + m.message);
  const pipeline = (format) => device.createRenderPipeline({layout: 'auto', vertex: {module},
      fragment: {module, targets: [{format}]}});
  const draw = (view, p) => {
    const enc = device.createCommandEncoder();
    const pass = enc.beginRenderPass({colorAttachments: [{view, clearValue: {r: 0, g: 0, b: 1, a: 1},
                                                           loadOp: 'clear', storeOp: 'store'}]});
    pass.setPipeline(p); pass.draw(3); pass.end();
    return enc;
  };
  const tex = device.createTexture({size: [S, S], format: 'rgba8unorm',
      usage: GPUTextureUsage.RENDER_ATTACHMENT | GPUTextureUsage.COPY_SRC});
  const buf = device.createBuffer({size: S * S * 4, usage: GPUBufferUsage.COPY_DST | GPUBufferUsage.MAP_READ});
  const enc = draw(tex.createView(), pipeline('rgba8unorm'));
  enc.copyTextureToBuffer({texture: tex}, {buffer: buf, bytesPerRow: S * 4}, [S, S]);
  device.queue.submit([enc.finish()]);
  await buf.mapAsync(GPUMapMode.READ);
  const px = new Uint8Array(buf.getMappedRange());
  const at = (x, y) => Array.from(px.slice((y * S + x) * 4, (y * S + x) * 4 + 4));
  r.readback = {center: at(S / 2, S / 2), corner: at(8, 8)};
  buf.unmap();
  const canvas = document.getElementById('gpu'), ctx = canvas.getContext('webgpu');
  r.canvasContext = !!ctx;
  ctx.configure({device, format: r.preferredCanvasFormat, alphaMode: 'opaque'});
  const canvasPipeline = pipeline(r.preferredCanvasFormat);
  const copy = document.createElement('canvas').getContext('2d', {willReadFrequently: true});
  copy.canvas.width = copy.canvas.height = S;
  const frame = () => {
    try {
      device.queue.submit([draw(ctx.getCurrentTexture().createView(), canvasPipeline).finish()]);
      if (r.frames === 3) {
        copy.drawImage(canvas, 0, 0);
        r.canvasCopy = {center: Array.from(copy.getImageData(S / 2, S / 2, 1, 1).data),
                        corner: Array.from(copy.getImageData(8, 8, 1, 1).data)};
      }
      r.frames++;
    } catch (e) { fail('frame', e); return; }
    setTimeout(frame, 50);
  };
  frame();
  await device.queue.onSubmittedWorkDone();
  const scopeError = await device.popErrorScope();
  if (scopeError) fail('validation', scopeError);
  const deadline = performance.now() + 15000;
  await new Promise(resolve => { const wait = () => r.frames > 5 || r.errors.length || performance.now() > deadline
      ? resolve() : setTimeout(wait, 50); wait(); });
  if (r.frames <= 5 && !r.errors.length) fail('frames', 'only ' + r.frames + ' in 15 s');
})().catch(e => fail('page', e)).finally(() => { r.done = true; report(); });
</script>""" % {"S": SIZE}

GPU_TEXT_JS = r"""(() => { const walk = (n) => { let t = ''; for (const c of n.childNodes) {
  if (c.nodeType === 3) t += c.textContent; else if (c.nodeType === 1 && !['STYLE', 'SCRIPT'].includes(c.tagName)) {
    t += walk(c.shadowRoot || c); if (/^(DIV|LI|TR|H\d|P|BR|UL|TABLE)$/.test(c.tagName)) t += '\n'; } } return t; };
  return walk(document.body); })()"""


def is_colour(rgb, name: str) -> bool:
    """Loose on purpose: the display's colour profile shifts pure sRGB colours (P3 turns red into 234,51,35)."""
    red, green, blue = rgb[:3]
    top, rest = {RED: (red, (green, blue)), GREEN: (green, (red, blue)), BLUE: (blue, (red, green))}[name]
    return top >= 170 and max(rest) <= 110


class Reports(ThreadingHTTPServer):
    def __init__(self):
        self.reports: dict[str, dict] = {}
        super().__init__(("127.0.0.1", 0), Handler)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args) -> None:
        pass

    def do_GET(self) -> None:
        body = PAGE.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:
        data = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        self.server.reports[self.path.rsplit("who=", 1)[-1]] = json.loads(data)
        self.send_response(204)
        self.end_headers()


def verdict(report: dict | None) -> tuple[int, str]:
    """What the page itself proved (the grab comes on top, in the Qt run)."""
    if not report or not report.get("secure") or not report.get("hasGpu"):
        return 1, f"the page didn't run as expected: {report}"
    if not report.get("used") and report.get("errors"):
        return 1, f"stopped before an adapter: {report['errors']}"
    if not report.get("used"):
        return 3, "navigator.gpu is there, but every requestAdapter() gave null"
    back, copy = report.get("readback") or {}, report.get("canvasCopy") or {}
    if not (report.get("device") and is_colour(back.get("center", (0, 0, 0)), RED)
            and is_colour(back.get("corner", (0, 0, 0)), BLUE)):
        return 4, f"adapter '{report['used']}', but device/render/read-back failed: errors {report.get('errors')}, " \
                  f"lost {report.get('lost')}, readback {back}"
    if report.get("errors") or report.get("lost"):
        return 5, f"Dawn renders (read-back {back}), but the canvas failed: errors {report.get('errors')}, " \
                  f"lost {report.get('lost')}, canvas copy {copy}, frames {report.get('frames')}"
    copied = is_colour(copy.get("center", (0, 0, 0)), RED) and is_colour(copy.get("corner", (0, 0, 0)), BLUE)
    return 0, "adapter, device, triangle read back, canvas frames drawn" + ("" if copied else f" (copy in the page wrong: {copy})")


def show(report: dict | None, label: str) -> None:
    print(f"---- {label}")
    if not report:
        print("  no report")
        return
    print(f"  secure context {report.get('secure')}, navigator.gpu {report.get('hasGpu')}, "
          f"preferred format {report.get('preferredCanvasFormat')}\n  {report.get('userAgent')}")
    for name, info in (report.get("adapters") or {}).items():
        if info is None:
            print(f"  requestAdapter[{name}]: null")
        else:
            print(f"  requestAdapter[{name}]: vendor={info['vendor']!r} architecture={info['architecture']!r} "
                  f"device={info['device']!r} description={info['description']!r} "
                  f"isFallbackAdapter={info['isFallbackAdapter']} core={info['coreFeaturesAndLimits']} "
                  f"maxTextureDimension2D={info['maxTextureDimension2D']} features={len(info['features'])}")
    print(f"  visibility {report.get('visibility')}, animation frames {report.get('rafs')}, used {report.get('used')}, "
          f"device {report.get('device')}, frames {report.get('frames')}, "
          f"readback {report.get('readback')}, canvas copy {report.get('canvasCopy')}, "
          f"errors {report.get('errors')}, adapter errors {report.get('adapterErrors')}, "
          f"lost {report.get('lost')}, shader {report.get('shaderMessages')}")


def run_chrome(chrome: str, headless: bool, url: str, server: Reports, seconds: float) -> dict | None:
    """The same page in a real Chrome (stock GPU flags): does THIS machine give Dawn an adapter?"""
    import time
    server.reports.pop("chrome", None)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile:
        proc = subprocess.Popen([chrome, *(["--headless=new"] if headless else []), "--no-first-run",
                                 "--no-default-browser-check", "--use-mock-keychain",
                                 f"--user-data-dir={profile}", "--window-size=600,300", url + "?who=chrome"],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        end = time.monotonic() + seconds
        while time.monotonic() < end and "chrome" not in server.reports and proc.poll() is None:
            time.sleep(0.25)
        proc.terminate()
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.kill()
    return server.reports.get("chrome")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", required=True, help="folder for report.json, grab.png, chrome-gpu.txt")
    parser.add_argument("--platform", default="cocoa", help="Qt platform; WebGPU needs a real one (not offscreen)")
    parser.add_argument("--chrome", action="append", default=[], help="a Chrome binary: run the page there first, as the control")
    parser.add_argument("--timeout", type=float, default=90.0)
    args = parser.parse_args()
    os.makedirs(args.out, exist_ok=True)
    os.environ["QT_QPA_PLATFORM"] = args.platform
    os.environ.setdefault("QSG_INFO", "1")
    os.environ.setdefault("QT_LOGGING_RULES", "qt.webenginecontext.debug=true")

    server = Reports()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    out: dict = {"url": url, "platform": args.platform, "flags": os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "")}
    out["controls"] = []
    for chrome in args.chrome:
        for headless in (True, False):
            try:
                report = run_chrome(chrome, headless, url, server, 60)
            except OSError as error:
                print("control:", error)
                report = None
            out["controls"].append({"chrome": chrome, "headless": headless, "report": report, "verdict": verdict(report)})
            show(report, f"control ({'headless' if headless else 'window'}): {chrome}")
            print(f"  control verdict: {out['controls'][-1]['verdict']}")

    from PyQt6.QtCore import QT_VERSION_STR, QTimer, QUrl
    from PyQt6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, qWebEngineChromiumVersion
    from PyQt6.QtWebEngineWidgets import QWebEngineView
    from PyQt6.QtWidgets import QApplication
    app = QApplication([sys.argv[0]])
    out["engine"] = {"qt": QT_VERSION_STR, "chromium": qWebEngineChromiumVersion(), "qpa": app.platformName()}
    profile = QWebEngineProfile()
    view = QWebEngineView()
    page = QWebEnginePage(profile, view)
    view.setPage(page)
    view.resize(2 * SIZE, SIZE)
    view.show()
    view.raise_()
    state = {"phase": "page", "ticks": 0}

    def finish() -> None:
        state["phase"] = "end"
        app.quit()

    def got_gpu_text(text) -> None:
        text = text or ""
        if "Graphics Feature Status" not in text and state["ticks"] < 40:
            return
        with open(os.path.join(args.out, "chrome-gpu.txt"), "w", encoding="utf-8") as fh:
            fh.write(text)
        lines = [line.strip().lstrip("* ").strip() for line in text.splitlines() if line.strip()]
        out["chrome_gpu_webgpu"] = [line for line in lines if line.lower().startswith(("webgpu", "gpu0", "gl_renderer"))]
        start = next((i for i, line in enumerate(lines) if line.startswith("Dawn Info")), None)
        out["chrome_gpu_dawn"] = [line for line in lines[start:start + 400] if "backend" in line or "Available" in line
                                  or line.startswith(("Blocklisted", "[WebGPU Status]"))] if start is not None else None
        finish()

    def grab_then_gpu_page() -> None:
        image = view.grab().toImage()
        image.save(os.path.join(args.out, "grab.png"))
        scale = image.width() / max(1, view.width())

        def pixel(x: float, y: float):
            colour = image.pixelColor(int(x * scale), int(y * scale))
            return [colour.red(), colour.green(), colour.blue()]

        out["grab"] = {"size": [image.width(), image.height()], "scale": scale,
                       "control_center": pixel(SIZE / 2, SIZE * 0.6), "control_corner": pixel(8, 8),
                       "webgpu_center": pixel(SIZE * 1.5, SIZE * 0.6), "webgpu_corner": pixel(SIZE + 8, 8)}
        if sys.platform == "darwin" and os.environ.get("GITHUB_ACTIONS"):
            try:
                subprocess.run(["screencapture", "-x", os.path.join(args.out, "screen.png")], check=False, timeout=30)
            except (OSError, subprocess.SubprocessError) as error:
                print("screencapture:", error)
        state.update(phase="gpu", ticks=0)
        page.load(QUrl("chrome://gpu"))

    def tick() -> None:
        state["ticks"] += 1
        if state["phase"] == "page":
            report = server.reports.get("qt")
            if report or state["ticks"] > args.timeout * 4:
                out["qt"] = report
                state["phase"] = "settle"
                QTimer.singleShot(1500, grab_then_gpu_page)
        elif state["phase"] == "gpu":
            if state["ticks"] > 60:
                got_gpu_text("")
            else:
                page.runJavaScript(GPU_TEXT_JS, got_gpu_text)

    timer = QTimer()
    timer.timeout.connect(tick)
    timer.start(250)
    page.load(QUrl(url + "?who=qt"))
    app.exec()
    timer.stop()
    view.close()
    del page, view, profile

    code, reason = verdict(out.get("qt"))
    grab = out.get("grab") or {}
    control = is_colour(grab.get("control_center", (0, 0, 0)), GREEN) and is_colour(grab.get("control_corner", (0, 0, 0)), BLUE)
    composited = is_colour(grab.get("webgpu_center", (0, 0, 0)), RED) and is_colour(grab.get("webgpu_corner", (0, 0, 0)), BLUE)
    if code == 0 and not control:
        code, reason = 6, f"WebGPU works in the page, but the grab doesn't even show the 2D control: {grab}"
    elif code == 0 and not composited:
        code, reason = 5, f"WebGPU renders, the 2D control is in the grab, the WebGPU canvas is not: {grab}"
    elif code == 0:
        reason += ", and the triangle is in the grabbed view (composited)"
    out.update(exit=code, reason=reason, grab_control_ok=control, grab_webgpu_ok=composited)
    with open(os.path.join(args.out, "report.json"), "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=2)
    show(out.get("qt"), f"Qt {out['engine']['qt']} / Chromium {out['engine']['chromium']} ({out['engine']['qpa']})")
    print(f"  grab: {grab}\n  grab control (2D canvas) {'OK' if control else 'MISSING'}, "
          f"WebGPU canvas {'OK' if composited else 'MISSING'}")
    print(f"  chrome://gpu WebGPU: {out.get('chrome_gpu_webgpu')}\n  chrome://gpu Dawn adapters: {out.get('chrome_gpu_dawn')}")
    print(f"WEBGPU CHECK: exit {code} - {reason}")
    if code == 3 and any(control["verdict"][0] == 0 for control in out["controls"]):
        print("  (a control Chrome DID get an adapter on this machine: the fault is in the engine, not the machine)")
    return code


if __name__ == "__main__":
    sys.exit(main())
