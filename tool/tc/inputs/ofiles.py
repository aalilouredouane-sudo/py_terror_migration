"""Clymene o-files and Notus cube of an import run: found, checked, read in a stream.

O-files. The R tool finds the 11 o-files of the o-file folder by the end of their name (icd/1 -
load_exposure_data_1.R lines 74-84) and reads the columns marked Include in www/CLYMENE_OFILE_REFERENCE.xlsx,
with their type (lines 59-72): fread(..., na.strings = "NULL", select = <columns and types>). These columns and
types are now in OFILE_TABLES below (the workbook is no longer needed); LAYER_SITE_EXCLUSION has no sheet in the
workbook: R reads all its columns.

Reading as R: "NULL" is a missing value; an empty cell is missing in a number column and an empty text in a
text column; the text "NA" stays "NA" (na.strings = "NULL" replaces the default "NA" of fread); spaces around a
value are removed (fread strip.white). Numbers are doubles, as R numeric, rounded to the nearest double (fread
is sometimes one bit off: OFL-001). The o-files of an entity are several gigabytes: they are scanned lazily (polars) and the
filters of the import (phase 2) are applied while reading; no file is loaded whole.

Notus cube (AXA XL): one row per site and coverage, columns SiteId, Coverage (B, C, I), GulExposure,
NetExposure. R (lines 278-287) takes per site BValue, CValue, IValue = GulExposure of each coverage, TIV = sum
of GulExposure, NIV = sum of NetExposure.

Checks (every problem is added to the IssueLog):

    CHK-OFILE-MISSING     an o-file is missing from the o-file folder (R stops)
    CHK-OFILE-TWICE       several files end with the name of one o-file, e.g. two extracts (R stops)
    CHK-OFILE-READ        an o-file cannot be read (encoding, separator)
    CHK-OFILE-COLUMNS     a column read by the tool is missing (R goes on without it, or stops later)
    CHK-OFILE-TYPE        a value of a number column is not a number (R reads the column as text)
    CHK-NOTUS-READ        the Notus cube cannot be read
    CHK-NOTUS-COLUMNS     SiteId, Coverage, GulExposure or NetExposure missing
    CHK-NOTUS-VALUE       SiteId, GulExposure or NetExposure empty or not a number, or an exposure negative
    CHK-NOTUS-COVERAGE    a coverage other than B, C, I (R adds it to the TIV and NIV without message); a site
                          without one of B, C, I (R drops the site without message) or with one twice (R keeps the
                          site twice: its exposure counts twice). R with dplyr 1.0, as in production (ENV-02)
    CHK-NOTUS-NET         NetExposure above GulExposure on a row (warning)
"""

from dataclasses import dataclass
from pathlib import Path

import polars as pl

from tc.common.csv_format import CsvFormatError, detect_separator

