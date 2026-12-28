"""Import step (tc/exposure/): the portfolio of the peril read from the o-files as R builds it, the attributes and
split values of its sites, their TIV and NIV, their speed on real o-files."""

import csv
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import polars as pl

from paths import BENCHMARK_OFILES, PARITY_DIR, R_TEST_INPUTS, R_TOOL_DIR, TOOL_DIR, r_environment, rscript
from tc.common.issues import IssueLog
from tc.exposure.portfolio import PORTFOLIO_TABLES, read_portfolio
from tc.exposure.niv import add_niv
from tc.exposure.sites import add_site_attributes
from tc.inputs.ofiles import check_ofile_columns, find_ofiles, read_notus_cube
from tc.inputs.perils import PERILS, run_peril_ids
from tc.inputs.referentials import REFERENTIALS_FILE, read_referentials
from tests.evidence import TraceableTestCase
from tests.test_ofiles import read_r_table, table_differences, write_fake_ofiles

OFILES = R_TEST_INPUTS / "terrorism" / "ofiles"
INDUSTRIAL_OFILES = R_TEST_INPUTS / "conflagration_industrial" / "ofiles_subset_v2"
R_NA = "<NA>"

# Rows added by hand to the FAKE o-files of OFL-005 (IMP-001): missing keys where R `%in%` matches a missing value
# with a missing value, a site excluded by LAYER_SITE_EXCLUSION, layers of other perils.
EDGE_ROWS = {
    # a covered layer without id: the layers without id are kept (NA %in% c(..., NA) is TRUE)
    "output.FILE_LAYER_COVERED_PERIL.txt": [{"DatasetId": "1", "ContractId": "", "LayerId": "NULL", "PerilTypeId": "12"},
                                            {"DatasetId": "1", "ContractId": "", "LayerId": "990000001",
                                             "PerilTypeId": "14"},
                                            {"DatasetId": "1", "ContractId": "", "LayerId": "990000002",
                                             "PerilTypeId": "1"}],
    # a layer without id; a layer of a contract without id (CONTRACT then keeps the contracts without id)
    "output.FILE_LAYER.txt": [{"Id": "NULL", "ContractId": "1577860503", "Share": "1.0000000000000"},
                              {"Id": "990000001", "ContractId": "NULL", "Share": "0.5000000000000"},
                              {"Id": "990000002", "ContractId": "990000009", "Share": "1"}],
    "output.FILE_CONTRACT.txt": [{"Id": "NULL", "OriginalId": "NO_ID_FAKE", "LobTypeId": "10"},
                                 {"Id": "990000009", "OriginalId": "ALL_PERILS_FAKE", "LobTypeId": "8"}],
    # a site of a contract without id; a site without id; sites of the contract 990000009
    "output.FILE_SITE.txt": [{"Id": "990000101", "OriginalId": "SITE_NO_CONTRACT_FAKE", "ContractId": "NULL",
                              "Value": "1000.0000"},
                             {"Id": "NULL", "OriginalId": "SITE_NO_ID_FAKE", "ContractId": "990000009",
                              "Value": "2000.0000"},
                             {"Id": "990000102", "OriginalId": "SITE_EXCLUDED_FAKE", "ContractId": "990000009",
                              "Value": "3000.0000"},
                             {"Id": "990000103", "OriginalId": "SITE_KEPT_FAKE", "ContractId": "990000009",
                              "Value": "4000.0000"}],
    # exclusion of 990000102 for the run peril, of 990000103 for another peril; an exclusion without site id
    "output.FILE_LAYER_SITE_EXCLUSION.txt": [{"ContractId": "990000009", "LayerId": "990000002", "SiteId": "990000102",
                                              "PerilTypeId": "1"},
                                             {"ContractId": "990000009", "LayerId": "990000002", "SiteId": "990000103",
                                              "PerilTypeId": "29"},
                                             {"ContractId": "990000009", "LayerId": "990000002", "SiteId": "NULL",
                                              "PerilTypeId": "1"}],
    "output.FILE_SITE_CONSTRAINT.txt": [{"PerilTypeId": "1", "SiteId": "990000103", "Deduct": "100"},
                                        {"PerilTypeId": "12", "SiteId": "990000102", "Deduct": "100"},
                                        {"PerilTypeId": "1", "SiteId": "NULL", "Deduct": "100"}],
}
# Rows added to the edge o-files for the site attributes (IMP-003, IMP-004): contracts whose LoB has no split
# coefficient in R (99, none), a contract id written twice, a contract with two layers, ids absent from the
# referentials, sites given with Value, BcValue or both.
SITE_ROWS = {
    "output.FILE_LAYER_COVERED_PERIL.txt": [{"DatasetId": "1", "LayerId": "990000003", "PerilTypeId": "12"},
                                            {"DatasetId": "1", "LayerId": "990000004", "PerilTypeId": "12"},
                                            {"DatasetId": "1", "LayerId": "990000005", "PerilTypeId": "1"}],
    "output.FILE_LAYER.txt": [{"Id": "990000003", "ContractId": "990000010", "OriginalId": "FIRST_LAYER_FAKE",
                               "Share": "1"},
                              {"Id": "990000004", "ContractId": "990000010", "OriginalId": "SECOND_LAYER_FAKE",
                               "Share": "1"},
                              {"Id": "990000005", "ContractId": "990000011", "OriginalId": "LOB_NONE_LAYER_FAKE",
                               "Share": "1"}],
    # LoB 99 (no coefficient), an entity id absent from the referentials, no business unit; the same contract id
    # written again with LoB 10 (R takes the first row); a contract without LoB
    "output.FILE_CONTRACT.txt": [{"Id": "990000010", "OriginalId": "LOB_99_FAKE", "ClientName": "LOB_99_FAKE",
                                  "LobTypeId": "99", "EntityTypeId": "999999", "NetworkTypeId": "410",
                                  "BusinessUnitTypeId": "NULL"},
                                 {"Id": "990000010", "OriginalId": "DUPLICATE_FAKE", "ClientName": "DUPLICATE_FAKE",
                                  "LobTypeId": "10", "EntityTypeId": "419", "NetworkTypeId": "410",
                                  "BusinessUnitTypeId": "469"},
                                 {"Id": "990000011", "OriginalId": "LOB_NONE_FAKE", "ClientName": "LOB_NONE_FAKE",
                                  "LobTypeId": "NULL", "EntityTypeId": "419", "NetworkTypeId": "410",
                                  "BusinessUnitTypeId": "469"}],
    "output.FILE_SITE.txt": [{"Id": "990000201", "OriginalId": "SPLIT_LOB_99_FAKE", "ContractId": "990000010",
                              "CountryId": "99999", "OccupancyTypeId": "NULL", "Value": "1000"},
                             {"Id": "990000202", "OriginalId": "SPLIT_LOB_NONE_FAKE", "ContractId": "990000011",
                              "CountryId": "756", "OccupancyTypeId": "43", "BcValue": "500", "IValue": "100"},
                             {"Id": "990000203", "OriginalId": "VALUE_AND_BCI_FAKE", "ContractId": "990000009",
                              "CountryId": "756", "Value": "1000", "BcValue": "3", "BValue": "7", "IValue": "9"},
                             {"Id": "990000204", "OriginalId": "BC_ONLY_FAKE", "ContractId": "990000009",
                              "CountryId": "756", "BcValue": "800"},
                             {"Id": "990000205", "OriginalId": "C_ONLY_FAKE", "ContractId": "990000009",
                              "CountryId": "756", "CValue": "50"}],
}
# Rows added to the site rows for the NIV (IMP-005, IMP-007), each for a behaviour of R get_NL2 (R tool
# KNOWN_ISSUES): site deductible with and without site limit (IMP-26), a percentage deductible on a site and on a
# layer (IMP-20), a site and a layer with two constraint rows and a site id written twice (IMP-28), a layer BcLimit
# (IMP-25), minimum / maximum layer deductibles (IMP-21), constraints on groups of sites (IMP-22), site and layer
# facultatives; the contract 990000010 of SITE_ROWS has two layers, a deductible on the second one (IMP-27).
NIV_ROWS = {
    "output.FILE_SITE.txt": [{"Id": "990000204", "OriginalId": "SITE_TWICE_FAKE", "ContractId": "990000009",
                              "CountryId": "756", "CValue": "70"}],
    "output.FILE_SITE_CONSTRAINT.txt": [{"PerilTypeId": "1", "SiteId": "990000203", "Deduct": "50", "Limit": "900"},
                                        {"PerilTypeId": "1", "SiteId": "990000204", "Deduct": "30"},
                                        {"PerilTypeId": "12", "SiteId": "990000204", "BDeduct": "10"},
                                        {"PerilTypeId": "1", "SiteId": "990000205", "CDeduct": "-0.2"}],
    "output.FILE_SITE_FACULTATIVE.txt": [{"OriginalId": "FAC_1_FAKE", "SiteId": "990000103", "XsPoint": "100",
                                          "LayerAmount": "1000", "Share": "0.5", "ApplicationOrder": "1"},
                                         {"OriginalId": "FAC_2_FAKE", "SiteId": "990000103", "Share": "0.2",
                                          "ApplicationOrder": "2"}],
    "output.FILE_LAYER_CONSTRAINT.txt": [{"LayerId": "990000002", "PerilTypeId": "1", "Deduct": "20", "BcLimit": "1500",
                                          "IDeduct": "-0.05", "MinDeduct": "5", "MaxDeduct": "500"},
                                         {"LayerId": "990000002", "PerilTypeId": "12", "CDeduct": "7"},
                                         # second layer of the contract 990000010: R uses the first one only
                                         {"LayerId": "990000004", "PerilTypeId": "12", "Deduct": "100"}],
    "output.FILE_LAYER_FACULTATIVE.txt": [{"OriginalId": "LAYER_FAC_FAKE", "PolicyId": "990000002", "XsPoint": "50",
                                           "LayerAmount": "500", "Share": "0.3", "ApplicationOrder": "1"}],
    "output.FILE_CONTRACT_SITE_CONSTRAINT.txt": [{"OriginalId": "GROUP_FAKE", "ContractId": "990000009",
                                                  "SiteId": "990000204", "PerilTypeId": "1", "Deduct": "1"}],
    "output.FILE_LAYER_SITE_CONSTRAINT.txt": [{"OriginalId": "LAYER_GROUP_FAKE", "ContractId": "990000009",
                                               "LayerId": "990000002", "SiteId": "990000204", "PerilTypeId": "1",
                                               "LayerPerilConstraintOrder": "1", "Deduct": "1"}],
}
NOTUS_CUBE = R_TEST_INPUTS / "terrorism" / "notus_FAKE" / "Notus_cube_FAKE.csv"
# (label, o-file folder: "test", "industrial" or "niv" (edge, site and NIV rows), peril code)
NIV_CASES = (
    ("o-files of the R tests, Terrorism", "test", "TE"),
    ("industrial o-files of the R tests, Conflagration", "industrial", "CF"),
    ("FAKE, edge, site and NIV rows, Terrorism", "niv", "TE"),
    ("FAKE, edge, site and NIV rows, Conflagration", "niv", "CF"),
)
# (label, o-file folder: "test", "industrial" or "sites" (edge rows and SITE_ROWS), peril code)
SITE_CASES = (
    ("o-files of the R tests, Terrorism", "test", "TE"),
    ("industrial o-files of the R tests, Conflagration", "industrial", "CF"),
    ("FAKE, edge and site rows, Terrorism", "sites", "TE"),
    ("FAKE, edge and site rows, Conflagration", "sites", "CF"),
)
# (label, o-file folder: "test", "industrial" or "edge", peril code)
PORTFOLIO_CASES = (
    ("o-files of the R tests, Terrorism", "test", "TE"),
    ("industrial o-files of the R tests, Conflagration", "industrial", "CF"),
    ("FAKE and edge rows, Terrorism", "edge", "TE"),
    ("FAKE and edge rows, Conflagration", "edge", "CF"),
    ("FAKE and edge rows, Earthquake (parents and children)", "edge", "EQ"),
    ("FAKE and edge rows, ALL (every child)", "edge", "ALL"),
)


