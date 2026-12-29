"""Referentials of the model: referentials.xlsx in the tool folder (the www/ folder of the R tool).

One workbook, one sheet per table, a Read me sheet saying where each table comes from. Built once
from www/ by validation/parity/build_referentials.py (every value checked against www/, test
RFD-001); updated afterwards by the model owner in Excel.

    sheet                from (R tool)                                          used by
    ENTITY, NETWORK, BUSINESS_UNIT, LOB, OCCUPANCY, STRUCTURE, GEOCODE_RESOLUTION, COUNTRY
                         www/CLYMENE_REFERENCE_TABLES.xlsx (Clymene year N),     import, ELT
                         columns FORMAT and empty columns removed
    FREQ_CORRELATION     same file, TERROR_FREQ_CORRELATION: the countries in     YELT
                         scope (TE_CF_Scope), values instead of array formulas
    AREA_PROFILES        same file, YELT_AREA_PROFILE                           YELT (weighting 1)
    WEIGHTS              www/WEIGHTS_DISTRIBUTION.xlsx, one sheet per region,    YELT (weighting 1)
                         in one table (Region, Targets, weight classes in order)
    WEIGHT_TARGETS       same file, Target_mapping                              YELT (weighting 1)
    WEIGHT_CLASSES       same file, CLASSES_mapping                             YELT (weighting 1)
    CITIES               www/Referentiel_villes_osm.csv                          YELT (weighting 1), maps
    DAMAGE_CURVES_TE     www/Structure Lists/list_struct_TE.RData                ELT (Terrorism)
    WORLD_CITIES         package maps of R (world.cities): the cities with at   import (exposure summary:
                         least 50,000 inhabitants                                nearest city of each site)

Not taken from www/ (not used by the R tool, or replaced): the sheets CLIENT, TCD-SEG, SEGMENT, BENCH;
the Clymene referentials of the years N-1 and N-2 (AoC only); CLYMENE_OFILE_REFERENCE.xlsx (columns of
the o-files, in the code of the import); the user guide.

Column names are those of the R tool, so that the code of each phase can be compared with R.
The tables are read by column name, never by position (R read the LoB flag as column 5).
"""

from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

REFERENTIALS_FILE = "referentials.xlsx"
README_SHEET = "Read me"

# sheet -> columns (in this order). WEIGHTS: Region, Targets, then the classes of WEIGHT_CLASSES;
# FREQ_CORRELATION: NAME, then one column per country of the rows.
TABLE_COLUMNS = {
    "ENTITY": ("ID_CLIENT", "ID", "NAME", "SHORTNAME", "CLIENT_NAME"),
    "NETWORK": ("ID", "NAME", "SHORTNAME", "DESCRIPTION"),
    "BUSINESS_UNIT": ("ID_CLIENT", "ID", "NAME", "SHORTNAME", "CLIENT_NAME"),
    "LOB": ("ID", "NAME", "SHORTNAME", "GRM_TE_CF_LOB", "alpha", "beta"),
    "OCCUPANCY": ("ID", "NAME", "DESCRIPTION", "LOB", "LOB_OCC", "GRM_TE_CF_INDUSTRIAL"),
    "STRUCTURE": ("ID", "NAME", "DESCRIPTION", "GRM_TE_CF_STRUCTURE", "GRM_TE_CF_STRUCTURE_old"),
    "GEOCODE_RESOLUTION": ("ID", "GEOCODE RESOLUTION", "GRM_TE_CF_GEOCODING"),
    "COUNTRY": ("ID", "NAME", "CNTRY_L", "CNTRY_S", "CONTINENT_S", "CONTINENT_L"),
    "FREQ_CORRELATION": ("NAME",),
    "AREA_PROFILES": ("PROFILE", "PRIORITY", "WEIGHT_TYPE", "WEIGHT", "TNT_SECONDARY_FLOOR"),
    "WEIGHTS": ("Region", "Targets"),
    "WEIGHT_TARGETS": ("Targets", "Shortname"),
    "WEIGHT_CLASSES": ("class", "min", "max"),
    "CITIES": ("Country", "Nom_FR", "Name", "RELATION_ID", "ID", "NODE_ID", "Continent"),
    "DAMAGE_CURVES_TE": ("TNT_KG", "STRUCTURE", "DISTANCE_INDEX", "DAMAGE_RATIO"),
    "WORLD_CITIES": ("name", "country.etc", "pop", "lat", "long"),
}

TABLE_NOTES = {
    "ENTITY": "Clymene entities (import: name of the entity of each contract).",
    "NETWORK": "Clymene distribution networks (import).",
    "BUSINESS_UNIT": "Clymene business units (import).",
    "LOB": "Clymene LoBs: GRM_TE_CF_LOB = LoB modelled; alpha / beta = split of the values into B / C / I "
           "(read from the code in the R tool, same values).",
    "OCCUPANCY": "Clymene occupancies; GRM_TE_CF_INDUSTRIAL = 2 for the Seveso sites (industrial site failure).",
    "STRUCTURE": "Clymene structures and the structure type of the damage curves.",
    "GEOCODE_RESOLUTION": "Clymene geocoding resolutions; GRM_TE_CF_GEOCODING = resolution kept.",
    "COUNTRY": "Clymene countries and continents.",
    "FREQ_CORRELATION": "Correlation of the frequencies of the countries in scope (identity matrix: independent "
                        "countries, intended).",
    "AREA_PROFILES": "Profiles of the grid points of the areas and their secondary severity floor (weighting 1).",
    "WEIGHTS": "Weight of each target, per region and per class of charge (weighting 1).",
    "WEIGHT_TARGETS": "Short name of each target; -99 = target not used.",
    "WEIGHT_CLASSES": "Classes of charge (kg TNT) of the weights.",
    "CITIES": "OSM cities: the region (Continent) of an area named as a city (weighting 1).",
    "DAMAGE_CURVES_TE": "Terrorism damage ratio by charge, structure type and distance: the value at DISTANCE_INDEX "
                        "applies to a site at a distance from DISTANCE_INDEX - 1 to DISTANCE_INDEX metres (index 1: "
                        "under 1 metre); the last index of a curve is never used (as R). "
                        "Exists for the 11 charges of the 12-charge resolution only.",
    "WORLD_CITIES": "Cities of the world with at least 50,000 inhabitants (package maps of R): each located site is "
                    "given its nearest city in the exposure summary of the import.",
}


