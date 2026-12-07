"""Full screen: Chrome's "Always Show Toolbar in Full Screen" (View menu), and a window that closes or restarts while
it is in full screen."""
from __future__ import annotations

import json

from PyQt6 import sip
from PyQt6.QtCore import QPoint

from helpers import wait_until


def test_the_toolbar_hides_in_full_screen_when_the_view_menu_says_so(window, fg, monkeypatch):
    """Chrome's two View menu items. With the second one off, full screen hides the tabs, the address bar and the
    bookmarks bar; the pointer at the top edge of the screen and a jump to the address bar bring them back."""
    assert window.act_bookmarks_bar.text() == "Always Show Bookmarks Bar" and window.act_bookmarks_bar.isChecked()
    assert window.act_toolbar.text() == "Always Show Toolbar in Full Screen" and window.act_toolbar.isChecked()
    assert window.act_toolbar.shortcut().isEmpty()
    if fg.IS_MAC:
        view = next(m for m in window.mac_menubar.actions() if m.text() == "View").menu().actions()
        assert view[:2] == [window.act_bookmarks_bar, window.act_toolbar]
    window.bookmarks.add_bookmark("Example", "https://example.com/", "toolbar")
    chrome = (window.tab_strip, window.nav_bar, window.bookmarks_bar, window.separator)
    hidden = lambda: [w.isHidden() for w in chrome]
    window.toggle_fullscreen()
    assert window.isFullScreen() and not any(hidden())

    window.act_toolbar.trigger()
    assert window.settings.get("fullscreen_toolbar") is False and all(hidden())

    pointer = [QPoint(300, 0)]
    monkeypatch.setattr(fg.QCursor, "pos", staticmethod(lambda: window.mapToGlobal(pointer[0])))
    window._watch_toolbar()
    assert not any(hidden())
    pointer[0] = QPoint(300, window.content.y() + 4)
    window._watch_toolbar()
    assert not any(hidden())
    pointer[0] = QPoint(300, window.content.y() + 200)
    window._watch_toolbar()
    assert all(hidden())

    window.focus_url_bar()
    wait_until(lambda: window.url_bar.hasFocus(), 10, "the address bar to take the keyboard")
    window._watch_toolbar()
    assert not any(hidden())
    window.current_tab().view.setFocus()
    wait_until(lambda: not window.url_bar.hasFocus(), 10, "the page to take the keyboard")
    window._watch_toolbar()
    assert all(hidden())

    window._fullscreen_tab = window.current_tab()
    pointer[0] = QPoint(300, 0)
    window._watch_toolbar()
    window._fullscreen_tab = None
    assert all(hidden())

    window.toggle_fullscreen()
    assert not window.isFullScreen() and not any(hidden()) and not window._toolbar_watch.isActive()
    window.toggle_fullscreen()
    assert all(hidden())
    window.act_toolbar.trigger()
    assert window.settings.get("fullscreen_toolbar") is True and not any(hidden())


def test_a_window_in_full_screen_leaves_it_before_it_closes_and_comes_back_in_it(harness, fg):
    """A process that ended or restarted inside a full-screen Space left a dead black "Fullscreen" Space in Mission
    Control (the restart after a VPN change did): the window leaves full screen first, closes after that, and the
    restart request holds. The next window opens in full screen again. Ctrl+C and a closed terminal (close_unasked)
    take the same way, and a second request during the wait (Cmd+Q twice) waits with the first; only the end of
    main() (close_now), with no event loop left, closes at once."""
    first = harness.window()
    session = first.session_path
    first.toggle_fullscreen()
    first.restart_browser()
    assert not first.isFullScreen() and not first._closing and first.restart_request["requested"]
    wait_until(lambda: sip.isdeleted(first) or first._closing, 10, "the window to close")
    assert json.loads(session.read_text())["fullscreen"] is True

    second = harness.window()
    assert second.isFullScreen()
    second.toggle_fullscreen()
    assert second.close() and second._closing
    assert json.loads(session.read_text())["fullscreen"] is False
    wait_until(lambda: sip.isdeleted(second), 10, "the window to go")

    third = harness.window()
    assert not third.isFullScreen()
    third.toggle_fullscreen()
    third.close_unasked()
    assert not third.isFullScreen() and not third._closing
    assert not third.close() and not third._closing
    wait_until(lambda: sip.isdeleted(third) or third._closing, 10, "the window to close")
    assert json.loads(session.read_text())["fullscreen"] is True

    last = harness.window()
    assert last.isFullScreen()
    last.close_now()
    assert last._closing
