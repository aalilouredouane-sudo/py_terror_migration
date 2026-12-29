"""Reports of the import run, in the folder import_reports/ of the run (R: Excel files at the root of the output).

    ofiles_non_empty_fields.xlsx       per o-file table, the number of filled cells of each column, read before any
                                       computation (R icd/1 - load_exposure_data_1.R lines 186-188)
    premapping_exposure_summary.xlsx   TIV, NIV and number of risks of the sites before the mapping, by city, country,
                                       entity, LoB, segment, structure, geocoding... (R assess_exposure of
                                       start/0 - functions_vulnerability.R, lines 576-678, called at line 296)
    industrial_sites_exposures.xlsx    industrial site failure: the industrial sites of type 1 and 2, their summaries
                                       and the default selection (R lines 727-829, tc/exposure/industrial.py)

The city of a site is the nearest city of WORLD_CITIES (cities of the package maps of R with at least 50,000
inhabitants, sheet of referentials.xlsx) by the distance between (latitude, longitude) taken as plane coordinates,
as R (exposure_reporting_city, lines 836-911, SearchTrees knnLookup with k = 1). R names the cities city-country and
adds (b), (c)... to a name already taken. Sites without latitude or longitude have no city.

As R, every table of the summary is sorted by decreasing NIV, the groups in the order of their keys when equal (City
tables: then by city). R also draws the sites per city on two maps (Map_Number_sites_per_city.html,
Map_Total_NIV_per_city.html) and the 10 and 100 largest industrial sites on two others: the maps come with the
reports and maps of phase 8.
"""

from pathlib import Path

import numpy as np
import polars as pl
from openpyxl import Workbook
from scipy.spatial import cKDTree

from tc.common.layout import EXPOSURE_SUMMARY_FILE, INDUSTRIAL_REPORT_FILE, NON_EMPTY_FIELDS_FILE
from tc.common.logs import get_logger

logger = get_logger("exposure")

CITY_POPULATION = 50_000            # R: N <- 50000 (line 841)
CITY = "City (world.cities database from package maps)"
COUNTRY = "Country (Clymene database)"

# sheet of the summary -> keys of its groups, in the order of the sheets of R (lines 665-677)
SUMMARY_SHEETS = {
    "Exposure_by_City": ("city", "Country"),
    "Exposure_by_City_LoB_SEGMENT": ("city", "Country", "STEC_LOB", "SEGMENT"),
    "Exposure_by_Country": ("Country",),
    "Exposure_by_Entity_Net_BU": ("Entity", "Network", "BusinessUnit"),
    "Exposure_by_STEC_LoB": ("STEC_LOB",),
    "Exposure_by_STEC_LoBxSEGMENT": ("STEC_LOB", "SEGMENT"),
    "Exposure_by_SEGMENT": ("SEGMENT",),
    "Exposure_by_Structure": ("STRUCTURE_NAME",),
    "Exposure_by_Geocode": ("RESOLUTION",),
    "Exposure_by_Entity": ("Client_name",),
    "Exposure_by_MULTISITE": ("MULTISITE",),
    "Exposure_by_Entity_Net_BU_LoB": ("Entity", "Network", "BusinessUnit", "LoBName"),
}
CONTINENT_SHEETS = ("Exposure_by_City", "Exposure_by_City_LoB_SEGMENT", "Exposure_by_Country")


def non_empty_fields(portfolio):
    """table, column, count: the cells of each column neither missing nor empty text (R: !is.na(s) & s != "", a
    number is never "")."""
    rows = []
    for table, frame in portfolio.tables.items():
        for column, dtype in frame.schema.items():
            values = frame[column]
            filled = values.is_not_null()
            if dtype == pl.String:
                filled = filled & (values != "")
            rows.append((table, column, int(filled.sum())))
    return pl.DataFrame(rows, schema={"table": pl.String, "column": pl.String, "count": pl.Int64}, orient="row")


def city_names(cities):
    """Names of the cities as R: city-country, then (b), (c)... added to a name already taken (lines 846-856)."""
    original = [f"{name}-{country}" for name, country in zip(cities["name"], cities["country.etc"])]
    names = list(original)
    letter = 1
    while True:
        seen, duplicated = set(), []
        for position, name in enumerate(names):
            if name in seen:
                duplicated.append(position)
            seen.add(name)
        if not duplicated:
            return names
        for position in duplicated:
            names[position] = f"{original[position]}({chr(ord('a') + letter)})"
        letter += 1


