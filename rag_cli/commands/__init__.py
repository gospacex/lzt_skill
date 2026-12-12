"""Command implementations for the ``rag`` CLI.

Each module registers its subparsers on the top-level subparsers action and
exposes the corresponding ``run`` handler used by :mod:`rag_cli.cli`.
"""

from __future__ import annotations

from . import build
from . import index
from . import parse
from . import query
from . import system
from . import websearch

__all__ = ["build", "index", "parse", "query", "system", "websearch"]
