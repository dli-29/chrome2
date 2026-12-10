"""The downloads panel: Chrome's bubble under a toolbar button that is always there. It opens when a download starts
and stays until a click somewhere else, it lists the latest downloads of earlier sessions too, and a finished file
drags out of it onto a page."""
from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from PyQt6 import sip
from PyQt6.QtCore import QEvent, QPoint, QPointF, Qt, QUrl
from PyQt6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent, QMouseEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QLabel

from helpers import load, spin, wait_until

LEFT, NO_KEYS = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
DROP_PAGE = b"""<!doctype html><title>waiting</title><body style="margin:0;height:100vh"><script>
document.addEventListener('dragover', (e) => e.preventDefault());
document.addEventListener('drop', (e) => { e.preventDefault(); const f = e.dataTransfer.files[0];
  f.text().then((t) => { document.title = f.name + '=' + t; }); });
</script>drop a file here</body>"""


@pytest.fixture
def slow():
    """A server that sends the first half of a 200 000 byte file and keeps the rest until slow.gate is set."""
    gate = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args) -> None:
            pass

        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", "200000")
            self.end_headers()
            try:
                self.wfile.write(b"a" * 100000)
                self.wfile.flush()
                gate.wait(30)
                self.wfile.write(b"b" * 100000)
            except OSError:
                pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    httpd.gate = gate
    yield httpd
    gate.set()
    httpd.shutdown()
    httpd.server_close()


def download(window, server, name: str, body: bytes = b"hello"):
    """Download *name* from the test server into the window's download folder; the finished item."""
    server.add(f"/files/{name}", body)
    before = window.downloads[-1:]
    window.current_tab().load(QUrl(server.url(f"/files/{name}")))
    wait_until(lambda: window.downloads[-1:] != before and window.downloads[-1].state == window.downloads[-1].D.DownloadCompleted,
               20, f"{name} to download")
    return window.downloads[-1]


def open_panel(window):
    wait_until(lambda: window._downloads_panel() is not None, 10, "the downloads panel to open")
    return window._downloads_panel()


def rows(panel) -> list:
    return [panel.rows.itemAt(i).widget() for i in range(panel.rows.count())]


def names(panel) -> list[str]:
    """The file names of the rows, top to bottom. Every row, and the buttons under them, must be in view."""
    inside = panel.rect().adjusted(0, 0, 0, -8)
    assert all(w.isVisible() and w.height() >= 40 and inside.contains(w.geometry()) for w in rows(panel))
    assert inside.contains(panel.clear.geometry()) and panel.clear.height() >= 20
    return [row.name.text() for row in rows(panel)]


def drag_gesture(row, leave: bool = True) -> None:
    """Press on the row and move the pointer out of the panel, as a hand does; with *leave* off, 40 px inside it."""
    start = QPoint(80, 12)
    QTest.mousePress(row, LEFT, NO_KEYS, start)
    end = QPointF(row.mapFrom(row.parentWidget(), QPoint(-40, 80)) if leave else start + QPoint(40, 40))
    QApplication.sendEvent(row, QMouseEvent(QEvent.Type.MouseMove, end, QPointF(row.mapToGlobal(end.toPoint())),
                                            Qt.MouseButton.NoButton, LEFT, NO_KEYS))