def add_rows(folder, rows_by_file):
    """Append rows {column: text} to o-files of folder, the other columns empty."""
    for name, rows in rows_by_file.items():
        path = folder / name
        text = path.read_text(encoding="utf-8-sig")
        header = text.splitlines()[0].split(";")
        lines = [";".join(row.get(column, "") for column in header) for row in rows]
        path.write_text("\ufeff" + text.rstrip("\n") + "\n" + "\n".join(lines) + "\n", encoding="utf-8")


def tool_portfolio(folder, code):
    log = IssueLog()
    portfolio = read_portfolio(check_ofile_columns(find_ofiles(folder, log), log), run_peril_ids(code), log)
    return portfolio, log


def tool_sites(folder, code):
    """Portfolio of the tool with the attributes of its sites, and the issues."""
    portfolio, log = tool_portfolio(folder, code)
    add_site_attributes(portfolio, read_referentials(TOOL_DIR / REFERENTIALS_FILE), log)
    return portfolio, log


def tool_niv(folder, code, cube=None):
    """Portfolio of the tool with the attributes, TIV and NIV of its sites, and the issues."""
    portfolio, log = tool_sites(folder, code)
    add_niv(portfolio, log, read_notus_cube(cube, log) if cube is not None else None)
    return portfolio, log


