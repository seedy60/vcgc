"""Version consistency checks for the server."""

from playpalace_version import __version__
from server import __version__ as server_version
from server.core.server import VERSION


def test_server_version_uses_shared_module() -> None:
    """Package and protocol versions resolve to the shared version."""
    assert server_version == __version__
    assert VERSION == __version__
