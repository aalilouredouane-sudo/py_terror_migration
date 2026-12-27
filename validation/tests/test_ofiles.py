"""Clymene o-files and Notus cube (tc/inputs/ofiles.py): found, read as R reads them, checked."""

import csv
import math
import shutil
import subprocess
import tempfile
from pathlib import Path

import polars as pl

from paths import PARITY_DIR, R_TEST_INPUTS, R_TOOL_DIR, r_environment, rscript
from tc.common.issues import ERROR, WARNING, IssueLog
from tc.common.layout import CHECKS_FILE, PARAMETERS_FILE
from tc.inputs.ofiles import (OFILE_TABLES, check_ofile_columns, find_ofiles, read_notus_cube, read_ofile)
from tc.inputs.parameters import build_parameters_workbook
from tc.run import orchestration
from tests.evidence import TraceableTestCase

OFILES = R_TEST_INPUTS / "terrorism" / "ofiles"
NOTUS_FAKE = R_TEST_INPUTS / "terrorism" / "notus_FAKE" / "Notus_cube_FAKE.csv"
NOTUS_CASES = (NOTUS_FAKE, R_TEST_INPUTS / "cases" / "notus_half_sites" / "Notus_cube.csv",
               R_TEST_INPUTS / "cases" / "notus_net_zero" / "Notus_cube.csv")
R_NA = "<NA>"                                      # missing value written by dump_r_ofiles.R
NOTUS_HEADER = "SiteId,Coverage,GulExposure,NetExposure\n"
NOTUS_SITE_2 = "2,B,10,5\n2,C,20,10\n2,I,0,0\n"

# O-file written by hand (o-file folder of the R test with this CONTRACT): missing values, "NA" text, quotes,
# spaces, a column the tool does not read (OFL-002).
CRAFTED_CONTRACT = (
    "Id;OriginalId;OriginalName;ClientName;LobTypeId;EntityTypeId;NetworkTypeId;BusinessUnitTypeId;Udf1\n"
    "1;NA;;NULL;10;419;410;469;x\n"
    '2;A B;"Quoted; with semicolon";C;NULL;;410;469;y\n'
    "3; spaced ;x;NA;1e3;419.5;410;469;\n"
)

# Notus cubes written by hand: cube, R result (R 3.5.2 with dplyr 1.0, as in production: ENV-02, IMP-15,
# IMP-17), site 1 as R gives it (SiteId, B, C, I, TIV, NIV; one tuple per row R keeps), checks of the tool (NOT-002).
NOTUS_R_CASES = (
    ("coverage I missing", NOTUS_HEADER + "1,B,1,1\n1,C,2,2\n" + NOTUS_SITE_2, "site 1 dropped without message",
     [], {"CHK-NOTUS-COVERAGE"}),
    ("coverage B twice", NOTUS_HEADER + "1,B,1,1\n1,B,2,2\n1,C,2,2\n1,I,3,3\n" + NOTUS_SITE_2,
     "site 1 kept twice, its exposure counted twice", [(1.0, 1.0, 2.0, 3.0, 8.0, 8.0), (1.0, 2.0, 2.0, 3.0, 8.0, 8.0)],
     {"CHK-NOTUS-COVERAGE"}),
    ("coverage X", NOTUS_HEADER + "1,B,1,1\n1,C,2,2\n1,I,3,3\n1,X,31,16\n" + NOTUS_SITE_2,
     "X added to the TIV and NIV of site 1", [(1.0, 1.0, 2.0, 3.0, 37.0, 22.0)], {"CHK-NOTUS-COVERAGE"}),
    ("coverage b in lower case", NOTUS_HEADER + "1,b,1,1\n1,C,2,2\n1,I,3,3\n" + NOTUS_SITE_2,
     "site 1 dropped without message (no B)", [], set()),
)
NOTUS_COLUMNS = ("SiteId", "BValue", "CValue", "IValue", "TIV", "NIV")

