"""The VPN / Proxy panel stays open when focus moves away and the shield button toggles it."""
from __future__ import annotations

import base64
import gc
import itertools
import json
import os
import socket
import socketserver
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PyQt6.QtCore import Qt, QTimer, QUrl
from PyQt6.QtNetwork import QAuthenticator, QNetworkAccessManager, QNetworkProxy, QNetworkProxyQuery
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QPushButton

from helpers import spin, wait_until


def test_vpn_panel_stays_until_the_shield_is_clicked_again(window, fg):
    window.show()
    window.vpn_button.click()
    panel = window.findChild(fg.VpnPanel)
    assert panel is not None and panel.isVisible()
    assert not panel.isWindow()
    top = panel.y()
    spin(0.4)
    assert panel.y() > top and panel.graphicsEffect() is None  # it dropped into place and faded in  # inside the window, not a popup that closes on focus loss

    other = fg.QWidget(None)  # focus moves to another window
    other.show()
    other.activateWindow()
    window.resize(window.width() - 60, window.height())
    spin(0.3)
    assert panel.isVisible()
    assert panel.geometry().right() <= window.width()  # still beside the shield after the resize
    other.close()

    window.act_vpn.trigger()  # the menu item brings it forward, never closes it
    assert panel.isVisible()
    window.vpn_button.click()  # the shield closes it
    spin(0.35)  # (it slides away first)
    assert window.findChild(fg.VpnPanel) is None or not window.findChild(fg.VpnPanel).isVisible()

    window.vpn_button.click()  # and opens it again; Esc closes it too
    panel = window.findChild(fg.VpnPanel)
    assert panel is not None and panel.isVisible()
    QTest.keyClick(panel, fg.Qt.Key.Key_Escape)
    spin(0.35)  # (it slides away first)
    assert not any(p.isVisible() for p in window.findChildren(fg.VpnPanel) if not fg.sip.isdeleted(p))


def test_notes_panel_stays_open_and_keeps_its_text(window, fg):
    window.show()
    assert window.notes_button.x() < window.vpn_button.x()  # just left of the VPN shield
    window.notes_button.click()
    panel = window.findChild(fg.NotesPanel)
    assert panel is not None and panel.isVisible() and not panel.isWindow()
    QTest.keyClicks(panel.edit, "buy milk")
    other = fg.QWidget(None)  # focus moves away: it stays
    other.show()
    other.activateWindow()
    spin(0.3)
    assert panel.isVisible()
    other.close()
    window.notes_button.click()  # its button closes it
    spin(0.35)  # (it slides away first)
    assert not any(p.isVisible() for p in window.findChildren(fg.NotesPanel) if not fg.sip.isdeleted(p))
    assert fg.Settings(window.settings.path).get("notes") == "buy milk"  # on disk: still there after a restart
    window.notes_button.click()  # and it opens with the saved text
    assert window.findChild(fg.NotesPanel).edit.toPlainText() == "buy milk"


def test_a_check_that_ends_after_the_panel_closed_changes_nothing(window, fg):
    """(The panel slides away first: a reachable answer then must not save the VPN and restart.)"""
    window.show()
    window.vpn_button.click()
    panel = window.findChild(fg.VpnPanel)
    before = window.settings.get("vpn")
    cfg = fg.sanitize_vpn({"mode": "custom", "type": "http", "host": "127.0.0.1", "port": 9})
    panel.close()
    assert panel.leaving
    panel._after_probe(cfg, True)
    assert window.settings.get("vpn") == before and not window.restart_request.get("requested")