class ReferentialsError(ValueError):
    """referentials.xlsx misses a sheet or a column."""


@dataclass
class Referentials:
    """Tables of referentials.xlsx: tables[sheet] is a pandas DataFrame with the columns of TABLE_COLUMNS."""
    path: Path
    tables: dict = field(default_factory=dict)

    def __getitem__(self, sheet):
        return self.tables[sheet]

    @property
    def weight_classes(self):
        return list(self.tables["WEIGHT_CLASSES"]["class"])

    @property
    def frequency_correlation(self):
        """Correlation matrix of the countries: DataFrame indexed and labelled by the country codes."""
        table = self.tables["FREQ_CORRELATION"]
        return table.set_index("NAME")


def default_referentials_path(tool_dir):
    return Path(tool_dir) / REFERENTIALS_FILE


# ---------------------------------------------------------------------------- writing

_HEADER_FILL = PatternFill("solid", fgColor="D9DDEF")
_TITLE_FILL = PatternFill("solid", fgColor="00008F")


def write_referentials(path, tables, sources):
    """Write referentials.xlsx: tables {sheet: DataFrame}, sources {sheet: text of the Read me}."""
    workbook = Workbook()
    readme = workbook.active
    readme.title = README_SHEET
    readme["B1"] = "TERRORISM & CONFLAGRATION – REFERENTIALS"
    readme["B1"].font = Font(bold=True, size=14, color="FFFFFF")
    for column in "BCD":
        readme[f"{column}1"].fill = _TITLE_FILL
    readme["B2"] = ("Tables of the model, read by the tool by sheet and column name. Edit the values, never the "
                    "sheet or column names.")
    readme["B2"].font = Font(italic=True, color="595959")
    for column, header in zip("BCD", ("Sheet", "Content", "Source")):
        cell = readme[f"{column}4"]
        cell.value, cell.font, cell.fill = header, Font(bold=True), _HEADER_FILL
    for row, sheet in enumerate(tables, start=5):
        readme[f"B{row}"], readme[f"C{row}"], readme[f"D{row}"] = sheet, TABLE_NOTES[sheet], sources[sheet]
        for column in "CD":
            readme[f"{column}{row}"].alignment = Alignment(wrap_text=True, vertical="top")
    for column, width in zip("ABCD", (2, 22, 80, 60)):
        readme.column_dimensions[column].width = width

    for sheet, table in tables.items():
        worksheet = workbook.create_sheet(sheet)
        worksheet.append(list(table.columns))
        for cell in worksheet[1]:
            cell.font, cell.fill = Font(bold=True), _HEADER_FILL
        for row in table.itertuples(index=False):
            worksheet.append([None if _is_missing(value) else _plain(value) for value in row])
        worksheet.freeze_panes = "B2" if sheet == "FREQ_CORRELATION" else "A2"
        for index, name in enumerate(table.columns, start=1):
            width = 60 if name == "DESCRIPTION" else max(10, min(40, len(str(name)) + 4))
            worksheet.column_dimensions[get_column_letter(index)].width = width
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    workbook.save(path)


def _is_missing(value):
    return value is None or (isinstance(value, float) and value != value)


def _plain(value):
    """numpy scalars to Python values (openpyxl writes Python types)."""
    return value.item() if hasattr(value, "item") else value


# ---------------------------------------------------------------------------- reading

def read_referentials(path):
    """Read referentials.xlsx; raises ReferentialsError when a sheet or a column is missing."""
    path = Path(path)
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        missing = [sheet for sheet in TABLE_COLUMNS if sheet not in workbook.sheetnames]
        if missing:
            raise ReferentialsError(f"{path.name}: sheet(s) missing: {', '.join(missing)}")
        referentials = Referentials(path)
        for sheet, expected in TABLE_COLUMNS.items():
            rows = list(workbook[sheet].iter_rows(values_only=True))
            # columns found by their header, wherever they are (a column moved leaves an empty one)
            positions = {name: index for index, name in enumerate(rows[0] if rows else ()) if name is not None}
            absent = [name for name in expected if name not in positions]
            if absent:
                raise ReferentialsError(f"{path.name}, sheet {sheet}: column(s) missing: {', '.join(absent)}")
            data = [[row[index] if index < len(row) else None for index in positions.values()]
                    for row in rows[1:] if any(value is not None for value in row)]
            referentials.tables[sheet] = pd.DataFrame(data, columns=list(positions))
        classes = referentials.weight_classes
        absent = [name for name in classes if name not in referentials.tables["WEIGHTS"].columns]
        if absent:
            raise ReferentialsError(f"{path.name}, sheet WEIGHTS: column(s) of the weight classes missing: "
                                    f"{', '.join(absent)}")
        return referentials
    finally:
        workbook.close()