def test_the_button_is_always_there_and_the_panel_stays_until_a_click_somewhere_else(window, server, tmp_path, monkeypatch, fg):
    """The old panel was a pop-up window: it went away when the keyboard focus moved, and its button showed only
    after the first download. Now the button is in the toolbar from the start, a download opens the panel under it
    without a move of the keyboard, a later download adds its row, and only a click outside the panel closes it."""
    window.settings.set("download_dir", str(tmp_path))
    opened: list[str] = []
    monkeypatch.setattr(fg.QDesktopServices, "openUrl", staticmethod(lambda url: opened.append(url.toLocalFile()) or True))
    button = window.download_button
    assert button.isVisible() and not window.downloads and window._downloads_panel() is None

    QTest.mouseClick(button, LEFT)
    panel = open_panel(window)
    assert [w.text() for w in rows(panel)] == ["No downloads yet."] and not panel.clear.isEnabled() and panel.hasFocus()
    QTest.mouseClick(button, LEFT)
    assert window._downloads_panel() is None and panel.leaving

    window.focus_url_bar()
    wait_until(lambda: window.url_bar.hasFocus(), 10, "the address bar to take the keyboard")
    first = download(window, server, "report.pdf", b"%PDF-1.4 report")
    panel = open_panel(window)
    assert first.path == tmp_path / "report.pdf" and first.path.read_bytes() == b"%PDF-1.4 report"
    assert panel.parentWidget() is window and not panel.isWindow() and window.url_bar.hasFocus()
    assert names(panel) == ["report.pdf"] and rows(panel)[0].status.text() == "Completed — 15 B"
    corner = button.mapTo(window, QPoint(button.width(), button.height()))
    wait_until(lambda: panel.pos() == QPoint(corner.x() - panel.width(), corner.y() + 4), 10, "the panel to sit under its button")
    assert corner.x() > window.width() // 2 and corner.y() < 120

    spin(1.0)
    download(window, server, "photo.png", b"png")
    spin(0.4)
    assert window._downloads_panel() is panel and panel.isVisible() and names(panel) == ["photo.png", "report.pdf"]
    assert panel.clear.isEnabled() and not button.attention

    QTest.mouseClick(panel, LEFT, NO_KEYS, QPoint(60, 16))
    QTest.mouseClick(rows(panel)[0].action, LEFT)
    assert window._downloads_panel() is panel and opened == [str(tmp_path)]
    opened.clear()

    QTest.mouseClick(panel.clear, LEFT)
    assert window._downloads_panel() is panel and [w.text() for w in rows(panel)] == ["No downloads yet."]
    assert not window.downloads and button.isVisible() and (tmp_path / "photo.png").exists()

    download(window, server, "notes.txt", b"notes")
    spin(0.4)
    assert names(panel) == ["notes.txt"]
    QTest.mouseClick(window.current_tab().view.focusProxy(), LEFT, NO_KEYS, QPoint(60, 200))
    assert window._downloads_panel() is None and panel.leaving
    wait_until(lambda: sip.isdeleted(panel), 10, "the closed panel to go")

    button.progress = 0.5
    window._update_download_button()
    assert button.attention and button.progress < 0
    QTest.mouseClick(button, LEFT)
    panel = open_panel(window)
    assert not button.attention
    button.progress = 0.5
    window._update_download_button()
    assert not button.attention
    QTest.mouseClick(rows(panel)[0], LEFT, NO_KEYS, QPoint(80, 12))
    assert opened == [str(tmp_path / "notes.txt")] and window._downloads_panel() is None


def test_a_finished_download_drags_out_of_the_panel_onto_a_page(window, server, tmp_path, monkeypatch, fg):
    """A drag of a finished row carries the file itself, so a page's upload area reads it. The panel hides while the
    file is dragged (the page under it can take the drop), closes after a drop that Qt reports and comes back after
    one that it does not (a drop nowhere; on a Mac a drop in another app too). A file that is gone and a download
    that failed do not drag."""
    window.settings.set("download_dir", str(tmp_path))
    opened: list[str] = []
    monkeypatch.setattr(fg.QDesktopServices, "openUrl", staticmethod(lambda url: opened.append(url.toLocalFile()) or True))
    server.add("/drop", DROP_PAGE, "text/html; charset=utf-8")
    tab = window.current_tab()
    assert load(tab.page, server.url("/drop"))
    item = download(window, server, "letter.txt", b"dear page")
    panel = open_panel(window)
    row = rows(panel)[0]
    assert "Drag it onto a page" in row.toolTip() and not row.picture.pixmap().isNull()
    seen: list[tuple] = []

    def drop_on_the_page(drag, actions):
        seen.append((panel.isVisible(), actions, [u.toLocalFile() for u in drag.mimeData().urls()],
                     drag.pixmap().isNull(), drag.parent() is window))
        target, at = tab.view.focusProxy(), QPoint(200, 200)
        how = (Qt.DropAction.CopyAction, drag.mimeData(), LEFT, NO_KEYS)
        QApplication.sendEvent(target, QDragEnterEvent(at, *how))
        spin(0.2)
        QApplication.sendEvent(target, QDragMoveEvent(at, *how))
        spin(0.2)
        drop = QDropEvent(QPointF(at), *how)
        QApplication.sendEvent(target, drop)
        return drop.dropAction() if drop.isAccepted() else Qt.DropAction.IgnoreAction

    monkeypatch.setattr(fg.QDrag, "exec", lambda drag, actions: Qt.DropAction.IgnoreAction)
    drag_gesture(row)
    assert window._downloads_panel() is panel and panel.isVisible()
    QTest.mouseRelease(row, LEFT, NO_KEYS, QPoint(120, 52))
    assert not opened and window._downloads_panel() is panel

    monkeypatch.setattr(fg.QDrag, "exec", drop_on_the_page)
    drag_gesture(row)
    assert seen == [(False, Qt.DropAction.CopyAction, [str(item.path)], False, True)]
    wait_until(lambda: tab.page.title() == "letter.txt=dear page", 10, "the page to read the dropped file")
    assert window._downloads_panel() is None and (sip.isdeleted(panel) or not panel.isVisible()) and not opened

    window.show_downloads(toggle=True)
    panel = open_panel(window)
    row = rows(panel)[0]
    item.path.unlink()
    drag_gesture(row)
    item.path.write_bytes(b"back")
    item.state = item.D.DownloadInterrupted
    drag_gesture(row)
    assert len(seen) == 1 and panel.isVisible()


