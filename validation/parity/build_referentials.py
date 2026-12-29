"""Build tool/referentials.xlsx from the www/ folder of the R tool (once; then the model owner edits it).

Usage (from the validation folder):
    python parity/build_referentials.py

Reads www/ of the R tool (r_terror_shiny_cancellation) directly with openpyxl (the cached values of
the cells, so the values of the array formulas of TERROR_FREQ_CORRELATION) and the csv module; the
Terrorism damage curves, kept in an RData, are exported by R (dump_r_referentials.R) in hexadecimal.
Writes tool/referentials.xlsx (tc/inputs/referentials.py describes its sheets).

Every value is then checked against the referentials as R reads them (test RFD-001).
"""

import csv
import subprocess
import sys
import tempfile
from pathlib import Path

import pandas as pd
from openpyxl import load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paths import PARITY_DIR, R_TOOL_DIR, TOOL_DIR, r_environment, rscript  # noqa: E402
from tc.common.csv_format import read_csv_table  # noqa: E402
from tc.inputs.referentials import REFERENTIALS_FILE, TABLE_COLUMNS, write_referentials  # noqa: E402

WWW = R_TOOL_DIR / "www"
CLYMENE_FILE = WWW / "CLYMENE_REFERENCE_TABLES.xlsx"
WEIGHTS_FILE = WWW / "WEIGHTS_DISTRIBUTION.xlsx"
CITIES_FILE = WWW / "Referentiel_villes_osm.csv"
CURVES_FILE = WWW / "Structure Lists" / "list_struct_TE.RData"
CLYMENE_SHEETS = ("ENTITY", "NETWORK", "BUSINESS_UNIT", "LOB", "OCCUPANCY", "STRUCTURE", "GEOCODE_RESOLUTION",
                  "COUNTRY")
WEIGHT_SHEETS_NOT_REGIONS = ("Target_mapping", "CLASSES_mapping")


def _rows(workbook, sheet):
    return [row for row in workbook[sheet].iter_rows(values_only=True)]


def _table(rows, columns, rename=None):
    """DataFrame of the columns asked (by header name) of the rows of a sheet; empty rows dropped."""
    header = list(rows[0])
    rename = rename or {}
    positions = [header.index(rename.get(column, column)) for column in columns]
    data = [[_strip(row[position]) for position in positions] for row in rows[1:]
            if any(row[position] not in (None, "") for position in positions)]
    return pd.DataFrame(data, columns=list(columns))


def _strip(value):
    """Text without its leading and trailing spaces, as openxlsx::read.xlsx reads it in R."""
    return value.strip() if isinstance(value, str) else value


def clymene_tables():
    workbook = load_workbook(CLYMENE_FILE, data_only=True, read_only=True)
    try:
        tables = {sheet: _table(_rows(workbook, sheet), TABLE_COLUMNS[sheet]) for sheet in CLYMENE_SHEETS}
        tables["AREA_PROFILES"] = _table(_rows(workbook, "YELT_AREA_PROFILE"), TABLE_COLUMNS["AREA_PROFILES"])
        tables["FREQ_CORRELATION"] = frequency_correlation(_rows(workbook, "TERROR_FREQ_CORRELATION"))
    finally:
        workbook.close()
    return tables


def frequency_correlation(rows):
    """Countries in scope (column TE_CF_Scope) and their matrix, as icd/1 - load_exposure_data_1.R lines 46-51.

    Excel rows: 1 headers, 2 country codes of the columns (from column E), then one row per country:
    COUNTRY, CONTINENT, TE_CF_Scope, NAME, values.
    """
    codes = list(rows[1][4:])
    data = [row for row in rows[2:] if row[3] is not None]
    keep = [bool(row[2]) for row in data]
    columns = [code for code, kept in zip(codes, keep) if kept]
    matrix = [[row[3]] + [value for value, kept in zip(row[4:], keep) if kept] for row, kept in zip(data, keep) if kept]
    return pd.DataFrame(matrix, columns=["NAME"] + columns)


def weight_tables():
    workbook = load_workbook(WEIGHTS_FILE, data_only=True, read_only=True)
    try:
        classes = _table(_rows(workbook, "CLASSES_mapping"), TABLE_COLUMNS["WEIGHT_CLASSES"])
        targets = _table(_rows(workbook, "Target_mapping"), TABLE_COLUMNS["WEIGHT_TARGETS"])
        frames = []
        for sheet in workbook.sheetnames:
            if sheet in WEIGHT_SHEETS_NOT_REGIONS:
                continue
            region = _table(_rows(workbook, sheet), ["Targets", *classes["class"]])
            region.insert(0, "Region", sheet)
            frames.append(region)
    finally:
        workbook.close()
    return {"WEIGHTS": pd.concat(frames, ignore_index=True), "WEIGHT_TARGETS": targets, "WEIGHT_CLASSES": classes}


