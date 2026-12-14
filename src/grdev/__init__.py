"""psdev: the developer's tool for working with Claude (unpack a patch, run its checks in the background, pack the
results). Not part of the app: it only runs the app's commands (pytest, npm) and never imports the app; the app never
imports it. Copied into another project as src/<x>dev it works there under that name (see tool.py)."""

from .tool import main

__all__ = ["main"]