N, C = "numeric", "character"
# O-file -> (end of the file name, {column: type}): the columns marked Include in CLYMENE_OFILE_REFERENCE.xlsx.
OFILE_TABLES = {
    "LAYER_COVERED_PERIL": ("FILE_LAYER_COVERED_PERIL.txt",
                            {"DatasetId": N, "ContractId": N, "LayerId": N, "PerilTypeId": N}),
    "LAYER": ("FILE_LAYER.txt",
              {"Id": N, "ContractId": N, "OriginalId": C, "OriginalName": C, "ClientId": N, "CurrencyId": N,
               "Share": N, "XsPoint": N, "LayerAmount": N}),
    "LAYER_FAC": ("FILE_LAYER_FACULTATIVE.txt",
                  {"PolicyId": N, "XsPoint": N, "LayerAmount": N, "Share": N, "ApplicationOrder": N, "Surplus": N,
                   "Premium": N}),
    "LAYER_CONSTRAINT": ("FILE_LAYER_CONSTRAINT.txt",
                         {column: N for column in (
                             "LayerId", "PerilTypeId", "Deduct", "BcDeduct", "BDeduct", "CDeduct", "IDeduct", "Limit",
                             "BcLimit", "BLimit", "CLimit", "ILimit", "MinDeduct", "BcMinDeduct", "BMinDeduct",
                             "CMinDeduct", "IMinDeduct", "MaxDeduct", "BcMaxDeduct", "BMaxDeduct", "CMaxDeduct",
                             "IMaxDeduct")}),
    "LAYER_SITE_CONSTRAINT": ("FILE_LAYER_SITE_CONSTRAINT.txt",
                              {column: N for column in (
                                  "ContractId", "LayerId", "SiteId", "PerilTypeId", "LayerPerilConstraintOrder",
                                  "Deduct", "BcDeduct", "BDeduct", "CDeduct", "IDeduct", "Limit", "BcLimit", "BLimit",
                                  "CLimit", "ILimit", "MinDeduct", "BcMinDeduct", "BMinDeduct", "CMinDeduct",
                                  "IMinDeduct", "MaxDeduct", "BcMaxDeduct", "BMaxDeduct", "CMaxDeduct", "IMaxDeduct")}),
    "CONTRACT": ("FILE_CONTRACT.txt",
                 {"Id": N, "OriginalId": C, "OriginalName": C, "ClientName": C, "LobTypeId": N, "EntityTypeId": N,
                  "NetworkTypeId": N, "BusinessUnitTypeId": N}),
    "SITE": ("FILE_SITE.txt",
             {"Id": N, "OriginalId": C, "OriginalName": C, "ContractId": N, "OccupancyTypeId": N, "StructureTypeId": N,
              "RiskCount": N, "Value": N, "BcValue": N, "BValue": N, "CValue": N, "IValue": N, "Latitude": N,
              "Longitude": N, "CountryId": N, "GeocodeLevelTypeId": N}),
    "SITE_FAC": ("FILE_SITE_FACULTATIVE.txt",
                 {"SiteId": N, "XsPoint": N, "LayerAmount": N, "Share": N, "ApplicationOrder": N, "Surplus": N,
                  "Premium": N}),
    "SITE_CONSTRAINT": ("FILE_SITE_CONSTRAINT.txt",
                        {column: N for column in (
                            "PerilTypeId", "SiteId", "Deduct", "BcDeduct", "BDeduct", "CDeduct", "IDeduct", "Limit",
                            "BcLimit", "BLimit", "CLimit", "ILimit")}),
    "CONTRACT_SITE_CONSTRAINT": ("FILE_CONTRACT_SITE_CONSTRAINT.txt",
                                 {column: N for column in (
                                     "ContractId", "SiteId", "PerilTypeId", "Deduct", "BcDeduct", "BDeduct", "CDeduct",
                                     "IDeduct", "Limit", "BcLimit", "BLimit", "CLimit", "ILimit", "MinDeduct",
                                     "BcMinDeduct", "BMinDeduct", "CMinDeduct", "IMinDeduct", "MaxDeduct",
                                     "BcMaxDeduct", "BMaxDeduct", "CMaxDeduct", "IMaxDeduct")}),
    # No sheet in CLYMENE_OFILE_REFERENCE.xlsx: R reads every column (fread guesses numbers).
    "LAYER_SITE_EXCLUSION": ("FILE_LAYER_SITE_EXCLUSION.txt",
                             {"ContractId": N, "LayerId": N, "SiteId": N, "PerilTypeId": N}),
}

NOTUS_COLUMNS = ("SiteId", "Coverage", "GulExposure", "NetExposure")
COVERAGES = ("B", "C", "I")
QUOTED = 5
_NUMBER = pl.Float64


@dataclass(frozen=True)
class OfileLayout:
    """How an o-file is written: its separator and its columns (header line)."""
    path: Path
    separator: str
    columns: tuple


def _shown(values):
    values = [str(value) for value in values]
    more = f" and {len(values) - QUOTED} more" if len(values) > QUOTED else ""
    return ", ".join(values[:QUOTED]) + more


def find_ofiles(folder, log):
    """{o-file: path} of the o-file folder; an error for each o-file missing or found twice."""
    folder = Path(folder)
    names = [path for path in folder.iterdir() if path.is_file()]
    found = {}
    for table, (suffix, _) in OFILE_TABLES.items():
        matches = sorted(path for path in names if path.name.lower().endswith(suffix.lower())
                         and not any(path.name.lower().endswith(other.lower()) and len(other) > len(suffix)
                                     for other, _ in OFILE_TABLES.values()))
        if not matches:
            log.error("CHK-OFILE-MISSING", f"no o-file *{suffix} in the o-file folder (R stops)", folder.name,
                      hint="put the 11 o-files of the Clymene extract in the o-file folder")
        elif len(matches) > 1:
            log.error("CHK-OFILE-TWICE", f"{len(matches)} files end with {suffix}: {_shown(p.name for p in matches)} "
                      "(R stops)", folder.name, hint="keep the o-files of one Clymene extract only")
        else:
            found[table] = matches[0]
    return found