def test_finished_downloads_come_back_in_the_next_session(harness, server, tmp_path, monkeypatch, fg):
    """The list was one session's. Now the files of the latest finished downloads are kept in the settings: the next
    window lists the ones that are still there, and takes the others out of the settings (the name of a deleted file
    stayed there, where Clear List could not get to it). Clear List and cleared history empty the list (the files
    stay)."""
    monkeypatch.setattr(fg, "RECENT_DOWNLOADS", 3)
    first = harness.window()
    first.settings.set("download_dir", str(tmp_path))
    for name in ("one.txt", "two.txt", "three.txt", "four.txt"):
        download(first, server, name, name.encode())
    kept = [str(tmp_path / name) for name in ("two.txt", "three.txt", "four.txt")]
    assert first.settings.get("recent_downloads") == kept
    assert names(open_panel(first)) == ["four.txt", "three.txt", "two.txt"]
    (tmp_path / "three.txt").unlink()
    first.close()
    wait_until(lambda: sip.isdeleted(first) or first._closing, 10, "the first window to close")

    second = harness.window()
    assert [i.path.name for i in second.downloads] == ["two.txt", "four.txt"]
    assert second.settings.get("recent_downloads") == [str(tmp_path / "two.txt"), str(tmp_path / "four.txt")]
    assert all(i.request is None and not i.active and i.fraction() == 1.0 for i in second.downloads)
    assert second.download_button.isVisible() and second._downloads_panel() is None
    second.show_downloads(toggle=True)
    panel = open_panel(second)
    assert names(panel) == ["four.txt", "two.txt"] and rows(panel)[0].status.text() == "Completed — 8 B"
    assert rows(panel)[0].action.toolTip() == "Show in folder"
    download(second, server, "five.txt", b"five")
    spin(0.4)
    assert names(panel) == ["five.txt", "four.txt", "two.txt"]
    assert second.settings.get("recent_downloads") == [str(tmp_path / n) for n in ("two.txt", "four.txt", "five.txt")]

    second.clear_history_traces()
    assert second.settings.get("recent_downloads") == [] and not second.downloads
    assert [w.text() for w in rows(panel)] == ["No downloads yet."] and isinstance(rows(panel)[0], QLabel)
    assert (tmp_path / "five.txt").exists() and second.download_button.isVisible()
    second.settings.set("recent_downloads", [str(tmp_path / "five.txt"), 7, str(tmp_path / "missing.txt")])
    second.close()
    wait_until(lambda: sip.isdeleted(second) or second._closing, 10, "the second window to close")
    assert [i.path.name for i in harness.window().downloads] == ["five.txt"]


def test_a_download_in_full_screen_brings_the_hidden_toolbar_with_the_panel(window, server, tmp_path, monkeypatch, fg):
    """With "Always Show Toolbar in Full Screen" off, the button is hidden with the toolbar. A download shows the
    toolbar and the panel under its button (as Chrome does), and the toolbar stays for as long as the panel is open."""
    window.settings.set("download_dir", str(tmp_path))
    window.toggle_fullscreen()
    window.act_toolbar.trigger()
    monkeypatch.setattr(fg.QCursor, "pos", staticmethod(lambda: window.mapToGlobal(QPoint(300, 400))))
    window._watch_toolbar()
    assert window.isFullScreen() and window.nav_bar.isHidden()

    download(window, server, "movie.mp4", b"frames")
    panel = open_panel(window)
    assert not window.nav_bar.isHidden() and window.download_button.isVisible()
    window._watch_toolbar()
    assert not window.nav_bar.isHidden()
    button = window.download_button
    wait_until(lambda: panel.pos() == button.mapTo(window, QPoint(button.width() - panel.width(), button.height() + 4)),
               10, "the panel to sit under its button")

    QTest.mouseClick(window.current_tab().view.focusProxy(), LEFT, NO_KEYS, QPoint(60, 200))
    assert window._downloads_panel() is None
    window._watch_toolbar()
    assert window.nav_bar.isHidden()


