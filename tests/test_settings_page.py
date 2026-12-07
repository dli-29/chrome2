"""The look: colour themes, the backdrop, and foxglove://settings (chrome://settings)."""
from __future__ import annotations

import json

import pytest
from PyQt6.QtCore import Qt, QTimer, QUrl
from PyQt6.QtGui import QColor

from helpers import load, poll_js, run_js, run_js_async, spin, wait_until


@pytest.fixture
def settings_page(fg, window, harness):
    """The real settings page on the window's profile (the harness serves a stub for foxglove://)."""
    harness.profile.removeUrlSchemeHandler(harness.pages_handler)
    page = fg.SettingsPage(window.settings, "", harness.profile)
    ntp = fg.NewTabPage(window.settings, window.history, window.favicons, harness.profile)
    harness.profile.installUrlSchemeHandler(b"foxglove", fg.InternalPages(ntp, harness.profile, page))
    page.command.connect(window.settings_command)
    window.resize(1280, 900)
    yield page
    window.settings.set("ui_theme", fg.DEFAULT_THEME)
    window.apply_theme()


def open_settings(window):
    window.show_settings()
    tab = window.current_tab()
    wait_until(lambda: tab.url().host() == "settings", 10, "the settings tab")
    poll_js(tab.page, "document.readyState === 'complete' && document.querySelectorAll('.theme').length === 7")
    return tab


def test_settings_is_a_page_in_a_tab(fg, window, settings_page):
    tab = open_settings(window)
    assert run_js(tab.page, "document.title") == "Settings" and tab.title() == "Settings"
    assert window.url_bar.text() == "chrome://settings"
    assert fg.url_from_input("chrome://settings", "") == QUrl(fg.SETTINGS_URL)
    assert fg.url_from_input("chrome://settings/", "") == QUrl(fg.SETTINGS_URL)
    count = window.tab_bar.count()
    window.open_new_tab()
    window.show_settings()  # the open one again, not another
    assert window.tab_bar.count() == count + 1 and window.current_tab() is tab
    names = run_js(tab.page, "[...document.querySelectorAll('.theme .name')].map((n) => n.textContent)")
    assert names == ["Dusk", "Aurora", "Ember", "Lagoon", "Orchid", "Graphite", "Custom"]
    assert run_js(tab.page, "document.querySelector('.theme[aria-checked=true]').dataset.theme") == "dusk"


