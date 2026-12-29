"""Import step, reports (tc/exposure/reports.py): the non-empty fields of the o-files, the exposure summary before the
mapping with the city of each site, the industrial sites report, as R; on real o-files."""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import polars as pl
from openpyxl import load_workbook

from paths import BENCHMARK_OFILES, PARITY_DIR, R_TOOL_DIR, r_environment, rscript
from tc.common.layout import (EXPOSURE_SUMMARY_FILE, IMPORT_REPORTS_DIR, INDUSTRIAL_REPORT_FILE, NON_EMPTY_FIELDS_FILE,
                              PARAMETERS_FILE, RUN_INFO_FILE)
from tc.exposure.reports import SUMMARY_SHEETS, city_names, exposure_summary, non_empty_fields
from tc.inputs.parameters import build_parameters_workbook
from tc.run import orchestration
from tests.evidence import TraceableTestCase
from tests.test_import import (INDUSTRIAL_OFILES, OFILES, add_rows, as_r_values, check_like_r, measured, read_r_frame,
                               tool_niv, tool_portfolio)
from tests.test_industrial import EDGE_ROWS as INDUSTRIAL_EDGE_ROWS
from tests.test_industrial import referentials

# R names the table of the clients Exposure_by_Client_name and writes it in the sheet Exposure_by_Entity
R_TABLE_NAMES = {"Exposure_by_Entity": "Exposure_by_Client_name"}
# Rows added to the industrial o-files with their FAKE rows (IMP-012), on the same contract: a site in a country
# unknown to the referentials (Country missing), a site without RiskCount (NumberofRisks missing in R), a site in
# Japan (another continent and a city far from the others) and one in Korea with the same value, written after it
# (a tie of NIV between two countries and two cities, ordered by their names)
SITE = {"ContractId": "990000020", "OccupancyTypeId": "1", "GeocodeLevelTypeId": "1", "RiskCount": "1",
        "CountryId": "756", "Latitude": "47.1", "Longitude": "8.1"}
REPORT_ROWS = [
    {**SITE, "Id": "990000401", "OriginalId": "UNKNOWN_COUNTRY_FAKE", "CountryId": "999", "Value": "1000000"},
    {**SITE, "Id": "990000402", "OriginalId": "NO_RISKCOUNT_FAKE", "RiskCount": "", "Value": "2000000"},
    {**SITE, "Id": "990000403", "OriginalId": "JAPAN_FAKE", "CountryId": "392", "Latitude": "35.68",
     "Longitude": "139.69", "Value": "3000000"},
    {**SITE, "Id": "990000404", "OriginalId": "KOREA_FAKE", "CountryId": "410", "Latitude": "37.57",
     "Longitude": "126.98", "Value": "3000000"},
]


def edge_ofiles(folder):
    """The industrial o-files with INDUSTRIAL_EDGE_ROWS and REPORT_ROWS, in folder."""
    shutil.copytree(INDUSTRIAL_OFILES, folder)
    rows = {name: list(table) for name, table in INDUSTRIAL_EDGE_ROWS.items()}
    rows["output.FILE_SITE.txt"] += REPORT_ROWS
    add_rows(folder, rows)
    return folder


def r_reports(out, folder, code, timing_only=False):
    environment = r_environment()
    if timing_only:
        environment["TC_TIMING_ONLY"] = "1"
    return [rscript(), PARITY_DIR / "dump_r_reports.R", R_TOOL_DIR, out, folder, code], environment