def _cell(text):
    """Value of a CSV cell as fread reads it: integer, number or text."""
    for convert in (int, float):
        try:
            return convert(text)
        except ValueError:
            pass
    return text


def cities_table():
    """Cities of the OSM referential (encoding detected: the file is in Windows-1252)."""
    table, _csv_format = read_csv_table(CITIES_FILE)
    columns = list(TABLE_COLUMNS["CITIES"])
    return pd.DataFrame({column: [_cell(value) for value in table[column]] for column in columns})


def damage_curves(r_dump_dir):
    """Terrorism damage curves exported by R (dump_r_referentials.R, values in hexadecimal)."""
    with open(Path(r_dump_dir) / "DAMAGE_CURVES_TE.csv", newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    return pd.DataFrame({
        "TNT_KG": [float(row["TNT"]) for row in rows],
        "STRUCTURE": [row["STRUCTURE"] for row in rows],
        "DISTANCE_INDEX": [int(row["INDEX"]) for row in rows],
        "DAMAGE_RATIO": [float.fromhex(row["DAMAGE_RATIO"]) for row in rows],
    })


def world_cities(r_dump_dir):
    """Cities of the package maps with at least 50,000 inhabitants, exported by R (dump_r_referentials.R)."""
    with open(Path(r_dump_dir) / "WORLD_CITIES.csv", newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    return pd.DataFrame({
        "name": [row["name"] for row in rows],
        "country.etc": [row["country.etc"] for row in rows],
        "pop": [int(row["pop"]) for row in rows],
        "lat": [float.fromhex(row["lat"]) for row in rows],
        "long": [float.fromhex(row["long"]) for row in rows],
    })


def dump_r_referentials(out_dir):
    """Run dump_r_referentials.R (R 3.5.2): the referentials as the R tool reads them."""
    if rscript() is None:
        raise SystemExit("Rscript of R 3.5.2 not found (set TC_RSCRIPT)")
    process = subprocess.run([str(rscript()), str(PARITY_DIR / "dump_r_referentials.R"), str(R_TOOL_DIR),
                              str(out_dir)], capture_output=True, text=True, env=r_environment())
    if process.returncode != 0:
        raise SystemExit(f"dump_r_referentials.R failed:\n{process.stdout}\n{process.stderr}")


def sources():
    clymene = f"R tool www/{CLYMENE_FILE.name}, sheet "
    text = {sheet: clymene + sheet for sheet in CLYMENE_SHEETS}
    text.update({
        "FREQ_CORRELATION": clymene + "TERROR_FREQ_CORRELATION (countries with TE_CF_Scope = TRUE, cell values)",
        "AREA_PROFILES": clymene + "YELT_AREA_PROFILE",
        "WEIGHTS": f"R tool www/{WEIGHTS_FILE.name}, one sheet per region",
        "WEIGHT_TARGETS": f"R tool www/{WEIGHTS_FILE.name}, sheet Target_mapping",
        "WEIGHT_CLASSES": f"R tool www/{WEIGHTS_FILE.name}, sheet CLASSES_mapping",
        "CITIES": f"R tool www/{CITIES_FILE.name}",
        "DAMAGE_CURVES_TE": "R tool www/Structure Lists/list_struct_TE.RData (object list_struct)",
        "WORLD_CITIES": "R package maps 3.3.0, data world.cities (cities with at least 50,000 inhabitants)",
    })
    return text


def build(target=None):
    target = Path(target or TOOL_DIR / REFERENTIALS_FILE)
    tables = clymene_tables()
    tables.update(weight_tables())
    tables["CITIES"] = cities_table()
    with tempfile.TemporaryDirectory() as dump_dir:
        dump_r_referentials(dump_dir)
        tables["DAMAGE_CURVES_TE"] = damage_curves(dump_dir)
        tables["WORLD_CITIES"] = world_cities(dump_dir)
    ordered = {sheet: tables[sheet] for sheet in TABLE_COLUMNS}
    write_referentials(target, ordered, sources())
    return target, {sheet: len(table) for sheet, table in ordered.items()}


if __name__ == "__main__":
    path, counts = build()
    print(f"Written: {path}")
    for sheet, count in counts.items():
        print(f"  {sheet:20s} {count:6d} rows")