# O-files left empty by the R test and by CHE: FAKE rows written for OFL-005 (file -> full Clymene header).
FAKE_HEADERS = {
    "output.FILE_LAYER_SITE_CONSTRAINT.txt":
        "OriginalId;ContractId;LayerId;SiteId;PerilTypeId;LayerPerilConstraintOrder;Deduct;BcDeduct;BDeduct;CDeduct;"
        "IDeduct;Limit;BcLimit;BLimit;CLimit;ILimit;MinDeduct;BcMinDeduct;BMinDeduct;CMinDeduct;IMinDeduct;MaxDeduct;"
        "BcMaxDeduct;BMaxDeduct;CMaxDeduct;IMaxDeduct",
    "output.FILE_CONTRACT_SITE_CONSTRAINT.txt":
        "OriginalId;ContractId;SiteId;PerilTypeId;Deduct;BcDeduct;BDeduct;CDeduct;IDeduct;Limit;BcLimit;BLimit;CLimit;"
        "ILimit;MinDeduct;BcMinDeduct;BMinDeduct;CMinDeduct;IMinDeduct;MaxDeduct;BcMaxDeduct;BMaxDeduct;CMaxDeduct;"
        "IMaxDeduct",
    "output.FILE_SITE_FACULTATIVE.txt": "OriginalId;SiteId;XsPoint;LayerAmount;Share;ApplicationOrder;Surplus;Premium",
    "output.FILE_LAYER_FACULTATIVE.txt": "OriginalId;PolicyId;XsPoint;LayerAmount;Share;ApplicationOrder;Surplus;Premium",
    "output.FILE_LAYER_SITE_EXCLUSION.txt": "ContractId;LayerId;SiteId;PerilTypeId",
}
FAKE_ROWS = 200
PERIL_IDS = ("1", "2", "10", "14", "29")         # ALL, TE, ... as in the o-files of the R test


def write_fake_ofiles(folder, seed=20261227):
    """Write FAKE rows into the o-files of folder that the R test leaves empty or nearly: ids taken from its SITE,
    CONTRACT and LAYER files; amounts written as Clymene writes them (4 decimals, shares with 13), with empty
    cells, NULL, integers, a scientific notation and large values. Returns {file: rows written}."""
    random = __import__("random").Random(seed)

    def ids(name, column):
        with open(folder / name, newline="", encoding="utf-8-sig") as handle:
            return [row[column] for row in csv.DictReader(handle, delimiter=";")]

    sites, site_contracts = ids("output.FILE_SITE.txt", "Id"), ids("output.FILE_SITE.txt", "ContractId")
    layers, layer_contracts = ids("output.FILE_LAYER.txt", "Id"), ids("output.FILE_LAYER.txt", "ContractId")

    def amount(empty=0.6):
        draw = random.random()
        if draw < empty:
            return ""
        if draw < empty + 0.05:
            return "NULL"
        if draw < empty + 0.08:
            return str(random.randint(0, 10 ** 6))
        if draw < empty + 0.09:
            return f"{random.uniform(1, 9):.3f}e+0{random.randint(3, 8)}"
        return f"{random.choice((random.uniform(0, 5000), random.uniform(1e5, 5e9))):.4f}"

    def share():
        return random.choice(("", "1.0000000000000", f"{random.random():.13f}"))

    written = {}
    for name, header in FAKE_HEADERS.items():
        columns = header.split(";")
        lines = [header]
        for number in range(FAKE_ROWS):
            index = random.randrange(len(sites))
            layer = random.randrange(len(layers))
            values = {"OriginalId": random.choice((f"{random.randint(10 ** 7, 10 ** 8)}_FAKE", "", "NA")),
                      "ContractId": layer_contracts[layer] if "Layer" in header else site_contracts[index],
                      "LayerId": layers[layer], "SiteId": sites[index], "PolicyId": layers[layer],
                      "PerilTypeId": random.choice(PERIL_IDS), "LayerPerilConstraintOrder": str(random.randint(1, 3)),
                      "ApplicationOrder": str(random.randint(1, 2)), "Share": share(),
                      "Surplus": random.choice(("", "0", "1"))}
            lines.append(";".join(values[column] if column in values else amount() for column in columns))
        (folder / name).write_text("\ufeff" + "\n".join(lines) + "\n", encoding="utf-8")
        written[name] = FAKE_ROWS
    return written