def test_the_page_changes_settings_and_the_window_follows(fg, window, settings_page, qapp):
    tab = open_settings(window)
    settings = window.settings
    run_js(tab.page, "document.querySelector('[data-key=memory_saver]').click(); 1")
    wait_until(lambda: settings.get("memory_saver") is False, 5, "Memory Saver off")
    run_js(tab.page, "document.querySelector('[data-key=show_bookmarks_bar]').click(); 1")
    wait_until(lambda: settings.get("show_bookmarks_bar") is False, 5, "the bookmarks bar setting")
    assert not window.act_bookmarks_bar.isChecked()
    run_js(tab.page, "const s = document.querySelector('[data-key=search_engine]'); s.value = 'DuckDuckGo';"
                     "s.dispatchEvent(new Event('change')); 1")
    wait_until(lambda: settings.get("search_engine") == "DuckDuckGo", 5, "the search engine")
    # a theme: the page, the accent and the window's glow all change
    run_js(tab.page, "document.querySelector('.theme[data-theme=ember]').click(); 1")
    wait_until(lambda: fg.P.ACCENT == "#ffb36b", 5, "Ember's accent")
    assert settings.get("ui_theme") == "ember"
    assert [c.name() for c in window.backdrop.glows] == list(fg.THEMES["ember"][2])
    assert fg.P.ACCENT in qapp.styleSheet()
    assert poll_js(tab.page, "document.querySelector('.theme[aria-checked=true]').dataset.theme") == "ember"
    # custom colours
    run_js(tab.page, "document.querySelector('.theme[data-theme=custom]').click(); 1")
    assert poll_js(tab.page, "document.querySelector('#custom').classList.contains('open') && !document.querySelector('#custom').inert")
    run_js(tab.page, """document.querySelector('.chip[data-custom=accent]').click();
const i = document.querySelector('#hex'); i.value = '33AA77'; i.dispatchEvent(new Event('change')); 1""")
    wait_until(lambda: fg.P.ACCENT == "#33aa77", 5, "the custom accent")
    assert settings.get("ui_theme") == "custom" and settings.get("ui_custom")["accent"] == "#33aa77"
    assert poll_js(tab.page, "getComputedStyle(document.querySelector('.theme.custom .swatch')).getPropertyValue('--a')"
                             ".trim() === '#33aa77'")  # the Custom tile shows the new colours
    assert fg.P.ON_ACCENT == "#ffffff"  # (a dark accent gets light text)
    # a preset, then a drag across the colour square, change the chosen glow
    run_js(tab.page, "document.querySelector('.chip[data-custom=\"1\"]').click(); document.querySelector('#presets button').click(); 1")
    wait_until(lambda: settings.get("ui_custom")["glow"][1] == "#6d7cff", 5, "the preset")
    run_js(tab.page, """{const sv = document.querySelector('#sv'), r = sv.getBoundingClientRect();
const at = (type, x, y) => sv.dispatchEvent(new PointerEvent(type, {pointerId: 1, bubbles: true, clientX: r.left + x * r.width, clientY: r.top + y * r.height}));
at('pointerdown', 0.1, 0.1); at('pointermove', 0.5, 0.5); at('pointerup', 0.99, 0.01);} 1""")
    wait_until(lambda: settings.get("ui_custom")["glow"][1] not in ("#6d7cff",), 5, "the dragged colour")
    glow = QColor(settings.get("ui_custom")["glow"][1])
    assert glow.valueF() > 0.95 and glow.hsvSaturationF() > 0.9  # top right: bright and saturated
    assert settings.get("ui_custom")["accent"] == "#33aa77"
    # the keyboard: arrows on the hue bar turn the hue, and it's saved when the key comes up
    before = settings.get("ui_custom")["glow"][1]
    run_js(tab.page, """{const h = document.querySelector('#hue'); h.focus();
for (const type of ['keydown', 'keydown', 'keyup']) h.dispatchEvent(new KeyboardEvent(type, {key: 'ArrowRight', shiftKey: true, bubbles: true}));} 1""")
    wait_until(lambda: settings.get("ui_custom")["glow"][1] != before, 5, "the keyboard's colour")
    assert QColor(settings.get("ui_custom")["glow"][1]).hsvHue() != QColor(before).hsvHue()
    assert run_js(tab.page, "document.querySelector('#hue').tabIndex === 0 && document.querySelector('#sv').getAttribute('aria-valuetext')")
    before = settings.get("ui_custom")["glow"][1]  # a key held while focus moves on: still saved
    run_js(tab.page, """{const h = document.querySelector('#sv'); h.focus();
h.dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowLeft', shiftKey: true, bubbles: true})); h.blur();} 1""")
    wait_until(lambda: settings.get("ui_custom")["glow"][1] != before, 5, "the colour saved on blur")
    run_js(tab.page, "document.querySelector('.theme[data-theme=dusk]').click(); 1")
    assert poll_js(tab.page, "document.querySelector('#custom').inert")


def test_the_rail_scrolls_to_the_section(fg, window, settings_page):
    """(Clicking a section in the rail did nothing: the link loaded the page again.)"""
    tab = open_settings(window)
    run_js(tab.page, "window.__same = 1; document.querySelector('#nav a[href=\"#network\"]').click(); 1")
    assert poll_js(tab.page, "Math.abs(document.querySelector('#network').getBoundingClientRect().top - 28) < 4"
                             " || innerHeight + scrollY >= document.documentElement.scrollHeight - 2", timeout=5)
    assert run_js(tab.page, "window.__same === 1 && document.querySelector('#nav a[aria-current=true]').hash") == "#network"
    assert not tab.url().hasFragment()
    run_js(tab.page, "document.querySelector('#nav a[href=\"#appearance\"]').click(); 1")
    assert poll_js(tab.page, "scrollY < 12 && document.querySelector('#nav a[aria-current=true]').hash === '#appearance'", timeout=5)


def test_the_page_names_the_version(fg, window, settings_page):
    """(The owner replaces foxglove.py by hand: the page tells which copy runs, at any window width.)"""
    window.resize(700, 800)
    tab = open_settings(window)
    shown = run_js(tab.page, "(e => e.getClientRects().length ? e.textContent : '')(document.querySelector('#version'))")
    assert shown == f"Version {fg.APP_VERSION}" and fg.APP_VERSION != "1.0"
    assert "Chromium 1" in run_js(tab.page, "document.querySelector('#about').textContent")


def test_buttons_open_the_windows_dialogs(fg, window, settings_page, monkeypatch):
    opened = []
    monkeypatch.setattr(window, "show_vpn_panel", lambda *a, **k: opened.append("vpn"))
    monkeypatch.setattr(window, "show_autofill_settings", lambda section="": opened.append(section))
    tab = open_settings(window)
    run_js(tab.page, "document.querySelector('[data-command=vpn]').click();"
                     "document.querySelector('[data-command=payments]').click(); 1")
    wait_until(lambda: sorted(opened) == ["payments", "vpn"], 5, "the dialogs")


