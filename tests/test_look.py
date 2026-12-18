"""Chrome 2's look: the name, the logo, the New Tab page (a greeting, which only the browser may read), the privacy
screen and the macOS app made by --install-app."""
from __future__ import annotations

import base64
import hashlib
import html
import json
import os
import plistlib
import re
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest
from PyQt6 import sip
from PyQt6.QtTest import QTest
from PyQt6.QtCore import QCoreApplication, QPoint, QRect, QStandardPaths, Qt, QUrl
from PyQt6.QtGui import QColor, QImage
from PyQt6.QtWebEngineCore import QWebEngineSettings
from PyQt6.QtWidgets import QAbstractButton, QLabel, QWidget

import extbuilder as eb
from helpers import load, poll_js, run_js, run_js_async, spin, stays_absent, wait_until
from test_extension_review import ext_page, simple_ext

NTP = "foxglove://newtab"


# ══════════════════════════════════════════════════════════════════════════════════════════
#  The name: "Chrome 2" wherever people see it - data stays where it was
# ══════════════════════════════════════════════════════════════════════════════════════════
def _texts(widget: QWidget) -> list[str]:
    found = [widget.windowTitle()]
    for child in widget.findChildren(QWidget):
        if isinstance(child, (QLabel, QAbstractButton)):
            found.append(child.text() + " " + child.toolTip())
        found += [action.text() + " " + action.toolTip() for action in child.actions()]
    found += [action.text() for action in widget.actions()]
    return found


def test_the_browser_is_called_chrome_2(fg, window):
    assert fg.APP_NAME == "Chrome 2" and fg.DATA_NAME == "Foxglove"
    assert fg.__doc__.lstrip().startswith("Chrome 2 - ")
    assert window.windowTitle() == "Chrome 2"  # the New Tab page
    assert window.act_about.text() == "About Chrome 2"
    texts = _texts(window)
    dialog = fg.ExtensionsDialog(window)
    texts += _texts(dialog)
    dialog.deleteLater()
    texts.append(fg.SettingsPage(window.settings).render())
    assert not [t for t in texts if "Foxglove" in t]
    joined = "\n".join(texts)
    assert "Open previous tabs when Chrome 2 starts" in joined and "Hide pages when Chrome 2 isn't in focus" in joined
    assert "Add to Chrome 2" in joined  # the Extensions dialog's how-to
    assert "Chrome 2" in fg.EXTENSION_SHIM_JS and "Foxglove couldn't" not in fg.EXTENSION_SHIM_JS


def test_the_data_folder_and_extension_ids_dont_move(fg, harness, tmp_path):
    root = fg.set_application_names()
    assert QCoreApplication.applicationName() == "Foxglove"
    assert root == Path(os.environ["XDG_DATA_HOME"]) / "Foxglove"  # where the browser kept it as "Foxglove"
    assert root == Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation))
    assert "Foxglove" in Path(harness.profile.persistentStoragePath()).parts  # Qt WebEngine's cookies, extensions...
    # a profile written by the browser before the rename (hard-coded old place) is the one it opens now
    old = Path(os.environ["XDG_DATA_HOME"]) / "Foxglove" / "Profiles" / "renamed-profile"
    old.mkdir(parents=True, exist_ok=True)
    (old / "settings.json").write_text(json.dumps({"search_engine": "Bing", "website_appearance": "light", "ui_theme": "ember",
                                                   "ntp_shortcuts": [{"title": "A", "url": "https://a.example/"}],
                                                   "ntp_hidden": ["https://very-private.example/"]}))
    (old / "extensions.json").write_text(json.dumps({"abcdefghijklmnopabcdefghijklmnop": {"enabled": True}}))
    profile_dir = fg.set_application_names() / "Profiles" / "renamed-profile"
    settings = fg.Settings(profile_dir / "settings.json")
    assert settings.get("search_engine") == "Bing" and settings.get("privacy_screen") is True  # (new keys: defaults)
    assert settings.get("user_name") == ""  # (a key of the colour themes, now gone: no harm)
    # the addresses that the old New Tab page kept (its shortcuts, the sites taken off it) leave the file at once:
    # no page shows them now, and clearing the history no longer reaches them
    kept = json.loads((profile_dir / "settings.json").read_text())
    assert kept == {"search_engine": "Bing", "website_appearance": "light", "ui_theme": "ember"}
    assert fg.read_json(profile_dir / "extensions.json", {}) == {"abcdefghijklmnopabcdefghijklmnop": {"enabled": True}}
    # an unpacked extension keeps the ID it was given as "Foxglove:<folder>" (and with it its data)
    src = simple_ext(tmp_path / "unpacked", "Same ID")
    entry = harness.install_ok(src, "Same ID")
    key = hashlib.sha256(f"Foxglove:{src.resolve()}".encode()).digest()
    assert entry.id == fg.extension_id_from_key(key)