def test_a_running_download_shows_in_the_panel_with_its_progress_and_cancel(window, slow, tmp_path, monkeypatch, fg):
    """The panel opens while the file still comes in: the row has the progress bar and Cancel, and the button shows
    the progress. The row keeps its height when the bar goes, so the panel never has to grow or shrink under the
    pointer. Only a finished file is kept for the next session, and only a finished file drags. Clear List was
    set only when the panel made its rows: it stayed off after the download that opened the panel was complete."""
    window.settings.set("download_dir", str(tmp_path))
    drags: list = []
    monkeypatch.setattr(fg.QDrag, "exec", lambda drag, actions: drags.append(drag) or Qt.DropAction.IgnoreAction)
    address, button = QUrl(f"http://127.0.0.1:{slow.server_address[1]}/big.bin"), window.download_button
    window.current_tab().load(address)
    panel = open_panel(window)
    item = window.downloads[-1]
    wait_until(lambda: item.received > 0 and item.total == 200000, 20, "the first half of the file")
    row = rows(panel)[0]
    assert item.active and names(panel) == ["big.bin"] and row.bar.isVisible() and 0 < row.bar.value() < 1000
    assert row.action.toolTip() == "Cancel download" and not row.toolTip() and 0 < button.progress < 1
    assert window.settings.get("recent_downloads") == [] and not panel.clear.isEnabled()
    drag_gesture(row)
    QTest.mouseRelease(row, LEFT, NO_KEYS, QPoint(120, 52))
    height = row.height()
    assert not drags and window._downloads_panel() is panel

    slow.gate.set()
    wait_until(lambda: item.state == item.D.DownloadCompleted, 20, "the rest of the file")
    assert (tmp_path / "big.bin").stat().st_size == 200000 and row.status.text() == "Completed — 195.3 KB"
    assert not row.bar.isVisible() and row.height() == height and names(panel) == ["big.bin"]
    assert row.action.toolTip() == "Show in folder" and "Drag it" in row.toolTip()
    assert button.progress < 0 and not button.attention and panel.clear.isEnabled()
    assert window.settings.get("recent_downloads") == [str(tmp_path / "big.bin")]

    slow.gate.clear()
    window.current_tab().load(address)
    wait_until(lambda: len(window.downloads) == 2 and window.downloads[-1].received > 0, 20, "the second download")
    wait_until(lambda: len(rows(panel)) == 2, 10, "the second row")
    second, row = window.downloads[-1], rows(panel)[0]
    assert names(panel) == ["big (1).bin", "big.bin"] and second.active
    QTest.mouseClick(row.action, LEFT)
    wait_until(lambda: second.state == second.D.DownloadCancelled, 10, "the download to stop")
    assert row.status.text() == "Canceled" and row.action.toolTip() == "Retry" and not row.bar.isVisible()
    drag_gesture(row)
    assert not drags and window.settings.get("recent_downloads") == [str(tmp_path / "big.bin")]


def test_a_short_window_shows_the_latest_downloads_that_fit(window, server, tmp_path):
    """Eight rows are taller than a short window: the lower rows and the two buttons went under the window's edge,
    where no pointer gets to them. The panel now keeps the latest rows that fit, and all of them in a tall window."""
    window.settings.set("download_dir", str(tmp_path))
    window.resize(1000, 380)
    spin(0.2)
    for number in range(6):
        download(window, server, f"file{number}.txt")
    panel = open_panel(window)
    spin(0.4)
    shown = names(panel)
    assert 1 <= len(shown) < 6 and shown == [f"file{number}.txt" for number in range(5, 5 - len(shown), -1)]
    assert window.rect().contains(panel.geometry()) and len(window.downloads) == 6

    window.resize(1000, 900)
    spin(0.2)
    window.show_downloads()
    assert names(panel) == [f"file{number}.txt" for number in range(5, -1, -1)]