def test_the_settings_api_only_answers_its_own_page(fg, window, settings_page, harness):
    settings = window.settings
    handle = settings_page._handle
    for request in ({"action": "set", "key": "single_process", "value": True},  # not one the page shows
                    {"action": "set", "key": "memory_saver", "value": "yes"},
                    {"action": "set", "key": "search_engine", "value": "Evil"},
                    {"action": "set", "key": "ui_theme", "value": "neon"},
                    {"action": "set", "key": "search_engine", "value": []},  # (unhashable: refused, not a crash)
                    {"action": "set", "key": "ui_theme", "value": {}},
                    {"action": "set", "key": "website_appearance", "value": ["dark"]},
                    {"action": "set", "key": "ui_custom", "value": {"glow": ["#fff", "#000000", "#000000"], "accent": "#000000"}},
                    {"action": "set", "key": "ui_custom", "value": {"glow": ["red"] * 3, "accent": "#000000"}},
                    {"action": "command", "name": "quit"}, {"action": "nope"}):
        with pytest.raises(fg.NtpError):
            handle(request)
    assert settings.get("single_process") is False and settings.get("search_engine") == "Google"
    # a broken saved custom theme falls back to the default one
    settings.set("ui_theme", "custom")
    settings.set("ui_custom", {"glow": "x"})
    assert fg.theme_of(settings) == fg.THEMES["dusk"][1:]
    # other pages can't call it, the page can't without its token
    tab = open_settings(window)
    call = "return (await (await fetch('foxglove://settings/api', {method: 'POST', headers: {'X-NTP-Token': %s}, " \
           "body: JSON.stringify({action: 'state'})})).json()).error || 'ok'"
    assert run_js_async(tab.page, call % json.dumps(settings_page.token)) == "ok"
    assert run_js_async(tab.page, call % json.dumps("guess")) == "Not allowed"
    window.open_new_tab()
    assert load(window.current_tab().page, "foxglove://newtab")
    assert run_js_async(window.current_tab().page, call % json.dumps(settings_page.token)) == "Not allowed"


def test_backdrop_glows_around_a_rounded_card(fg, window):
    window.resize(1000, 700)
    window.show()
    spin(0.2)
    backdrop = window.backdrop
    image = window.grab().toImage()
    base = QColor(fg.THEMES["dusk"][1])
    top = image.pixelColor(500, 6)
    assert abs(top.red() - base.red()) + abs(top.green() - base.green()) + abs(top.blue() - base.blue()) > 20  # a glow
    card = window.side_split.geometry()
    assert card.left() == 7 and window.width() - card.right() - 1 == 7  # the pages float on the backdrop
    assert all(c.isVisible() for c in window.content.corners)
    before = backdrop.image.copy()
    spin(0.15)
    assert backdrop.image == before
    assert not backdrop.findChildren(QTimer, options=Qt.FindChildOption.FindDirectChildrenOnly)
    window._set_card(False)  # a page in full screen: edge to edge
    window.centralWidget().layout().activate()
    assert window.side_split.geometry().left() == 0 and not any(c.isVisible() for c in window.content.corners)
    window._set_card(True)


def test_the_tab_pill_glides(fg, window):
    window.open_new_tab()
    bar = window.tab_bar
    window.show()
    spin(0.1)
    bar.repaint()
    bar.setCurrentIndex(0)
    assert bar.pill.state() == bar.pill.State.Running and bar.property("sliding") is True
    wait_until(lambda: bar.pill.state() != bar.pill.State.Running, 3, "the pill to arrive")
    assert bar.pill_now() == bar.pill_rect(0) and bar.property("sliding") is False


def test_the_pill_follows_tabs_that_open_and_close(fg, window):
    """(It used to slide back, then jump; then it trailed behind the new tab. Now it grows in on the new tab at once.)"""
    window.resize(700, 600)
    window.show()
    bar = window.tab_bar
    for _ in range(3):
        window.open_new_tab()
    wait_until(lambda: bar.pill.state() != bar.pill.State.Running, 3, "the pill to settle")
    bar.repaint()
    frames = []
    bar.pill.valueChanged.connect(lambda *_: frames.append((bar.pill_now(), bar.pill_rect(bar.count() - 1))))
    window.open_new_tab()  # the tabs get narrower
    wait_until(lambda: bar.pill.state() != bar.pill.State.Running, 3, "the pill to grow in")
    assert len(frames) > 2 and all(abs(now.center().x() - tab.center().x()) < 0.5 for now, tab in frames)  # on it at once
    assert [now.width() for now, _ in frames] == sorted(now.width() for now, _ in frames)  # growing
    assert bar.pill_now() == bar.pill_rect(bar.currentIndex()) == bar.pill_rect(bar.count() - 1)
    window.close_tab(window.current_tab())
    wait_until(lambda: bar.pill.state() != bar.pill.State.Running, 3, "the pill to arrive")
    assert bar.pill_now() == bar.pill_rect(bar.currentIndex()) and bar.property("sliding") is False