def test_the_logo_is_chromes(fg, qapp):
    image = fg.logo_image(480)
    def color(x, y):
        return image.pixelColor(x, y).name()
    def near(name, expected, tolerance=40):
        a, b = QColor(name), QColor(expected)
        return all(abs(getattr(a, c)() - getattr(b, c)()) <= tolerance for c in ("red", "green", "blue"))
    assert near(color(240, 240), "#1a73e8")                               # blue centre
    assert near(color(240, 240 - 107), "#ffffff")                         # white ring (radius 9.5..12 of 24)
    assert near(color(240, 20), "#ea4335")                                # red at the top
    assert near(color(240 + 180, 240 + 60), "#fbbc04")                    # yellow, lower right
    assert near(color(240 - 180, 240 + 60), "#34a853")                    # green, lower left
    assert image.pixelColor(2, 2).alpha() == 0                            # round: clear corners
    # the pinwheel: red/yellow meet along the tangent at the top of the white ring (y = 120), running right to the rim;
    # left of the ring's top, red goes on down
    assert near(color(300, 125), "#fbbc04") and near(color(300, 115), "#ea4335") and near(color(180, 125), "#ea4335")
    mono = fg.logo_image(480, svg=fg.LOGO_MONO_SVG)  # inside the window (tab icon, Settings, privacy screen): greys
    points = [mono.pixelColor(x, y) for x, y in ((240, 240), (240, 20), (420, 300), (60, 300))]
    assert all(max(c.red(), c.green(), c.blue()) - min(c.red(), c.green(), c.blue()) <= 10 for c in points)
    assert mono.pixelColor(240, 240).name() != mono.pixelColor(240, 20).name() != mono.pixelColor(420, 300).name()
    # the Dock / taskbar icon and the installed app's icon are the grey logo too (the owner asked for it)
    for image in (fg.icons().app_icon().pixmap(512).toImage(), QImage.fromData(fg._png(512))):
        image = image.scaled(480, 480)
        assert all(near(image.pixelColor(x, y).name(), mono.pixelColor(round(240 + (x - 240) / 0.84), round(240 + (y - 240) / 0.84)).name())
                   for x, y in ((240, 240), (240, 60), (380, 290), (100, 290)))


# ══════════════════════════════════════════════════════════════════════════════════════════
#  The New Tab page
# ══════════════════════════════════════════════════════════════════════════════════════════
@pytest.fixture
def ntp(fg, window, harness):
    """The real New Tab page on the window's profile (the harness serves a stub)."""
    harness.profile.removeUrlSchemeHandler(harness.pages_handler)
    harness.profile.installUrlSchemeHandler(b"foxglove", fg.InternalPages(lambda: fg.newtab_html(window.settings),
                                                                         harness.profile))
    window.settings.set("user_name", "Robin")
    window.resize(1280, 900)


def open_ntp(window):
    tab = window.current_tab()
    assert load(tab.page, NTP)
    poll_js(tab.page, "!!document.querySelector('h1') && document.readyState === 'complete'")
    return tab.page


def greeting_shown(window) -> str:
    return run_js(open_ntp(window), "document.querySelector('h1').textContent")


def style(page, selector: str, prop: str) -> str:
    return run_js(page, f"getComputedStyle(document.querySelector({json.dumps(selector)}))[{json.dumps(prop)}]")


