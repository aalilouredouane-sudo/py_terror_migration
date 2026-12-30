"""The ELT of an area: one row per grid point and TNT charge, written as R writes it.

R equivalent: elt/2 - vulnerability_property.R lines 1210-1302 (no AoC), after stochLossCalculation:

    rows        one row per grid point and charge (largest first, 0 last): LAT, LON, TNT, NIV_AXA, NIV_200, NIV_1000,
                then the loss columns (tc/elt/exposure.py). R writes them to temporary files with fwrite and reads them
                back with fread: every number goes through 15 significant digits, here too
    clean       rows without LAT removed, then the rows written twice (the same point twice in a map) kept once
    order       by LON, then LAT from north to south, then TNT
    NIV         NIV_AXA, NIV_200 and NIV_1000 of every row of a point = those of its last row (the largest charge)
    weights     gas leak: WEIGHT 1 and PROFILE Neutral when NIV_AXA > 0 (a site near the point), else 0 and NoCloseSite;
                industrial site failure: 1 and Neutral; both after the loss columns. Terrorism: WEIGHT and PROFILE of
                the grid point (map: as written in the area file; box: 1 and Neutral) joined on the coordinates rounded
                to 5 decimals (a point given twice in a map then gives its rows twice), with LAT and LON of the grid;
                columns LAT, LON, TNT, WEIGHT, PROFILE, NIV_AXA, NIV_200, NIV_1000, then the loss columns sorted
                (R sort, C order as in the R runs of the reference)
    file        MM_<entity>_<peril TE|CF>_ELT_<currency>_<area>.csv, comma separated, numbers as fwrite (15 digits)

The name of the area is the name of its file (R cuts it on "_" when it merges its temporary files: an entity or an
area with "_" in its name gives a wrong ELT name in R, KNOWN_ISSUES ELT-05; not reproduced, r_differences.md).

Completeness: every point of the grid has a row for every charge before the weights (R can lose rows when its
parallel jobs fail, KNOWN_ISSUES ELT-01): checked, the run stops on an unexpected gap.
"""

import csv
import io

import numpy as np
import pandas as pd

from tc.common.csv_format import fwrite_number, fwrite_text
from tc.elt.losses import NIV_COLUMNS

BASE_COLUMNS = ("LAT", "LON", "TNT")
POINT_DECIMALS = 5
GAS_LEAK, INDUSTRIAL, TERRORISM = "Gas leak", "Industrial site failure", "Terrorism"
LOGICAL = {"TRUE": "TRUE", "T": "TRUE", "True": "TRUE", "true": "TRUE",
           "FALSE": "FALSE", "F": "FALSE", "False": "FALSE", "false": "FALSE"}


class IncompleteEltError(RuntimeError):
    """A grid point without a row for each charge."""


def elt_file_name(entity, peril, currency, area):
    """R: paste("MM", entity_name, peril_type, "ELT", local_currency, area, sep = "_")."""
    return f"MM_{entity}_{'TE' if peril == TERRORISM else 'CF'}_ELT_{currency}_{area}.csv"


def as_written(values):
    """Doubles after fwrite then fread: rounded to 15 significant digits."""
    values = np.asarray(values, dtype=float)
    return np.array([float(text) if text else np.nan for text in map(fwrite_number, values.tolist())])


def r_column(texts):
    """A column of an area file as R reads it (read.csv: type.convert) then fwrite writes it: the fields written.

    Every value missing (empty or NA): a logical NA column, empty fields; every other value a number: a number
    column (fwrite), missing values empty; TRUE / FALSE: a logical column; otherwise texts: NA empty, an empty
    text "" ."""
    texts = ["" if value is None or (isinstance(value, float) and value != value) else str(value) for value in texts]
    present = [text for text in texts if text not in ("", "NA")]
    if not present:
        return [""] * len(texts)
    if all(text in LOGICAL for text in present):
        return ["" if text in ("", "NA") else LOGICAL[text] for text in texts]
    try:
        numbers = [None if text in ("", "NA") else float(text) for text in texts]
    except ValueError:
        return ["" if text == "NA" else fwrite_text(text) for text in texts]
    return ["" if number is None else fwrite_number(number) for number in numbers]