def as_r_values(frame):
    """A table of the tool as R writes it: logicals as TRUE / FALSE, integers as doubles."""
    return frame.with_columns(
        [pl.col(c).replace_strict({True: "TRUE", False: "FALSE"}, return_dtype=pl.String)
         for c in frame.columns if frame[c].dtype == pl.Boolean]
        + [pl.col(c).cast(pl.Float64) for c in frame.columns if frame[c].dtype.is_integer()])


def frame_differences(tool, r_frame):
    """Vectorised comparison of a tool table with a table of R read as text (doubles written with %.17g):
    (number of values, differences [(column, row, tool, R)], values one bit apart)."""
    differences, one_bit, values = [], 0, 0
    for column in tool.columns:
        values += tool.height
        expected = r_frame[column].replace(R_NA, None)
        if tool[column].dtype == pl.Float64:
            actual = tool[column].to_numpy()
            wanted = expected.cast(pl.Float64).to_numpy()
            same = (actual == wanted) | (np.isnan(actual) & np.isnan(wanted))
            near = ~same & (np.nextafter(actual, wanted) == wanted)
            one_bit += int(near.sum())
            wrong = np.flatnonzero(~same & ~near)
        else:
            wrong = np.flatnonzero(~(tool[column].eq_missing(expected)).to_numpy())
        differences += [(column, int(row) + 1, tool[column][int(row)], expected[int(row)]) for row in wrong[:3]]
    return values, differences, one_bit


def measured(command, env=None):
    """(seconds, peak memory in bytes or None, process) of a command run in its own process.

    Peak memory: on macOS the peak memory footprint of the process (/usr/bin/time -l): the memory the system must
    give it, without the pages of the files it reads, which both fread and polars map into memory and the system
    can drop at any time; the maximum resident set counts them and varies by 0.3 GB from run to run (CHE). On
    Linux the maximum resident set (resource module); on Windows not measured (None).
    """
    import time
    system = platform.system()
    if system == "Darwin":
        started = time.perf_counter()
        process = subprocess.run(["/usr/bin/time", "-l"] + [str(part) for part in command], capture_output=True,
                                 text=True, env=env)
        seconds = time.perf_counter() - started
        footprint = [line for line in process.stderr.splitlines() if line.strip().endswith("peak memory footprint")]
        return seconds, int(footprint[-1].split()[0]) if footprint else None, process
    if system == "Windows":
        started = time.perf_counter()
        process = subprocess.run([str(part) for part in command], capture_output=True, text=True, env=env)
        return time.perf_counter() - started, None, process
    wrapper = ("import resource, subprocess, sys, time; t = time.perf_counter(); "
               "p = subprocess.run(sys.argv[1:], capture_output=True, text=True); "
               "s = time.perf_counter() - t; m = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss; "
               "sys.stdout.write(p.stdout); sys.stderr.write(p.stderr); "
               "sys.stdout.write(f'\\n__measure__ {s} {m} {p.returncode}\\n')")
    process = subprocess.run([sys.executable, "-c", wrapper] + [str(part) for part in command],
                             capture_output=True, text=True, env=env)
    _, seconds, peak, code = process.stdout.strip().splitlines()[-1].split()
    process.returncode = int(code)
    return float(seconds), int(peak) * 1024, process          # ru_maxrss in kilobytes on Linux