def test_the_keyboard_goes_back_to_the_page_when_the_panel_goes(window, server, tmp_path, monkeypatch, fg):
    """A panel that its button opened holds the keyboard. Hidden for a drag, it gave the keyboard to the address bar,
    which selects the whole address: the next key replaced it, and Return loaded the page again. Closed, it gave the
    keyboard to no widget, and the page got no key until a click."""
    window.settings.set("download_dir", str(tmp_path))
    tab = window.current_tab()
    server.add("/keyboard", b"<!doctype html><title>page</title><input autofocus>", "text/html")
    assert load(tab.page, server.url("/keyboard"))
    download(window, server, "letter.txt")
    open_panel(window)
    window.show_downloads(toggle=True)
    wait_until(lambda: window._downloads_panel() is None, 10, "the panel that the download opened to close")
    window.activateWindow()
    tab.view.setFocus()
    page_widgets = (tab.view, tab.view.focusProxy())
    assert QApplication.focusWidget() in page_widgets

    window.show_downloads(toggle=True)
    panel = open_panel(window)
    assert QApplication.focusWidget() is panel
    during: list = []
    monkeypatch.setattr(fg.QDrag, "exec", lambda drag, actions: during.append(QApplication.focusWidget()) or Qt.DropAction.CopyAction)
    drag_gesture(rows(panel)[0])
    wait_until(lambda: sip.isdeleted(panel) or not panel.isVisible(), 10, "the panel to close after the drop")
    assert during[0] in page_widgets and QApplication.focusWidget() in page_widgets
    assert not window.url_bar.hasFocus() and not window.url_bar.selectedText()

    window.show_downloads(toggle=True)
    panel = open_panel(window)
    assert QApplication.focusWidget() is panel
    QTest.keyClick(panel, Qt.Key.Key_Escape)
    wait_until(lambda: window._downloads_panel() is None, 10, "Escape to close the panel")
    assert QApplication.focusWidget() in page_widgets


def test_a_click_that_claude_makes_in_the_page_leaves_the_panel_open(window, server, tmp_path, fg):
    """Claude's clicks go to the page with sendEvent. The panel took each one for a click somewhere else and closed,
    though the owner clicked nowhere. The owner's click in the same place still closes it."""
    window.settings.set("download_dir", str(tmp_path))
    download(window, server, "letter.txt")
    panel, tab = open_panel(window), window.current_tab()
    target = fg.AgentBrowser._input_target(tab)
    at = QPoint(40, target.height() - 40)
    assert not panel.geometry().contains(target.mapTo(window, at))
    press = QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(at), QPointF(target.mapToGlobal(at)), LEFT, LEFT, NO_KEYS)
    fg.AgentBrowser._send(tab, target, press)
    spin(0.3)
    assert window._downloads_panel() is panel and not panel.leaving

    QTest.mouseClick(target, LEFT, NO_KEYS, at)
    wait_until(lambda: window._downloads_panel() is None, 10, "the owner's click to close the panel")


def test_a_click_that_moves_inside_the_panel_opens_the_file_and_drags_nothing(window, server, tmp_path, monkeypatch, fg):
    """The drag started after the usual few pixels, and the panel hides for a drag: a click with a small move, or a
    drag let go at once, dropped the file on the page under the panel, which could read it. The drag now starts when
    the pointer leaves the panel, and a release inside it is a click."""
    window.settings.set("download_dir", str(tmp_path))
    opened: list[str] = []
    drags: list = []
    monkeypatch.setattr(fg.QDesktopServices, "openUrl", staticmethod(lambda url: opened.append(url.toLocalFile()) or True))
    monkeypatch.setattr(fg.QDrag, "exec", lambda drag, actions: drags.append(drag) or Qt.DropAction.CopyAction)
    download(window, server, "statement.txt")
    panel = open_panel(window)
    row = rows(panel)[0]
    drag_gesture(row, leave=False)
    assert not drags and panel.isVisible() and window._downloads_panel() is panel
    QTest.mouseRelease(row, LEFT, NO_KEYS, QPoint(120, 52))
    assert opened == [str(tmp_path / "statement.txt")] and not drags


def test_a_file_downloaded_again_to_the_same_place_has_one_row(window, server, tmp_path):
    """The first file was moved away and the same file came again: two rows had one path, the older row opened and
    dragged the newer file, and the next session listed the path twice."""
    window.settings.set("download_dir", str(tmp_path))
    download(window, server, "report.pdf", b"first")
    (tmp_path / "report.pdf").unlink()
    download(window, server, "report.pdf", b"second one")
    download(window, server, "other.txt")
    panel = open_panel(window)
    spin(0.4)
    assert names(panel) == ["other.txt", "report.pdf"] and rows(panel)[1].status.text() == "Completed — 10 B"
    assert window.settings.get("recent_downloads") == [str(tmp_path / "report.pdf"), str(tmp_path / "other.txt")]
