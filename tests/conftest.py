"""Shared test setup.

Puts the repo root on sys.path so `analysis` and `bard` import the same way
they do from a notebook or `python -m bard`, rather than requiring the
project to be pip-installed. `analysis` has no __init__.py (it's an
implicit namespace package), so this is what makes it importable at all.
"""

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