def test_the_direct_list_takes_host_names_only_and_a_refused_site_can_join_it(window, fg, monkeypatch):
    cfg = fg.sanitize_vpn({"mode": "custom", "type": "http", "host": "p.example", "port": 8080,
                           "bypass": ["Stripe.com", "a.b;*", "<-loopback>", "x.y --no-proxy-server", 5, "stripe.com", "nodot"]})
    assert cfg["bypass"] == ["stripe.com"]
    assert fg.sanitize_vpn({"bypass": "stripe.com"})["bypass"] == []
    assert fg.sanitize_vpn({"bypass": ["B\u00fccher.de"]})["bypass"] == ["xn--bcher-kva.de"]
    window.settings.set("vpn", cfg)
    window.vpn = fg.vpn_endpoint(cfg, probe=False)
    window.show()
    window.vpn_button.click()
    panel = window.findChild(fg.VpnPanel)
    assert panel.bypass.text() == "stripe.com" and panel._config() == cfg
    panel.bypass.setText("https://Buy.Stripe.com/pay, link.com  bad_host b\u00fccher.de")
    assert panel._config()["bypass"] == ["buy.stripe.com", "link.com", "xn--bcher-kva.de"]
    panel.close()

    restarts = []
    monkeypatch.setattr(window, "restart_browser", lambda: restarts.append(1))
    tab = window.current_tab()

    class Failed:
        def __init__(self, code: int):
            self.code = code

        def status(self):
            return fg.QWebEngineLoadingInfo.LoadStatus.LoadFailedStatus

        def errorCode(self) -> int:
            return self.code

        def url(self) -> QUrl:
            return QUrl("https://checkout.paypal.com/pay")

    def bars() -> list[str]:
        return [b.text.text() for b in tab.findChildren(fg.InfoBar)]

    monkeypatch.setattr(fg, "proxy_reply", lambda vpn, host, port: (403, "403 Forbidden"))
    window._on_loading_changed(tab, Failed(-130))
    assert len(bars()) == 1 and "Can't connect through the VPN" in bars()[0]
    window._on_loading_changed(tab, Failed(-111))
    window._on_loading_changed(tab, Failed(-111))
    wait_until(lambda: len(bars()) == 2, 10, "the proxy's own answer")
    assert "Your proxy refused paypal.com" in bars()[1]
    window._on_loading_changed(tab, Failed(-111))
    spin(0.3)
    assert len(bars()) == 2
    next(b for b in tab.findChildren(QPushButton) if b.text() == "Connect Directly").click()
    assert window.settings.get("vpn")["bypass"] == ["paypal.com", "stripe.com"] and restarts == [1]


def test_hidden_pages_and_extension_downloads_follow_the_direct_list_too(window, fg, monkeypatch):
    """With a direct list Qt forgets the application proxy and its login: every page that loads from the web answers
    the proxy itself (the VPN panel's check and the site-data cleaner use plain pages), and the extension downloader
    gets the proxy with the same exceptions. The saved login answers every time the proxy asks, also a second time
    for one address; with no saved login there is no answer."""
    monkeypatch.setattr(fg.WebPage, "proxy_login", ("me", "secret"))
    first, again = QAuthenticator(), QAuthenticator()
    assert fg.WebPage.proxy_answer(QUrl("http://a.test/x"), first) and (first.user(), first.password()) == ("me", "secret")
    assert fg.WebPage.proxy_answer(QUrl("http://a.test/x"), again) and again.user() == "me"
    monkeypatch.setattr(fg.WebPage, "proxy_login", None)
    assert not fg.WebPage.proxy_answer(QUrl("http://a.test/x"), QAuthenticator())
    monkeypatch.setattr(fg.WebPage, "proxy_login", ("me", "secret"))

    loads = []
    monkeypatch.setattr(fg.QWebEnginePage, "load", lambda page, url: loads.append(page))
    window.show()
    window.vpn_button.click()
    panel = window.findChild(fg.VpnPanel)
    panel._check()
    cleaner = fg.SiteDataCleaner(window.profile, ["https://a.test"], thorough=True, parent=window)
    cleaner.start()
    hidden = [panel.check_page, *cleaner.findChildren(fg.QWebEnginePage)]
    assert len(hidden) == 2 and loads == [panel.check_page]
    assert all(page.receivers(page.proxyAuthenticationRequired) == 1 for page in hidden)
    panel.close()

    proxy = QNetworkProxy(QNetworkProxy.ProxyType.HttpProxy, "p.example", 8080)
    nam = QNetworkAccessManager()
    nam.setProxyFactory(fg.DirectList(proxy, ["stripe.com"]))
    gc.collect()

    def via(url: str) -> QNetworkProxy:
        return nam.proxyFactory().queryProxy(QNetworkProxyQuery(QUrl(url)))[0]

    assert via("https://stripe.com/").type() == via("https://Buy.Stripe.com/x").type() == QNetworkProxy.ProxyType.NoProxy
    assert via("https://notstripe.com/").hostName() == via("https://stripe.com.evil.test/").hostName() == "p.example"


