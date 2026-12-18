"""The look: black and grey, the backdrop, and foxglove://settings (chrome://settings)."""
from __future__ import annotations

import json

import pytest
from PyQt6.QtCore import QPoint, QRect, Qt, QTimer, QUrl
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QStandardItem, QStandardItemModel, QTextDocument
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QListWidget, QStyle, QStyleOptionViewItem, QVBoxLayout, QWidget

from helpers import load, poll_js, run_js, run_js_async, spin, wait_until


@pytest.fixture
def settings_page(fg, window, harness):
    """The real settings page on the window's profile (the harness serves a stub for foxglove://)."""
    harness.profile.removeUrlSchemeHandler(harness.pages_handler)
    page = fg.SettingsPage(window.settings, "", harness.profile)
    harness.profile.installUrlSchemeHandler(b"foxglove", fg.InternalPages(lambda: fg.newtab_html(window.settings),
                                                                         harness.profile, page))
    page.command.connect(window.settings_command)
    window.resize(1280, 900)
    return page


def open_settings(window):
    window.show_settings()
    tab = window.current_tab()
    wait_until(lambda: tab.url().host() == "settings", 10, "the settings tab")
    poll_js(tab.page, "document.readyState === 'complete' && !!document.querySelector('[data-key=user_name]')")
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
    assert run_js(tab.page, "document.querySelectorAll('.theme, #themes, #custom, .aura').length") == 0  # one look
    assert run_js(tab.page, "getComputedStyle(document.body).backgroundColor") == \
        "rgb({}, {}, {})".format(*QColor(fg.P.TOOLBAR).getRgb()[:3])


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
    # the name for the New Tab page's greeting
    run_js(tab.page, "const n = document.querySelector('[data-key=user_name]'); n.value = '  Robin ';"
                     "n.dispatchEvent(new Event('change', {bubbles: true})); 1")
    wait_until(lambda: settings.get("user_name") == "Robin", 5, "the name")
    assert poll_js(tab.page, "document.querySelector('#saved.show').textContent") == "Name saved"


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
                    {"action": "set", "key": "ui_theme", "value": "ember"},  # (the colour themes are gone)
                    {"action": "set", "key": "search_engine", "value": []},  # (unhashable: refused, not a crash)
                    {"action": "set", "key": ["user_name"], "value": "x"},
                    {"action": "set", "key": {"user_name": 1}, "value": "x"},
                    {"action": "set", "key": "website_appearance", "value": ["dark"]},
                    {"action": "set", "key": "user_name", "value": "x" * 61},
                    {"action": "set", "key": "user_name", "value": 7},
                    {"action": "set", "key": "homepage", "value": "x" * 4097},
                    {"action": "command", "name": "quit"}, {"action": "nope"}):
        with pytest.raises(fg.PageError):
            handle(request)
    assert settings.get("single_process") is False and settings.get("search_engine") == "Google"
    assert settings.get("user_name") == "" and settings.get("homepage") == ""
    assert handle({"action": "set", "key": "user_name", "value": " " + "x" * 59})["values"]["user_name"] == "x" * 59
    # other pages can't call it, the page can't without its token
    tab = open_settings(window)
    call = "try { return (await (await fetch('foxglove://settings/api', {method: 'POST', headers: {'X-NTP-Token': %s}, " \
           "body: JSON.stringify({action: 'state'})})).json()).error || 'ok'; } catch (e) { return 'refused'; }"
    assert run_js_async(tab.page, call % json.dumps(settings_page.token)) == "ok"
    assert run_js_async(tab.page, call % json.dumps("guess")) == "Not allowed"
    window.open_new_tab()
    assert load(window.current_tab().page, "foxglove://newtab")
    assert run_js_async(window.current_tab().page, call % json.dumps(settings_page.token)) in ("Not allowed", "refused")


class _Job:
    def __init__(self, initiator: str, token: str = "", method: bytes = b"POST"):
        self._initiator, self._token, self._method = initiator, token, method

    def initiator(self):
        return QUrl(self._initiator)

    def requestHeaders(self):
        return {b"X-NTP-Token": self._token.encode()} if self._token else {}

    def requestMethod(self):
        return self._method