def rgb(color: str) -> str:
    c = QColor(color)
    return f"rgb({c.red()}, {c.green()}, {c.blue()})"


NET_LIGHT = """(([x, y, side]) => { const c = document.getElementById('net'), r = c.width / innerWidth;
  const d = c.getContext('2d').getImageData(Math.round((x - side / 2) * r), Math.round((y - side / 2) * r),
                                            Math.round(side * r), Math.round(side * r)).data;
  let sum = 0; for (let i = 3; i < d.length; i += 4) sum += d[i]; return sum; })"""


def test_the_new_tab_net_moves_and_follows_the_pointer(fg, window, ntp):
    """(The owner asked for a light net of dots and lines behind the greeting that moves and follows the pointer.)"""
    page = open_ntp(window)
    window.show()
    spin(0.6)
    assert run_js(page, "document.getElementById('net').width >= innerWidth && innerWidth > 1000")
    whole = f"{NET_LIGHT}([innerWidth / 2, innerHeight / 2, Math.min(innerWidth, innerHeight)])"
    first = run_js(page, whole)
    spin(0.5)
    assert first > 0 and run_js(page, whole) != first  # drawn, and drifting
    corner = f"{NET_LIGHT}([220, 220, 260])"
    def light() -> int:  # over a few frames: the dots drift in and out of the square
        total = 0
        for _ in range(4):
            spin(0.1)
            total += run_js(page, corner)
        return total
    before = light()
    run_js(page, "dispatchEvent(new PointerEvent('pointermove', {clientX: 220, clientY: 220})); 1")
    spin(1.2)
    after = light()
    assert after > before * 1.3  # drawn in and lit round the pointer
    # the one script: its nonce in the page's policy, and no way out to the network
    policy = run_js(page, "document.querySelector('meta[http-equiv]').content")
    nonce = run_js(page, "document.querySelector('script').nonce")
    assert len(nonce) >= 16 and f"script-src 'nonce-{nonce}'" in policy and "connect-src" not in policy
    assert "default-src 'none'" in policy and fg.newtab_html(window.settings) != fg.newtab_html(window.settings)


def test_the_greeting_follows_the_hour_and_the_name(fg):
    said = {hour: {fg.greeting("Robin", hour) for _ in range(400)} for hour in range(24)}
    assert "Good morning, Robin" in said[5] and said[5] == said[8] == said[11]
    assert "Good afternoon, Robin" in said[12] and said[12] == said[17]
    assert "Good evening, Robin" in said[18] and said[18] == said[21]
    assert "Working late, Robin?" in said[22] and said[22] == said[23] == said[0] == said[4]
    assert len({frozenset(texts) for texts in said.values()}) == 4  # morning, afternoon, evening, night
    assert all(len(texts) > 1 and all("Robin" in text for text in texts) for texts in said.values())
    nameless = {fg.greeting("", hour) for hour in (2, 9, 14, 20) for _ in range(400)}
    assert {"Working late?", "Good morning"} <= nameless and not [text for text in nameless if "," in text]
    # variety: many greetings for each part of the day, and never the same one twice in a row
    assert all(len(texts) >= 10 for texts in said.values())
    row = [fg.greeting("Robin", 9) for _ in range(200)]
    assert all(a != b for a, b in zip(row, row[1:]))


def test_the_new_tab_page_greets_for_the_local_hour(fg, window, monkeypatch):
    window.settings.set("user_name", "Robin")
    for hour, start in ((9, 5), (14, 12), (20, 18), (23, 22), (3, 22)):
        monkeypatch.setattr(fg.time, "localtime", lambda *_a, h=hour: time.struct_time((2026, 1, 1, h, 0, 0, 3, 1, -1)))
        said = html.unescape(re.search(r"<h1>(.*?)</h1>", fg.newtab_html(window.settings)).group(1))
        assert said in {phrase.format(name=", Robin") for phrase in dict(fg.GREETINGS)[start]}, (hour, said)