class ReportsTest(TraceableTestCase):
    def setUp(self):
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()
        super().tearDown()

    def check_reports_like_r(self, label, fields, sheets, located, r_out):
        """The non-empty fields, the twelve tables of the summary and the city of each located site equal to R's."""
        r_fields = pl.read_csv(r_out / "non_empty_fields.csv")
        self.check_equal(f"{label}: non-empty fields (table, column, count)", fields.rows(), r_fields.rows())
        for sheet, table in sheets.items():
            check_like_r(self, f"{label}: {sheet}", as_r_values(table),
                         read_r_frame(r_out / f"{R_TABLE_NAMES.get(sheet, sheet)}.csv"))
        r_cities = pl.read_csv(r_out / "cities.csv", infer_schema=False)
        self.check_equal(f"{label}: located sites", located.height, r_cities.height)
        self.check_equal(f"{label}: sites given another city than R's",
                         sum(a != b for a, b in zip(located["city"], r_cities["city"])), 0)

    def test_reports_parity_with_r(self):
        """[IMP-014] The reports of the import (non-empty fields, exposure summary, cities) are R's

        Purpose: the entity checks its exposure in these reports before the mapping (by city, country, entity,
            LoB, segment...); a count or a city different from R would mislead it. The city comes from a database
            of R (world.cities of the package maps), now a sheet of referentials.xlsx.
        Source: icd/1 - load_exposure_data_1.R line 187 (non-empty fields) and assess_exposure of
            start/0 - functions_vulnerability.R lines 576-663 with exposure_reporting_city (lines 836-911), run by
            dump_r_reports.R (R 3.5.2) on the o-files of the R tests: Terrorism, industrial Conflagration, and the
            industrial o-files with their FAKE rows (IMP-012) and REPORT_ROWS (a country unknown to the
            referentials, a site without RiskCount, sites in Japan and Korea of the same NIV); tc.exposure.reports
            on the same o-files.
        Expected: the count of filled cells of every column of every o-file table equal to R's; the twelve tables
            equal to R's (same columns, rows and order; values within 0.01 EUR or relative 1e-9), the missing
            Country and its missing CONTINENT kept as a group, NumberofRisks missing where a RiskCount is, the tie
            of NIV of Japan and Korea ordered by name (the same tables with the sites in the reverse order); every
            located site in R's city; the 8,878 city names of R, (b), (c)... included.
        """
        if rscript() is None:
            self.skipTest("Rscript of R 3.5.2 not found (set TC_RSCRIPT)")
        cases = (("Terrorism", OFILES, "TE"), ("industrial Conflagration", INDUSTRIAL_OFILES, "CF"),
                 ("FAKE rows", edge_ofiles(self.root / "edge_ofiles"), "CF"))
        for number, (label, folder, code) in enumerate(cases):
            out = self.root / f"r_{number}"
            command, environment = r_reports(out, folder, code)
            process = subprocess.run([str(part) for part in command], capture_output=True, text=True, env=environment)
            self.assertEqual(process.returncode, 0, process.stderr[-2000:])
            portfolio, _ = tool_portfolio(folder, code)
            fields = non_empty_fields(portfolio)
            portfolio, _ = tool_niv(folder, code)
            sheets, located = exposure_summary(portfolio["SITE"], referentials())
            self.check_reports_like_r(label, fields, sheets, located, out)

        country = sheets["Exposure_by_Country"]
        self.check_equal("FAKE rows: countries (unknown one missing, with no continent)",
                         sorted(zip(country["Country"], country["CONTINENT"]), key=str),
                         sorted([("CHE", "Europe"), ("AUT", "Europe"), ("JPN", "Asia"), ("KOR", "Asia"), (None, None)], key=str))
        self.check_equal("FAKE rows: NumberofRisks of CHE missing (a site without RiskCount)",
                         country.filter(pl.col("Country") == "CHE")["NumberofRisks"][0], None)
        self.check_true("FAKE rows: the site in Japan in Tokyo",
                        "Tokyo-Japan" in located.filter(pl.col("Id") == 990000403)["city"].to_list())
        tie = [country for country in country["Country"] if country in ("JPN", "KOR")]
        self.check_equal("FAKE rows: tie of NIV between countries, by name", tie, ["JPN", "KOR"])
        reverse, _ = exposure_summary(portfolio["SITE"].reverse(), referentials())
        self.check_equal("FAKE rows: same rows in the same order with the sites in the reverse order (amounts "
                         "left out: their last bits depend on the order of the sum)",
                         [name for name in sheets
                          if not reverse[name].drop("TIV", "NIV").equals(sheets[name].drop("TIV", "NIV"))], [])
        names = city_names(referentials()["WORLD_CITIES"])
        self.check_equal("names of the cities: R's", names, pl.read_csv(out / "city_names.csv")["name"].to_list())
        self.check_equal("names of the cities: given a letter", sum("(" in name for name in names), 121)

    def test_reports_written_by_the_import_run(self):
        """[IMP-015] The import run writes its reports in import_reports/, in each pass as R

        Purpose: the entity finds the reports of R in every import run that R writes them: before any computation
            (non-empty fields) and before the mapping (exposure summary, industrial sites).
        Source: tc.exposure.run.run_import through tc.run.orchestration.run on the o-files of the R tests:
            Terrorism, default mapping; custom mapping, first pass then import mapping=yes; industrial site failure
            (threshold 10,000,000).
        Expected: default run: import_reports/ with the non-empty fields (one sheet per o-file table, 10 sheets)
            and the exposure summary (the 12 sheets of R in its order), listed in outputs.reports of run_info.json;
            first pass of the custom mapping: the same two reports; second pass: no report (R writes them in the
            first pass only); industrial run: the two reports and industrial_sites_exposures.xlsx (sheets
            Industrial_CF1_TIV, Industrial_CF1, Industrial_CF2_TIV, Industrial_CF2, Default_selected_sites; 44 sites
            selected, the first CHE-IndustrialSite1).
        """
        inputs = self.root / "inputs"
        inputs.mkdir()
        shutil.copytree(OFILES, inputs / "ofiles")
        shutil.copytree(INDUSTRIAL_OFILES, inputs / "industrial")
        outputs = self.root / "outputs"

        def run(name, values, mapping_done=False):
            build_parameters_workbook(inputs / PARAMETERS_FILE, values=values)
            code = orchestration.run(inputs, outputs, "import", mapping_done=mapping_done, run_dir=outputs / name)
            info = json.loads((outputs / name / RUN_INFO_FILE).read_text(encoding="utf-8"))
            return code, info, outputs / name / IMPORT_REPORTS_DIR

        def sheets(path):
            workbook = load_workbook(path, read_only=True)
            names = workbook.sheetnames
            workbook.close()
            return names

        both = [f"{IMPORT_REPORTS_DIR}/{NON_EMPTY_FIELDS_FILE}", f"{IMPORT_REPORTS_DIR}/{EXPOSURE_SUMMARY_FILE}"]
        terrorism = {"General": {"entity": "AXA_GIE", "peril": "Terrorism"}, "Import": {"ofiles_folder": "ofiles"}}
        code, info, reports = run("import_1_default", terrorism)
        self.check_equal("default: exit code", code, orchestration.EXIT_DONE)
        self.check_equal("default: outputs.reports", info["outputs"].get("reports"), both)
        self.check_equal("default: sheets of the non-empty fields", sheets(reports / NON_EMPTY_FIELDS_FILE),
                         ["LAYER_COVERED_PERIL", "LAYER", "LAYER_FAC", "LAYER_CONSTRAINT", "LAYER_SITE_CONSTRAINT",
                          "CONTRACT", "SITE", "SITE_CONSTRAINT", "SITE_FAC", "CONTRACT_SITE_CONSTRAINT"])
        self.check_equal("default: sheets of the summary", sheets(reports / EXPOSURE_SUMMARY_FILE),
                         list(SUMMARY_SHEETS))

        custom = {**terrorism, "Import": {"ofiles_folder": "ofiles", "mapping_mode": "Custom"}}
        code, info, reports = run("import_2_first", custom)
        self.check_equal("custom, first pass: outputs.reports", (code, info["outputs"].get("reports")),
                         (orchestration.EXIT_DONE, both))
        code, info, reports = run("import_3_second", custom, mapping_done=True)
        self.check_equal("custom, second pass: no report", (code, info["outputs"].get("reports"), reports.exists()),
                         (orchestration.EXIT_DONE, None, False))

        code, info, reports = run("import_4_industrial", {
            "General": {"entity": "CHE", "peril": "Conflagration", "conflagration_type": "Industrial site failure"},
            "Import": {"ofiles_folder": "industrial", "industrial_threshold": 10_000_000}})
        self.check_equal("industrial: outputs.reports", (code, info["outputs"].get("reports")),
                         (orchestration.EXIT_DONE, both + [f"{IMPORT_REPORTS_DIR}/{INDUSTRIAL_REPORT_FILE}"]))
        self.check_equal("industrial: sheets of the industrial report", sheets(reports / INDUSTRIAL_REPORT_FILE),
                         ["Industrial_CF1_TIV", "Industrial_CF1", "Industrial_CF2_TIV", "Industrial_CF2",
                          "Default_selected_sites"])
        workbook = load_workbook(reports / INDUSTRIAL_REPORT_FILE, read_only=True)
        rows = list(workbook["Default_selected_sites"].iter_rows(values_only=True))
        workbook.close()
        self.check_equal("industrial: sites selected, first one", (len(rows) - 1, rows[1][rows[0].index("name")]),
                         (44, "CHE-IndustrialSite1"))


