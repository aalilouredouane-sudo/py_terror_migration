"""Regenerate the blank parameter workbook templates/parameters.xlsx (model owner).

Usage:
    python templates/make_templates.py
"""

import sys
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_DIR / "tool"))

from tc.common.layout import PARAMETERS_FILE  # noqa: E402
from tc.inputs.parameters import build_parameters_workbook  # noqa: E402

if __name__ == "__main__":
    target = REPO_DIR / "templates" / PARAMETERS_FILE
    build_parameters_workbook(target)
    print(f"Template written to {target}")
