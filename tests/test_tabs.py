"""Pinned tabs and split view (like Chrome's): ordering, looks, dragging, closing/reopening, the session, and what
the focused side of a split view drives (address bar, find, zoom, extension APIs, full screen); keyboard shortcuts the
page gets first; Backspace in a Slate-like (Discord) editor."""
from __future__ import annotations

import os
import re
import signal
from urllib.parse import quote, unquote

from PyQt6.QtCore import QEvent, QPointF, Qt, QUrl
from PyQt6.QtGui import QInputMethodEvent, QKeyEvent, QMouseEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QTabBar

from helpers import run_js, spin, wait_until

FAKE_EXT = "a" * 32  # an extension id nobody installed: tab_info as an extension without "tabs" sees it


def page(text: str) -> QUrl:
    return QUrl("data:text/html," + quote(f"<!doctype html><title>{text}</title><body><p>{text}</p></body>"))


def shows(tab) -> str:
    """The text of the data: page a tab is on (from its address)."""
    match = re.search(r"<p>(.*?)</p>", unquote(tab.url().toString()))
    return match.group(1) if match else ""


def loaded(window, tab, url: QUrl):
    """Load *url* in *tab* and wait until it shows it."""
    tab.load(url)
    target = url.toString()
    wait_until(lambda: tab.pending is None and not tab.loading and tab.page.url().toString() == target, 20,
               f"{shows(tab) or 'the tab'} to load {unquote(target)[-40:]}")
    return tab


def settled(tab) -> None:
    wait_until(lambda: tab.pending is None and not tab.loading and tab.page.url().scheme() == "data", 20,
               "the tab to load its page")


def open_tabs(window, *texts: str) -> list:
    """The window's first tab plus one per text, all loaded (the first shows texts[0])."""
    tabs = [window.current_tab()] + [window.new_tab(None, background=True) for _ in texts[1:]]
    for tab, text in zip(tabs, texts):
        loaded(window, tab, page(text))
    return tabs


def order(window) -> list:
    return window.tabs()


