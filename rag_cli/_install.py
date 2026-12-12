"""Optional, opt-in auto-installation of the ``raganything`` backend.

The CLI keeps working without ``raganything`` installed (see :mod:`rag_cli._deps`).
This module adds the *optional* ``--auto-install`` / ``doctor --fix`` flow: when
the user explicitly passes one of those flags and the backend is missing, a
``pip install -e ".[rag]"`` is run for this project's own ``[rag]`` extra.

Safety contract:

- Installation is **only** ever attempted when an explicit flag is present.
  Without the flag, behaviour is identical to the reminder-only path.
- The pip target is always this project's own ``[rag]`` extra (installed from
  the project root), never any other package.
- stdout/stderr are inherited so the user sees live pip output; the attempt is
  bounded by a timeout. On any failure the caller falls back to the manual
  install reminder via :func:`ensure_rag_for_command`.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any

from . import _deps

#: Project root — the directory containing ``pyproject.toml``. ``-e ".[rag]"``
#: is a relative path, so pip must run from here for it to resolve correctly.
_PROJECT_ROOT = Path(__file__).resolve().parent.parent

#: Seconds before a pip install attempt is abandoned.
_INSTALL_TIMEOUT_SECONDS = 300


def try_auto_install() -> bool:
    """Run ``pip install -e ".[rag]"`` from the project root.

    Prints an ``[auto-install]`` notice before invoking pip and inherits its
    stdio so the user sees live progress. Returns ``True`` when pip exits
    successfully; ``False`` on any failure (timeout, missing pip, OS error,
    or non-zero exit code).
    """

    print(
        "[auto-install] raganything is missing; "
        "installing via 'pip install -e \".[rag]\"' "
        f"(timeout {_INSTALL_TIMEOUT_SECONDS}s) ..."
    )
    try:
        result = subprocess.run(
            [sys.executable, "-m", "pip", "install", "-e", ".[rag]"],
            cwd=str(_PROJECT_ROOT),
            check=False,
            timeout=_INSTALL_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        print(
            f"[auto-install] pip install timed out after "
            f"{_INSTALL_TIMEOUT_SECONDS}s.",
            file=sys.stderr,
        )
        return False
    except FileNotFoundError:
        print("[auto-install] pip could not be found.", file=sys.stderr)
        return False
    except OSError as exc:
        print(f"[auto-install] failed to start pip: {exc}", file=sys.stderr)
        return False

    if result.returncode == 0:
        print("[auto-install] raganything installed successfully.")
        return True
    print(
        f"[auto-install] pip install failed with exit code "
        f"{result.returncode}.",
        file=sys.stderr,
    )
    return False


def ensure_rag_for_command(auto_install: bool) -> Any | None:
    """Return the ``raganything`` module, installing it when requested.

    When ``auto_install`` is false this simply mirrors
    :func:`rag_cli._deps.try_import_raganything` — returning the module or
    ``None`` — and **never** triggers a pip install.

    When ``auto_install`` is true and the module is missing,
    :func:`try_auto_install` is invoked and, on success, the module is
    re-imported. Returns ``None`` if the backend could not be made available,
    in which case the caller should print the install reminder and exit
    non-zero.
    """

    module = _deps.try_import_raganything()
    if module is not None:
        return module
    if not auto_install:
        return None
    if try_auto_install():
        return _deps.try_import_raganything()
    return None