def test_the_first_name_comes_from_the_computer_account(fg, monkeypatch):
    import pwd

    class Entry:
        pw_gecos = "Robin Example,,,"
    monkeypatch.setattr(pwd, "getpwuid", lambda uid: Entry)
    assert fg.account_first_name() == "Robin"
    Entry.pw_gecos = ""
    assert fg.account_first_name() == ""
    # a Mac keeps the full name, and a school's or a company's Mac writes it "Last, First" (the greeting said "Example")
    monkeypatch.setattr(fg.sys, "platform", "darwin")
    for full in ("Robin Example", "Example, Robin", "Example, Robin, Jr.", "Robin,"):
        Entry.pw_gecos = full
        assert fg.account_first_name() == "Robin", full

    def unknown(uid):
        raise KeyError(uid)
    monkeypatch.setattr(pwd, "getpwuid", unknown)
    assert fg.account_first_name() == ""


def test_new_tab_page_greets_and_shows_the_version(fg, window, ntp, monkeypatch):
    """A greeting in the middle and the version in the bottom left corner: no shortcuts, no Google bar, no Customize
    Chrome, and nothing that takes a click."""
    page = open_ntp(window)
    assert run_js(page, "document.title") == "New Tab" and window.windowTitle() == "Chrome 2"
    assert window.url_bar.text() == ""
    said = run_js(page, "document.querySelector('h1').textContent")
    assert said in {phrase.format(name=", Robin") for _start, phrases in fg.GREETINGS for phrase in phrases}
    assert run_js(page, "document.querySelector('footer').textContent") == f"Chrome 2 {fg.APP_VERSION}"
    left, below, size = run_js(page, "(r => [r.left, innerHeight - r.bottom, parseFloat(getComputedStyle("
                                     "document.querySelector('footer')).fontSize)])"
                                     "(document.querySelector('footer').getBoundingClientRect())")
    assert left < 40 and below < 40 and size <= 12
    middle = run_js(page, "(r => [(r.left + r.right) / 2 / innerWidth, (r.top + r.bottom) / 2 / innerHeight])"
                          "(document.querySelector('h1').getBoundingClientRect())")
    assert middle[0] == pytest.approx(0.5, abs=0.02) and 0.3 < middle[1] < 0.55
    assert style(page, "body", "backgroundColor") == rgb(fg.P.TOOLBAR)  # the colour of the tab before the page paints
    assert run_js(page, "[...document.body.children].map(e => e.tagName).join()") == "CANVAS,H1,FOOTER,SCRIPT"
    assert run_js(page, "document.querySelectorAll('a, button, input, img, svg').length") == 0
    # no text on the page takes a selection (the owner asked, 2026-12-18): select all gives nothing
    assert run_js(page, "[...document.querySelectorAll('h1, footer')].map(e => getComputedStyle(e).userSelect)"
                        ".join()") == "none,none"
    assert run_js(page, "document.execCommand('selectAll'), String(getSelection())") == ""
    # Reduce Motion: also the light behind the greeting, which a rule for * alone does not reach
    assert ("(prefers-reduced-motion: reduce) { *, *::before, *::after { animation: none !important; "
            "transition: none !important; } }") in fg.NEWTAB_HTML
    # no name in Settings: the computer account's first name; none there: no name
    window.settings.set("user_name", "")
    monkeypatch.setattr(fg, "account_first_name", lambda: "Sam")
    assert greeting_shown(window).rstrip("?").endswith(", Sam")
    monkeypatch.setattr(fg, "account_first_name", lambda: "")
    assert "," not in greeting_shown(window)
    # an account name in an encoding that is not UTF-8 has a character that UTF-8 can't hold (the page did not come)
    monkeypatch.setattr(fg, "account_first_name", lambda: "Ren\udce9")
    assert ", Ren?" in greeting_shown(window)
    # a name is text
    window.settings.set("user_name", "<img src=x onerror=\"document.title='pwned'\">")
    assert "<img src=x" in greeting_shown(window)
    spin(0.3)
    assert run_js(window.current_tab().page, "document.title + document.images.length") == "New Tab0"


