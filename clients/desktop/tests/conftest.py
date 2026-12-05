import sys
from pathlib import Path

import pytest
import wx

# Make the repository-wide version module importable in client tests.
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))


@pytest.fixture(scope="session")
def wx_app():
    """Ensure a wx App exists for dialog tests."""
    if not wx.App.IsDisplayAvailable():
        pytest.skip("GUI display is not available for wx dialogs")
    app = wx.App(False)
    yield app
    app.Destroy()