def test_sites_on_the_direct_list_skip_the_proxy_and_the_rest_still_log_in_to_it(tmp_path):
    """The real main(). Qt's application proxy has no exceptions, so with a direct list the proxy goes to Chromium as
    --proxy-server/--proxy-bypass-list, which Qt WebEngine follows only in system-configuration mode; the proxy's
    username and password must still be sent without a prompt. A direct page (a Stripe checkout) starts many proxied
    requests at once, and the proxy asks each of them for the login before the first answer is cached. A proxy also
    refuses a valid login now and then (the second one here): the page answers every time the proxy asks, as Qt does
    with an application proxy. One answer per address made a login dialog and a failed request out of it."""
    seen: list[str] = []
    login = "Basic " + base64.b64encode(b"me:secret").decode()
    together = threading.Barrier(6)
    valid = itertools.count(1)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args) -> None:
            pass

        def do_GET(self) -> None:
            seen.append(self.path)
            proxied = self.path.startswith("http://")
            unknown = proxied and self.headers.get("Proxy-Authorization") != login
            refused = unknown or proxied and next(valid) == 2
            body = b"via proxy" if proxied else (
                b"<!doctype html><title>wait</title><body>direct<script>Promise.all([1, 2, 3, 4, 5, 6].map(n => "
                b"fetch('http://p' + n + '.test/x').then(r => r.text(), e => 'failed'))).then(all => {"
                b" document.body.append(' + ' + all.join(' + ')); document.title = 'done'; })</script>")
            if unknown:
                try:
                    together.wait(5)
                except threading.BrokenBarrierError:
                    pass
            if refused:
                body = b""
            self.send_response(407 if refused else 200)
            if refused:
                self.send_header("Proxy-Authenticate", 'Basic realm="test"')
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(body)

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    httpd.daemon_threads = True
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    profile = tmp_path / "data" / "Foxglove" / "Profiles" / "default"
    profile.mkdir(parents=True)
    (profile / "settings.json").write_text(json.dumps({"vpn": {
        "mode": "custom", "type": "http", "host": "127.0.0.1", "port": port, "username": "me", "password": "secret",
        "bypass": ["direct.test"]}}))
    out = tmp_path / "text.txt"
    env = dict(os.environ, FOXGLOVE_TEST_ROOT=str(tmp_path),
               QTWEBENGINE_CHROMIUM_FLAGS=f'--no-sandbox --host-resolver-rules="MAP direct.test 127.0.0.1:{port}"')
    try:
        done = subprocess.run([sys.executable, str(Path(__file__).with_name("site_driver.py")), "text",
                               "http://direct.test", str(out)], env=env, capture_output=True, text=True, timeout=90)
    finally:
        httpd.shutdown()
        httpd.server_close()
    assert out.exists(), done.stderr[-3000:]
    assert out.read_text() == "direct" + " + via proxy" * 6
    assert "/text" in seen and {f"http://p{n}.test/x" for n in range(1, 7)} <= set(seen)
    assert not any(path.startswith("http://direct.test") for path in seen)


def test_a_failed_connection_check_names_the_reason(window, fg):
    """The owner's pages stopped loading through the proxy and the check only said that it failed. Chromium's reason
    tells a dead proxy, a refused login and a refused site apart."""
    window.show()
    window.vpn_button.click()
    panel = window.findChild(fg.VpnPanel)
    panel._check()
    with socket.socket() as closed:
        closed.bind(("127.0.0.1", 0))
        panel.check_page.load(QUrl(f"http://127.0.0.1:{closed.getsockname()[1]}/"))
    wait_until(lambda: panel.check_button.isEnabled(), 20, "the check to end")
    assert "ERR_CONNECTION_REFUSED (error -102)" in panel.result.text(), panel.result.text()


