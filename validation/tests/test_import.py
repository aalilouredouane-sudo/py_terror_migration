"""Import step (tc/exposure/): the portfolio of the peril read from the o-files as R builds it, its speed on real o-files."""

import csv
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import polars as pl

from paths import BENCHMARK_OFILES, PARITY_DIR, R_TEST_INPUTS, R_TOOL_DIR, r_environment, rscript
from tc.common.issues import IssueLog
from tc.exposure.portfolio import PORTFOLIO_TABLES, read_portfolio
from tc.inputs.ofiles import check_ofile_columns, find_ofiles
from tc.inputs.perils import PERILS, run_peril_ids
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
