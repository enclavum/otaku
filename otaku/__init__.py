"""The package root: its version and the day it was released, and where
this otaku lives — the git checkout it runs from, if any, and its home
folder.

The layout and the import rules are `docs/code_structure.md`'s: the
frontends (terminal, web) reach the app through `backend.api` alone;
`agents` is the third actor, scheduled by the backend and driven by
idleness; `context` composes what the model sees.
"""

import os
from pathlib import Path

from otaku import envvars

__version__ = "0.12.2"
__release_date__ = "2026-12-23"

# otaku's home folder in the reader's own, and a git checkout's, beside its code.
_DEFAULT_HOME_FOLDER = "~/.otaku"
_CHECKOUT_HOME_FOLDER = "data"


def home_folder(root: str | Path | None = None) -> Path:
    """otaku's home folder: the first of the rules below that holds."""
    default_home_folder = Path(_DEFAULT_HOME_FOLDER).expanduser()
    checkout = checkout_folder()
    checkout_home_folder = checkout / _CHECKOUT_HOME_FOLDER if checkout is not None else None
    # 1. the one the caller names
    if root:
        return Path(root).expanduser()
    # 2. the one the first of `envvars.HOME` set names
    for name in envvars.HOME:
        if named := os.environ.get(name, "").strip():
            return Path(named).expanduser()
    # 3. a git checkout's own, once it has one
    if checkout_home_folder is not None and checkout_home_folder.is_dir():
        return checkout_home_folder
    # 4. ~/.otaku where it exists: every install's, and a checkout's from
    #    before checkouts kept their own
    if default_home_folder.exists():
        return default_home_folder
    # 5. a git checkout's own, made there
    if checkout_home_folder is not None:
        return checkout_home_folder
    # 6. ~/.otaku
    return default_home_folder


def checkout_folder() -> Path | None:
    """The folder of the git checkout this otaku runs from — the one
    holding its `.git`, a file in a worktree — or None for an install."""
    folder = Path(__file__).resolve().parents[1]
    return folder if (folder / ".git").exists() else None