class FakeProxy(socketserver.ThreadingTCPServer):
    """An HTTP proxy that only answers tunnel requests: 407 without the login me:secret, 403 for a blocked.* site
    and for every port but 443, 200 for open.test, 502 for down.test, and 402 with a reason for every other site (a
    plan that is used up)."""
    allow_reuse_address = True
    daemon_threads = True

    class Handler(socketserver.StreamRequestHandler):
        def handle(self) -> None:
            head = b""
            while b"\r\n\r\n" not in head and (chunk := self.request.recv(4096)):
                head += chunk
            lines = head.decode("latin-1").split("\r\n")
            host, _, port = lines[0].split(" ")[1].rpartition(":") if lines[0].startswith("CONNECT ") else ("", "", "")
            login = "Proxy-Authorization: Basic " + base64.b64encode(b"me:secret").decode()
            if login not in lines:
                answer = b"HTTP/1.1 407 Proxy Authentication Required\r\nProxy-Authenticate: Basic realm=\"x\"\r\n\r\n"
            elif "blocked." in host or port != "443":
                answer = b"HTTP/1.1 403 Forbidden\r\nX-Reason: client_connect_forbidden_host\r\n\r\n"
            elif host.endswith("open.test"):
                answer = b"HTTP/1.1 200 Connection established\r\n\r\n"
            elif host.endswith("down.test"):
                answer = b"HTTP/1.1 502 Bad Gateway\r\n\r\n"
            else:
                answer = b"HTTP/1.1 402 Payment Required\r\nContent-Length: 44\r\n\r\n<b>client_connect_out_of_bandwidth</b> \x07&lt;"
            self.request.sendall(answer)

    def __init__(self):
        super().__init__(("127.0.0.1", 0), self.Handler)
        threading.Thread(target=self.serve_forever, daemon=True).start()


def test_a_proxy_that_refuses_every_site_says_why_and_no_site_leaves_the_vpn(window, fg, monkeypatch):
    """The owner's proxy refused every site. Chromium reports each refusal as ERR_TUNNEL_CONNECTION_FAILED, so each
    failed page offered to connect its site directly, and the connection check gave no reason. The proxy's own answer
    tells a blocked site (403: the offer) from a plan that is used up or a refused login (a warning, no offer) and
    from a site that is down (502: the page's own error is enough). Two sites that fail together each get their
    answer, the question names the page's port (a proxy can block all ports but 443), and a 200 after a failure
    that was not a refusal only says that the proxy accepts the login. An answer that comes too late is not a proxy
    that is gone, an earlier warning does not hide the next cause, and with no saved login (it was typed into the
    browser's own dialog) the proxy's 407 says nothing: the site keeps its offer. A login that the proxy refuses
    ends as ERR_TOO_MANY_RETRIES (-375) in the browser, and gets the proxy's reason too."""
    proxy = FakeProxy()
    port = proxy.server_address[1]
    vpn = fg.VpnEndpoint("custom", "http", "127.0.0.1", port, "me", "secret")
    used_up = (402, "402 Payment Required (client_connect_out_of_bandwidth)")
    assert fg.proxy_reply(vpn, "www.google.com") == used_up
    assert fg.proxy_reply(vpn, "pay.blocked.test") == (403, "403 Forbidden (client_connect_forbidden_host)")
    assert fg.proxy_reply(vpn, "open.test") == (200, "200 Connection established")
    assert fg.proxy_reply(vpn, "open.test", 8443)[0] == 403
    assert fg.proxy_reply(fg.VpnEndpoint("custom", "http", "127.0.0.1", port, "me", "wrong"), "open.test")[0] == 407
    with socket.socket() as closed:
        closed.bind(("127.0.0.1", 0))
        dead = fg.VpnEndpoint("custom", "http", "127.0.0.1", closed.getsockname()[1])
    assert fg.proxy_reply(dead, "open.test")[0] == 0
    assert "plan can't be used" in fg.proxy_verdict(*used_up) and "no answer" in fg.proxy_verdict(0, "refused")

    window.vpn = vpn
    window.show()
    tab = window.current_tab()

    def refused(*addresses: str, code: int = -111):
        for address in addresses:
            class Failed:
                status = staticmethod(lambda: fg.QWebEngineLoadingInfo.LoadStatus.LoadFailedStatus)
                errorCode = staticmethod(lambda: code)
                url = staticmethod(lambda address=address: QUrl(address))
            window._on_loading_changed(tab, Failed)
        wait_until(lambda: not window._refusal_asked, 10, "the proxy's own answer")

    def bars() -> list[str]:
        return [b.text.text() for b in tab.findChildren(fg.InfoBar)]

    def buttons() -> list[str]:
        return [b.text() for b in tab.findChildren(QPushButton)]

    refused("https://open.test/")
    refused("https://down.test/")
    window._on_proxy_reply(tab, "slow.test", 0, "timed out")
    assert bars() == [] and not window._vpn_warned
    refused("https://www.google.com/", code=-130)
    assert len(bars()) == 1 and "Can't connect through the VPN" in bars()[0]
    refused("https://www.google.com/")
    assert len(bars()) == 2 and "Your proxy refuses connections" in bars()[1] and used_up[1] in bars()[1]
    assert "Connect Directly" not in buttons()
    refused("https://mail.google.com/")
    assert len(bars()) == 2
    refused("https://pay.blocked.test/")
    assert len(bars()) == 3 and "Your proxy refused blocked.test" in bars()[2] and "Connect Directly" in buttons()
    refused("https://blocked.example/", "https://open.test:8443/")
    assert len(bars()) == 5 and all(any(f"refused {s}.</b>" in b for b in bars()) for s in ("blocked.example", "open.test"))

    window.vpn_button.click()
    panel = window.findChild(fg.VpnPanel)
    panel._check()
    with socket.socket() as closed:
        closed.bind(("127.0.0.1", 0))
        panel.check_page.load(QUrl(f"http://127.0.0.1:{closed.getsockname()[1]}/"))
    wait_until(lambda: "The proxy answered" in panel.result.text(), 20, "the proxy's own answer in the panel")
    assert "(error -102)" in panel.result.text() and used_up[1] in panel.result.text()
    assert "plan can't be used" in panel.result.text()
    for failed, note in ((True, f"so the fault is on {fg.APP_NAME}'s side."), (False, "asked directly.")):
        panel._show_result("failed", error=True)
        panel._show_proxy_reply("failed", failed, 200, "200 Connection established")
        assert panel.result.text().endswith(note)

    window.vpn = fg.VpnEndpoint("custom", "http", "127.0.0.1", port, "me", "wrong")
    refused("https://again.test/", code=-375)
    assert len(bars()) == 6 and "407 Proxy Authentication Required" in bars()[5]

    window.vpn = fg.VpnEndpoint("custom", "http", "127.0.0.1", port)
    window._vpn_warned.clear()
    refused("https://typed.test/")
    assert len(bars()) == 7 and "Your proxy refused typed.test" in bars()[6] and window._vpn_warned == set()
    panel._show_result("failed", error=True)
    panel._show_proxy_reply("failed", True, 407, "407 Proxy Authentication Required")
    assert panel.result.text() == "failed"
    proxy.shutdown()


