"""Mapping of the sites (SEGMENT, STEC_LOB, MULTISITE), then structure and geocoding of the sites, as R.

R equivalent:
    icd/1 - load_exposure_data_1.R lines 301-317   the site mapping files written, cut into files of
                                                   site_file_split sites (write_mapping_files)
    icd/1 - load_mapped_data.R lines 2-82          the files read back, checked, merged on the sites, then the
                                                   structure and the geocoding of each site (read_mapping_files,
                                                   apply_mapping)

Default mapping: R writes the files and reads them back untouched; the tool takes the same values from the sites
directly (default_mapping), with the same result. Custom mapping: the files are written by the first pass of the
import and edited by the user; the second pass reads them (import mapping=yes).

What R does with the mapping, reproduced:
    - SEGMENT loses its "_" and its spaces, STEC_LOB has its spaces replaced by "." (R tool KNOWN_ISSUES IMP-05);
    - the sites are merged with the rows of the files on Id, keeping only the sites found in the files (a site
      missing from the files is lost: IMP-03) and every row of a site written twice (counted twice: IMP-04); a
      missing Id matches a missing Id; the rows stay sorted by Id (as the NIV step leaves them);
    - MULTISITE is TRUE only when written TRUE (fread reads TRUE / FALSE as logicals; any other text, such as the
      VRAI / FAUX of a French Excel, makes a text column that is never equal to TRUE: IMP-19);
    - LobTypeId of the contract of each site; STRUCTURE_NAME from the STRUCTURE sheet of the referentials
      (column GRM_TE_CF_STRUCTURE in Terrorism, GRM_TE_CF_STRUCTURE_old in Conflagration), missing when the
      StructureTypeId is not in the sheet;
    - RESOLUTION and GEOCODING from the GEOCODE_RESOLUTION sheet, merged on GeocodeLevelTypeId: a site whose level
      is not in the sheet is lost (the sheet has no level 13 or 15); the rows are then sorted by
      GeocodeLevelTypeId (then Id);
    - OccupancyTypeId and CountryId removed.
Each loss or change is reported (CHK-SITEMAP-*, CHK-GEOCODE-LEVEL) with its number of sites and its NIV; an empty
SEGMENT, STEC_LOB or MULTISITE stops the run as in R ("Mapping uncomplete"), with the files and rows to fill.
"""

import io
from pathlib import Path

import polars as pl

from tc.common.csv_format import CsvFormatError, _decode, detect_separator
from tc.common.logs import get_logger
from tc.exposure.sites import r_match

logger = get_logger("exposure")

MAPPING_FILE_PREFIX = "Full_exposed_sites_list_for_segment_and_STEC_lob_mapping_"
# Columns of the mapping files, in the order of R (line 306)
MAPPING_COLUMNS = ("ContractId", "LayerOriginalId", "Id", "OriginalId", "Country", "Client_name", "Entity",
                   "Network", "BusinessUnit", "LoBName", "NIV", "Occupancy", "SEGMENT", "STEC_LOB", "MULTISITE")
MAPPED = ("SEGMENT", "STEC_LOB", "MULTISITE")
READ_COLUMNS = ("Id",) + MAPPED
SHOWN = 5          # rows or values named in a message


def mapping_file_name(number):
    return f"{MAPPING_FILE_PREFIX}{number}.csv"