def read_r_table(path):
    """{column: [values]} of a table written by dump_r_ofiles.R: doubles from hexadecimal, missing as None."""
    with open(path, newline="", encoding="utf-8") as handle:
        rows = list(csv.reader(handle))
    columns = {name: [] for name in rows[0]}
    for row in rows[1:]:
        for name, value in zip(rows[0], row):
            columns[name].append(value)
    return columns


def r_value(text, number):
    if text == R_NA:
        return None
    return float.fromhex(text) if number else text


def notus_rows(r_columns):
    """Sorted rows (SiteId, BValue, CValue, IValue, TIV, NIV) of a Notus cube aggregated by R."""
    return sorted(zip(*[[r_value(text, True) for text in r_columns[column]] for column in NOTUS_COLUMNS]))


def one_bit_apart(a, b):
    """Two doubles next to each other (fread does not always round to the nearest double)."""
    return isinstance(a, float) and isinstance(b, float) and math.nextafter(a, b) == b


def table_differences(tool, r_columns, types):
    """(column, row, tool, R) of every value that differs, numbers compared to the bit; and the number of values
    where R is one bit away from the tool."""
    differences, one_bit = [], 0
    for column, kind in types.items():
        number = kind == "numeric"
        expected = [r_value(text, number) for text in r_columns[column]]
        actual = tool[column].to_list()
        if len(actual) != len(expected):
            differences.append((column, "rows", len(actual), len(expected)))
            continue
        for row, (a, e) in enumerate(zip(actual, expected), start=1):
            if a != e and one_bit_apart(a, e):
                one_bit += 1
            elif a != e:
                differences.append((column, row, a, e))
    return differences, one_bit


def not_nearest(tool, path, types):
    """(column, row, tool, text) of every number of the tool that is not float(text) of the file, the nearest
    double of the text written (Python rounds correctly)."""
    with open(path, newline="", encoding="utf-8-sig") as handle:
        rows = list(csv.reader(handle, delimiter=";"))
    header = rows[0]
    wrong = []
    for column, kind in types.items():
        if kind != "numeric":
            continue
        position = header.index(column)
        for row, (line, value) in enumerate(zip(rows[1:], tool[column].to_list()), start=1):
            text = line[position].strip()
            nearest = None if text in ("", "NULL") else float(text)
            if value != nearest:
                wrong.append((column, row, value, text))
    return wrong