def test_a_second_switch_mid_glide_starts_where_the_pill_is(fg, window):
    """(It used to start from a point toward the new tab: the pill jumped.)"""
    window.resize(900, 600)
    window.show()
    bar = window.tab_bar
    for _ in range(2):
        window.open_new_tab()
    wait_until(lambda: bar.pill.state() != bar.pill.State.Running, 3, "the pill to settle")
    bar.repaint()
    bar.setCurrentIndex(0)
    spin(0.08)
    bar.repaint()
    drawn = bar._last_pill
    bar.setCurrentIndex(1)
    assert bar.pill_now() == drawn


def test_releasing_off_the_close_button_cancels(fg, window):
    from PyQt6.QtTest import QTest
    window.show()
    window.open_new_tab()
    bar = window.tab_bar
    spin(0.1)
    closed = []
    bar.tabCloseRequested.connect(closed.append)
    button = bar.tabButton(0, bar.ButtonPosition.RightSide)
    for off in (fg.QPoint(-6, 10), fg.QPoint(10, 40), fg.QPoint(25, 10)):  # left, below, the margin on its right
        QTest.mousePress(button, fg.Qt.MouseButton.LeftButton, pos=fg.QPoint(10, 10))
        QTest.mouseRelease(button, fg.Qt.MouseButton.LeftButton, pos=off)
    assert closed == []


def test_tab_contents_are_centred_in_the_pill(fg, window):
    window.show()
    bar = window.tab_bar
    spin(0.1)
    pill, label = bar.pill_rect(0), bar.label(0)
    close = bar.tabButton(0, bar.ButtonPosition.RightSide).geometry()
    icon_ = label.icon_rect().translated(label.pos())
    assert icon_.center().x() - pill.left() == pytest.approx(pill.right() - (close.left() + fg.TabClose.SIZE / 2), abs=1)
    assert pill.center().y() == pytest.approx(icon_.center().y() + 0.5, abs=1) == pytest.approx(close.center().y() + 0.5, abs=1)
    closed = []
    bar.tabCloseRequested.connect(closed.append)
    bar.tabButton(0, bar.ButtonPosition.RightSide).click()
    assert closed == [0]


def test_toast_fades_in_and_out(fg, window):
    toast = window.content.toast
    toast.show_message("Hello", timeout=800)
    assert toast.isVisible()
    wait_until(lambda: toast.fade.opacity() == 1.0, 3, "the toast to appear")
    wait_until(lambda: not toast.isVisible(), 3, "the toast to leave")


def test_address_bar_icons_sit_in_the_middle_of_its_round_ends(fg, window, qapp):
    window.show()
    bar = window.url_bar
    bar.identity.setVisible(True)
    bar.star.setVisible(True)
    spin(0.1)
    buttons = [b for b in bar.findChildren(fg.QToolButton) if b.isVisible()]
    assert buttons
    half = bar.height() / 2
    for button in buttons:  # the info button on the left, the star on the right
        centre = button.geometry().center()
        assert min(centre.x() + 0.5, bar.width() - centre.x() - 0.5) == pytest.approx(half, abs=1.5)
        assert centre.y() + 0.5 == pytest.approx(half, abs=1)


def test_claude_the_panels_and_new_tabs_follow_the_theme(fg, window):
    """(The Claude panel, the VPN and notes panels kept the default theme's greys; a new tab flashed white.)"""
    window.show()
    window.toggle_agent_panel(True)
    try:
        window.settings.set("ui_theme", "ember")
        window.apply_theme()
        base = fg.THEMES["ember"][1]
        assert fg.P.FRAME == base and fg.P.PANEL == fg._mix("#ffffff", base, .06) and fg.P.TOOLBAR == fg._mix("#ffffff", base, .045)
        assert f"#Panel {{ background: {fg.P.PANEL}" in fg.QApplication.instance().styleSheet()  # VPN, notes, ...
        assert f"#AgentPanel {{ background: {fg.P.TOOLBAR}" in window.agent_panel.styleSheet()
        window.open_new_tab()
        assert window.current_tab().page.backgroundColor() == QColor(fg.P.TOOLBAR)  # before the page paints: no flash
    finally:
        window.settings.set("ui_theme", fg.DEFAULT_THEME)
        window.apply_theme()


def test_the_loading_spinner_repaints_the_tab_strip_15_times_a_second(fg, qapp):
    """(At 30 a second it took 4-5% of a core for as long as a tab was loading.)"""
    assert fg.THROBBER.timer.interval() == 66