def ofile_layout(path, lines=20):
    """Separator and columns of an o-file, from its first lines. Raises CsvFormatError / OSError / UnicodeError."""
    with open(path, encoding="utf-8-sig") as handle:
        head = []
        for line in handle:
            if line.strip():
                head.append(line.rstrip("\r\n"))
            if len(head) >= lines:
                break
    if not head:
        raise CsvFormatError("the file is empty")
    if len(head) == 1:                 # header only (no row): the separator is the one that splits it
        separator = next((sep for sep in (";", "\t", ",") if sep in head[0]), ";")
        rows = [head[0].split(separator)]
    else:
        separator, rows = detect_separator(head)
    return OfileLayout(Path(path), separator, tuple(cell.strip() for cell in rows[0]))


def check_ofile_columns(files, log):
    """Layout of each o-file found, with an error for each column the tool reads and the file lacks."""
    layouts = {}
    for table, path in files.items():
        try:
            layout = ofile_layout(path)
        except (CsvFormatError, OSError, UnicodeError) as error:
            log.error("CHK-OFILE-READ", f"the o-file cannot be read: {error}", path.name,
                      hint="give the o-files as exported by Clymene (UTF-8, separator ;)")
            continue
        missing = [column for column in OFILE_TABLES[table][1] if column not in layout.columns]
        if missing:
            log.error("CHK-OFILE-COLUMNS", f"column(s) missing: {_shown(missing)}", path.name, "line 1",
                      hint="the o-files must come from the Clymene extract the tool was built for")
            continue
        layouts[table] = layout
    return layouts


def scan_ofile(layout, table, raw=False):
    """Lazy frame of the columns the tool reads, typed as R: numbers as Float64 (missing when empty or NULL), texts
    without surrounding spaces (NULL missing, empty kept). Each number column gets a flag __bad_<column>, true
    where its text is not a number (type check of read_ofile); with raw, its text too, as __raw_<column>."""
    types = OFILE_TABLES[table][1]
    frame = pl.scan_csv(layout.path, separator=layout.separator, infer_schema=False, null_values=["NULL"],
                        missing_utf8_is_empty_string=True, encoding="utf8", quote_char='"')
    frame = frame.select([pl.col(column) for column in types])
    expressions = []
    for column, kind in types.items():
        if kind == C:
            expressions.append(pl.col(column).str.strip_chars(" \t"))
            continue
        text = pl.col(column).str.strip_chars()
        number = pl.when(text == "").then(None).otherwise(text).cast(_NUMBER, strict=False)
        bad = text.is_not_null() & (text != "") & number.is_null()
        expressions += [number.alias(column), bad.alias(f"__bad_{column}")]
        if raw:
            expressions.append(text.alias(f"__raw_{column}"))
    return frame.with_columns(expressions)


def read_ofile(layout, table, log, keep=None):
    """O-file read as R reads it, in a stream: keep(frame) -> filtered frame is applied while reading (the filters
    of the import). The number columns of the rows kept are checked (CHK-OFILE-TYPE): a flag per value while
    reading, the texts of the wrong values read again only when there are some. None if unreadable."""
    def scan(raw=False):
        frame = scan_ofile(layout, table, raw)
        return keep(frame) if keep is not None else frame

    try:
        data = scan().collect(engine="streaming")
    except (pl.exceptions.ComputeError, OSError) as error:
        log.error("CHK-OFILE-READ", f"the o-file cannot be read: {error}", layout.path.name,
                  hint="give the o-files as exported by Clymene (UTF-8, separator ;)")
        return None
    numbers = [column for column, kind in OFILE_TABLES[table][1].items() if kind == N]
    flags = [f"__bad_{column}" for column in numbers]
    counts = data.select([pl.col(flag).sum() for flag in flags]).row(0) if data.height else [0] * len(flags)
    for column, count in zip(numbers, counts):
        if count:
            examples = (scan(raw=True).filter(pl.col(f"__bad_{column}")).select(f"__raw_{column}").unique(
                maintain_order=True).head(QUOTED).collect().to_series().to_list())
            log.error("CHK-OFILE-TYPE", f"{count} value(s) of {column} are not numbers, e.g. {_shown(examples)}",
                      layout.path.name, f"column {column}",
                      hint="numbers are written with a dot decimal mark and no thousands separator")
    return data.drop(flags)