class OfilesTest(TraceableTestCase):
    def setUp(self):
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()
        super().tearDown()

    def ofile_folder(self, name, replace=None, drop=()):
        """Copy of the o-file folder of the R test, with files replaced {name: text} or left out."""
        folder = self.root / name
        folder.mkdir()
        for path in OFILES.iterdir():
            if path.name not in drop:
                shutil.copyfile(path, folder / path.name)
        for file_name, text in (replace or {}).items():
            (folder / file_name).write_text(text, encoding="utf-8")
        return folder

    def r_dump(self, ofile_folder, cubes=()):
        if rscript() is None:
            self.skipTest("Rscript of R 3.5.2 not found (set TC_RSCRIPT)")
        out = self.root / f"r_dump_{len(list(self.root.iterdir()))}"
        process = subprocess.run([str(rscript()), str(PARITY_DIR / "dump_r_ofiles.R"), str(R_TOOL_DIR), str(out),
                                  str(ofile_folder)] + [str(path) for path in cubes],
                                 capture_output=True, text=True, env=r_environment())
        self.assertEqual(process.returncode, 0, process.stderr)
        return out

    def tool_tables(self, folder):
        log = IssueLog()
        layouts = check_ofile_columns(find_ofiles(folder, log), log)
        tables = {table: read_ofile(layout, table, log) for table, layout in layouts.items()}
        return tables, log

    def test_columns_and_parity_with_r(self):
        """[OFL-001] The o-files are read with the columns, types and values of R

        Purpose: OFILE_TABLES replaces www/CLYMENE_OFILE_REFERENCE.xlsx; a column or a type missed, or a value
            read differently ("NULL", "NA", empty cell, number), would change the exposure of the import.
        Source: R 3.5.2 running icd/1 - load_exposure_data_1.R lines 59-72 (columns and types of the workbook),
            74-84 (o-files found) and its 11 fread(..., na.strings = "NULL", select = ...) calls as written
            (validation/parity/dump_r_ofiles.R), on the o-files of the R tests (terrorism/ofiles, 28,000 lines).
        Expected: the columns and types of each o-file are those of the workbook (LAYER_SITE_EXCLUSION: no
            sheet, the 4 columns of the file); every value equal to R, numbers to the bit, missing where R has NA;
            except numbers where fread is one bit away from the nearest double of the text (fewer than 10): the
            tool gives the nearest double of every number written (float of the text).
        """
        out = self.r_dump(OFILES)
        labels = {}
        with open(out / "labels.csv", newline="", encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                labels.setdefault(row["table"], {})[row["column"]] = row["type"]
        expected = {table: types for table, (_, types) in OFILE_TABLES.items() if table != "LAYER_SITE_EXCLUSION"}
        self.check_equal("columns and types of the reference workbook", labels, expected)
        exclusion = read_r_table(out / "ofile_LAYER_SITE_EXCLUSION.csv")
        self.check_equal("LAYER_SITE_EXCLUSION: columns R reads (all)", list(exclusion),
                         list(OFILE_TABLES["LAYER_SITE_EXCLUSION"][1]))

        tables, log = self.tool_tables(OFILES)
        self.check_equal("issues on the o-files of the R test", [issue.describe() for issue in log.issues], [])
        self.check_equal("o-files read", sorted(tables), sorted(OFILE_TABLES))
        one_bit_total = 0
        for table, (_, types) in OFILE_TABLES.items():
            differences, one_bit = table_differences(tables[table], read_r_table(out / f"ofile_{table}.csv"), types)
            one_bit_total += one_bit
            self.check_equal(f"{table} ({tables[table].height} rows): values different from R", differences[:5], [])
            self.check_equal(f"{table}: numbers not the nearest double of their text",
                             not_nearest(tables[table], find_ofiles(OFILES, IssueLog())[table], types)[:5], [])
        self.check_true("values where R fread is one bit away from the nearest double (accepted)", one_bit_total < 10,
                        str(one_bit_total))

    def test_crafted_values(self):
        """[OFL-002] Missing values, "NA" text, quotes and spaces are read as R reads them

        Purpose: R reads the o-files with na.strings = "NULL": "NULL" is missing, the text "NA" stays a text,
            an empty cell is an empty text or a missing number; the tool must do the same.
        Source: dump_r_ofiles.R (R 3.5.2) on the o-file folder of the R test with a CONTRACT written by hand
            (CRAFTED_CONTRACT: NA, NULL, empty, quoted separator, spaces, 1e3, 419.5, an extra column).
        Expected: every value of CONTRACT equal to R; no issue.
        """
        folder = self.ofile_folder("crafted", {"output.FILE_CONTRACT.txt": CRAFTED_CONTRACT})
        out = self.r_dump(folder)
        tables, log = self.tool_tables(folder)
        self.check_equal("issues", [issue.describe() for issue in log.issues], [])
        r_columns = read_r_table(out / "ofile_CONTRACT.csv")
        types = OFILE_TABLES["CONTRACT"][1]
        self.check_equal("CONTRACT: values different from R", table_differences(tables["CONTRACT"], r_columns, types),
                         ([], 0))
        self.check_equal("CONTRACT as read by the tool", tables["CONTRACT"].rows(), [
            (1.0, "NA", "", None, 10.0, 419.0, 410.0, 469.0),
            (2.0, "A B", "Quoted; with semicolon", "C", None, None, 410.0, 469.0),
            (3.0, "spaced", "x", "NA", 1000.0, 419.5, 410.0, 469.0)])

    def test_ofile_checks(self):
        """[OFL-003] Every problem of the o-file folder gets its check; the filters apply while reading

        Purpose: R stops with an obscure message when an o-file is missing or found twice (list.files gives 0
            or 2 paths to fread), goes on without a missing column until a later step fails, and reads a number
            column holding a text as text; the o-files of an entity are several gigabytes, read in a stream.
        Source: icd/1 - load_exposure_data_1.R lines 74-84 and 91-180; tc/inputs/ofiles.py.
        Expected: each wrong folder gives exactly its checks (table in the test); a filter given to read_ofile
            keeps only its rows and a type error outside them is not reported.
        """
        site = (OFILES / "output.FILE_SITE.txt").read_text(encoding="utf-8-sig")
        header, first, rest = site.split("\n", 2)
        wrong_value = first.split(";")
        wrong_value[header.split(";").index("Latitude")] = "46,2"
        cases = (
            ("SITE missing", {}, ("output.FILE_SITE.txt",), [("CHK-OFILE-MISSING", ERROR)]),
            ("two LAYER files", {"old.FILE_LAYER.txt": (OFILES / "output.FILE_LAYER.txt").read_text(encoding="utf-8")},
             (), [("CHK-OFILE-TWICE", ERROR)]),
            ("column Latitude missing", {"output.FILE_SITE.txt": site.replace("Latitude", "Lat")}, (),
             [("CHK-OFILE-COLUMNS", ERROR)]),
            ("empty file", {"output.FILE_LAYER_FACULTATIVE.txt": ""}, (), [("CHK-OFILE-READ", ERROR)]),
            ("decimal comma in Latitude", {"output.FILE_SITE.txt": "\n".join([header, ";".join(wrong_value), rest])},
             (), [("CHK-OFILE-TYPE", ERROR)]),
        )
        for label, replace, drop, expected in cases:
            folder = self.ofile_folder(f"case_{label.replace(' ', '_')}", replace, drop)
            _, log = self.tool_tables(folder)
            self.check_equal(f"{label}: checks", [(issue.code, issue.severity) for issue in log.issues], expected)

        folder = self.ofile_folder("filtered", {"output.FILE_SITE.txt": "\n".join([header, ";".join(wrong_value),
                                                                                    rest])})
        log = IssueLog()
        layouts = check_ofile_columns(find_ofiles(folder, log), log)
        first_id = float(first.split(";")[0])
        kept = read_ofile(layouts["SITE"], "SITE", log, keep=lambda frame: frame.filter(pl.col("Id") != first_id))
        self.check_equal("filter: rows kept", kept.height, site.count("\n") - 1 - (0 if site.endswith("\n") else -1) - 1)
        self.check_equal("filter: no type error outside the rows kept", log.codes(), set())

    def test_notus_parity_with_r(self):
        """[NOT-001] The Notus cube gives per site the B, C, I values, TIV and NIV of R

        Purpose: with a Notus cube, R takes the values and the NIV of each site from the cube instead of the
            financial conditions of the o-files.
        Source: R 3.5.2 running icd/1 - load_exposure_data_1.R lines 279-282 (dump_r_ofiles.R) on the cubes of
            the R tests: notus_FAKE (IMP-09), notus_half_sites (IMP-10), notus_net_zero (IMP-11).
        Expected: same sites, every value equal to R to the bit; notus_FAKE: CHK-NOTUS-NET warnings only (the
            FAKE cube spreads the NIV of the R tool, which exceeds the TIV of some sites, see r_differences.md).
        """
        out = self.r_dump(OFILES, NOTUS_CASES)
        for index, path in enumerate(NOTUS_CASES, start=1):
            log = IssueLog()
            tool = read_notus_cube(path, log)
            label = path.parent.name
            self.check_equal(f"{label}: errors", log.codes(ERROR), set())
            r_rows = notus_rows(read_r_table(out / f"notus_{index}.csv"))
            tool_rows = sorted(tool.select(NOTUS_COLUMNS).rows())
            self.check_equal(f"{label}: sites", len(tool_rows), len(r_rows))
            differences = [(t, r) for t, r in zip(tool_rows, r_rows) if t != r]
            self.check_equal(f"{label}: sites different from R", differences[:5], [])
            if label == "notus_FAKE":
                self.check_equal(f"{label}: warnings", log.codes(WARNING), {"CHK-NOTUS-NET"})

    def test_notus_checks(self):
        """[NOT-002] Every problem of the Notus cube gets its check, where R loses or doubles a site silently

        Purpose: R aggregates the cube without check. With dplyr 1.0 (production, ENV-02) a site without one of
            the coverages B, C, I is dropped, a site with a coverage twice is kept twice (its exposure counts
            twice), another coverage is added to the TIV and NIV, "b" in lower case is not B (site dropped).
        Source: R 3.5.2 with dplyr 1.0 running icd/1 - load_exposure_data_1.R lines 279-282 (dump_r_ofiles.R) on
            the cubes of NOTUS_R_CASES; KNOWN_ISSUES.md IMP-15, IMP-17.
        Expected: R result of each case as in NOTUS_R_CASES, the other site unchanged; the tool refuses the
            first three cases with CHK-NOTUS-COVERAGE and reads "b" as B; other wrong cubes give exactly the
            checks of the test table.
        """
        paths = []
        for number, case in enumerate(NOTUS_R_CASES, start=1):
            path = self.root / f"Notus_cube_{number}.csv"
            path.write_text(case[1], encoding="utf-8")
            paths.append(path)
        out = self.r_dump(OFILES, paths)
        for index, ((label, _, r_behaviour, r_site_1, expected), path) in enumerate(zip(NOTUS_R_CASES, paths), start=1):
            r_rows = notus_rows(read_r_table(out / f"notus_{index}.csv"))
            self.check_equal(f"{label}: R ({r_behaviour}): site 1", [row for row in r_rows if row[0] == 1.0], r_site_1)
            self.check_equal(f"{label}: R: site 2 unchanged", [row for row in r_rows if row[0] == 2.0],
                             [(2.0, 10.0, 20.0, 0.0, 30.0, 15.0)])
            log = IssueLog()
            cube = read_notus_cube(path, log)
            self.check_equal(f"{label}: checks of the tool", log.codes(), expected)
            if not expected:
                self.check_equal(f"{label}: tool site 1", sorted(cube.select(NOTUS_COLUMNS).rows())[0],
                                 (1.0, 1.0, 2.0, 3.0, 6.0, 6.0))
            else:
                self.check_equal(f"{label}: refused by the tool", cube, None)

        wrong = (
            ("NetExposure missing", "SiteId,Coverage,GulExposure\n1,B,1\n", [("CHK-NOTUS-COLUMNS", ERROR)]),
            ("GulExposure empty", NOTUS_HEADER + "1,B,,1\n1,C,2,2\n1,I,3,3\n", [("CHK-NOTUS-VALUE", ERROR)]),
            ("NetExposure negative", NOTUS_HEADER + "1,B,1,-1\n1,C,2,2\n1,I,3,3\n", [("CHK-NOTUS-VALUE", ERROR)]),
            ("SiteId not a number", NOTUS_HEADER + "A1,B,1,1\nA1,C,2,2\nA1,I,3,3\n", [("CHK-NOTUS-VALUE", ERROR)]),
            ("net above gul", NOTUS_HEADER + "1,B,1,2\n1,C,2,2\n1,I,3,3\n", [("CHK-NOTUS-NET", WARNING)]),
            ("empty file", "", [("CHK-NOTUS-READ", ERROR)]),
        )
        for label, text, expected in wrong:
            path = self.root / f"wrong_{label.replace(' ', '_')}.csv"
            path.write_text(text, encoding="utf-8")
            log = IssueLog()
            read_notus_cube(path, log)
            self.check_equal(f"{label}: checks", [(issue.code, issue.severity) for issue in log.issues], expected)

        path = self.root / "lower.csv"
        path.write_text("siteid;coverage;gulexposure;netexposure\n1;b;1;1\n1;c;2;2\n1;i;3;3\n", encoding="utf-8")
        log = IssueLog()
        cube = read_notus_cube(path, log)
        self.check_equal("lower case names and coverages, semicolons: issues", log.codes(), set())
        self.check_equal("lower case: site 1", cube.select(NOTUS_COLUMNS).rows(), [(1.0, 1.0, 2.0, 3.0, 6.0, 6.0)])

    def test_fake_rows_of_empty_ofiles(self):
        """[OFL-005] The o-files left empty by the R test and by CHE are read as R reads them, on FAKE rows

        Purpose: LAYER_SITE_CONSTRAINT, CONTRACT_SITE_CONSTRAINT, SITE_FACULTATIVE and LAYER_SITE_EXCLUSION have no
            row in the o-files of the R test nor in the CHE o-files (LAYER_FACULTATIVE: 2 rows); other entities
            fill them. Their reading must match R before the import (phase 2) applies them.
        Source: write_fake_ofiles (FAKE, seed 20261227): 200 rows per file with the full Clymene header, ids
            of the o-files of the R test, amounts as Clymene writes them, empty cells, NULL, "NA" ids, integers,
            scientific notation; dump_r_ofiles.R (R 3.5.2) on that folder. LAYER_SITE_EXCLUSION has no sheet in
            the reference workbook: R guesses its types.
        Expected: no issue; each of the 5 files read with 200 rows; every value equal to R to the bit, missing
            where R has NA (one bit away accepted as in OFL-001: none expected here).
        """
        folder = self.ofile_folder("fake")
        written = write_fake_ofiles(folder)
        out = self.r_dump(folder)
        tables, log = self.tool_tables(folder)
        self.check_equal("issues", [issue.describe() for issue in log.issues], [])
        suffixes = {suffix: table for table, (suffix, _) in OFILE_TABLES.items()}
        for name, rows in written.items():
            table = suffixes[name.replace("output.", "")]
            types = OFILE_TABLES[table][1]
            self.check_equal(f"{table}: rows read", tables[table].height, rows)
            if table != "LAYER_SITE_EXCLUSION":         # ids only
                missing = sum(tables[table][column].null_count() for column in types)
                self.check_true(f"{table}: missing values present in the FAKE rows", missing > 0, str(missing))
            differences = table_differences(tables[table], read_r_table(out / f"ofile_{table}.csv"), types)
            self.check_equal(f"{table}: values different from R", differences, ([], 0))

    def test_run_stops_on_ofile_errors(self):
        """[OFL-004] An import run reads the o-files and the Notus cube before the step and stops on their errors

        Purpose: a missing o-file or a wrong Notus cube is reported when the import starts, not after
            several minutes of reading.
        Source: tc/inputs/run_inputs.py; exit codes of tc/run/orchestration.py.
        Expected: o-file SITE missing: exit 1, CHK-OFILE-MISSING; Notus cube with a coverage missing: exit 1,
            CHK-NOTUS-COVERAGE; o-files and Notus cube of the R test: no input error, exit 3 (step not
            available yet).
        """
        for number, (drop, cube, exit_expected, codes) in enumerate((
                (("output.FILE_SITE.txt",), None, orchestration.EXIT_INPUT_ERRORS, {"CHK-OFILE-MISSING"}),
                ((), NOTUS_R_CASES[0][1], orchestration.EXIT_INPUT_ERRORS, {"CHK-NOTUS-COVERAGE"}),
                ((), NOTUS_FAKE.read_text(encoding="utf-8"), orchestration.EXIT_NOT_AVAILABLE, set())), start=1):
            inputs = self.root / f"inputs_{number}"
            inputs.mkdir()
            shutil.copytree(self.ofile_folder(f"ofiles_{number}", drop=drop), inputs / "ofiles")
            values = {"General": {"entity": "AXA_GIE", "peril": "Terrorism"}, "Import": {"ofiles_folder": "ofiles"}}
            if cube is not None:
                (inputs / "notus").mkdir()
                (inputs / "notus" / "Notus_cube.csv").write_text(cube, encoding="utf-8")
                values["Import"]["notus_folder"] = "notus"
            build_parameters_workbook(inputs / PARAMETERS_FILE, values=values)
            run_dir = self.root / f"run_{number}"
            exit_code = orchestration.run(inputs, self.root, "import", run_dir=run_dir)
            with open(run_dir / CHECKS_FILE, newline="", encoding="utf-8") as handle:
                errors = {row["code"] for row in csv.DictReader(handle)
                          if row["severity"] == ERROR and row["code"] != "RUN-NOT-AVAILABLE"}
            self.check_equal(f"case {number}: exit code", exit_code, exit_expected)
            self.check_equal(f"case {number}: input errors", errors, codes)
