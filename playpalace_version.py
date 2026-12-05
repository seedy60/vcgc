"""Single source of truth for the PlayPalace desktop client and server version.

Update ``__version__`` here when preparing a release. The desktop client,
server, package metadata, Linux packages, and Windows installer all read this
file, so no other desktop or server source file needs a version edit.

The browser client keeps its own cache-busting version in
``clients/web/version.js``, as documented in ``clients/web/AGENTS.md``.
"""

__version__ = "2524.1 (preview)"