def nearest_cities(sites, referentials):
    """The located sites (latitude and longitude known) with their nearest city in the column city."""
    table = referentials["WORLD_CITIES"]
    cities = table[table["pop"] >= CITY_POPULATION].reset_index(drop=True)
    names = np.array(city_names(cities), dtype=object)
    located = sites.filter(pl.col("Latitude").is_not_null() & pl.col("Longitude").is_not_null())
    tree = cKDTree(np.column_stack([cities["lat"].to_numpy(float), cities["long"].to_numpy(float)]))
    _, nearest = tree.query(np.column_stack([located["Latitude"].to_numpy(), located["Longitude"].to_numpy()]), k=1)
    return located.with_columns(city=pl.Series(names[nearest].tolist(), dtype=pl.String))


def _sums(sites, keys):
    """TIV, NIV (missing values left out) and NumberofRisks (missing when a RiskCount is) by keys, sorted by
    decreasing NIV, then by the keys (R: group_by, summarise, arrange(desc(NIV)))."""
    return (sites.group_by(list(keys))
            .agg(TIV=pl.col("TIV").sum(), NIV=pl.col("NIV").sum(),
                 NumberofRisks=pl.when(pl.col("RiskCount").null_count() == 0).then(pl.col("RiskCount").sum()))
            .sort(list(keys), nulls_last=True)
            .sort("NIV", descending=True, maintain_order=True))


def exposure_summary(sites, referentials):
    """{sheet: table} of premapping_exposure_summary.xlsx, with the column names of R."""
    countries = referentials["COUNTRY"]
    continent = pl.DataFrame({"Country": [str(name) for name in countries["NAME"]],
                              "CONTINENT": [None if value is None else str(value)
                                            for value in countries["CONTINENT_L"]]}).unique("Country", keep="first")
    located = nearest_cities(sites, referentials)
    sheets = {}
    for sheet, keys in SUMMARY_SHEETS.items():
        table = _sums(located if "city" in keys else sites, keys)
        if sheet in CONTINENT_SHEETS:
            table = table.join(continent, on="Country", how="left", maintain_order="left")
        if "city" in keys:
            # R: merge on Country (Country first), arrange(desc(NIV), city) (already in this order), columns renamed
            table = (table.select("Country", "city", *keys[2:], "TIV", "NIV", "NumberofRisks", "CONTINENT")
                     .rename({"Country": COUNTRY, "city": CITY}))
        elif sheet == "Exposure_by_Country":
            table = table.select("Country", "TIV", "NIV", "NumberofRisks", "CONTINENT")
        sheets[sheet] = table
    return sheets, located


def write_workbook(path, sheets):
    """One sheet per table, its column names in the first row."""
    workbook = Workbook(write_only=True)
    for name, table in sheets.items():
        worksheet = workbook.create_sheet(name)
        worksheet.append(list(table.columns))
        for row in table.iter_rows():
            worksheet.append(list(row))
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    workbook.save(path)
    return Path(path)


def write_non_empty_fields(portfolio, folder):
    """ofiles_non_empty_fields.xlsx: one sheet per o-file table, its columns and their count of filled cells."""
    fields = non_empty_fields(portfolio)
    sheets = {table: fields.filter(pl.col("table") == table).select("column", "count")
              for table in portfolio.tables}
    return write_workbook(Path(folder) / NON_EMPTY_FIELDS_FILE, sheets)


def write_exposure_summary(sites, referentials, folder):
    """premapping_exposure_summary.xlsx; returns its path."""
    sheets, located = exposure_summary(sites, referentials)
    path = write_workbook(Path(folder) / EXPOSURE_SUMMARY_FILE, sheets)
    logger.info(f"Exposure summary written in {path} ({located.height:,} located sites in "
                f"{sheets['Exposure_by_City'].height:,} cities)")
    return path


def write_industrial_report(found, folder):
    """industrial_sites_exposures.xlsx from the result of tc.exposure.industrial.industrial_sites."""
    selection = found["extracted"][[position - 1 for position in found["selection"]]]
    sheets = {"Industrial_CF1_TIV": found["summaries"][1], "Industrial_CF1": found["types"][1],
              "Industrial_CF2_TIV": found["summaries"][2], "Industrial_CF2": found["types"][2],
              "Default_selected_sites": selection}
    return write_workbook(Path(folder) / INDUSTRIAL_REPORT_FILE, sheets)