def test_a_local_file_cant_read_the_page(fg, window, settings_page, tmp_path, monkeypatch):
    """(An HTML file from the disk, opened in the browser, read the page with fetch(): the name, the home page, the
    download folder and the token.)"""
    local = tmp_path / "local.html"
    local.write_text("<!doctype html><title>local</title>")
    page = window.current_tab().page
    assert load(page, QUrl.fromLocalFile(str(local)).toString())
    assert run_js_async(page, "return (await (await fetch('foxglove://settings/')).text()).length;") == 0
    # the browser's own load gets it, also with an account name that UTF-8 can't hold (the page never came)
    monkeypatch.setattr(fg, "account_first_name", lambda: "Ren\udce9")
    tab = open_settings(window)
    assert run_js(tab.page, "document.querySelector('[data-key=user_name]').placeholder") == "Ren?"


def test_only_the_settings_origin_with_its_token_is_trusted(fg, window, settings_page):
    token = settings_page.token
    assert settings_page.trusted(_Job("foxglove://settings", token))
    for job in (_Job("https://evil.example", token), _Job("chrome-extension://abcdefghijklmnopabcdefghijklmnop", token),
                _Job("foxglove://newtab", token), _Job("", token), _Job("foxglove://settings", "x" + token),
                _Job("foxglove://settings")):
        assert not settings_page.trusted(job)
        assert settings_page.api(job) is None
    assert settings_page.api(_Job("foxglove://settings", token, b"GET")) is None


def spread(color: QColor) -> int:
    """How far a colour is from grey."""
    return max(color.red(), color.green(), color.blue()) - min(color.red(), color.green(), color.blue())


