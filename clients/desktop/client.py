"""
Play Palace 2523 Client

A wxPython-based client for Play Palace with websocket support.
Features:
- Menu list with multiletter navigation (toggle-able)
- Chat input
- History display
- Alt+M shortcut to focus menu
"""

import wx
from ui import MainWindow
from ui.login_dialog import LoginDialog

try:
    import wxdarkmode
except ImportError:  # pragma: no cover - dependency is optional at runtime
    wxdarkmode = None


def main():
    """Main entry point for the Play Palace 2523 client."""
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