def test_a_second_check_gets_its_own_thirty_seconds(window, fg, monkeypatch):
    """Each check used to start its own 30 s timer, so the timer of a check that had ended long ago stopped the
    next one with "No answer" a few seconds after the click. One timer, restarted by every check."""
    monkeypatch.setattr(fg.QWebEnginePage, "load", lambda page, url: None)
    window.show()
    window.vpn_button.click()
    panel = window.findChild(fg.VpnPanel)
    panel._check()
    first = panel.check_timer
    panel.check_button.setEnabled(True)
    spin(0.3)
    panel._check()
    assert panel.check_timer is first and first.isSingleShot() and first.remainingTime() > 29500
    assert len(panel.findChildren(QTimer, options=Qt.FindChildOption.FindDirectChildrenOnly)) == 1
    panel.close()


def test_a_check_site_that_answers_with_an_error_status_says_so(window, fg):
    """For an HTTP status Qt's error text is Chromium's error-page template ("<strong>$1</strong> is currently unable
    to handle this request."), and the plain-text result showed the markup and the placeholder as they are."""
    class Busy(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:
            pass

        def do_GET(self) -> None:
            self.send_response(503)
            self.send_header("Content-Length", "0")
            self.end_headers()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Busy)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        window.show()
        window.vpn_button.click()
        panel = window.findChild(fg.VpnPanel)
        panel._check()
        panel.check_page.load(QUrl(f"http://127.0.0.1:{server.server_address[1]}/"))
        wait_until(lambda: panel.check_button.isEnabled(), 20, "the check to end")
    finally:
        server.shutdown()
    assert "HTTP 503" in panel.result.text() and "$1" not in panel.result.text(), panel.result.text()
