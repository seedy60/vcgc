"""Version consistency checks for the desktop client."""

import ui.login_dialog
import ui.main_window
from playpalace_version import __version__


def test_desktop_client_uses_shared_version() -> None:
    """Desktop UI modules resolve the shared version."""
    assert ui.main_window.__version__ == __version__
    assert ui.login_dialog.__version__ == __version__
