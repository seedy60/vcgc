"""Hatch hooks for the repository-wide PlayPalace version.

The version lives in ``playpalace_version.py`` at the repository root so the
desktop client and server cannot drift apart. These hooks read it for package
metadata and make sure it is also present when a wheel is built from an sdist.
"""

import re
from pathlib import Path
from typing import Any

from hatchling.builders.hooks.plugin.interface import BuildHookInterface
from hatchling.metadata.plugin.interface import MetadataHookInterface

_VERSION_PATTERN = re.compile(r'__version__\s*=\s*"([^"]+)"')


def _find_version_file(root: str) -> Path:
    """Return the shared version module visible from a project or sdist root."""
    root_path = Path(root).resolve()
    for base in (root_path, *root_path.parents):
        candidate = base / "playpalace_version.py"
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("playpalace_version.py not found")


def _read_version(root: str) -> str:
    """Read the version string from the shared module without importing it."""
    source = _find_version_file(root).read_text(encoding="utf-8")
    match = _VERSION_PATTERN.search(source)
    if match is None:
        raise ValueError("playpalace_version.py does not define __version__")
    return match.group(1)


class VersionMetadataHook(MetadataHookInterface):
    """Fill the dynamic project version from the shared module."""

    def update(self, metadata: dict[str, Any]) -> None:
        """Set the project version."""
        metadata["version"] = _read_version(self.root)


class VersionBuildHook(BuildHookInterface):
    """Ship the shared version module in wheels and source distributions."""

    def initialize(self, version: str, build_data: dict[str, Any]) -> None:
        """Add the version module to the build output."""
        build_data["force_include"][str(_find_version_file(self.root))] = "playpalace_version.py"