def write_mapping_files(sites, folder, sites_per_file):
    """The site mapping files of R (MAPPING_COLUMNS, sites_per_file sites per file, numbered from 1) in folder;
    returns their paths. Written with "," and ".", UTF-8 with a byte order mark (so that Excel shows accents);
    ids without decimals, MULTISITE as TRUE / FALSE.

    R cuts the sites into files of site_file_split sites; when the number of sites is a multiple of it, R adds a
    file with an empty row and a copy of the last site, then stops with "Mapping uncomplete" (R tool KNOWN_ISSUES
    IMP-01): not reproduced."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    table = sites.select(MAPPING_COLUMNS).with_columns(
        [pl.col(column).cast(pl.Int64, strict=False) for column in ("ContractId", "Id")]
        + [pl.when(pl.col("MULTISITE")).then(pl.lit("TRUE")).otherwise(pl.lit("FALSE")).alias("MULTISITE")])
    paths = []
    for number, start in enumerate(range(0, max(table.height, 1), sites_per_file), start=1):
        path = folder / mapping_file_name(number)
        with open(path, "wb") as handle:
            handle.write("\ufeff".encode("utf-8"))
            table.slice(start, sites_per_file).write_csv(handle, include_header=True)
        paths.append(path)
    return paths


def default_mapping(sites):
    """The mapping R reads back from the default files: (Id, SEGMENT, STEC_LOB, MULTISITE) of every site, in
    order."""
    return sites.select("Id", "SEGMENT", "STEC_LOB", "MULTISITE")


# ------------------------------------------------------------------------------------- custom files

def _mapping_files(folder):
    """The mapping files of folder in the order R reads them (list.files: sorted by name)."""
    return sorted(path for path in Path(folder).iterdir()
                  if path.is_file() and path.name.startswith(MAPPING_FILE_PREFIX))


def _read_file(path, log):
    """(Id, SEGMENT, STEC_LOB, MULTISITE) of one mapping file as text, stripped, with its row numbers; None and an
    error when it cannot be read."""
    try:
        text = _decode(path.read_bytes())
        lines = [line for line in text.splitlines()[:50] if line.strip()]
        if not lines:
            raise CsvFormatError("the file is empty")
        separator, rows = detect_separator(lines)
    except (OSError, CsvFormatError) as error:
        log.error("CHK-SITEMAP-READ", f"the mapping file cannot be read: {error}", path.name,
                  hint="save it again as CSV (comma or semicolon separator) from Excel")
        return None
    header = [cell.strip() for cell in rows[0]]
    missing = [column for column in READ_COLUMNS if column not in header]
    if missing:
        log.error("CHK-SITEMAP-COLUMNS", f"columns missing: {', '.join(missing)} (columns found: {', '.join(header)})",
                  path.name, hint="keep the header line written by the first pass; only SEGMENT, STEC_LOB and "
                                  "MULTISITE are to be edited")
        return None
    frame = pl.read_csv(io.BytesIO(text.encode("utf-8")), separator=separator, infer_schema=False,
                        columns=list(READ_COLUMNS), missing_utf8_is_empty_string=True, truncate_ragged_lines=True)
    return frame.with_columns([pl.col(column).str.strip_chars() for column in READ_COLUMNS]).with_columns(
        __file=pl.lit(path.name), __row=pl.int_range(2, frame.height + 2))


def read_mapping_files(folder, log):
    """The edited mapping files of folder, checked: (Id, SEGMENT, STEC_LOB, MULTISITE, __file, __row), Id as a
    number (empty: missing, as R), MULTISITE True only for TRUE (as R). None when there is an error (no file, a file
    that cannot be read, columns missing, an Id that is not a number, an empty SEGMENT, STEC_LOB or MULTISITE)."""
    files = _mapping_files(folder)
    if not files:
        log.error("CHK-SITEMAP-FILES", f"no mapping file ({MAPPING_FILE_PREFIX}<n>.csv) in {folder}", str(folder),
                  hint="the first pass of the import writes them there: run import again with the custom mapping")
        return None
    frames = [_read_file(path, log) for path in files]
    if any(frame is None for frame in frames):
        return None
    table = pl.concat(frames)
    logger.info(f"Mapping files read: {len(files)} file(s), {table.height:,} rows")

    ids = table.with_columns(__id=pl.col("Id").str.replace_all(r"[\s\u00a0']", "").cast(pl.Float64, strict=False))
    wrong = ids.filter(pl.col("__id").is_null() & (pl.col("Id") != ""))
    ok = True
    if wrong.height:
        log.error("CHK-SITEMAP-ID", f"{wrong.height:,} rows have an Id that is not a number: {_rows(wrong)}",
                  wrong["__file"][0], "Id", hint="do not edit the Id column; copy it back from the first pass")
        ok = False
    # R: "" and NA (fread reads the text NA as missing) are empty
    empty = {column: table.filter(pl.col(column).is_in(["", "NA"])) for column in MAPPED}
    for column, rows in empty.items():
        if rows.height:
            log.error("CHK-SITEMAP-EMPTY", f"{column} is empty on {rows.height:,} rows: {_rows(rows)}",
                      rows["__file"][0], column, hint=f"fill {column} on every row (R stops with \"Mapping "
                                                      f"uncomplete\" without saying where)")
            ok = False
    if not ok:
        return None

    multisite = table["MULTISITE"]
    other = multisite.filter(~multisite.is_in(["TRUE", "FALSE"]))
    if other.len():
        values = other.unique(maintain_order=True)
        log.warning("CHK-SITEMAP-MULTISITE", f"MULTISITE is neither TRUE nor FALSE on {other.len():,} rows (values "
                    f"{_values(values)}): as R, these sites are not treated as multisites.", "mapping files",
                    "MULTISITE", hint="write TRUE or FALSE (Excel in French writes VRAI / FAUX: save the TRUE / FALSE "
                                      "as text, or type them in English); R tool KNOWN_ISSUES IMP-19")
    return ids.select(pl.col("__id").alias("Id"), "SEGMENT", "STEC_LOB", (pl.col("MULTISITE") == "TRUE").alias(
        "MULTISITE"), "__file", "__row")


def _rows(frame):
    shown = [f"{file} row {row}" for file, row in zip(frame["__file"][:SHOWN], frame["__row"][:SHOWN])]
    return ", ".join(shown) + (" ..." if frame.height > SHOWN else "")


def _values(series):
    shown = [repr(value) for value in series[:SHOWN].to_list()]
    return ", ".join(shown) + (" ..." if series.len() > SHOWN else "")


def clean_mapping(mapping, log=None):
    """R lines 30-32: SEGMENT without "_" nor spaces, STEC_LOB with "." for its spaces. With log (custom mapping), a
    warning counts the values changed."""
    cleaned = mapping.with_columns(SEGMENT=pl.col("SEGMENT").str.replace_all("_", "", literal=True)
                                   .str.replace_all(" ", "", literal=True),
                                   STEC_LOB=pl.col("STEC_LOB").str.replace_all(" ", ".", literal=True))
    if log is not None:
        for column in ("SEGMENT", "STEC_LOB"):
            changed = mapping.filter(pl.col(column) != cleaned[column])[column].unique(maintain_order=True)
            if changed.len():
                rule = "\"_\" and spaces removed" if column == "SEGMENT" else "spaces replaced by \".\""
                log.warning("CHK-SITEMAP-CLEANED", f"{column}: {rule} in {changed.len():,} values, as R (e.g. "
                            f"{_values(changed)})", "mapping files", column,
                            hint="the catfiles and the Clymene STEC LoB mapping of the YELT use the cleaned names "
                                 "(R tool KNOWN_ISSUES IMP-05)")
    return cleaned


# --------------------------------------------------------------------------------------- merge

def _niv(frame):
    return frame["NIV"].fill_null(0).sum() if frame.height else 0.0


def apply_mapping(portfolio, mapping, referentials, terrorism, log):
    """SITE of the portfolio with the mapping, the LoB, the structure and the geocoding of R (load_mapped_data.R
    lines 30-66); the portfolio is changed and returned. mapping: default_mapping, or read_mapping_files of the
    custom mapping (its rows are checked against the sites)."""
    sites = portfolio["SITE"]
    custom = "__file" in mapping.columns
    mapping = clean_mapping(mapping, log if custom else None)
    if custom:
        _check_custom(sites, mapping, log)
    mapping = mapping.select("Id", *MAPPED)

    # merge by Id (data.table merge: inner, cartesian on repeated ids, the key first, sorted by Id: the sites are
    # already sorted by Id by the NIV step, so the order of the sites is kept)
    others = [column for column in sites.columns if column not in ("Id",) + MAPPED]
    merged = sites.select("Id", *others).join(mapping, on="Id", how="inner", nulls_equal=True,
                                              maintain_order="left_right")

    # LoB of the contract; structure of the site (in place of STRUCTURE_NAME)
    merged = r_match(merged, "ContractId", portfolio["CONTRACT"], "Id", [("LobTypeId", "LobTypeId")])
    structure_column = "GRM_TE_CF_STRUCTURE" if terrorism else "GRM_TE_CF_STRUCTURE_old"
    structure = _sheet(referentials, "STRUCTURE", {"ID": pl.Float64, structure_column: pl.String})
    merged = r_match(merged.drop("STRUCTURE_NAME"), "StructureTypeId", structure, "ID",
                     [(structure_column, "STRUCTURE_NAME")])
    merged = merged.select("Id", *others, *MAPPED, "LobTypeId")      # STRUCTURE_NAME back in its place

    # geocoding (merge by GeocodeLevelTypeId: inner, sorted by the level, the key first)
    geocoding = _sheet(referentials, "GEOCODE_RESOLUTION",
                       {"ID": pl.Float64, "GEOCODE RESOLUTION": pl.String, "GRM_TE_CF_GEOCODING": pl.Boolean}).rename(
        {"ID": "GeocodeLevelTypeId", "GEOCODE RESOLUTION": "RESOLUTION", "GRM_TE_CF_GEOCODING": "GEOCODING"})
    merged = merged.drop("RESOLUTION")
    lost = merged.join(geocoding, on="GeocodeLevelTypeId", how="anti")
    if lost.height:
        levels = sorted({"missing" if level is None else f"{level:g}" for level in lost["GeocodeLevelTypeId"]})
        log.warning("CHK-GEOCODE-LEVEL", f"{lost.height:,} sites (TIV {lost['TIV'].fill_null(0).sum():,.0f}, NIV "
                    f"{_niv(lost):,.0f}) have a geocoding level ({', '.join(levels)}) that is not in the sheet "
                    "GEOCODE_RESOLUTION of the referentials: as R, they are left out of the exposure.",
                    "SITE", "GeocodeLevelTypeId",
                    hint="check GeocodeLevelTypeId in Clymene; the levels of the sheet are "
                         f"{', '.join(f'{level:g}' for level in geocoding['GeocodeLevelTypeId'])}")
    rest = [column for column in merged.columns if column != "GeocodeLevelTypeId"]
    merged = (merged.join(geocoding, on="GeocodeLevelTypeId", how="inner", maintain_order="left")
              .sort("GeocodeLevelTypeId", maintain_order=True)
              .select("GeocodeLevelTypeId", *rest, "RESOLUTION", "GEOCODING")
              .drop("OccupancyTypeId", "CountryId"))
    portfolio.tables["SITE"] = merged
    logger.info(f"Sites mapped: {merged.height:,} (before: {sites.height:,})")
    return portfolio


def _sheet(referentials, sheet, columns):
    """Columns of a referential sheet as a polars DataFrame of the given types (missing cells: null)."""
    table = referentials[sheet]
    return pl.DataFrame({name: pl.Series(name, [None if value != value else value for value in table[name].tolist()],
                                         dtype=kind, strict=False)
                         for name, kind in columns.items()})


def _check_custom(sites, mapping, log):
    """Warnings for what R does silently with edited files: sites missing (lost), ids written twice (counted
    twice), ids unknown (ignored)."""
    site_ids = sites.select("Id", "NIV")
    missing = site_ids.join(mapping.select("Id").unique(), on="Id", how="anti", nulls_equal=True)
    if missing.height:
        log.warning("CHK-SITEMAP-MISSING", f"{missing.height:,} sites of the exposure (NIV {_niv(missing):,.0f}) are not "
                    "in the mapping files: as R, they are left out of the exposure.", "mapping files", "Id",
                    hint="put back the rows deleted from the files (R tool KNOWN_ISSUES IMP-03)")
    counts = mapping.group_by("Id").agg(rows=pl.len()).filter(pl.col("rows") > 1)
    if counts.height:
        twice = site_ids.join(counts, on="Id", how="inner", nulls_equal=True)
        extra = (twice["NIV"].fill_null(0) * (twice["rows"] - 1)).sum() if twice.height else 0.0
        rows = mapping.join(counts.select("Id"), on="Id", how="semi", nulls_equal=True)
        log.warning("CHK-SITEMAP-TWICE", f"{counts.height:,} ids are written more than once in the mapping files "
                    f"({_rows(rows)}): as R, each row is a copy of the site, its exposure is counted again (NIV "
                    f"+{extra:,.0f}).", "mapping files", "Id",
                    hint="keep one row per site (R tool KNOWN_ISSUES IMP-04)")
    unknown = mapping.join(site_ids.select("Id").unique(), on="Id", how="anti", nulls_equal=True)
    if unknown.height:
        log.warning("CHK-SITEMAP-UNKNOWN", f"{unknown.height:,} rows of the mapping files have an Id that is not in the "
                    f"exposure ({_rows(unknown)}): ignored, as R.", "mapping files", "Id",
                    hint="the ids must be those written by the first pass of this import")
