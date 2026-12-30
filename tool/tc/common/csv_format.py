"""CSV reading with automatic detection of the regional format.

Users no longer declare the CSV format. The rule is deterministic:

1. Encoding: UTF-8 (with or without BOM), otherwise Windows-1252.
2. Separator: the first of ";", tab, "," that splits every non-empty line into the
   same number (>= 2) of fields. ";" and tab are tried before "," because a comma can
   be a decimal mark.
3. Decimal mark: "." when the separator is ",". Otherwise it is read from the numbers
   themselves: numbers written like 0,5 mean a decimal comma (French format), numbers
   written like 0.5 mean a decimal dot (German format). If both appear, the file is
   ambiguous and an error is reported instead of guessing.
4. Thousands separators (spaces, non-breaking spaces, apostrophes) inside numbers are
   ignored.
"""

import csv
import io
import re
from dataclasses import dataclass

import pandas as pd

SEPARATOR_CANDIDATES = (";", "\t", ",")
SEPARATOR_NAMES = {";": "semicolon", "\t": "tab", ",": "comma"}

_THOUSANDS = re.compile(r"[\s\u00a0\u202f']")
_COMMA_DECIMAL = re.compile(r"^[+-]?\d*,\d+$")
_DOT_DECIMAL = re.compile(r"^[+-]?(\d+\.\d*|\.\d+)([eE][+-]?\d+)?$")


class CsvFormatError(ValueError):
    """The file cannot be read or its format cannot be detected unambiguously."""


@dataclass(frozen=True)
class CsvFormat:
    separator: str
    decimal: str

    def describe(self):
        return f"{SEPARATOR_NAMES[self.separator]} separator, '{self.decimal}' decimal"


def _decode(raw):
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise CsvFormatError("unknown text encoding (expected UTF-8 or Windows-1252)")


def _split(lines, separator):
    return list(csv.reader(io.StringIO("\n".join(lines)), delimiter=separator))


def detect_separator(lines):
    """Return the first separator that splits every line into the same number (>= 2) of cells, and
    the split rows."""
    for separator in SEPARATOR_CANDIDATES:
        rows = _split(lines, separator)
        widths = {len(row) for row in rows}
        if len(widths) == 1 and widths.pop() >= 2:
            return separator, rows
    raise CsvFormatError(
        "cannot detect the column separator: lines do not all have the same number of "
        "columns with ';', tab or ','"
    )


def detect_decimal(rows, separator):
    """Return the decimal mark of the data cells."""
    if separator == ",":
        return "."
    # every data cell, first column included (e.g. a first column of numbers)
    cells = [_THOUSANDS.sub("", cell) for row in rows[1:] for cell in row]
    has_comma = any(_COMMA_DECIMAL.match(cell) for cell in cells)
    has_dot = any(_DOT_DECIMAL.match(cell) for cell in cells)
    if has_comma and has_dot:
        raise CsvFormatError(
            "ambiguous decimal mark: some numbers use ',' and others '.'; use one decimal mark in the whole file"
        )
    return "," if has_comma else "."


def parse_number(text, decimal):
    """Parse one cell as a float. Raise ValueError when it is not a number."""
    cleaned = _THOUSANDS.sub("", str(text).strip())
    if decimal == ",":
        if "." in cleaned and "e" not in cleaned.lower():
            raise ValueError(f"unexpected '.' in a number of a decimal-comma file: {text!r}")
        cleaned = cleaned.replace(",", ".")
    elif "," in cleaned:
        raise ValueError(f"unexpected ',' in a number of a decimal-dot file: {text!r}")
    if cleaned == "":
        raise ValueError("empty cell")
    return float(cleaned)


def read_csv_rows(path):
    """Read a CSV file as rows of stripped strings (first line included), with its detected format.

    For files without a header line (e.g. YELT_areas_allocation.csv); the first line is not used
    to detect the decimal mark. Empty lines are skipped. Raises CsvFormatError if the format cannot
    be detected, OSError if the file cannot be read.
    """
    with open(path, "rb") as handle:
        text = _decode(handle.read())
    lines = [line for line in text.splitlines() if line.strip()]
    if len(lines) < 2:
        raise CsvFormatError("the file needs a header line and at least one data line")
    separator, rows = detect_separator(lines)
    decimal = detect_decimal(rows, separator)
    return [[cell.strip() for cell in row] for row in rows], CsvFormat(separator, decimal)


def read_csv_table(path):
    """Read a CSV file as a table of stripped strings, with its detected format.

    Returns (DataFrame of str, CsvFormat). Raises CsvFormatError if the format cannot
    be detected, OSError if the file cannot be read.
    """
    rows, csv_format = read_csv_rows(path)
    return pd.DataFrame(rows[1:], columns=rows[0], dtype=str), csv_format


# ------------------------------------------------------------------------------------------- writing as R

R_SCIPEN = 20         # options(scipen = 20) of the R tool (server.R line 9, headless/common.R line 44)


def fwrite_number(value, scipen=R_SCIPEN):
    """A double as data.table fwrite (1.12.8) writes it in the R tool: at most 15 significant digits, the scientific
    notation only when it is shorter than the fixed one by more than scipen characters (R tool: 20, so 200000,
    0.0000463276836158193, but 1e+25 and 1e-30), an exponent of at least two digits; missing (None, NaN) as an empty
    field. scipen 0 gives fwrite's default (2e+05, 4.63276836158193e-05)."""
    if value is None or value != value:
        return ""
    if value in (float("inf"), float("-inf")):
        return "Inf" if value > 0 else "-Inf"
    if value == 0:
        return "0"
    mantissa, exponent = f"{value:.14e}".split("e")
    sign = "-" if mantissa.startswith("-") else ""
    digits = mantissa.lstrip("-").replace(".", "").rstrip("0") or "0"
    exponent = int(exponent)
    # scientific: d[.ddd]e+XX
    scientific = f"{sign}{digits[0]}{'.' + digits[1:] if len(digits) > 1 else ''}e{'-' if exponent < 0 else '+'}" \
                 f"{abs(exponent):02d}"
    # fixed
    if exponent >= 0:
        whole = digits[:exponent + 1].ljust(exponent + 1, "0")
        fraction = digits[exponent + 1:]
        fixed = f"{sign}{whole}{'.' + fraction if fraction else ''}"
    else:
        fixed = f"{sign}0.{'0' * (-exponent - 1)}{digits}"
    return scientific if len(scientific) + scipen < len(fixed) else fixed


def fwrite_text(value):
    """A text as fwrite writes it (quote = "auto"): missing as an empty field, the empty text as "", quoted when it
    holds the separator, a quote or a line break (quotes doubled)."""
    if value is None:
        return ""
    if value == "":
        return '""'
    if any(character in value for character in ',"\n\r'):
        return '"' + value.replace('"', '""') + '"'
    return value
