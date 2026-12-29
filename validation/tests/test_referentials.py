"""referentials.xlsx (tc/inputs/referentials.py): same values as the R tool reads in its www/ folder."""

import subprocess
import tempfile
import unittest
from pathlib import Path

from openpyxl import load_workbook

from paths import PARITY_DIR, R_TOOL_DIR, TOOL_DIR, r_environment, rscript
from tc.common.csv_format import read_csv_table
from tc.inputs.referentials import REFERENTIALS_FILE, TABLE_COLUMNS, ReferentialsError, read_referentials
from tests.evidence import TraceableTestCase

# sheet of referentials.xlsx -> table exported by dump_r_referentials.R
R_TABLES = {
    "ENTITY": "ENTITY", "NETWORK": "NETWORK", "BUSINESS_UNIT": "BUSINESS_UNIT", "LOB": "LOB",
    "OCCUPANCY": "OCCUPANCY", "STRUCTURE": "STRUCTURE", "GEOCODE_RESOLUTION": "GEOCODE_RESOLUTION",
    "COUNTRY": "COUNTRY", "FREQ_CORRELATION": "TERROR_FREQ_CORRELATION", "AREA_PROFILES": "YELT_AREA_PROFILE",
    "WEIGHT_TARGETS": "WEIGHTS_Target_mapping", "WEIGHT_CLASSES": "WEIGHTS_CLASSES_mapping", "CITIES": "CITIES",
    "WORLD_CITIES": "WORLD_CITIES",
}
R_COLUMN_NAMES = {"GEOCODE RESOLUTION": "GEOCODE.RESOLUTION"}      # read.xlsx: spaces of the headers become dots
R_COLUMNS_DROPPED = {"FORMAT"}                                      # constant column of the Clymene sheets
# read.xlsx reads the text "NA" as a missing value (na.strings = "NA"): Namibia (ISO2 NA) and North
# America (continent NA) are missing in R. referentials.xlsx keeps the text; these columns are not used
# by the R code (no reference to CNTRY_S nor CONTINENT_S).
TEXT_NA_READ_AS_MISSING_BY_R = {("COUNTRY", "CNTRY_S"): 1, ("COUNTRY", "CONTINENT_S"): 41}


def _r_value(text, r_class):
    """Value of a cell of the R dump: None for NA, float for numeric (hexadecimal), bool, or text."""
    if text == "NA":
        return None
    if r_class == "numeric":
        return float.fromhex(text)
    if r_class in ("integer", "integer64"):
        return float(text)
    if r_class == "logical":
        return text == "TRUE"
    return text


def _ours(value, r_class):
    """Value of referentials.xlsx in the form of the R value."""
    if value is None or (isinstance(value, float) and value != value):
        return None
    if r_class in ("numeric", "integer", "integer64"):
        return float(value)
    if r_class == "logical":
        return bool(value)
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value)