def test_the_greeting_moves_down_with_the_suggestions(fg, window, ntp):
    """The suggestions drop down from the address bar, and on the New Tab page the greeting moves down with them, clear
    of the list; it goes back when the list closes (the owner asked, 2026-12-18)."""
    page = open_ntp(window)
    window.show()
    bar, popup = window.url_bar, window.url_bar.suggestion_view
    spin(1.2)  # (the greeting rises into its place first)
    top = run_js(page, "document.querySelector('h1').getBoundingClientRect().top")
    bar.setFocus()
    wait_until(bar.hasFocus, message="the address bar to take the keyboard")
    QTest.keyClicks(bar, "abc")
    wait_until(popup.isVisible, message="the suggestions")
    home = bar._drop_home
    assert home is not None and popup.y() < home.y()  # (it starts above its place, and faded on a Mac)
    spin(fg.SUGGESTIONS_DROP_MS / 1000 + 0.2)
    assert popup.y() == home.y() == bar._drop_home.y()
    below = (home.y() + popup.height() - window.current_tab().view.mapToGlobal(QPoint(0, 0)).y())
    assert below > 0
    wait_until(lambda: abs(run_js(page, "document.querySelector('h1').getBoundingClientRect().top") - (top + below)) < 1,
               message="the greeting to move down as far as the list reaches into the page")
    assert run_js(page, "getComputedStyle(document.querySelector('h1')).transitionProperty") == "translate"
    bar.hide_suggestions()
    wait_until(lambda: abs(run_js(page, "document.querySelector('h1').getBoundingClientRect().top") - top) < 1,
               message="the greeting to go back")
    # a website's page is left as it is, also when it has an h1 of its own
    page.runJavaScript("document.documentElement.style.removeProperty('--drop')")
    assert run_js(page, fg.MAKE_ROOM_JS.replace("foxglove:", "https:") % 300 + ", document.documentElement.style"
                        ".getPropertyValue('--drop')") == ""


def test_forced_dark_mode_leaves_the_new_tab_page_as_drawn(fg, window, ntp, harness, server):
    """(Forced dark mode is for websites. With a light website appearance, which the tests have, Chromium also darkened
    the browser's own dark pages: the gradient in the greeting's letters lost its light.)"""
    forced = QWebEngineSettings.WebAttribute.ForceDarkMode
    harness.profile.settings().setAttribute(forced, True)
    window.show()
    page = open_ntp(window)
    assert not page.settings().testAttribute(forced)
    spin(1.5)  # the greeting has come in
    top, bottom = run_js(page, "(r => [r.top, r.bottom])(document.querySelector('h1').getBoundingClientRect())")
    view = window.current_tab().view
    image = view.grab().toImage()
    scale = image.height() / view.height()
    assert max(image.pixelColor(x, y).lightness() for x in range(0, image.width(), 3)
               for y in range(int(top * scale), int(bottom * scale), 2)) > 220
    assert load(page, server.page_url())
    assert page.settings().testAttribute(forced)  # a website again


# ── only the browser shows the page: it has the owner's name ──
REACH_NTP = """
const out = {};
try { const r = await fetch("foxglove://newtab/"); out.page = "read " + r.status + " " + (await r.text()).slice(0, 40); }
catch (e) { out.page = "refused"; }
out.xhr = await new Promise((done) => {
  const x = new XMLHttpRequest();
  try { x.open("GET", "foxglove://newtab/"); x.onload = () => done("read"); x.onerror = () => done("refused"); x.send(); }
  catch (e) { done("refused"); }
});
return out;"""


def test_web_pages_cant_read_the_new_tab_page(fg, window, ntp, server, harness):
    open_ntp(window)
    web = harness.fresh_page(server.page_url())
    assert run_js_async(web, REACH_NTP) == {"page": "refused", "xhr": "refused"}
    run_js(web, "const f = document.createElement('iframe'); f.src = 'foxglove://newtab/'; document.body.append(f); 1")
    spin(1.0)
    assert run_js(web, "(() => { try { return document.querySelector('iframe').contentDocument.querySelector('h1') ? "
                       "'read' : 'empty'; } catch (e) { return 'blocked'; } })()") in ("empty", "blocked")