def elt_table(grid, events, charges, loss_columns, peril):
    """The ELT of an area as a pandas DataFrame of the fields written (texts), in R's order.

    grid: tc.elt.grid.AreaGrid; events: {charge: (NIV n x 3, losses n x len(loss_columns))} of its points."""
    points = grid.points
    n_points = len(points)
    n_charges = len(charges)
    lat = np.repeat(points["LAT"].to_numpy(dtype=float), n_charges)
    lon = np.repeat(points["LON"].to_numpy(dtype=float), n_charges)
    tnt = np.tile(np.asarray(charges, dtype=float), n_points)
    niv = np.empty((n_points * n_charges, 3))
    losses = np.empty((n_points * n_charges, len(loss_columns)))
    for position, charge in enumerate(charges):
        niv[position::n_charges] = events[charge][0]
        losses[position::n_charges] = events[charge][1]

    numbers = np.column_stack([lat, lon, tnt, niv, losses])
    numbers = as_written(numbers.reshape(-1)).reshape(numbers.shape)
    columns = list(BASE_COLUMNS) + list(NIV_COLUMNS) + list(loss_columns)
    table = pd.DataFrame(numbers, columns=columns)

    table = table[~table["LAT"].isna()]
    table = table[~table.duplicated(subset=columns, keep="first")]
    table = table.assign(__minus_lat=-table["LAT"]).sort_values(["LON", "__minus_lat", "TNT"], kind="stable")
    table = table.drop(columns="__minus_lat").reset_index(drop=True)
    fields = {column: [fwrite_number(value) for value in table[column].tolist()] for column in columns}
    key = pd.Series(fields["LAT"]) + "_" + pd.Series(fields["LON"])          # R paste(LAT, LON, sep = "_")
    check_complete(grid.name, key, table["TNT"], charges)
    last = table.groupby(key, sort=False)[list(NIV_COLUMNS)].transform("last")
    table[list(NIV_COLUMNS)] = last.to_numpy()
    for column in NIV_COLUMNS:
        fields[column] = [fwrite_number(value) for value in table[column].tolist()]
    if peril == GAS_LEAK:
        near = table.groupby(key, sort=False)["NIV_AXA"].transform("sum") > 0
        fields["WEIGHT"] = np.where(near, "1", "0").tolist()
        fields["PROFILE"] = np.where(near, "Neutral", "NoCloseSite").tolist()
        return pd.DataFrame(fields, columns=columns + ["WEIGHT", "PROFILE"])
    if peril == INDUSTRIAL:
        fields["WEIGHT"] = ["1"] * len(table)
        fields["PROFILE"] = ["Neutral"] * len(table)
        return pd.DataFrame(fields, columns=columns + ["WEIGHT", "PROFILE"])
    return _with_grid(table, fields, grid, loss_columns)


def check_complete(name, key, tnt, charges):
    """Every point of the ELT has one row for each charge (KNOWN_ISSUES ELT-01); IncompleteEltError otherwise."""
    wanted = set(as_written(charges).tolist())
    found = pd.DataFrame({"key": key.to_numpy(), "TNT": tnt.to_numpy()}).groupby("key")["TNT"]
    wrong = int(((found.count() != len(wanted)) | (found.nunique() != len(wanted))
                 | ~found.agg(lambda values: set(values.tolist()) == wanted)).sum())
    if wrong:
        raise IncompleteEltError(f"ELT of {name}: {wrong} grid point(s) without exactly one row for each of the "
                                 f"{len(wanted)} charges")


def _with_grid(table, fields, grid, loss_columns):
    """Terrorism: R grid_sp[[area]][[1]][ELT, on = .(roundedLAT, roundedLON)], columns LAT, LON (of the grid), TNT,
    WEIGHT, PROFILE, NIV, sorted loss columns."""
    points = grid.points
    if "WEIGHT" in points.columns:
        weight, profile = r_column(points["WEIGHT"]), r_column(points["PROFILE"])
    else:
        weight, profile = ["1"] * len(points), ["Neutral"] * len(points)
    grid_table = pd.DataFrame({
        "__lat": _rounded(points["LAT"]), "__lon": _rounded(points["LON"]),
        "LAT": [fwrite_number(value) for value in points["LAT"].astype(float).tolist()],
        "LON": [fwrite_number(value) for value in points["LON"].astype(float).tolist()],
        "WEIGHT": weight, "PROFILE": profile})
    rows = pd.DataFrame({column: fields[column] for column in fields if column not in ("LAT", "LON")})
    rows["__lat"] = _rounded(table["LAT"])
    rows["__lon"] = _rounded(table["LON"])
    rows["__row"] = np.arange(len(rows))
    joined = rows.merge(grid_table, on=["__lat", "__lon"], how="left", sort=False)
    joined = joined.sort_values("__row", kind="stable")
    for column in ("LAT", "LON", "WEIGHT", "PROFILE"):
        joined[column] = joined[column].fillna("")
    lobs = sorted(loss_columns)
    columns = ["LAT", "LON", "TNT", "WEIGHT", "PROFILE", *NIV_COLUMNS, *lobs]
    return joined[columns].reset_index(drop=True)


def _rounded(values):
    """R round(x, 5) of the coordinates (only used as a join key)."""
    return np.round(np.asarray(values, dtype=float), POINT_DECIMALS)


def write_elt(table, path):
    """The ELT as fwrite writes it: header, fields already formatted, comma separated, LF line ends."""
    header = ",".join(fwrite_text(column) for column in table.columns)
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write(header + "\n")
        for row in table.itertuples(index=False, name=None):
            handle.write(",".join(row) + "\n")