class ReportsBenchmarkTest(TraceableTestCase):
    def test_real_reports_parity_and_speed(self):
        """[BEN-006] On the real o-files of an entity, the import reports are R's, faster

        Purpose: the reports go through every site of the entity (millions), the nearest city of each included:
            they must be R's on real data, faster than R, with no more memory. Nothing in the tool or in this test
            is specific to one entity.
        Source: the real Clymene o-files of paths.BENCHMARK_OFILES (as BEN-001; TC_BENCHMARK_OFILES gives another
            entity), Terrorism; dump_r_reports.R (R 3.5.2: line 187 and lines 576-663, the city maps included as R
            draws them there) against parity/run_tool_reports.py (non_empty_fields and exposure_summary).
        Expected: the non-empty fields, the twelve tables and the city of every located site equal to R's (as
            IMP-014); Python faster than R's line 187 and lines 576-663; Python peak memory (whole process) not
            above R's.
        """
        if not BENCHMARK_OFILES.is_dir():
            self.skipTest(f"real o-files not found: {BENCHMARK_OFILES} (set TC_BENCHMARK_OFILES)")
        if rscript() is None:
            self.skipTest("Rscript of R 3.5.2 not found (set TC_RSCRIPT)")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            command, environment = r_reports(root / "r", BENCHMARK_OFILES, "TE")
            process = subprocess.run([str(part) for part in command], capture_output=True, text=True, env=environment)
            self.assertEqual(process.returncode, 0, process.stderr[-2000:])
            py_out = root / "py"
            _, python_peak, process = measured([sys.executable, PARITY_DIR / "run_tool_reports.py", BENCHMARK_OFILES,
                                                "TE", py_out])
            self.assertEqual(process.returncode, 0, process.stderr[-2000:])
            python_seconds = float(next(line for line in process.stdout.splitlines()
                                        if line.startswith("seconds")).split()[1])
            sheets = {sheet: pl.read_parquet(py_out / f"{sheet}.parquet") for sheet in SUMMARY_SHEETS}
            ReportsTest.check_reports_like_r(self, "TE", pl.read_csv(py_out / "non_empty_fields.csv"), sheets,
                                             pl.read_parquet(py_out / "cities.parquet"), root / "r")

            command, environment = r_reports(root / "r_timing", BENCHMARK_OFILES, "TE", timing_only=True)
            _, r_peak, process = measured(command, env=environment)
            self.assertEqual(process.returncode, 0, process.stderr[-2000:])
            r_seconds = float(pl.read_csv(root / "r_timing" / "timing.csv")["seconds"].sum())
            self.check_true("TE: Python seconds below R seconds (reports only)", python_seconds < r_seconds,
                            f"Python {python_seconds:.2f} s, R {r_seconds:.2f} s")
            if python_peak is not None:
                self.check_true("TE: Python peak memory not above R", r_peak is not None and python_peak <= r_peak,
                                f"Python {python_peak / 1e9:.2f} GB, R {r_peak / 1e9:.2f} GB")