def test_local_files_cant_read_the_new_tab_page(fg, window, ntp, tmp_path):
    """(An HTML file from the disk, opened in the browser, read the page with fetch(): to Chromium both are local.)"""
    local = tmp_path / "local.html"
    local.write_text("<!doctype html><title>local</title><a href='foxglove://newtab/'>x</a>")
    page = window.current_tab().page
    assert load(page, QUrl.fromLocalFile(str(local)).toString())
    assert run_js_async(page, "return (await (await fetch('foxglove://newtab/')).text()).length;") == 0
    run_js(page, "document.querySelector('a').click(); 1")
    spin(1.0)
    assert "Robin" not in run_js(page, "document.documentElement.textContent")
    assert "Robin" in greeting_shown(window)  # the browser's own load gets the page


def test_site_icons_are_kept_for_the_next_run(fg, qapp, tmp_path):
    """(The old New Tab page's test was the only one that stored and read an icon; tabs, bookmarks and history still
    use the cache.)"""
    cache = fg.FaviconCache(tmp_path / "favicons")
    assert cache.get("https://icons.example/a", fallback=False).isNull()
    cache.store_data_uri("https://icons.example/a", "data:image/png;base64," +
                         base64.b64encode(eb.tiny_png(32, (200, 30, 30))).decode())
    assert (tmp_path / "favicons" / "icons.example.png").is_file()
    again = fg.FaviconCache(tmp_path / "favicons")  # the next run reads the file, for any page of the site
    assert again.get("https://icons.example/b", fallback=False).pixmap(32, 32).toImage().pixelColor(16, 16).name() == "#c81e1e"
    cache.clear()
    assert not list((tmp_path / "favicons").glob("*.png")) and cache.get("https://icons.example/a", fallback=False).isNull()


NTP_PROBE_CS = "document.documentElement.setAttribute('data-ntp-probe', location.href);\n"


def test_extensions_cant_read_the_new_tab_page(fg, window, ntp, harness, tmp_path):
    ext = harness.install_ok(simple_ext(tmp_path / "x", "Snoop", {"cs.js": NTP_PROBE_CS},
                                        permissions=["storage", "scripting", "tabs"], host_permissions=["<all_urls>"],
                                        content_scripts=[{"matches": ["<all_urls>"], "js": ["cs.js"], "all_frames": True}]),
                             "Snoop")
    page = open_ntp(window)
    assert stays_absent(page, "data-ntp-probe", 2.5)  # no content script in it
    epage = ext_page(harness, ext)
    assert run_js_async(epage, REACH_NTP) == {"page": "refused", "xhr": "refused"}
    tab = window.current_tab()
    with pytest.raises(AssertionError, match="Cannot access contents"):
        run_js_async(epage, f"return await chrome.scripting.executeScript({{target: {{tabId: {tab.tab_id}}}, "
                            "func: () => document.querySelector('h1').textContent})")


# ══════════════════════════════════════════════════════════════════════════════════════════
#  The privacy screen
# ══════════════════════════════════════════════════════════════════════════════════════════
def set_app_state(qapp, state) -> None:
    qapp.applicationStateChanged.emit(state)


INACTIVE, ACTIVE = Qt.ApplicationState.ApplicationInactive, Qt.ApplicationState.ApplicationActive


