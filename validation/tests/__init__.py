"""Traceable tests of the migration (rules in validation/docs/testing.md).

Importing the package puts the tool and the validation folders on sys.path (validation/paths.py),
so that the tests import tc and the validation scripts by their name.
"""

import sys
from pathlib import Path

_VALIDATION_DIR = Path(__file__).resolve().parents[1]
if str(_VALIDATION_DIR) not in sys.path:
    sys.path.insert(0, str(_VALIDATION_DIR))

import paths  # noqa: E402,F401
