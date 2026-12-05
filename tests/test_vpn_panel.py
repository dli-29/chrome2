"""The VPN / Proxy panel stays open when focus moves away and the shield button toggles it."""
from __future__ import annotations

from PyQt6.QtTest import QTest

from helpers import spin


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