class PortfolioTest(TraceableTestCase):
    def setUp(self):
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()
        super().tearDown()

    def require_r(self):
        if rscript() is None:
            self.skipTest("Rscript of R 3.5.2 not found (set TC_RSCRIPT)")

    def edge_folder(self):
        folder = self.root / "edge_ofiles"
        shutil.copytree(OFILES, folder)
        write_fake_ofiles(folder)
        add_rows(folder, EDGE_ROWS)
        return folder

    def r_portfolio(self, folder, code, out, decimal=False):
        environment = r_environment()
        if decimal:
            environment["TC_DECIMAL17"] = "1"
        process = subprocess.run([str(rscript()), str(PARITY_DIR / "dump_r_portfolio.R"), str(R_TOOL_DIR), str(out),
                                  str(folder), "CF" if code == "CF" else "TE", code],
                                 capture_output=True, text=True, env=environment)
        self.assertEqual(process.returncode, 0, process.stderr[-2000:])
        return out

    def test_portfolio_parity_with_r(self):
        """[IMP-001] The o-files are filtered on the peril of the run exactly as R

        Purpose: the portfolio is the exposure of everything after; a row kept or left out differently from R
            (layers of another peril, a site excluded, a missing key) would change the exposure of the entity.
        Source: R 3.5.2 running icd/1 - load_exposure_data_1.R lines 18-37 (PERIL_ID) and 86-185 (the 11 o-files
            read with fread and filtered on the tables read before them) itself (validation/parity/
            dump_r_portfolio.R), on: the o-files of the R tests (Terrorism), the industrial o-files of the R tests
            (Conflagration), and the o-files of the R tests with the FAKE rows of OFL-005 and rows written by hand
            (EDGE_ROWS: layers, contracts and sites without id, R matching a missing value with a missing value; a
            site excluded for the run peril, one for another peril; layers of perils 1, 14, 29), read for TE, CF,
            EQ (parents and children) and ALL.
        Expected: for each case, the same tables as R (LAYER_SITE_EXCLUSION removed, LAYER_FAC PolicyId renamed
            LayerId), the same columns, the same rows in the same order, every value equal to R (numbers to the
            bit; fewer than 10 values where fread is one bit away from the nearest double, as OFL-001); no issue.
            On the edge rows, as R: in Terrorism the contract 990000009 keeps only SITE_KEPT_FAKE (one site excluded
            for the run peril, the site without id excluded by the exclusion without site id); in Conflagration the
            layer of the contract without id covers the peril 14, so the contract without id and its site are kept.
        """
        self.require_r()
        folders = {"test": OFILES, "industrial": INDUSTRIAL_OFILES, "edge": self.edge_folder()}
        for number, (label, folder, code) in enumerate(PORTFOLIO_CASES):
            out = self.r_portfolio(folders[folder], code, self.root / f"r_{number}")
            portfolio, log = tool_portfolio(folders[folder], code)
            self.check_equal(f"{label}: issues", [issue.describe() for issue in log.issues], [])
            self.check_equal(f"{label}: tables", sorted(portfolio.tables),
                             sorted(path.stem for path in out.glob("*.csv") if path.stem.isupper()))
            one_bit = 0
            for table, data in portfolio.tables.items():
                r_table = read_r_table(out / f"{table}.csv")
                self.check_equal(f"{label}: {table} columns", data.columns, list(r_table))
                types = {column: "numeric" if data[column].dtype == pl.Float64 else "character"
                         for column in data.columns}
                differences, bits = table_differences(data, r_table, types)
                one_bit += bits
                self.check_equal(f"{label}: {table} ({data.height} rows) values different from R", differences[:5], [])
            self.check_true(f"{label}: values one bit away in R (fread)", one_bit < 10, str(one_bit))
        fake_sites = pl.col("OriginalId").str.ends_with("_FAKE") & pl.col("OriginalId").str.starts_with("SITE_")
        for code, expected in (("TE", ["SITE_KEPT_FAKE"]), ("CF", ["SITE_NO_CONTRACT_FAKE", "SITE_KEPT_FAKE"])):
            edge = tool_portfolio(folders["edge"], code)[0]
            self.check_equal(f"edge rows, {code}: sites written by hand that are kept",
                             edge["SITE"].filter(fake_sites)["OriginalId"].to_list(), expected)

    def sites_folder(self):
        folder = self.edge_folder()
        add_rows(folder, SITE_ROWS)
        return folder

    def r_sites(self, folder, code, out, decimal=False):
        environment = r_environment()
        if decimal:
            environment["TC_DECIMAL17"] = "1"
        process = subprocess.run([str(rscript()), str(PARITY_DIR / "dump_r_sites.R"), str(R_TOOL_DIR), str(out),
                                  str(folder), "CF" if code == "CF" else "TE", code],
                                 capture_output=True, text=True, env=environment)
        self.assertEqual(process.returncode, 0, process.stderr[-2000:])
        return out

    def test_site_attributes_parity_with_r(self):
        """[IMP-003] The sites get the attributes and the B / C / I values of R

        Purpose: the attributes (country, occupancy, entity, LoB, STEC_LOB key) and the split of the values into
            Building, Contents and BI feed the mapping files, the NIV and the ELT; a site split or keyed
            differently from R would change the exposure of each coverage and the LoB of its losses.
        Source: R 3.5.2 running icd/1 - load_exposure_data_1.R line 43 (referentials of www/), lines 86-185
            (portfolio) and 191-257 (attributes, split, STEC_LOB, LayerOriginalId) itself
            (validation/parity/dump_r_sites.R), against tc.exposure.sites.add_site_attributes with referentials.xlsx,
            on: the o-files of the R tests (Terrorism), the industrial o-files (Conflagration), and the o-files with
            the FAKE and edge rows of IMP-001 plus SITE_ROWS (a LoB without coefficient, a contract without LoB, a
            contract id written twice, a contract with two layers, ids absent from the referentials, a site given
            with Value and B / C / I values, with BcValue only, with CValue only), for TE and CF.
        Expected: for each case the same columns as R in the same order, every value equal to R (numbers to the
            bit; fewer than 10 values one bit away in fread, as IMP-001). On the site rows, as R: Value replaces
            the BcValue and IValue given (VALUE_AND_BCI_FAKE: B 0.75 x 0.9 x 1000); a missing B, C or I is 0; the
            first row of a contract id written twice gives the LoB (99, not 10); the first layer of the contract
            gives LayerOriginalId; an id absent from the referentials gives a missing name, written NA in STEC_LOB;
            a LoB without coefficient splits with -1 (SPLIT_LOB_99_FAKE: B 1000, C -2000, I 2000).
        """
        self.require_r()
        folders = {"test": OFILES, "industrial": INDUSTRIAL_OFILES, "sites": self.sites_folder()}
        for number, (label, folder, code) in enumerate(SITE_CASES):
            out = self.r_sites(folders[folder], code, self.root / f"r_sites_{number}")
            portfolio, _ = tool_sites(folders[folder], code)
            sites = as_r_values(portfolio["SITE"])
            r_table = read_r_table(out / "SITE.csv")
            self.check_equal(f"{label}: SITE columns", sites.columns, list(r_table))
            types = {column: "numeric" if sites[column].dtype == pl.Float64 else "character"
                     for column in sites.columns}
            differences, bits = table_differences(sites, r_table, types)
            self.check_equal(f"{label}: SITE ({sites.height} rows) values different from R", differences[:5], [])
            self.check_true(f"{label}: values one bit away in R (fread)", bits < 10, str(bits))

        sites = tool_sites(folders["sites"], "TE")[0]["SITE"]
        network = sites.filter(pl.col("OriginalId") == "SPLIT_LOB_99_FAKE")["Network"][0]
        rows = {row["OriginalId"]: row for row in sites.filter(pl.col("OriginalId").is_in(
            ["SPLIT_LOB_99_FAKE", "SPLIT_LOB_NONE_FAKE", "VALUE_AND_BCI_FAKE", "BC_ONLY_FAKE", "C_ONLY_FAKE"])
        ).iter_rows(named=True)}
        values = {name: (row["BValue"], row["CValue"], row["IValue"], row["Value"], row["BcValue"])
                  for name, row in rows.items()}
        self.check_equal("site rows: B, C, I, Value, BcValue", values, {
            "SPLIT_LOB_99_FAKE": (1000.0, -2000.0, 2000.0, None, None),
            "SPLIT_LOB_NONE_FAKE": (-500.0, 1000.0, 100.0, None, None),
            "VALUE_AND_BCI_FAKE": (0.75 * (0.9 * 1000), (1 - 0.75) * (0.9 * 1000), (1 - 0.9) * 1000, None, None),
            "BC_ONLY_FAKE": (0.75 * 800, (1 - 0.75) * 800, 0.0, None, None),
            "C_ONLY_FAKE": (0.0, 50.0, 0.0, None, None)})
        lob99 = rows["SPLIT_LOB_99_FAKE"]
        self.check_equal("contract written twice: first row (client, LoB)",
                         (lob99["Client_name"], lob99["LoBName"]), ("LOB_99_FAKE", None))
        self.check_equal("ids absent from the referentials: missing names",
                         (lob99["Country"], lob99["Occupancy"], lob99["Entity"], lob99["BusinessUnit"]),
                         (None, None, None, None))
        self.check_equal("STEC_LOB with missing names", lob99["STEC_LOB"], f"NA#NA#NA#{network}")
        self.check_equal("first layer of the contract", lob99["LayerOriginalId"], "FIRST_LAYER_FAKE")

    def test_split_warning(self):
        """[IMP-004] A site that R splits with no coefficient is reported, whatever the entity

        Purpose: R gives the coefficient -1 to a LoB outside its list (or a contract without LoB) and splits the
            values of the site with it, silently: one coverage becomes negative, another one too high. Reproduced
            during the migration (R tool KNOWN_ISSUES IMP-24), it must at least be seen.
        Source: tc.exposure.sites.add_site_attributes on the o-files of the R tests and on the FAKE, edge and site
            rows of IMP-003 (SITE_ROWS: one site given as Value under LoB 99, one given as BcValue and IValue under
            a contract without LoB; the other sites have a LoB of the list).
        Expected: no issue on the o-files of the R tests; on the site rows, exactly one warning CHK-SITE-SPLIT,
            naming 2 sites, their total value (1,600 = 1,000 + 500 + 100) and the LoBs 99 and none.
        """
        self.check_equal("o-files of the R tests: issues",
                         [issue.describe() for issue in tool_sites(OFILES, "TE")[1].issues], [])
        log = tool_sites(self.sites_folder(), "TE")[1]
        self.check_equal("site rows: codes of the issues", [issue.code for issue in log.issues], ["CHK-SITE-SPLIT"])
        message = log.issues[0].message
        for part in ("2 sites", "total 1,600", "LoB (99, none)"):
            self.check_true(f"warning names {part}", part in message, message)

    def niv_folder(self):
        folder = self.sites_folder()
        add_rows(folder, NIV_ROWS)
        return folder

    def r_niv(self, folder, code, out, cube=None, decimal=False):
        environment = r_environment()
        if decimal:
            environment["TC_DECIMAL17"] = "1"
        process = subprocess.run([str(rscript()), str(PARITY_DIR / "dump_r_niv.R"), str(R_TOOL_DIR), str(out),
                                  str(folder), "CF" if code == "CF" else "TE", code, str(cube) if cube else ""],
                                 capture_output=True, text=True, env=environment)
        self.assertEqual(process.returncode, 0, process.stderr[-2000:])
        return out

    def check_site_like_r(self, label, portfolio, out):
        """SITE of the tool against SITE.csv of an R dump: columns, then every value (numbers to the bit)."""
        sites = as_r_values(portfolio["SITE"])
        r_table = read_r_table(out / "SITE.csv")
        self.check_equal(f"{label}: SITE columns", sites.columns, list(r_table))
        types = {column: "numeric" if sites[column].dtype == pl.Float64 else "character" for column in sites.columns}
        differences, bits = table_differences(sites, r_table, types)
        self.check_equal(f"{label}: SITE ({sites.height} rows) values different from R", differences[:5], [])
        self.check_true(f"{label}: values one bit away in R (fread)", bits < 10, str(bits))

    def test_niv_parity_with_r(self):
        """[IMP-005] The TIV and NIV of the sites from the financial conditions are those of R, to the bit

        Purpose: the NIV is the exposure of the entity after its deductibles, limits, facultatives and layer terms;
            it is reported and drives the ELT. R computes it with its own reading of the conditions (R tool
            KNOWN_ISSUES IMP-20 to IMP-28), reproduced during the migration: every value must be R's.
        Source: R 3.5.2 running icd/1 - load_exposure_data_1.R lines 86-185, 191-257 and 266-294 (get_NIV_loss,
            get_NL1, get_NL2, get_net_loss_by_SITE of start/0 - functions_vulnerability.R) itself
            (validation/parity/dump_r_niv.R, no Notus cube), against tc.exposure.niv.add_niv, on: the o-files of the
            R tests (Terrorism), the industrial o-files (Conflagration), and the o-files with the FAKE, edge, site
            and NIV rows (NIV_ROWS: site deductible with and without site limit, percentage deductibles, two
            constraint rows for a site and for a layer, a site id written twice, layer BcLimit, minimum / maximum
            deductibles, constraints on groups of sites, two site facultatives, a layer facultative; a contract
            with two layers), for TE and CF.
        Expected: for each case SITE with the columns of R in its order (Id, ContractId first, then NIV, TIV,
            RESOLUTION), the rows in R's order (by Id, ContractId), every value equal to R, NIV included, to the bit
            (the sums done as R: in double for data.table GForce, exact for the long double sums of R).
        """
        self.require_r()
        folders = {"test": OFILES, "industrial": INDUSTRIAL_OFILES, "niv": self.niv_folder()}
        for number, (label, folder, code) in enumerate(NIV_CASES):
            out = self.r_niv(folders[folder], code, self.root / f"r_niv_{number}")
            self.check_site_like_r(label, tool_niv(folders[folder], code)[0], out)

    def test_notus_niv_parity_with_r(self):
        """[IMP-006] With a Notus cube, the sites take the values of the cube as R, and the sites R drops are reported

        Purpose: with a Notus cube R takes B, C, I, TIV and NIV of the cube and merges them on the sites with an
            inner join: a site missing from the cube disappears from the exposure without message (R tool
            KNOWN_ISSUES IMP-15), a site of the cube missing from the exposure is ignored (IMP-18). Reproduced
            during the migration, both must be reported.
        Source: R 3.5.2 running lines 266-294 with Notus_Cube set (dump_r_niv.R), on the o-files of the R tests
            with the FAKE cube of the R tests, and with the same cube without the rows of one site and with the
            rows of a site that is not in the exposure (written by the test).
        Expected: SITE equal to R (columns: Id first, then the sites' columns, then BValue, CValue, IValue, TIV,
            NIV of the cube, RESOLUTION; every value to the bit); with the full cube no CHK-NOTUS-SITES; with the
            changed cube 1102 sites (one left out, as R) and one warning CHK-NOTUS-SITES naming 1 site left out with
            its TIV and 1 site of the cube ignored.
        """
        self.require_r()
        cube = pl.read_csv(NOTUS_CUBE, infer_schema=False)
        dropped = cube["SiteId"][0]
        changed = pl.concat([cube.filter(pl.col("SiteId") != dropped),
                             pl.DataFrame({"SiteId": ["999999999"] * 3, "Coverage": ["B", "C", "I"],
                                           "GulExposure": ["1", "2", "3"], "NetExposure": ["1", "2", "3"]})])
        changed_path = self.root / "Notus_cube_changed.csv"
        changed.write_csv(changed_path)
        for label, path, sites, warned in (("FAKE cube", NOTUS_CUBE, 1103, False),
                                           ("cube without one site, with one site not in the exposure",
                                            changed_path, 1102, True)):
            out = self.r_niv(OFILES, "TE", self.root / f"r_notus_{sites}", cube=path)
            portfolio, log = tool_niv(OFILES, "TE", path)
            self.check_site_like_r(label, portfolio, out)
            self.check_equal(f"{label}: sites", portfolio["SITE"].height, sites)
            warnings = [issue.message for issue in log.issues if issue.code == "CHK-NOTUS-SITES"]
            self.check_equal(f"{label}: CHK-NOTUS-SITES warnings", len(warnings), 1 if warned else 0)
            if warned:
                for part in ("1 sites of the exposure are not in the Notus cube", "1 sites of the cube"):
                    self.check_true(f"{label}: warning names {part}", part in warnings[0], warnings[0])

    def test_niv_warnings(self):
        """[IMP-007] Each financial condition R reads in its own way is reported, whatever the entity

        Purpose: the R behaviours kept during the migration change the NIV silently; each must be reported with
            its count, so that an entity sees which of its conditions R does not apply as Clymene does (R tool
            KNOWN_ISSUES IMP-20 to IMP-28).
        Source: tc.exposure.niv.add_niv on the o-files of the R tests and on the NIV_ROWS of IMP-005 (Terrorism).
        Expected: on the o-files of the R tests exactly CHK-NIV-PCT-DEDUCT (site constraints), CHK-NIV-MINMAX,
            CHK-NIV-LAYER-LIMIT, CHK-NIV-SITE-DEDUCT, CHK-NIV-RANGE (the 123 sites whose NIV is above the TIV); on
            the NIV rows, in addition: CHK-NIV-PCT-DEDUCT on the layer constraints, CHK-NIV-GROUPS (1 contract site
            constraint, 1 layer site constraint), CHK-NIV-LAYERS (contract with 2 layers), CHK-NIV-TWICE (site id,
            site constraint and layer constraint written twice), and CHK-SITE-SPLIT of IMP-004.
        """
        codes = lambda log: sorted({issue.code for issue in log.issues})
        log = tool_niv(OFILES, "TE")[1]
        self.check_equal("o-files of the R tests: codes", codes(log),
                         ["CHK-NIV-LAYER-LIMIT", "CHK-NIV-MINMAX", "CHK-NIV-PCT-DEDUCT", "CHK-NIV-RANGE",
                          "CHK-NIV-SITE-DEDUCT"])
        above = [issue.message for issue in log.issues if issue.code == "CHK-NIV-RANGE"][0]
        self.check_true("o-files of the R tests: 123 sites above their TIV", above.startswith("123 sites"), above)
        log = tool_niv(self.niv_folder(), "TE")[1]
        self.check_equal("NIV rows: codes", codes(log),
                         ["CHK-NIV-GROUPS", "CHK-NIV-LAYER-LIMIT", "CHK-NIV-LAYERS", "CHK-NIV-MINMAX",
                          "CHK-NIV-PCT-DEDUCT", "CHK-NIV-RANGE", "CHK-NIV-SITE-DEDUCT", "CHK-NIV-TWICE",
                          "CHK-SITE-SPLIT"])
        found = {(issue.code, issue.file): issue.message for issue in log.issues}
        self.check_true("percentage deductible on the layer constraints",
                        ("CHK-NIV-PCT-DEDUCT", "LAYER_CONSTRAINT") in found, str(sorted(found)))
        twice = found[next(key for key in found if key[0] == "CHK-NIV-TWICE")]
        for part in ("SITE (Id) 1 ids on 2 rows", "SITE_CONSTRAINT (SiteId) 1 ids on 2 rows",
                     "LAYER_CONSTRAINT (LayerId) 1 ids on 2 rows"):
            self.check_true(f"written twice: {part}", part in twice, twice)
        groups = found[next(key for key in found if key[0] == "CHK-NIV-GROUPS")]
        self.check_true("groups of sites: both tables", "CONTRACT_SITE_CONSTRAINT 1" in groups
                        and "LAYER_SITE_CONSTRAINT 1" in groups, groups)

    def test_peril_ids_as_r(self):
        """[IMP-002] The Clymene peril ids of a run are those of R, for every peril code

        Purpose: the peril ids select the layers of the run (LAYER_COVERED_PERIL), then everything else; a parent
            or a child missed would leave out or add layers.
        Source: R 3.5.2 running start/0 - functions_load_gross_clymene_exposure.R (perils_parents, perils_enfants,
            nomenclature_peril) and icd/1 - load_exposure_data_1.R lines 18-37 for each code
            (validation/parity/dump_r_perils.R).
        Expected: for each of the 18 codes the tool accepts, the ids of tc.inputs.perils.run_peril_ids equal R's
            PERIL_ID, in the same order (TE: 12, 1; CF: 14, 1; ALL: the 17 ids).
        """
        self.require_r()
        out = self.root / "perils.csv"
        process = subprocess.run([str(rscript()), str(PARITY_DIR / "dump_r_perils.R"), str(R_TOOL_DIR), str(out)]
                                 + list(PERILS), capture_output=True, text=True, env=r_environment())
        self.assertEqual(process.returncode, 0, process.stderr)
        with open(out, newline="", encoding="utf-8") as handle:
            expected = {row["code"]: [int(value) for value in row["peril_ids"].split("|")]
                        for row in csv.DictReader(handle)}
        self.check_equal("peril ids of every code", {code: run_peril_ids(code) for code in PERILS}, expected)
        self.check_equal("TE", run_peril_ids("TE"), [12, 1])
        self.check_equal("CF", run_peril_ids("CF"), [14, 1])