def mouse(widget, kind: QEvent.Type, x: float, button=Qt.MouseButton.LeftButton, buttons=Qt.MouseButton.LeftButton):
    pos = QPointF(x, widget.height() / 2)
    event = QMouseEvent(kind, pos, widget.mapToGlobal(pos), button, buttons, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(widget, event)


def drag(bar, index: int, to_x: float, steps: int = 12, check=None) -> None:
    """Press on the tab at *index*, move to *to_x* in steps (calling *check* after each), release."""
    start = bar.tabRect(index).center().x()
    mouse(bar, QEvent.Type.MouseButtonPress, start)
    for i in range(1, steps + 1):
        mouse(bar, QEvent.Type.MouseMove, start + (to_x - start) * i / steps, Qt.MouseButton.NoButton)
        QApplication.processEvents()
        if check is not None:
            check()
    mouse(bar, QEvent.Type.MouseButtonRelease, to_x, buttons=Qt.MouseButton.NoButton)
    spin(0.45)  # Qt's drop animation, then the strip's clean-up


class FakeFullScreenRequest:
    def __init__(self, on: bool):
        self.on, self.answer = on, None

    def toggleOn(self) -> bool:
        return self.on

    def accept(self) -> None:
        self.answer = "accepted"

    def reject(self) -> None:
        self.answer = "rejected"


# ══════════════════════════════════════════════════════════════════════════════════════════
#  Pinned tabs
# ══════════════════════════════════════════════════════════════════════════════════════════
def test_pinning_moves_tabs_left_icon_only(window, fg):
    a, b, c, d = open_tabs(window, "a", "b", "c", "d")
    bar = window.tab_bar
    window.set_pinned(c, True)
    assert order(window) == [c, a, b, d] and c.pinned
    window.set_pinned(d, True)  # goes to the end of the pinned group
    assert order(window) == [c, d, a, b]
    spin(0.1)
    for i in (0, 1):  # compact, fixed width, no close button, the title only as a tooltip
        assert bar.tabRect(i).width() == fg.PINNED_TAB_WIDTH
        assert bar.tabButton(i, QTabBar.ButtonPosition.RightSide) is None
        assert bar.label(i).pinned
    assert bar.tabToolTip(0).startswith("c")
    assert bar.tabRect(2).width() > fg.PINNED_TAB_WIDTH and bar.tabButton(2, QTabBar.ButtonPosition.RightSide) is not None
    label = bar.label(0)  # the icon is centred in the tab
    icon_centre = label.mapTo(bar, label.icon_rect().center()).x()
    assert abs(icon_centre - bar.tabRect(0).center().x()) <= 2
    assert window.extensions.bridge.tab_info(FAKE_EXT, c)["pinned"] is True
    assert window.extensions.bridge.tab_info(FAKE_EXT, a)["pinned"] is False

    window.set_pinned(c, False)  # unpinned: first after the pinned tabs, with its close button back
    assert order(window) == [d, c, a, b] and not c.pinned
    spin(0.1)
    assert bar.tabButton(1, QTabBar.ButtonPosition.RightSide) is not None
    assert bar.tabRect(1).width() > fg.PINNED_TAB_WIDTH and not bar.label(1).pinned


def test_new_tabs_go_after_the_pinned_ones(window):
    a, b = open_tabs(window, "a", "b")
    window.set_pinned(b, True)
    assert order(window) == [b, a]
    first = window.new_tab(page("x"), index=0)  # an unpinned tab can't go in front of pinned ones
    assert window.index_of(first) == 1
    window.focus_tab(b)
    window.open_url(page("from pinned 1"), "background", opener=b)
    window.open_url(page("from pinned 2"), "background", opener=b)
    assert order(window)[0] is b  # right of the pinned group, in order
    assert [shows(t) for t in order(window)[1:]] == ["from pinned 1", "from pinned 2", "x", "a"]


def test_closing_a_new_tab_returns_to_the_tab_it_was_opened_from(window):
    a, b, c = open_tabs(window, "a", "b", "c")
    window.focus_tab(a)
    window.act_new_tab.trigger()
    fresh = window.current_tab()
    assert order(window) == [a, b, c, fresh]
    loaded(window, fresh, page("search"))
    window.act_close_tab.trigger()
    wait_until(lambda: window.index_of(fresh) < 0, message="the new tab to close")
    assert window.current_tab() is a
    window.act_new_tab.trigger()
    fresh = window.current_tab()
    window.focus_tab(b)
    window.focus_tab(fresh)
    window.act_close_tab.trigger()
    wait_until(lambda: window.index_of(fresh) < 0, message="the new tab to close")
    assert window.current_tab() is c


def test_tab_menu_pins_and_unpins(window):
    a, b = open_tabs(window, "a", "b")
    menu = window.tab_menu(b)
    actions = {action.text(): action for action in menu.actions()}
    assert "Pin Tab" in actions and actions["Add Tab to New Split View"].isEnabled()
    actions["Pin Tab"].trigger()
    assert b.pinned and order(window) == [b, a]
    menu = window.tab_menu(b)
    actions = {action.text(): action for action in menu.actions()}
    assert "Unpin Tab" in actions
    assert not actions["Add Tab to New Split View"].isEnabled()  # pinned tabs can't be in a split view
    assert actions["Close Other Tabs"].isEnabled()  # (it closes a, never other pinned tabs)
    actions["Unpin Tab"].trigger()
    assert not b.pinned


def test_dragging_never_mixes_pinned_and_other_tabs(window):
    a, b, c, d = open_tabs(window, "a", "b", "c", "d")
    window.set_pinned(a, True)
    window.set_pinned(b, True)
    bar = window.tab_bar
    spin(0.1)
    def apart():  # (all through the drag, not just after it)
        assert [t.pinned for t in order(window)] == [True, True, False, False]

    drag(bar, 0, bar.width() - 5, check=apart)  # a pinned tab dragged far right stays the last pinned one
    assert order(window)[:2] == [b, a] and order(window)[2:] == [c, d]
    drag(bar, 3, 2, check=apart)  # an unpinned tab dragged far left stops right after the pinned ones
    assert order(window) == [b, a, d, c]
    assert [t.pinned for t in order(window)] == [True, True, False, False]


def test_pinned_tabs_close_and_reopen_pinned(window):
    a, b, c = open_tabs(window, "a", "b", "c")
    window.set_pinned(c, True)
    window.set_pinned(b, True)
    window.focus_tab(b)
    assert window.current_tab() is b
    window.act_close_tab.trigger()  # Ctrl+W closes a pinned tab too
    wait_until(lambda: window.index_of(b) < 0, message="the pinned tab to close")
    assert order(window) == [c, a]
    window.reopen_closed_tab()  # comes back pinned, with the pinned tabs
    reopened = order(window)[1]
    assert reopened.pinned and reopened is not a and order(window)[2] is a
    settled(reopened)
    assert shows(reopened) == "b"
    bar = window.tab_bar  # middle-click closes a pinned tab as well
    x = bar.tabRect(0).center().x()
    mouse(bar, QEvent.Type.MouseButtonPress, x, Qt.MouseButton.MiddleButton, Qt.MouseButton.MiddleButton)
    mouse(bar, QEvent.Type.MouseButtonRelease, x, Qt.MouseButton.MiddleButton, Qt.MouseButton.NoButton)
    wait_until(lambda: window.index_of(c) < 0, message="middle-click to close the pinned tab")
    assert order(window) == [reopened, a]


# ══════════════════════════════════════════════════════════════════════════════════════════
#  Split view
# ══════════════════════════════════════════════════════════════════════════════════════════
def test_split_view_shows_both_and_the_focused_side_drives_the_toolbar(window):
    a, b, c = open_tabs(window, "alpha", "beta", "gamma")
    window.focus_tab(a)
    split = window.add_tab_to_split(c)  # the clicked tab joins the current one, next to it in the strip
    assert split is not None and a.split is split and c.split is split
    assert split.tabs == [a, c] and order(window) == [a, c, b]
    assert window.current_tab() is c and window.visible_tabs() == [a, c]
    assert window.stack.currentWidget() is split
    assert window.split_button.isVisible()
    spin(0.3)
    assert a.isVisible() and c.isVisible() and a.view.width() > 100 and c.view.width() > 100
    assert abs(a.view.width() - c.view.width()) < 20
    assert run_js(a.page, "document.body.textContent") == "alpha"  # both live
    assert run_js(c.page, "document.body.textContent") == "gamma"
    assert "gamma" in window.url_bar.text()
    assert window.windowTitle().startswith("gamma")

    window.activateWindow()
    a.view.setFocus()  # clicking into the other side focuses it
    wait_until(lambda: window.current_tab() is a, message="the left side to become current")
    assert "alpha" in window.url_bar.text() and window.windowTitle().startswith("alpha")
    assert window.visible_tabs() == [a, c] and window.stack.currentWidget() is split
    assert split.panes[0].property("focused") and not split.panes[1].property("focused")

    window.focus_tab(b)  # another tab: the split view goes away (but stays a split view)
    assert window.visible_tabs() == [b] and window.stack.currentWidget() is b and not window.split_button.isVisible()
    assert a.split is split
    window.focus_tab(c)  # and comes back with either of its tabs
    assert window.stack.currentWidget() is split and window.visible_tabs() == [a, c]


def test_back_reload_and_navigation_act_on_the_focused_side(window):
    a, b = open_tabs(window, "one", "two")
    window.focus_tab(a)
    window.add_tab_to_split(b)
    loaded(window, b, page("two-next"))
    assert window.back_button.isEnabled()  # b has history; a doesn't
    window.focus_tab(a)
    assert not window.back_button.isEnabled()
    window.focus_tab(b)
    window.act_back.trigger()
    wait_until(lambda: shows(b) == "two", message="b to go back")
    assert shows(a) == "one"
    window._navigate_from_url_bar(page("typed").toString())  # what Enter in the address bar does
    wait_until(lambda: shows(b) == "typed", message="b to navigate")
    assert shows(a) == "one"


def test_reload_and_back_put_the_address_back_in_the_address_bar(window, fg):
    """(Words typed into the address bar by mistake stayed there after a reload.)"""
    tab, = open_tabs(window, "first")
    loaded(window, tab, page("second"))
    window.show()
    bar = window.url_bar
    for act in (window.reload, window.act_back.trigger):
        bar.setFocus()
        wait_until(bar.hasFocus, message="the address bar to take the keyboard")
        QTest.keyClicks(bar, "oops")
        assert bar.isModified() and "oops" in bar.text()
        act()
        assert bar.text() == fg.display_url(tab.url()) and not bar.isModified()
        assert not bar.completer.popup().isVisible()
    wait_until(lambda: shows(tab) == "first", message="the tab to go back")
    assert bar.text() == fg.display_url(tab.url())


def test_dragging_a_tab_onto_the_page_opens_a_split_view(window, fg):
    """(Like cmux: drag a tab down onto a half of the page; an outline glides to show where it will open.)"""
    window.resize(1200, 800)
    window.show()
    a, b, c = open_tabs(window, "a", "b", "c")
    window.focus_tab(a)
    bar, zone, content = window.tab_bar, window.content.drop_zone, window.content

    def at(kind, point, buttons=Qt.MouseButton.LeftButton):
        pos = QPointF(point)
        button = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseMove else Qt.MouseButton.LeftButton
        QApplication.sendEvent(bar, QMouseEvent(kind, pos, bar.mapToGlobal(pos), button, buttons, Qt.KeyboardModifier.NoModifier))
        QApplication.processEvents()

    def glide(frm, to):
        for i in range(1, 9):
            at(QEvent.Type.MouseMove, frm + (to - frm) * (i / 8))

    strip = QPointF(bar.tabRect(2).center())
    right = QPointF(content.mapTo(bar, fg.QPoint(content.width() * 3 // 4, content.height() // 2)))
    left = QPointF(content.mapTo(bar, fg.QPoint(content.width() // 4, content.height() // 2)))
    at(QEvent.Type.MouseButtonPress, strip)
    glide(strip, right)
    spin(0.45)
    assert zone.isVisible() and zone.side == "right" and zone.opacity == 1.0 and zone.now() == zone.target("right")
    assert bar.tabRect(2).contains(strip.toPoint())  # the tab went back to its place in the strip
    glide(right, left)
    spin(0.45)
    assert zone.side == "left" and zone.now() == zone.target("left")
    glide(left, strip)  # back on the strip: the outline fades away
    spin(0.35)
    assert not zone.isVisible()
    glide(strip, right)
    at(QEvent.Type.MouseButtonRelease, right, Qt.MouseButton.NoButton)
    spin(0.5)
    assert c.split is not None and c.split.tabs == [a, c] and window.current_tab() is c
    assert order(window) == [a, c, b] and not zone.isVisible()
    assert window._split_side(c, bar.mapToGlobal(right.toPoint())) == ""  # (already in a split view)


def test_add_split_for_the_current_tab_opens_a_new_tab_beside_it(window, fg):
    a, b = open_tabs(window, "a", "b")
    window.focus_tab(b)
    split = window.add_tab_to_split(b)
    new = window.current_tab()
    assert split.tabs == [b, new] and new not in (a, b) and fg.is_newtab(new.url())
    assert order(window) == [a, b, new]


def test_reverse_and_separate_views(window, fg):
    a, b, c = open_tabs(window, "a", "b", "c")
    window.focus_tab(a)
    split = window.add_tab_to_split(b)
    split.set_ratio(0.3)
    window.reverse_split(split)
    assert split.tabs == [b, a] and order(window) == [b, a, c]
    assert abs(split.ratio - 0.7) < 0.01
    assert window.current_tab() is b and window.visible_tabs() == [b, a]
    menu_texts = [action.text() for action in window.tab_menu(a).actions()]
    assert "Reverse Views" in menu_texts and "Separate Views" in menu_texts
    menu = fg.Menu("", window)
    window._fill_split_menu(menu)  # the split view button's menu
    assert [action.text() for action in menu.actions() if action.text()] == \
        ["Reverse Views", "Separate Views", "Close Left View", "Close Right View"]
    window._update_tab_actions()  # (the macOS menu bar's Window menu)
    assert window.act_split_view.text() == "Separate Views" and window.act_pin_tab.text() == "Pin Tab"
    next(action for action in menu.actions() if action.text() == "Separate Views").trigger()
    assert a.split is None and b.split is None and order(window) == [b, a, c]
    assert window.current_tab() is b and window.visible_tabs() == [b]
    assert window.stack.currentWidget() is b and not window.split_button.isVisible()
    spin(0.2)
    assert b.isVisible() and not a.isVisible()
    window.focus_tab(a)
    assert window.stack.currentWidget() is a and a.isVisible()


def test_closing_one_side_ends_the_split_and_reopening_restores_it(window):
    a, b, c = open_tabs(window, "a", "b", "c")
    window.focus_tab(a)
    window.add_tab_to_split(b)
    a.split.set_ratio(0.35)
    window.focus_tab(a)
    window.close_tab(a)  # the focused side: the other one stays, on its own
    wait_until(lambda: window.index_of(a) < 0, message="the left side to close")
    assert b.split is None and window.current_tab() is b and window.visible_tabs() == [b]
    assert window.stack.currentWidget() is b and b.isVisible()
    window.reopen_closed_tab()
    back = window.current_tab()
    assert back is not b and back.split is b.split and back.split is not None
    assert back.split.tabs == [back, b] and order(window) == [back, b, c]
    assert abs(back.split.ratio - 0.35) < 0.01
    settled(back)
    assert shows(back) == "a"
    window.close_tab(b)  # the other side, not focused
    wait_until(lambda: window.index_of(b) < 0, message="the right side to close")
    assert back.split is None and window.current_tab() is back


def test_pinned_tabs_and_split_views_dont_mix(window):
    a, b, c = open_tabs(window, "a", "b", "c")
    window.set_pinned(a, True)
    toasts = []
    window.toast = lambda text, kind="success": toasts.append(text)
    assert window.add_tab_to_split(a) is None and a.split is None and toasts
    window.focus_tab(a)  # the current tab is pinned: the clicked tab gets a New Tab beside it instead
    split = window.add_tab_to_split(b)
    assert split is not None and b in split.tabs and a not in split.tabs and not any(t.pinned for t in split.tabs)
    window.set_pinned(b, True)  # pinning a tab of a split view ends the split view first
    assert b.pinned and b.split is None and all(t.split is None for t in order(window))
    assert order(window)[:2] == [a, b]


def test_strip_keeps_split_views_together(window):
    t0, t1, t2, t3 = open_tabs(window, "t0", "t1", "t2", "t3")
    window.focus_tab(t1)
    window.add_tab_to_split(t2)
    bar = window.tab_bar
    assert bar.split_pairs() == [(1, 2)]
    spin(0.1)
    def together():
        assert window.index_of(t2) == window.index_of(t1) + 1

    drag(bar, 1, bar.tabRect(3).right() + 30, check=together)  # dragging one half moves both, all the way
    assert order(window) == [t0, t3, t1, t2]
    drag(bar, 3, 2)  # (from the right half too, to the far left)
    assert order(window) == [t1, t2, t0, t3]
    drag(bar, 3, bar.tabRect(0).left() + 5)  # another tab dragged onto the pair goes past it, not between
    assert order(window) in ([t3, t1, t2, t0], [t1, t2, t3, t0])
    assert bar.split_pairs() and t1.split.tabs == [t1, t2]
    # an extension moving one half moves the pair; new tabs never land between the halves
    window.extensions.bridge.api_tabs_move(FAKE_EXT, {"tabIds": [t2.tab_id], "index": 0}, {})
    assert window.index_of(t2) == window.index_of(t1) + 1 and bar.split_pairs()
    middle = window.new_tab(page("middle"), index=window.index_of(t2))
    assert window.index_of(middle) == window.index_of(t2) + 1 and window.index_of(t2) == window.index_of(t1) + 1


def test_new_tabs_from_a_split_view_open_after_it(window):
    a, b, c = open_tabs(window, "a", "b", "c")
    window.focus_tab(a)
    window.add_tab_to_split(b)
    window.open_url(page("child"), "background", opener=a)
    assert order(window)[:2] == [a, b] and shows(order(window)[2]) == "child"
    dup = window.duplicate_tab(a)
    assert dup.split is None and window.index_of(dup) == 2 and dup.uid != a.uid


def test_find_bar_and_zoom_act_on_the_focused_side(window):
    a, b = open_tabs(window, "apple pie", "banana split")
    window.focus_tab(a)
    window.add_tab_to_split(b)
    window.focus_tab(a)
    window.find_bar.open()
    window.find_bar.edit.setText("apple")
    wait_until(lambda: window.find_bar.status.text() == "1 of 1 match", message="the left side's match")
    window.focus_tab(b)  # the find bar stays and searches the side that has the focus
    assert window.find_bar.isVisible()
    wait_until(lambda: window.find_bar.status.text() == "Phrase not found", message="no match on the right")
    window.find_bar.edit.setText("banana")
    wait_until(lambda: window.find_bar.status.text() == "1 of 1 match", message="the right side's match")
    window.find_bar.close_bar()
    window.zoom_in()
    assert b.view.zoomFactor() > 1.05 and abs(a.view.zoomFactor() - 1.0) < 0.001
    assert window.url_bar.zoom_action.isVisible()
    window.focus_tab(a)
    assert not window.url_bar.zoom_action.isVisible()
    window.zoom_out()
    assert a.view.zoomFactor() < 0.95 and b.view.zoomFactor() > 1.05


def test_extensions_see_the_focused_side_as_the_active_tab(window):
    a, b = open_tabs(window, "a", "b")
    window.focus_tab(a)
    window.add_tab_to_split(b)
    bridge = window.extensions.bridge
    active = bridge.api_tabs_query(FAKE_EXT, {"active": True, "currentWindow": True}, {})
    assert [t["id"] for t in active] == [b.tab_id]
    window.focus_tab(a)
    active = bridge.api_tabs_query(FAKE_EXT, {"active": True}, {})
    assert [t["id"] for t in active] == [a.tab_id]
    assert bridge._tab(None, current=True) is a
    bridge.api_tabs_update(FAKE_EXT, {"tabId": b.tab_id, "active": True}, {})  # activating the other side
    assert window.current_tab() is b and window.visible_tabs() == [a, b]
    bridge.api_tabs_update(FAKE_EXT, {"tabId": a.tab_id, "pinned": True}, {})  # pinning via the API ends the split
    assert a.pinned and a.split is None and b.split is None and order(window)[0] is a
    created = bridge.api_tabs_create(FAKE_EXT, {"url": "about:blank", "pinned": True, "active": False}, {})
    assert created["pinned"] is True and window.index_of(next(t for t in window.tabs() if t.tab_id == created["id"])) == 1


def test_only_the_full_screen_side_fills_the_window(window):
    a, b = open_tabs(window, "a", "b")
    window.focus_tab(a)
    split = window.add_tab_to_split(b)
    request = FakeFullScreenRequest(True)
    window._on_fullscreen_request(a, request)  # not the focused side: refused
    assert request.answer == "rejected"
    request = FakeFullScreenRequest(True)
    window._on_fullscreen_request(b, request)
    assert request.answer == "accepted" and window._fullscreen_tab is b
    spin(0.2)
    assert not split.panes[0].isVisible() and split.panes[1].isVisible()
    window._on_fullscreen_request(b, FakeFullScreenRequest(False))
    spin(0.2)
    assert window._fullscreen_tab is None and split.panes[0].isVisible() and split.panes[1].isVisible()
    assert window.tab_strip.isVisible() and window.split_button.isVisible()


def test_divider_ratio_is_kept(window):
    a, b = open_tabs(window, "a", "b")
    window.focus_tab(a)
    split = window.add_tab_to_split(b)
    spin(0.2)
    total = sum(split.splitter.sizes())
    split.splitter.moveSplitter(int(total * 0.25), 1)  # what dragging the divider does
    assert abs(split.ratio - 0.25) < 0.05
    assert window.session_data()["splits"] == [[0, 1, round(split.ratio, 4)]]


# ══════════════════════════════════════════════════════════════════════════════════════════
#  Session
# ══════════════════════════════════════════════════════════════════════════════════════════
def test_pins_and_split_views_survive_a_restart(harness):
    first = harness.window()
    a, b, c, d, e = open_tabs(first, "a", "b", "c", "d", "e")
    first.set_pinned(b, True)
    first.focus_tab(c)
    first.add_tab_to_split(e)
    c.split.set_ratio(0.3)
    first.focus_tab(d)
    first.add_tab_to_split(a)  # (a goes next to d)
    assert [shows(t) for t in order(first)] == ["b", "c", "e", "d", "a"]
    first.close_tab(a)  # the closed tab remembers its split view
    wait_until(lambda: first.index_of(a) < 0, message="a to close")
    first.focus_tab(c)  # the left side of the c|e split view is the current tab
    first.close_now()
    QApplication.processEvents()

    second = harness.window()
    tabs = order(second)
    assert [shows(t) for t in tabs] == ["b", "c", "e", "d"]
    assert [t.pinned for t in tabs] == [True, False, False, False]
    spin(0.1)
    assert second.tab_bar.tabButton(0, QTabBar.ButtonPosition.RightSide) is None and second.tab_bar.label(0).pinned
    current = second.current_tab()
    assert shows(current) == "c" and current.split is not None and current.split.tabs == tabs[1:3]
    assert abs(current.split.ratio - 0.3) < 0.01
    assert second.visible_tabs() == tabs[1:3] and second.stack.currentWidget() is current.split
    wait_until(lambda: all(t.pending is None for t in tabs[1:3]), message="both sides to load")
    assert tabs[0].pending is not None and tabs[3].pending is not None  # the others wait until you open them
    second.focus_tab(tabs[3])
    second.reopen_closed_tab()  # the closed side finds its partner again, after the restart too
    back = second.current_tab()
    assert shows(back) == "a" and back.split is not None and back.split.tabs == [tabs[3], back]


def test_pinned_tabs_come_back_even_without_session_restore(harness, fg):
    first = harness.window()
    a, b, c = open_tabs(first, "a", "b", "c")
    first.set_pinned(c, True)
    first.focus_tab(a)
    first.add_tab_to_split(b)
    first.settings.set("restore_session", False)
    first.close_now()
    QApplication.processEvents()

    second = harness.window()  # like Chrome: the pinned tabs, and a New Tab
    tabs = order(second)
    assert len(tabs) == 2 and tabs[0].pinned and shows(tabs[0]) == "c"
    assert fg.is_newtab(tabs[1].url()) and not tabs[1].pinned and second.current_tab() is tabs[1]
    assert all(t.split is None for t in tabs)


# ══════════════════════════════════════════════════════════════════════════════════════════
#  Keyboard shortcuts: the page first, as in Chrome
# ══════════════════════════════════════════════════════════════════════════════════════════
def box_page(window, script: str):
    """The current tab on a full-page editor (a chat's message box, #box) running *script*, the box focused."""
    html = ("<!doctype html><title>keys</title><p>#general</p>"  # (text shown: Chromium drops input until then)
            f"<div id=box contenteditable style='min-height:300px'></div><script>{script}</script>")
    tab = loaded(window, window.current_tab(), QUrl("data:text/html," + quote(html)))
    tab.view.setFocus()
    run_js(tab.page, "document.getElementById('box').focus()")
    wait_until(lambda: QApplication.focusWidget() is tab.view.focusProxy()
               and run_js(tab.page, "document.hasFocus() && document.activeElement.id") == "box", 10, "the focus")
    return tab


def keys_page(window, handles: bool):
    """A message box that logs its keys; with *handles* it takes every Ctrl/Cmd shortcut itself, as Discord does with
    Cmd+K (Quick Switcher) and Cmd+G (GIFs)."""
    return box_page(window, "window.keys = []; document.addEventListener('keydown', e => {"
                    " if (e.key.length > 1) return; keys.push(e.key.toLowerCase());"
                    f" if ({'true' if handles else 'false'} && (e.ctrlKey || e.metaKey)) e.preventDefault(); }});")


def press(tab, key) -> None:
    QTest.keyClick(tab.view.focusProxy(), key, Qt.KeyboardModifier.ControlModifier)


def page_keys(tab) -> list:
    return run_js(tab.page, "keys.join(',')").split(",")


def test_page_gets_the_shortcuts_it_handles_before_the_browser(window):
    tab = keys_page(window, handles=True)
    opened: list = []
    window.act_focus_url.triggered.connect(lambda *_: opened.append(1))
    press(tab, Qt.Key.Key_K)  # Discord's Quick Switcher: the typing used to go to the address bar
    wait_until(lambda: page_keys(tab) == ["k"], 10, "the page to see Ctrl+K")
    spin(0.4)
    assert opened == [] and not window.url_bar.hasFocus() and QApplication.focusWidget() is tab.view.focusProxy()
    press(tab, Qt.Key.Key_G)
    wait_until(lambda: page_keys(tab) == ["k", "g"], 10, "the page to see Ctrl+G")
    spin(0.4)
    assert not window.find_bar.isVisible() and QApplication.focusWidget() is tab.view.focusProxy()
    count = len(window.tabs())
    press(tab, Qt.Key.Key_T)  # new tab, close tab: the browser's, even on a page that takes every shortcut (as Chrome)
    assert len(window.tabs()) == count + 1 and window.current_tab() is not tab and page_keys(tab) == ["k", "g"]
    window.focus_tab(tab)
    tab.view.setFocus()
    wait_until(lambda: QApplication.focusWidget() is tab.view.focusProxy(), 10, "the page's focus again")
    press(tab, Qt.Key.Key_W)
    wait_until(lambda: tab not in window.tabs(), 10, "Ctrl+W to close the tab")
    assert len(window.tabs()) == count
    # (a new tab's page gets them first before its first load finished, too, and its input is noted from the start)
    fresh, finished = window.new_tab(None), []
    fresh.page.loadFinished.connect(finished.append)
    fresh.load(page("fresh"))
    override = QKeyEvent(QEvent.Type.ShortcutOverride, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier)
    override.ignore()
    assert fresh.view.focusProxy() is not None and finished == [] and fresh.user_input_at == 0
    QApplication.sendEvent(fresh.view.focusProxy(), override)
    QApplication.sendEvent(fresh.view.focusProxy(), QInputMethodEvent())
    assert override.isAccepted() and fresh.user_input_at > 0


def test_shortcuts_the_page_leaves_alone_still_run_once(window):
    tab = keys_page(window, handles=False)
    opened: list = []
    window.act_focus_url.triggered.connect(lambda *_: opened.append(1))
    press(tab, Qt.Key.Key_K)  # the page sees it first, then Qt WebEngine hands it back unhandled: the action runs
    wait_until(lambda: window.url_bar.hasFocus(), 10, "Ctrl+K to focus the address bar")
    spin(0.4)
    assert page_keys(tab) == ["k"] and opened == [1]
    tab.view.setFocus()
    wait_until(lambda: QApplication.focusWidget() is tab.view.focusProxy(), 10, "the page's focus again")
    press(tab, Qt.Key.Key_F)
    wait_until(lambda: window.find_bar.isVisible(), 10, "Ctrl+F to open the find bar")
    assert page_keys(tab) == ["k", "f"]


def test_a_crashed_tab_runs_the_browser_shortcuts_at_once(window, server):
    """A crashed tab has no page widget: no page to give Ctrl+L / Ctrl+F to first (they did nothing at all)."""
    server.add("/crashing", b"<!doctype html><title>Crashing</title><p>gone soon</p>", "text/html; charset=utf-8")
    tab = window.new_tab(None)  # (a site of its own: its own renderer)
    assert loaded(window, tab, QUrl(server.url("/crashing")))
    os.kill(tab.page.renderProcessPid(), signal.SIGKILL)
    wait_until(lambda: tab.crashed and tab.view.focusProxy() is None, 15, "the tab to crash")
    window.focus_tab(tab)
    tab.view.setFocus()
    wait_until(lambda: QApplication.focusWidget() is tab.view, 10, "the crashed tab's focus")
    QTest.keyClick(tab.view, Qt.Key.Key_L, Qt.KeyboardModifier.ControlModifier)
    wait_until(lambda: window.url_bar.hasFocus(), 10, "Ctrl+L to focus the address bar")
    tab.view.setFocus()
    QTest.keyClick(tab.view, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
    wait_until(lambda: window.find_bar.isVisible(), 10, "Ctrl+F to open the find bar")


def test_browser_shortcuts_are_not_typing(window):
    """Ctrl+F, Ctrl+L... reach the page first now, but they aren't typing: Memory Saver may still free the tab."""
    tab = keys_page(window, handles=False)
    spin(0.3)
    assert not tab.typed
    press(tab, Qt.Key.Key_F)
    wait_until(lambda: window.find_bar.isVisible(), 10, "Ctrl+F to open the find bar")
    assert page_keys(tab) == ["f"] and not tab.typed


# Backspace: Blink's own DeleteBackward, which fires beforeinput (Slate, Discord's editor, learns deletions from it)
SLATE = ("window.types = []; window.model = ''; const box = document.getElementById('box');"  # (like Slate: the
         "box.addEventListener('beforeinput', e => { types.push(e.inputType); e.preventDefault();"  # model is sent)
         " if (e.inputType == 'insertText') model += e.data;"
         " else if (e.inputType == 'deleteContentBackward') model = model.slice(0, -1);"
         " box.textContent = model; getSelection().collapse(box, box.childNodes.length); });")


def test_backspace_skips_qt_webengines_backward_delete_command(window):
    """macOS: Qt WebEngine stored Backspace's ShortcutOverride as its "BackwardDelete" edit command, which deletes with
    no beforeinput: Discord showed the text deleted, but its model kept it and sent it. Tab.eventFilter takes it."""
    tab = loaded(window, window.current_tab(), page("backspace"))
    proxy = tab.view.focusProxy()
    for mods in (Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.KeypadModifier):
        override = QKeyEvent(QEvent.Type.ShortcutOverride, Qt.Key.Key_Backspace, mods)
        override.ignore()
        QApplication.sendEvent(proxy, override)
        assert override.isAccepted()
        assert tab.eventFilter(proxy, QKeyEvent(QEvent.Type.ShortcutOverride, Qt.Key.Key_Backspace, mods)) is True
    mod = Qt.KeyboardModifier  # (Shift: Blink's DeleteBackward anyway; Meta+H, Control+H on a Mac: Blink has none)
    for key, mods in ((Qt.Key.Key_Backspace, mod.ShiftModifier), (Qt.Key.Key_Backspace, mod.AltModifier),
                      (Qt.Key.Key_Backspace, mod.ControlModifier), (Qt.Key.Key_H, mod.MetaModifier)):
        assert tab.eventFilter(proxy, QKeyEvent(QEvent.Type.ShortcutOverride, key, mods)) is False
    key_press = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Backspace, Qt.KeyboardModifier.NoModifier)
    assert tab.eventFilter(proxy, key_press) is False  # (the key itself goes on to the page)


def test_backspace_override_in_pop_ups_too(fg, window, server):
    """window.open pop-ups (sign-in windows) and extension pop-ups are plain web views: the same rule for Backspace."""
    server.add("/opener", b"<!doctype html><title>Opener</title><p>opener</p>", "text/html; charset=utf-8")
    server.add("/popped", b"<!doctype html><title>Popped</title><div contenteditable>x</div>", "text/html; charset=utf-8")
    tab = loaded(window, window.current_tab(), QUrl(server.url("/opener")))
    run_js(tab.page, f"window.open({server.url('/popped')!r}, 'p', 'width=400,height=300') && 1")
    popup = wait_until(lambda: next(iter(window.popups), None), 10, "the pop-up window")
    wait_until(lambda: popup.view.focusProxy() is not None and "/popped" in popup.view.url().toString(), 10, "its page")
    assert isinstance(popup.view, fg.PageView)
    override = QKeyEvent(QEvent.Type.ShortcutOverride, Qt.Key.Key_Backspace, Qt.KeyboardModifier.NoModifier)
    override.ignore()
    QApplication.sendEvent(popup.view.focusProxy(), override)
    assert override.isAccepted()
    popup.close()


def test_backspace_deletes_from_a_slate_like_editors_model(window):
    """(On Linux Qt WebEngine never stored "BackwardDelete": this passes without the fix too. It shows that taking the
    override leaves deletion, a held Backspace and Shift+Backspace working; the test above guards the fix itself.)"""
    tab = box_page(window, SLATE)
    proxy = tab.view.focusProxy()

    def state() -> list:
        return run_js(tab.page, "[box.textContent, model, types.filter(t => t == 'deleteContentBackward').length]")

    QTest.keyClicks(proxy, "hello")
    wait_until(lambda: state() == ["hello", "hello", 0], 10, "'hello' in the box and the model")
    QTest.keyClick(proxy, Qt.Key.Key_Backspace)
    QTest.keyClick(proxy, Qt.Key.Key_Backspace)
    wait_until(lambda: state() == ["hel", "hel", 2], 10, "two Backspaces to delete from the model too")
    QTest.keyClicks(proxy, "lo world")
    wait_until(lambda: state()[:2] == ["hello world"] * 2, 10, "'hello world'")
    none = Qt.KeyboardModifier.NoModifier  # held: a press, autorepeat presses (as macOS sends them), a release
    for repeat in (False, True, True, True):  # (the focus object's ShortcutOverride first, as from the window)
        QTest.simulateEvent(proxy, True, Qt.Key.Key_Backspace.value, none, "", repeat)
        spin(0.03)
    QTest.simulateEvent(proxy, False, Qt.Key.Key_Backspace.value, none, "", False)
    wait_until(lambda: state() == ["hello w", "hello w", 6], 10, "a held Backspace to delete from the model")
    QTest.keyClick(proxy, Qt.Key.Key_Backspace, Qt.KeyboardModifier.ShiftModifier)
    wait_until(lambda: state() == ["hello ", "hello ", 7], 10, "Shift+Backspace to delete from the model")
    assert run_js(tab.page, "types.filter(t => t != 'insertText' && t != 'deleteContentBackward').length") == 0
