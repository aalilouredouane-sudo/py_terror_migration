"""CSV tables of the reports (copy of the multiline tool, multiline/reporting/tables.py write_csv)."""

import csv
import math
from pathlib import Path

import numpy as np


def _value(value):
    """Plain CSV cell: full precision for floats (empty for NaN, inf as is), as is otherwise."""
    if isinstance(value, (float, np.floating)):
        return repr(float(value)) if math.isfinite(value) else ("" if math.isnan(value) else str(float(value)))
    if isinstance(value, np.integer):
        return int(value)
    return value


def write_csv(path, header, rows):
    """Write a UTF-8 CSV table, creating its folder; returns its path."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        for row in rows:
            writer.writerow([_value(value) for value in row])
    return path