# -------------------------------------------------------------------------------------------- Notus cube
def read_notus_cube(path, log):
    """Notus cube aggregated per site as R: SiteId, BValue, CValue, IValue, TIV, NIV (Float64). None on errors."""
    path = Path(path)
    try:
        layout = ofile_layout(path)
    except (CsvFormatError, OSError, UnicodeError) as error:
        log.error("CHK-NOTUS-READ", f"the Notus cube cannot be read: {error}", path.name,
                  hint="save it as CSV in UTF-8 with the columns SiteId, Coverage, GulExposure, NetExposure")
        return None
    names = {column.lower(): column for column in layout.columns}
    missing = [column for column in NOTUS_COLUMNS if column.lower() not in names]
    if missing:
        log.error("CHK-NOTUS-COLUMNS", f"column(s) missing: {', '.join(missing)} (columns found: "
                  f"{', '.join(layout.columns)})", path.name, "line 1",
                  hint="columns SiteId, Coverage, GulExposure, NetExposure: one row per site and coverage B, C, I")
        return None
    frame = pl.scan_csv(path, separator=layout.separator, infer_schema=False, encoding="utf8")
    frame = frame.select([pl.col(names[column.lower()]).str.strip_chars().alias(column) for column in NOTUS_COLUMNS])
    frame = frame.with_columns([pl.col(column).cast(_NUMBER, strict=False).alias(f"__{column}")
                                for column in ("SiteId", "GulExposure", "NetExposure")]
                               + [pl.col("Coverage").str.to_uppercase()])
    try:
        cube = frame.collect()
    except (pl.exceptions.ComputeError, OSError) as error:
        log.error("CHK-NOTUS-READ", f"the Notus cube cannot be read: {error}", path.name,
                  hint="save it as CSV in UTF-8 with the columns SiteId, Coverage, GulExposure, NetExposure")
        return None

    ok = True
    for column in ("SiteId", "GulExposure", "NetExposure"):
        wrong = cube.filter(pl.col(f"__{column}").is_null())
        negative = cube.filter(pl.col(f"__{column}") < 0) if column != "SiteId" else cube.clear()
        if wrong.height or negative.height:
            examples = _shown(wrong[column].unique(maintain_order=True).to_list()
                              + negative[column].unique(maintain_order=True).to_list())
            log.error("CHK-NOTUS-VALUE", f"{wrong.height + negative.height} value(s) of {column} are empty, not numbers "
                      f"or negative, e.g. {examples}", path.name, f"column {column}",
                      hint="numbers with a dot decimal mark, exposures >= 0")
            ok = False
    other = cube.filter(~pl.col("Coverage").is_in(COVERAGES))
    if other.height:
        log.error("CHK-NOTUS-COVERAGE", f"{other.height} row(s) with a coverage other than B, C, I: "
                  f"{_shown(other['Coverage'].unique(maintain_order=True).to_list())} (R adds them to the TIV and NIV "
                  "without message)", path.name, "column Coverage", hint="one row per site and coverage B, C, I")
        ok = False
    if not ok:
        return None
    counts = (cube.group_by("__SiteId").agg([(pl.col("Coverage") == coverage).sum().alias(coverage)
                                             for coverage in COVERAGES]))
    incomplete = counts.filter(pl.any_horizontal([pl.col(coverage) != 1 for coverage in COVERAGES]))
    if incomplete.height:
        sites = _shown(f"{site:.0f}" for site in incomplete.sort("__SiteId")["__SiteId"].to_list())
        log.error("CHK-NOTUS-COVERAGE", f"{incomplete.height} site(s) without one of the coverages B, C, I or with one "
                  f"twice: {sites} (R drops a site without a coverage and counts twice a site with one twice)",
                  path.name, "column Coverage",
                  hint="one row per site and coverage B, C, I (0 when the site has no value for the coverage)")
        return None
    above = cube.filter(pl.col("__NetExposure") > pl.col("__GulExposure"))
    if above.height:
        log.warning("CHK-NOTUS-NET", f"{above.height} row(s) with NetExposure above GulExposure", path.name,
                    "columns GulExposure, NetExposure", hint="check the cube: the net exposure is after the conditions")
    by_coverage = {coverage: pl.col("__GulExposure").filter(pl.col("Coverage") == coverage).first().alias(f"{coverage}Value")
                   for coverage in COVERAGES}
    return (cube.group_by("__SiteId", maintain_order=True)
            .agg(list(by_coverage.values()) + [pl.col("__GulExposure").sum().alias("TIV"),
                                               pl.col("__NetExposure").sum().alias("NIV")])
            .rename({"__SiteId": "SiteId"}))
