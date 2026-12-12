"""Graceful import layer for the optional ``raganything`` dependency.

The CLI must keep working (``--help``, ``rag info``, ``rag doctor``, ...) even
when ``raganything`` is not installed. Every module that needs the library goes
through :func:`require_raganything`, which raises :class:`RagUnavailable` with a
human-readable install hint instead of a raw traceback.
"""

from __future__ import annotations

from typing import Any

INSTALL_HINT = (
    "The 'raganything' package is not installed or failed to import.\n"
    "Install the backend with one of:\n"
    "  pip install -e '.[rag]'        # from this project\n"
    "  pip install raganything>=1.4.5,<2\n"
    "  pip install -e /Users/hyx/work/aiwork/RAG-Anything\n"
    "Or re-run this command with --auto-install (or `rag doctor --fix`) to "
    "install it automatically, then re-run the command."
)


class RagUnavailable(Exception):
    """Raised when ``raganything`` is required but not importable."""


def try_import_raganything() -> Any | None:
    """Return the ``raganything`` module, or ``None`` if unavailable.

    Import is attempted lazily so that commands which never touch the library
    (``--help``, ``parsers list``, ``index extensions`` ...) work without it.
    """

    try:
        import raganything  # type: ignore
    except Exception:  # noqa: BLE001 - any import failure degrades to None
        return None
    return raganything


def require_raganything() -> Any:
    """Return the ``raganything`` module or raise :class:`RagUnavailable`."""

    module = try_import_raganything()
    if module is None:
        raise RagUnavailable(INSTALL_HINT)
    return module