def contrast(a: str, b: str) -> float:
    """The contrast of two colours, as WCAG counts it."""
    def light(color: str) -> float:
        c = QColor(color)
        r, g, b = (v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in (c.redF(), c.greenF(), c.blueF()))
        return 0.2126 * r + 0.7152 * g + 0.0722 * b
    high, low = sorted((light(a), light(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def worst(image: QImage) -> int:
    """The pixel of a screenshot that is farthest from grey."""
    return max(spread(image.pixelColor(x, y)) for x in range(0, image.width(), 2) for y in range(0, image.height(), 2))


def suggestion_row(fg, qapp, selected: bool) -> tuple[QImage, int]:
    """A row of the address bar's suggestions, painted; and where its title ends."""
    model, item = QStandardItemModel(), QStandardItem()
    for role, value in ((fg.KIND_ROLE, "history"), (fg.TITLE_ROLE, "MMMMMMMM"), (fg.URL_ROLE, "https://mmmmmmmm.example/")):
        item.setData(value, role)
    model.appendRow(item)
    image = QImage(600, 34, QImage.Format.Format_ARGB32)
    image.fill(QColor(fg.P.PANEL))
    option = QStyleOptionViewItem()
    option.rect, option.fontMetrics = QRect(0, 0, 600, 34), QFontMetrics(qapp.font())
    if selected:
        option.state |= QStyle.StateFlag.State_Selected
    painter = QPainter(image)
    painter.setFont(qapp.font())
    fg.SuggestionDelegate(None, lambda: "Google").paint(painter, option, model.index(0, 0))
    painter.end()
    return image, 40 + option.fontMetrics.horizontalAdvance("MMMMMMMM")


def test_the_look_is_black_and_grey(fg, window, qapp):
    """(The owner asked for no colour: the themes, their glows and the lilac accent went. Red and amber stay for what
    is wrong.)"""
    greys = {name: QColor(value) for name, value in vars(fg.P).items()
             if name.isupper() and name not in ("DANGER", "WARNING") and value.startswith("#")}
    assert len(greys) > 20 and not {name: c.name() for name, c in greys.items() if spread(c) > 10}
    assert fg.P.ACCENT_SOFT.startswith("rgba(255, 255, 255,") and QColor(fg.P.FRAME).lightness() < 16
    assert QColor(fg.P.ACCENT).lightness() > 230 and QColor(fg.P.ON_ACCENT).lightness() < 20  # white buttons, dark text
    window.resize(1000, 700)
    window.show()
    window.toggle_agent_panel(True)
    spin(0.3)
    top = window.content.mapTo(window, fg.QPoint(0, 0)).y()
    assert top > 60
    chrome = window.grab(fg.QRect(0, 0, window.width(), top)).toImage()  # the tabs and the toolbar, Claude's icon too
    assert max(spread(chrome.pixelColor(x, y)) for x in range(chrome.width()) for y in range(chrome.height())) <= 12
    panel = window.agent_panel.grab().toImage()
    assert max(spread(panel.pixelColor(x, y)) for x in range(0, panel.width(), 2) for y in range(0, panel.height(), 2)) <= 12
    # two painters kept the lilac: the zoom level in the address bar and the selected row of its suggestions
    zoom = window._text_icon("110%").pixmap(46, 20).toImage()
    assert max(spread(zoom.pixelColor(x, y)) for x in range(zoom.width()) for y in range(zoom.height())) <= 12
    row, _title_end = suggestion_row(fg, qapp, True)
    assert row.pixelColor(590, 17).lightness() > QColor(fg.P.PANEL).lightness() + 10  # the selected row shows
    assert worst(row) <= 12
    assert spread(QColor(fg.PrivacyScreen.COLOR)) <= 12
    assert contrast(fg.P.TEXT_3, fg.P.PANEL) >= 4.5  # the small dim words in panels (4.38 with the first grey)
    assert contrast(fg.P.ACCENT, fg.P.ACCENT_HOVER) >= 1.2  # a white button under the pointer (1.09 from white to whiter)


def test_the_browsers_own_pages_are_grey(fg, window, settings_page):
    """(The test of the look saw the tabs, the toolbar and Claude's panel, and no page.)"""
    window.settings.set("user_name", "Robin")
    window.show()
    tab = window.current_tab()
    assert load(tab.page, "foxglove://newtab/")
    poll_js(tab.page, "!!document.querySelector('h1') && document.readyState === 'complete'")
    spin(2.2)  # the greeting has come in
    assert worst(window.grab().toImage()) <= 12
    open_settings(window)
    spin(1.0)
    assert worst(window.grab().toImage()) <= 12


def test_a_suggestions_address_is_dimmer_than_its_title(fg, qapp):
    """(With the white accent the address had the colour of the title, and the two ran together.)"""
    row, title_end = suggestion_row(fg, qapp, False)

    def brightest(start: int, end: int) -> int:
        return max(row.pixelColor(x, y).lightness() for x in range(start, end) for y in range(row.height()))
    title, address = brightest(40, title_end), brightest(title_end + 24, 590)
    assert address > 100 and title > address + 30


def test_a_suggestions_address_keeps_its_gap_from_the_title(fg, qapp):
    """(On a Mac the list measured the title in its smaller font and drew it in the larger one: the address ran into
    the title, "Review Your Gameshttps://taketaketake.com/".)"""
    model, item = QStandardItemModel(), QStandardItem()
    for role, value in ((fg.KIND_ROLE, "history"), (fg.TITLE_ROLE, "MMMMMMMM"), (fg.URL_ROLE, "https://mmmmmmmm.example/")):
        item.setData(value, role)
    model.appendRow(item)
    image = QImage(700, 34, QImage.Format.Format_ARGB32)
    image.fill(QColor(fg.P.PANEL))
    small, large = QFont(qapp.font()), QFont(qapp.font())
    small.setPointSize(8)
    large.setPointSize(16)
    option = QStyleOptionViewItem()
    option.rect, option.fontMetrics = QRect(0, 0, 700, 34), QFontMetrics(small)
    painter = QPainter(image)
    painter.setFont(large)
    fg.SuggestionDelegate(None, lambda: "Google").paint(painter, option, model.index(0, 0))
    painter.end()
    title_end = 40 + QFontMetrics(large).horizontalAdvance("MMMMMMMM")
    gap = QFontMetrics(large).horizontalAdvance(" ")
    background = QColor(fg.P.PANEL).lightness()
    ink = [x for x in range(title_end + 1, title_end + gap - 1) for y in range(34)
           if image.pixelColor(x, y).lightness() > background + 20]
    assert not ink
    assert max(image.pixelColor(x, y).lightness() for x in range(title_end + gap, 690) for y in range(34)) > background + 40


def test_states_show_without_colour(fg, window, qapp):
    """(Colour marked them before. A selected row had the grey of the row under the pointer, a white button with the
    keyboard had a white ring, the password manager's current section had dark words on dark grey, and a link in
    Claude's answer looked like the words round it.)"""
    rows = QListWidget()
    rows.addItems(["one", "two", "three"])
    rows.resize(300, 140)
    rows.show()
    rows.setCurrentRow(0)
    QTest.mouseMove(rows.viewport(), rows.visualItemRect(rows.item(1)).center())
    spin(0.2)
    shot = rows.viewport().grab().toImage()

    def tone(row: int) -> int:
        rect = rows.visualItemRect(rows.item(row))
        return shot.pixelColor(rect.right() - 6, rect.center().y()).lightness()
    assert tone(1) > tone(2) and tone(0) > tone(1) + 12
    rows.close()

    holder = QWidget()
    column = QVBoxLayout(holder)
    plain, primary = fg.make_button("Cancel"), fg.make_button("Apply", primary=True)
    column.addWidget(plain)
    column.addWidget(primary)
    holder.show()
    holder.activateWindow()
    plain.setFocus()
    spin(0.2)
    before = primary.grab().toImage()
    primary.setFocus()
    spin(0.2)
    after = primary.grab().toImage()
    assert primary.hasFocus() and after != before
    assert after.pixelColor(after.width() // 2, 0).lightness() < 190 < after.pixelColor(after.width() // 2, 6).lightness()
    holder.close()

    dialog = fg.AutofillDialog(window)
    dialog.show()
    spin(0.3)
    current = dialog.nav.checkedButton()
    section = dialog.grab(QRect(current.mapTo(dialog, QPoint(0, 0)), current.size())).toImage()
    assert max(section.pixelColor(x, y).lightness() for x in range(section.width()) for y in range(section.height())) > 220
    dialog.close()

    def underlined(label) -> list[bool]:
        marks, block = [], label.findChild(QTextDocument).begin()
        while block.isValid():
            parts = block.begin()
            while not parts.atEnd():
                if parts.fragment().charFormat().isAnchor():
                    marks.append(parts.fragment().charFormat().fontUnderline())
                parts += 1
            block = block.next()
        return marks
    window.toggle_agent_panel(True)
    panel = window.agent_panel
    assert underlined(panel._entry("Text", "It is on [the Example page](https://example.com/) and in these words.")) == [True]
    panel._on_transcript("text-start", "")
    panel._on_transcript("text", "See [this")
    panel._on_transcript("text", " page](https://example.com/) too.")
    assert underlined(panel._open["text"]) == [True]


def test_marks_on_a_page_show_on_white_and_on_black(fg, window, server):
    """(The accent became white: the frame round a tab that Claude controls, the place where a dragged tab opens in
    split view and the loading line did not show on a white page.)"""
    def shows(color: QColor) -> bool:
        return 80 <= color.lightness() <= 190 and spread(color) <= 12

    window.resize(1000, 700)
    window.show()
    tab = window.current_tab()
    server.add("/white", b"<!doctype html><title>white</title><body style='background: #fff'>", "text/html")
    assert load(tab.page, server.url("/white"))
    indicator = fg.AgentIndicator(lambda: None, window)
    indicator.show_on(tab)
    spin(0.3)
    assert shows(tab.grab().toImage().pixelColor(1, tab.height() // 2))
    indicator.clear()
    zone = window.content.drop_zone
    zone.aim("left")
    spin(0.5)
    edge = zone.now().toRect()
    assert shows(zone.grab().toImage().pixelColor(edge.left() + 1, edge.center().y()))
    zone.aim("")
    line = window.content.loading_bar
    line.set_progress(90, True)
    fg.THROBBER.phase, line.shown = 0.0, 90.0  # the light that runs along the line is off it
    drawn = line.grab().toImage()
    assert shows(drawn.pixelColor(2, 0)) and shows(drawn.pixelColor(int(line.width() * 0.85), 0))
    line.set_progress(100, False)


def test_backdrop_glows_around_a_rounded_card(fg, window):
    window.resize(1000, 700)
    window.show()
    spin(0.2)
    backdrop = window.backdrop
    image = window.grab().toImage()
    base = QColor(fg.P.FRAME)
    top = image.pixelColor(500, 6)
    assert abs(top.red() - base.red()) + abs(top.green() - base.green()) + abs(top.blue() - base.blue()) > 20  # a glow
    assert spread(top) <= 8  # grey light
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


def test_claude_the_panels_and_new_tabs_have_the_same_greys(fg, window):
    """(The Claude panel, the VPN and notes panels had greys of their own; a new tab flashed white.)"""
    window.show()
    window.toggle_agent_panel(True)
    assert f"#Panel {{ background: {fg.P.PANEL}" in fg.QApplication.instance().styleSheet()  # VPN, notes, ...
    assert f"#AgentPanel {{ background: {fg.P.TOOLBAR}" in window.agent_panel.styleSheet()
    window.open_new_tab()
    assert window.current_tab().page.backgroundColor() == QColor(fg.P.TOOLBAR)  # before the page paints: no flash


def test_the_loading_spinner_repaints_the_tab_strip_15_times_a_second(fg, qapp):
    """(At 30 a second it took 4-5% of a core for as long as a tab was loading.)"""
    assert fg.THROBBER.timer.interval() == 66
