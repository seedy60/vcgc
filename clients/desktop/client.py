"""
PlayPalace desktop client.

A wxPython-based client for PlayPalace with websocket support.
Features:
- Menu list with multiletter navigation (toggle-able)
- Chat input
- History display
- Alt+M shortcut to focus menu
"""

import sys
from pathlib import Path

if not getattr(sys, "frozen", False):
    # Make the repository-wide version module importable when running from source.
    _REPO_ROOT = Path(__file__).resolve().parents[2]
    if (_REPO_ROOT / "playpalace_version.py").is_file() and str(_REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(_REPO_ROOT))

import wx
from ui import MainWindow
from ui.login_dialog import LoginDialog

try:
    import wxdarkmode
except ImportError:  # pragma: no cover - dependency is optional at runtime
    wxdarkmode = None


def main():
    """Main entry point for the PlayPalace client."""
    if wxdarkmode is not None:
        # Must run before wx.App so the first HWND is created with dark styling.
        wxdarkmode.enable(mode="dark")
    app = wx.App(False)

    # Show login dialog
    login_dialog = LoginDialog()
    if login_dialog.ShowModal() == wx.ID_OK:
        credentials = login_dialog.get_credentials()
        login_dialog.Destroy()

        # Create main window with credentials
        frame = MainWindow(credentials)
        frame.Show()
        app.MainLoop()
    else:
        # User cancelled login
        login_dialog.Destroy()


if __name__ == "__main__":
    main()