class ReferentialsTest(TraceableTestCase):
    def setUp(self):
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()
        super().tearDown()

    def r_dump(self):
        out = self.folder / "r_dump"
        process = subprocess.run([str(rscript()), str(PARITY_DIR / "dump_r_referentials.R"), str(R_TOOL_DIR), str(out)],
                                 capture_output=True, text=True, env=r_environment())
        self.assertEqual(process.returncode, 0, process.stderr)
        classes, _ = read_csv_table(out / "tables.csv")
        r_classes = {}
        for table, column, r_class in zip(classes["table"], classes["column"], classes["class"]):
            r_classes.setdefault(table, {})[column] = r_class
        tables = {table: read_csv_table(out / f"{table}.csv")[0] for table in r_classes}
        return tables, r_classes

    def compare(self, label, ours, r_table, r_classes, column_map):
        """Every row and every column of ours equal to the R table (column_map: ours -> R name)."""
        self.check_equal(f"{label}: rows", len(ours), len(r_table))
        compared = mismatches = 0
        first = ""
        for column, r_column in column_map.items():
            r_class = r_classes[r_column]
            text_na = 0
            for row, (value, text) in enumerate(zip(ours[column], r_table[r_column])):
                compared += 1
                if value == "NA" and text == "NA":
                    text_na += 1            # text NA in referentials.xlsx, missing in R
                elif _ours(value, r_class) != _r_value(text, r_class):
                    mismatches += 1
                    first = first or f"{column} row {row + 1}: {value!r} vs R {text!r}"
            if text_na or (label, column) in TEXT_NA_READ_AS_MISSING_BY_R:
                self.check_equal(f"{label} {column}: text NA read as missing by R (column not used by R)",
                                 text_na, TEXT_NA_READ_AS_MISSING_BY_R.get((label, column), 0))
        self.check_equal(f"{label}: values different from R ({compared} compared)", mismatches, 0)
        if first:
            self.fail(f"{label}: first difference {first}")
        return compared

    def test_same_values_as_r(self):
        """[RFD-001] Every value of referentials.xlsx is the value the R tool reads in www/

        Purpose: replacing the www/ folder of the R tool by one referentials.xlsx must change no value
            used by the model: Clymene tables, frequency correlation, area profiles, weights, cities,
            Terrorism damage curves; nor the cities of the package maps that the import report uses.
        Source: www/ of the R tool read by R 3.5.2 with the code of the tool (dump_r_referentials.R:
            read_all_sheets, matrix of icd/1 - load_exposure_data_1.R lines 46-51, weights and cities of
            yelt/3 - yelt_generation.R, list_struct of list_struct_TE.RData, world.cities of the package maps with
            at least 50,000 inhabitants as start/0 - functions_vulnerability.R lines 839-845); tool/referentials.xlsx as
            built by parity/build_referentials.py (until the model owner updates it).
        Expected: same rows in the same order and every cell equal (numbers exactly, in binary) for the
            14 tables (8,878 cities of the package maps) and the 5 regions of the weights; the damage curves equal for the 11 charges x 8
            structures (23,360 values); the only R columns not kept are FORMAT and columns without any
            value; the only cells read differently are the text "NA" that R reads as missing, in the
            columns CNTRY_S (1) and CONTINENT_S (41) of COUNTRY, not used by the R code.
        """
        if rscript() is None:
            self.skipTest("Rscript of R 3.5.2 not found (set TC_RSCRIPT)")
        referentials = read_referentials(TOOL_DIR / REFERENTIALS_FILE)
        r_tables, r_classes = self.r_dump()
        total = 0
        for sheet, r_name in R_TABLES.items():
            ours = referentials[sheet]
            column_map = {column: R_COLUMN_NAMES.get(column, column) for column in ours.columns}
            if sheet == "WEIGHT_CLASSES":
                ours = ours.assign(**{"class": [name.replace(" ", ".") for name in ours["class"]]})
            total += self.compare(sheet, ours, r_tables[r_name], r_classes[r_name], column_map)
            dropped = set(r_classes[r_name]) - set(column_map.values())
            empty = {column for column in dropped if set(r_tables[r_name][column]) <= {"NA"}}
            self.check_equal(f"{sheet}: R columns not kept, other than FORMAT and empty columns",
                             sorted(dropped - R_COLUMNS_DROPPED - empty), [])

        weights = referentials["WEIGHTS"]
        regions = sorted(set(weights["Region"]))
        r_regions = sorted(table[len("WEIGHTS_"):] for table in r_tables
                           if table.startswith("WEIGHTS_") and table not in ("WEIGHTS_Target_mapping",
                                                                             "WEIGHTS_CLASSES_mapping"))
        self.check_equal("regions of the weights", regions, r_regions)
        for region in regions:
            ours = weights[weights["Region"] == region].reset_index(drop=True)
            column_map = {"Targets": "Targets"}
            column_map.update({name: name.replace(" ", ".") for name in referentials.weight_classes})
            total += self.compare(f"WEIGHTS {region}", ours, r_tables[f"WEIGHTS_{region}"],
                                  r_classes[f"WEIGHTS_{region}"], column_map)

        curves = referentials["DAMAGE_CURVES_TE"]
        r_curves = r_tables["DAMAGE_CURVES_TE"]
        self.check_equal("damage curves: values", len(curves), len(r_curves))
        same = all(float(tnt) == ours_tnt and structure == ours_structure and int(index) == ours_index
                   and float.fromhex(ratio) == ours_ratio
                   for tnt, structure, index, ratio, ours_tnt, ours_structure, ours_index, ours_ratio in zip(
                       r_curves["TNT"], r_curves["STRUCTURE"], r_curves["INDEX"], r_curves["DAMAGE_RATIO"],
                       curves["TNT_KG"], curves["STRUCTURE"], curves["DISTANCE_INDEX"], curves["DAMAGE_RATIO"]))
        self.check_true("damage curves: every value equal to R (charge, structure, index, ratio)", same)
        self.check_equal("damage curves: charges", sorted(set(curves["TNT_KG"])),
                         [50.0, 91.0, 165.7, 301.7, 549.3, 1000.0, 1820.6, 3314.6, 6034.4, 10986.1, 20001.0])
        self.check_equal("cells of the tables compared with R", total, 51812)

    def test_reading_errors(self):
        """[RFD-002] A referentials.xlsx with a sheet or a column missing is refused, naming what is missing

        Purpose: the model owner edits referentials.xlsx in Excel; a sheet renamed or a column deleted
            must stop the run with a clear message instead of a wrong reading (R read the LoB flag by
            its position, column 5).
        Source: tc/inputs/referentials.py read_referentials; R: mapping_LOBS[, 5] in
            elt/2 - vulnerability_property.R.
        Expected: ReferentialsError naming the sheet LOB when it is missing, the column alpha when it is
            deleted, the weight class "Over 600kg" when its column of WEIGHTS is deleted; the shipped file
            is read with every sheet of TABLE_COLUMNS, and a column moved is still read by its name.
        """
        source = TOOL_DIR / REFERENTIALS_FILE
        referentials = read_referentials(source)
        self.check_equal("sheets read", sorted(referentials.tables), sorted(TABLE_COLUMNS))

        cases = (("LOB", None, "LOB"), ("LOB", "alpha", "alpha"), ("WEIGHTS", "Over 600kg", "Over 600kg"))
        for index, (sheet, column, expected) in enumerate(cases):
            workbook = load_workbook(source)
            if column is None:
                del workbook[sheet]
            else:
                worksheet = workbook[sheet]
                position = [cell.value for cell in worksheet[1]].index(column) + 1
                worksheet.delete_cols(position)
            path = self.folder / f"broken_{index}.xlsx"
            workbook.save(path)
            with self.assertRaises(ReferentialsError) as error:
                read_referentials(path)
            self.check_true(f"{sheet} {column or '(sheet)'}: named in the error", expected in str(error.exception),
                            str(error.exception))

        workbook = load_workbook(source)
        worksheet = workbook["LOB"]
        worksheet.move_range("A1:A8", rows=0, cols=10)       # ID moved to the far right
        worksheet.delete_cols(1)
        moved = self.folder / "moved.xlsx"
        workbook.save(moved)
        lob = read_referentials(moved)["LOB"]
        self.check_equal("column moved: alpha of PROPERTY_PER", float(lob.loc[lob["NAME"] == "PROPERTY_PER", "alpha"].iloc[0]),
                         0.9)
        self.check_equal("column moved: IDs", list(lob["ID"]), [8, 9, 10, 11, 12, 13, 14])


if __name__ == "__main__":
    unittest.main()