class ImportBenchmarkTest(TraceableTestCase):
    def test_real_portfolio_parity_and_speed(self):
        """[BEN-001] On the real o-files of an entity, the portfolio equals R's and is read faster, with less memory

        Purpose: the o-files of the entities are several gigabytes, some much heavier than others: the reading and
            the filters must stay exact on real data, and be faster than R with no more memory, so that the import
            of the heaviest entities fits a PC. Nothing in the tool or in this test is specific to one entity.
        Source: the real Clymene o-files of paths.BENCHMARK_OFILES (default: CHE, 2.4 GB, 5.4 million contracts,
            6.2 million sites, the only real extract available so far; TC_BENCHMARK_OFILES gives another entity);
            R 3.5.2 running icd/1 - load_exposure_data_1.R lines 86-185 (dump_r_portfolio.R, doubles written with
            17 digits); the tool's read_portfolio (validation/parity/run_tool_portfolio.py); each side in its own
            process, timed and with its peak memory. Terrorism and Conflagration.
        Expected: every value of every table equal to R (numbers to the bit), except values where fread is one bit
            away from the nearest double (fewer than 1 in 100,000); Python faster than R (time of the reading and
            the filters, R measured on its own lines 86-185); Python peak memory not above R's (process of R
            running only its lines, without the export; on macOS the peak memory footprint, see measured()).
        """
        if not BENCHMARK_OFILES.is_dir():
            self.skipTest(f"real o-files not found: {BENCHMARK_OFILES} (set TC_BENCHMARK_OFILES)")
        if rscript() is None:
            self.skipTest("Rscript of R 3.5.2 not found (set TC_RSCRIPT)")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for code in ("TE", "CF"):
                r_out, py_out = root / f"r_{code}", root / f"py_{code}"
                environment = r_environment()
                environment["TC_DECIMAL17"] = "1"
                process = subprocess.run([str(rscript()), str(PARITY_DIR / "dump_r_portfolio.R"), str(R_TOOL_DIR),
                                          str(r_out), str(BENCHMARK_OFILES), code, code],
                                         capture_output=True, text=True, env=environment)
                self.assertEqual(process.returncode, 0, process.stderr[-2000:])
                python_seconds, python_peak, process = measured(
                    [sys.executable, PARITY_DIR / "run_tool_portfolio.py", BENCHMARK_OFILES, code, py_out])
                self.assertEqual(process.returncode, 0, process.stderr[-2000:])
                self.check_equal(f"{code}: issues of the tool", [line for line in process.stdout.splitlines()
                                                                 if line and not line.startswith(("seconds", "__"))],
                                 [])
                total, one_bit = 0, 0
                for table in PORTFOLIO_TABLES:
                    tool = pl.read_parquet(py_out / f"{table}.parquet")
                    r_frame = pl.read_csv(r_out / f"{table}.csv", infer_schema=False,
                                          missing_utf8_is_empty_string=True)
                    self.check_equal(f"{code}: {table} rows", tool.height, r_frame.height)
                    values, differences, bits = frame_differences(tool, r_frame)
                    total += values
                    one_bit += bits
                    self.check_equal(f"{code}: {table} values different from R", differences, [])
                self.check_true(f"{BENCHMARK_OFILES.parent.name} {code}: values compared", total > 0, f"{total:,}")
                self.check_true(f"{code}: values one bit away in R (fread), fewer than 1 in 100,000",
                                one_bit * 100_000 < total, f"{one_bit:,} of {total:,}")

                timing_env = r_environment()
                timing_env["TC_TIMING_ONLY"] = "1"
                _, r_peak, process = measured([rscript(), PARITY_DIR / "dump_r_portfolio.R", R_TOOL_DIR,
                                               root / f"r_timing_{code}", BENCHMARK_OFILES, code, code], env=timing_env)
                self.assertEqual(process.returncode, 0, process.stderr[-2000:])
                with open(root / f"r_timing_{code}" / "timing.csv", newline="", encoding="utf-8") as handle:
                    r_seconds = float(next(csv.DictReader(handle))["seconds"])
                self.check_true(f"{code}: Python seconds (whole process) below R seconds (its lines only)",
                                python_seconds < r_seconds, f"Python {python_seconds:.1f} s, R {r_seconds:.1f} s")
                if python_peak is not None:
                    self.check_true(f"{code}: Python peak memory not above R", r_peak is not None and python_peak <= r_peak,
                                    f"Python {python_peak / 1e9:.2f} GB, R {r_peak / 1e9:.2f} GB")

    def test_real_sites_parity_and_speed(self):
        """[BEN-002] On the real o-files of an entity, the sites get the attributes and values of R, faster

        Purpose: the attributes and the split are computed on every site of the entity (millions): they must stay
            exact on real data, be faster than R, with no more memory. Nothing in the tool or in this test is
            specific to one entity.
        Source: the real Clymene o-files of paths.BENCHMARK_OFILES (as BEN-001; TC_BENCHMARK_OFILES gives another
            entity); R 3.5.2 running icd/1 - load_exposure_data_1.R lines 86-185 then 191-257 (dump_r_sites.R,
            doubles written with 17 digits); the tool's read_portfolio then add_site_attributes
            (validation/parity/run_tool_sites.py); each side in its own process. Terrorism and Conflagration.
        Expected: SITE with the columns of R, every value equal to R (numbers to the bit) except values where fread
            is one bit away from the nearest double (fewer than 1 in 100,000); the issues of the tool printed (a
            CHK-SITE-SPLIT warning is allowed: it reports the data); Python add_site_attributes faster than R's
            lines 191-257; Python peak memory (whole process) not above R's (process running only its lines).
        """
        if not BENCHMARK_OFILES.is_dir():
            self.skipTest(f"real o-files not found: {BENCHMARK_OFILES} (set TC_BENCHMARK_OFILES)")
        if rscript() is None:
            self.skipTest("Rscript of R 3.5.2 not found (set TC_RSCRIPT)")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for code in ("TE", "CF"):
                r_out, py_out = root / f"r_{code}", root / f"py_{code}"
                environment = r_environment()
                environment["TC_DECIMAL17"] = "1"
                process = subprocess.run([str(rscript()), str(PARITY_DIR / "dump_r_sites.R"), str(R_TOOL_DIR),
                                          str(r_out), str(BENCHMARK_OFILES), code, code],
                                         capture_output=True, text=True, env=environment)
                self.assertEqual(process.returncode, 0, process.stderr[-2000:])
                _, python_peak, process = measured(
                    [sys.executable, PARITY_DIR / "run_tool_sites.py", BENCHMARK_OFILES, code, py_out])
                self.assertEqual(process.returncode, 0, process.stderr[-2000:])
                lines = [line for line in process.stdout.splitlines() if line and not line.startswith("__")]
                python_seconds = float(next(line for line in lines if line.startswith("seconds")).split()[1])
                issues = [line for line in lines if not line.startswith("seconds")]
                self.check_true(f"{code}: issues of the tool (only CHK-SITE-SPLIT allowed)",
                                all("[CHK-SITE-SPLIT]" in line for line in issues), "\n".join(issues) or "none")
                tool = as_r_values(pl.read_parquet(py_out / "SITE.parquet"))
                r_frame = pl.read_csv(r_out / "SITE.csv", infer_schema=False, missing_utf8_is_empty_string=True)
                self.check_equal(f"{code}: SITE columns", tool.columns, r_frame.columns)
                self.check_equal(f"{code}: SITE rows", tool.height, r_frame.height)
                total, differences, one_bit = frame_differences(tool, r_frame)
                self.check_equal(f"{code}: SITE values different from R", differences, [])
                self.check_true(f"{BENCHMARK_OFILES.parent.name} {code}: values compared", total > 0, f"{total:,}")
                self.check_true(f"{code}: values one bit away in R (fread), fewer than 1 in 100,000",
                                one_bit * 100_000 < total, f"{one_bit:,} of {total:,}")

                timing_env = r_environment()
                timing_env["TC_TIMING_ONLY"] = "1"
                _, r_peak, process = measured([rscript(), PARITY_DIR / "dump_r_sites.R", R_TOOL_DIR,
                                               root / f"r_timing_{code}", BENCHMARK_OFILES, code, code], env=timing_env)
                self.assertEqual(process.returncode, 0, process.stderr[-2000:])
                with open(root / f"r_timing_{code}" / "timing.csv", newline="", encoding="utf-8") as handle:
                    r_seconds = float(next(csv.DictReader(handle))["seconds"])
                self.check_true(f"{code}: Python seconds below R seconds (attributes and split only)",
                                python_seconds < r_seconds, f"Python {python_seconds:.2f} s, R {r_seconds:.2f} s")
                if python_peak is not None:
                    self.check_true(f"{code}: Python peak memory not above R", r_peak is not None and python_peak <= r_peak,
                                    f"Python {python_peak / 1e9:.2f} GB, R {r_peak / 1e9:.2f} GB")

    def test_real_niv_parity_and_speed(self):
        """[BEN-003] On the real o-files of an entity, the TIV and NIV of the sites are those of R, faster

        Purpose: the NIV goes through every site, coverage, constraint and layer of the entity (millions of rows):
            it must stay exact on real data, with the real conditions of an entity, be faster than R, with no more
            memory. Nothing in the tool or in this test is specific to one entity.
        Source: the real Clymene o-files of paths.BENCHMARK_OFILES (as BEN-001; TC_BENCHMARK_OFILES gives another
            entity); R 3.5.2 running icd/1 - load_exposure_data_1.R lines 86-185, 191-257, then 266-294 without
            Notus cube (dump_r_niv.R, doubles written with 17 digits); the tool's read_portfolio, add_site_attributes,
            then add_niv (validation/parity/run_tool_niv.py); each side in its own process. Terrorism and
            Conflagration.
        Expected: SITE with the columns of R, every value equal to R, NIV and TIV included (numbers to the bit),
            except values where fread is one bit away from the nearest double (fewer than 1 in 100,000); the
            warnings of the tool are CHK-NIV-* or CHK-SITE-SPLIT only (they report the data); Python add_niv faster
            than R's lines 266-294; Python peak memory (whole process) not above R's.
        """
        if not BENCHMARK_OFILES.is_dir():
            self.skipTest(f"real o-files not found: {BENCHMARK_OFILES} (set TC_BENCHMARK_OFILES)")
        if rscript() is None:
            self.skipTest("Rscript of R 3.5.2 not found (set TC_RSCRIPT)")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for code in ("TE", "CF"):
                r_out, py_out = root / f"r_{code}", root / f"py_{code}"
                environment = r_environment()
                environment["TC_DECIMAL17"] = "1"
                process = subprocess.run([str(rscript()), str(PARITY_DIR / "dump_r_niv.R"), str(R_TOOL_DIR),
                                          str(r_out), str(BENCHMARK_OFILES), code, code],
                                         capture_output=True, text=True, env=environment)
                self.assertEqual(process.returncode, 0, process.stderr[-2000:])
                _, python_peak, process = measured(
                    [sys.executable, PARITY_DIR / "run_tool_niv.py", BENCHMARK_OFILES, code, py_out])
                self.assertEqual(process.returncode, 0, process.stderr[-2000:])
                lines = [line for line in process.stdout.splitlines() if line and not line.startswith("__")]
                python_seconds = float(next(line for line in lines if line.startswith("seconds")).split()[1])
                issues = [line for line in lines if not line.startswith("seconds")]
                self.check_true(f"{code}: issues of the tool (only CHK-NIV-* and CHK-SITE-SPLIT allowed)",
                                all("[CHK-NIV-" in line or "[CHK-SITE-SPLIT]" in line for line in issues),
                                "\n".join(issues) or "none")
                tool = as_r_values(pl.read_parquet(py_out / "SITE.parquet"))
                r_frame = pl.read_csv(r_out / "SITE.csv", infer_schema=False, missing_utf8_is_empty_string=True)
                self.check_equal(f"{code}: SITE columns", tool.columns, r_frame.columns)
                self.check_equal(f"{code}: SITE rows", tool.height, r_frame.height)
                total, differences, one_bit = frame_differences(tool, r_frame)
                self.check_equal(f"{code}: SITE values different from R", differences, [])
                self.check_true(f"{BENCHMARK_OFILES.parent.name} {code}: values compared", total > 0, f"{total:,}")
                self.check_true(f"{code}: values one bit away in R (fread), fewer than 1 in 100,000",
                                one_bit * 100_000 < total, f"{one_bit:,} of {total:,}")

                timing_env = r_environment()
                timing_env["TC_TIMING_ONLY"] = "1"
                _, r_peak, process = measured([rscript(), PARITY_DIR / "dump_r_niv.R", R_TOOL_DIR,
                                               root / f"r_timing_{code}", BENCHMARK_OFILES, code, code], env=timing_env)
                self.assertEqual(process.returncode, 0, process.stderr[-2000:])
                with open(root / f"r_timing_{code}" / "timing.csv", newline="", encoding="utf-8") as handle:
                    r_seconds = float(next(csv.DictReader(handle))["seconds"])
                self.check_true(f"{code}: Python seconds below R seconds (TIV and NIV only)",
                                python_seconds < r_seconds, f"Python {python_seconds:.2f} s, R {r_seconds:.2f} s")
                if python_peak is not None:
                    self.check_true(f"{code}: Python peak memory not above R", r_peak is not None and python_peak <= r_peak,
                                    f"Python {python_peak / 1e9:.2f} GB, R {r_peak / 1e9:.2f} GB")