def test_privacy_screen_covers_windows_while_the_app_is_in_the_background(fg, window, qapp):
    shield = window.privacy_screen
    assert not shield.covering and not shield.isVisible()
    assert shield.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    assert shield.focusPolicy() == Qt.FocusPolicy.NoFocus
    try:
        set_app_state(qapp, INACTIVE)
        wait_until(lambda: shield.covering and shield.isVisible() and shield.opacity == 1.0, 5, "the window to be covered")
        assert shield.geometry() == window.rect()  # toolbars and all
        assert [c for c in window.children() if isinstance(c, QWidget) and c.isVisible()][-1] is shield  # on top
        image = window.grab().toImage()
        center = QPoint(image.width() // 2, image.height() // 2)
        assert image.pixelColor(5, image.height() - 5).name() == fg.PrivacyScreen.COLOR  # dark
        assert image.pixelColor(5, 5).name() == fg.PrivacyScreen.COLOR                    # over the tab strip too
        assert image.pixelColor(center).name() == "#f5f5f7"                                # the logo's light centre
        assert window.childAt(window.rect().center()) is not shield  # never takes a click
        window.resize(window.width() + 40, window.height() + 30)
        wait_until(lambda: shield.geometry() == window.rect(), 5, "the cover to follow the window's size")
        set_app_state(qapp, ACTIVE)
        assert not shield.covering and not shield.isVisible()  # at once
        # a moment in the background (a full-screen switch, a prompt) doesn't flash it
        set_app_state(qapp, INACTIVE)
        set_app_state(qapp, ACTIVE)
        spin(0.3)
        assert not shield.covering
        # full screen while the app is active: nothing
        window.showFullScreen()
        spin(0.3)
        assert not shield.covering
        window.showNormal()
        # pop-up windows too
        popup = fg.PopupWindow(window, QRect())
        popup.show()
        set_app_state(qapp, INACTIVE)
        wait_until(lambda: popup.privacy_screen.covering and shield.covering, 5, "the pop-up to be covered")
        assert popup.privacy_screen.geometry() == popup.rect()
        popup.close()  # closing while covered is fine
        spin(0.2)
        set_app_state(qapp, ACTIVE)
        assert not shield.covering
    finally:
        set_app_state(qapp, ACTIVE)


def test_privacy_screen_setting(fg, window, qapp):
    shield, settings = window.privacy_screen, window.settings
    assert settings.get("privacy_screen") is True
    page = fg.SettingsPage(settings)
    assert "Hide pages when Chrome 2 isn't in focus" in page.render()

    class Box:  # the page's switch
        @staticmethod
        def setChecked(on: bool) -> None:
            assert page._handle({"action": "set", "key": "privacy_screen", "value": on})["values"]["privacy_screen"] is on
    box = Box
    try:
        box.setChecked(False)
        assert settings.get("privacy_screen") is False
        set_app_state(qapp, INACTIVE)
        spin(0.4)
        assert not shield.covering and not shield.isVisible()
        set_app_state(qapp, ACTIVE)
        box.setChecked(True)
        set_app_state(qapp, INACTIVE)
        wait_until(lambda: shield.covering, 5, "the window to be covered")
        box.setChecked(False)  # turned off while covered: gone at once
        assert not shield.covering and not shield.isVisible()
        box.setChecked(True)
        set_app_state(qapp, INACTIVE)
        wait_until(lambda: shield.covering, 5, "the window to be covered")
        window.close_now()  # quitting while covered
        spin(0.2)
    finally:
        set_app_state(qapp, ACTIVE)


# ══════════════════════════════════════════════════════════════════════════════════════════
#  --install-app
# ══════════════════════════════════════════════════════════════════════════════════════════
def _icns_chunks(data: bytes) -> dict[bytes, bytes]:
    assert data[:4] == b"icns" and int.from_bytes(data[4:8], "big") == len(data)
    chunks, pos = {}, 8
    while pos < len(data):
        kind, size = data[pos:pos + 4], int.from_bytes(data[pos + 4:pos + 8], "big")
        chunks[kind] = data[pos + 8:pos + size]
        pos += size
    return chunks


def test_install_app_makes_a_macos_app_bundle(fg, tmp_path, monkeypatch, qapp):
    real_which = shutil.which
    monkeypatch.setattr(fg.shutil, "which", lambda name, *a, **k: None if name == "iconutil" else real_which(name, *a, **k))
    log_home = tmp_path / "home"
    recorder = tmp_path / "My Venv" / "bin" / "python3"  # stands in for the venv's Python: records how it was started
    recorder.parent.mkdir(parents=True)
    recorder.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$HOME/started-with"\necho started\n')
    recorder.chmod(0o755)
    script = tmp_path / "it's here" / "foxglove.py"
    bundle = fg.make_app_bundle(tmp_path / "Applications" / "Chrome 2.app", str(recorder), str(script))
    contents = bundle / "Contents"
    info = plistlib.loads((contents / "Info.plist").read_bytes())
    assert info["CFBundleName"] == info["CFBundleDisplayName"] == "Chrome 2"
    assert info["CFBundleIdentifier"] == fg.APP_BUNDLE_ID and info["CFBundlePackageType"] == "APPL"
    assert info["CFBundleIconFile"] == "icon.icns"
    launcher = contents / "MacOS" / info["CFBundleExecutable"]
    assert launcher.stat().st_mode & stat.S_IXUSR and launcher.read_text().startswith("#!/bin/sh\n")
    assert "Library/Logs/Chrome 2.log" in launcher.read_text()
    assert (contents / "PkgInfo").read_text() == "APPL????"
    assert not list(bundle.parent.glob("*.part"))
    # the launcher starts this script with that Python (quoting and all) from cached bytecode (python -c boot_command),
    # passing arguments on, output to the log
    log_home.mkdir()
    subprocess.run([str(launcher), "https://example.com/"], env={**os.environ, "HOME": str(log_home)}, check=True, timeout=30)
    started_with = (log_home / "started-with").read_text().splitlines()
    assert started_with == ["-c", *fg.boot_command(str(script)).splitlines(), "https://example.com/"]
    assert "started" in (log_home / "Library" / "Logs" / "Chrome 2.log").read_text()
    # no iconutil (not macOS): the icon is written directly, every size a PNG of the logo
    chunks = _icns_chunks((contents / "Resources" / "icon.icns").read_bytes())
    assert set(chunks) == set(fg.ICNS_TYPES.values())
    big = QImage.fromData(chunks[b"ic10"], "PNG")
    assert big.width() == 1024 and big.pixelColor(512, 512).name() == "#f5f5f7"  # the grey logo
    assert big.pixelColor(20, 20).alpha() == 0  # the margin app icons have
    # again (an update): replaces the old bundle
    fg.make_app_bundle(bundle, sys.executable, str(script))
    assert sys.executable in launcher.read_text()


def test_install_app_uses_iconutil_with_every_iconset_size(fg, tmp_path, monkeypatch, qapp):
    fake = tmp_path / "bin" / "iconutil"
    fake.parent.mkdir()
    fake.write_text('#!/bin/sh\n# iconutil -c icns <iconset> -o <file>\nls "$3" > "$5.list"\nprintf icns > "$5"\n')
    fake.chmod(0o755)
    real_which = shutil.which
    monkeypatch.setattr(fg.shutil, "which", lambda name, *a, **k: str(fake) if name == "iconutil" else real_which(name, *a, **k))
    target = tmp_path / "icon.icns"
    assert fg.write_icns(target) == "iconutil"
    assert sorted(Path(str(target) + ".list").read_text().split()) == sorted(
        f"icon_{s}x{s}{'@2x' if k == 2 else ''}.png" for s, k in fg.ICONSET_SIZES)


def test_install_app_command(fg, tmp_path, monkeypatch, capsys, qapp):
    monkeypatch.setattr(fg, "IS_MAC", True)
    assert fg.install_app(home=tmp_path) == 0
    bundle = tmp_path / "Applications" / "Chrome 2.app"
    assert (bundle / "Contents" / "Info.plist").exists() and (bundle / "Contents" / "Resources" / "icon.icns").exists()
    assert os.path.abspath(fg.__file__) in (bundle / "Contents" / "MacOS" / fg.APP_EXECUTABLE).read_text()
    out = capsys.readouterr().out
    assert "Keep in Dock" in out and str(bundle) in out
    # Linux: an app-menu entry instead
    monkeypatch.setattr(fg, "IS_MAC", False)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))
    assert fg.install_app(home=tmp_path) == 0
    desktop = (tmp_path / "share" / "applications" / "chrome-2.desktop").read_text()
    assert "Name=Chrome 2" in desktop and f'Exec="{sys.executable}" "{os.path.abspath(fg.__file__)}" %U' in desktop
    assert QImage(str(tmp_path / "share" / "icons" / "hicolor" / "256x256" / "apps" / "chrome-2.png")).width() == 256
    # main() hands --install-app over before starting any browser
    monkeypatch.setattr(fg, "install_app", lambda: 7)
    assert fg.main(["foxglove.py", "--install-app"]) == 7
