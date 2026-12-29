"""Import step, industrial site failure (tc/exposure/industrial.py): the industrial sites of the exposure, the areas
and the allocation written for the ELT and the YELT, the default selection, as R; on real o-files."""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import polars as pl

from paths import BENCHMARK_OFILES, PARITY_DIR, R_TOOL_DIR, TOOL_DIR, r_environment, rscript
from tc.common.issues import IssueLog
from tc.common.layout import INDUSTRIAL_AREAS_DIR, INDUSTRIAL_SELECTION_FILE, PARAMETERS_FILE, RUN_INFO_FILE
from tc.exposure.industrial import _located, industrial_sites, sites_of_type, typed_sites, write_industrial_areas
from tc.inputs.areas import read_allocation, read_areas
from tc.inputs.parameters import build_parameters_workbook
from tc.inputs.referentials import REFERENTIALS_FILE, read_referentials
from tc.run import orchestration
from tests.evidence import TraceableTestCase
from tests.test_import import INDUSTRIAL_OFILES, add_rows, as_r_values, check_like_r, measured, read_r_frame, tool_niv

# (label, extraction threshold, sites expected above it): the default threshold of R, a low one, one leaving fewer
# than 20 sites (R's selection then holds missing rows)
THRESHOLDS = (("default threshold 10,000,000", 10_000_000, 58), ("threshold 1,000,000", 1_000_000, 172),
              ("threshold 26,000,000 (16 sites)", 26_000_000, 16))
TABLES = ("Industrial_1", "Industrial_2", "Industrial_1_summary", "Industrial_2_summary")
# Rows added to the industrial o-files (IMP-012): a contract with one layer covering Conflagration (14) and, on it,
# sites that can fail (occupancy 28, INDUSTRIAL_CHEMICALS_PROCESSING; the value is the NIV, no condition): one in
# Austria (an allocation column before CHE), two with the same value written larger id first (a tie of NIV, ordered
# by Id), one id written twice with two latitudes (its NIV summed, the first row kept), one without coordinates.
SITE = {"ContractId": "990000020", "OccupancyTypeId": "28", "GeocodeLevelTypeId": "1", "RiskCount": "1",
        "CountryId": "756", "Latitude": "47.1", "Longitude": "8.1"}
EDGE_ROWS = {
    "output.FILE_CONTRACT.txt": [{"Id": "990000020", "OriginalId": "INDUSTRIAL_FAKE", "ClientName": "INDUSTRIAL_FAKE",
                                  "LobTypeId": "10", "EntityTypeId": "419", "NetworkTypeId": "410",
                                  "BusinessUnitTypeId": "469"}],
    "output.FILE_LAYER.txt": [{"Id": "990000020", "ContractId": "990000020", "OriginalId": "INDUSTRIAL_LAYER_FAKE",
                               "Share": "1"}],
    "output.FILE_LAYER_COVERED_PERIL.txt": [{"DatasetId": "1", "ContractId": "990000020", "LayerId": "990000020",
                                             "PerilTypeId": "14"}],
    "output.FILE_SITE.txt": [
        {**SITE, "Id": "990000310", "OriginalId": "AUSTRIA_FAKE", "CountryId": "40", "Latitude": "47.8",
         "Longitude": "13.0", "Value": "40000000"},
        {**SITE, "Id": "990000312", "OriginalId": "TIE_LARGER_ID_FAKE", "Value": "30000000"},
        {**SITE, "Id": "990000311", "OriginalId": "TIE_SMALLER_ID_FAKE", "Latitude": "47.2", "Value": "30000000"},
        {**SITE, "Id": "990000313", "OriginalId": "TWICE_FIRST_FAKE", "Latitude": "47.3", "Value": "12000000"},
        {**SITE, "Id": "990000313", "OriginalId": "TWICE_SECOND_FAKE", "Latitude": "47.4", "Value": "12000000"},
        {**SITE, "Id": "990000314", "OriginalId": "NO_COORD_FAKE", "Latitude": "", "Longitude": "",
         "Value": "50000000"}],
}
# A site that can fail (occupancy 28, INDUSTRIAL_CHEMICALS_PROCESSING) without coordinates, on a contract of the
# industrial o-files (IMP-013)
NO_COORDINATES = {"output.FILE_SITE.txt": [{"Id": "990000301", "OriginalId": "SEVESO_NO_COORD_FAKE",
                                            "ContractId": "1651059284", "CountryId": "756", "OccupancyTypeId": "28",
                                            "GeocodeLevelTypeId": "1", "BcValue": "50000000"}]}


def referentials():
    return read_referentials(TOOL_DIR / REFERENTIALS_FILE)


def r_selected(path):
    """selected_idx of R: positions, None for a missing one."""
    return [None if text == "<NA>" else int(text) for text in pl.read_csv(path, infer_schema=False)["selected"]]


class IndustrialTest(TraceableTestCase):
    def setUp(self):
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()
        super().tearDown()

    def r_industrial(self, threshold, out, folder=INDUSTRIAL_OFILES, decimal=False):
        if rscript() is None:
            self.skipTest("Rscript of R 3.5.2 not found (set TC_RSCRIPT)")
        environment = r_environment()
        if decimal:
            environment["TC_DECIMAL17"] = "1"
        process = subprocess.run([str(rscript()), str(PARITY_DIR / "dump_r_industrial.R"), str(R_TOOL_DIR), str(out),
                                  str(folder), str(threshold)], capture_output=True, text=True, env=environment)
        self.assertEqual(process.returncode, 0, process.stderr[-2000:])
        return out

    def check_areas_like_r(self, label, folder, r_folder):
        """Area files equal to R's byte for byte; the allocation: same rows Macro_Zone, Area, Sev_type, and the
        weights of R (written with 7 significant digits) within 5e-9."""
        names = sorted(path.name for path in Path(folder).iterdir())
        self.check_equal(f"{label}: files", names, sorted(path.name for path in Path(r_folder).iterdir()))
        different = [name for name in names if name != "YELT_areas_allocation.csv"
                     and (folder / name).read_bytes() != (r_folder / name).read_bytes()]
        self.check_equal(f"{label}: area files different from R", different, [])
        tool = (folder / "YELT_areas_allocation.csv").read_text().splitlines()
        r = (r_folder / "YELT_areas_allocation.csv").read_text().splitlines()
        self.check_equal(f"{label}: allocation rows Macro_Zone, Area, Sev_type", tool[:3], r[:3])
        weights = [(float(a), float(b)) for a, b in zip(tool[3].split(",")[1:], r[3].split(",")[1:])]
        self.check_true(f"{label}: allocation weights of R (7 digits) within 5e-9",
                        len(weights) == len(tool[1].split(",")) - 1 and all(abs(a - b) <= 5e-9 for a, b in weights),
                        f"largest gap {max(abs(a - b) for a, b in weights):.1e}")

    def test_industrial_parity_with_r(self):
        """[IMP-012] Industrial site failure: the industrial sites, areas, allocation and default selection are R's

        Purpose: for industrial site failure the import turns the industrial sites that can fail into the areas of
            the ELT; a site missed, numbered or weighted differently from R would change the areas the entity
            models and their events. R does it inside its exposure report (assess_exposure), on the exposure before
            the mapping.
        Source: R 3.5.2 running icd/1 - load_exposure_data_1.R until line 294, then the industrial block of
            assess_exposure (start/0 - functions_vulnerability.R lines 688-727 and 763-825) itself
            (validation/parity/dump_r_industrial.R), against tc.exposure.industrial, on the industrial o-files of
            the R tests (Conflagration) with the thresholds 10,000,000 (default of R: 58 sites), 1,000,000 (172),
            26,000,000 (16 sites, fewer than the top 20) and the exact NIV of the 30th site; and on the same o-files
            with EDGE_ROWS (a site in Austria, two sites with the same NIV written larger id first, an id written
            twice with two latitudes, a site without coordinates), threshold 10,000,000.
        Expected: for each threshold the tables Industrial_1, Industrial_2 and their summaries with the columns and
            rows of R in its order (by NIV, largest first), values within 0.01 EUR or relative 1e-9; the area files
            equal to R's byte for byte; the allocation with R's macro zones, areas and SevXX, its weights (R: 7
            significant digits) within 5e-9; the default selection of R (58 sites: 44 selected), without the missing
            positions R adds with fewer than 20 sites (16 sites: R 1 to 16 then NA, the tool 1 to 16); 30 sites at
            the exact NIV of the 30th (the threshold is reached when equal). On the FAKE rows (62 sites), as R: AUT
            first in the allocation (sorted by country), the tie ordered by Id (also with the rows in the reverse
            order), the id written twice in one row (NIV
            summed, checked against R) with its first latitude, the site without coordinates left out with one
            CHK-INDUSTRIAL-COORD warning.
        """
        edge = self.root / "edge_ofiles"
        shutil.copytree(INDUSTRIAL_OFILES, edge)
        add_rows(edge, EDGE_ROWS)
        portfolio, _ = tool_niv(INDUSTRIAL_OFILES, "CF")
        # a threshold equal to the NIV of the 30th site (the sites at the threshold are kept: 30 sites)
        exact = industrial_sites(portfolio["SITE"], referentials(), 1e7, IssueLog())["types"][2]["NIV"][29]
        cases = [(label, INDUSTRIAL_OFILES, threshold, count) for label, threshold, count in THRESHOLDS]
        cases += [(f"threshold equal to the NIV of the 30th site ({exact!r})", INDUSTRIAL_OFILES, exact, 30),
                  ("FAKE industrial rows, threshold 10,000,000", edge, 10_000_000, 62)]
        for number, (label, folder, threshold, count) in enumerate(cases):
            out = self.r_industrial(repr(threshold), self.root / f"r_{number}", folder=folder)
            portfolio, log = tool_niv(folder, "CF")
            found = industrial_sites(portfolio["SITE"], referentials(), threshold, log)
            frames = {"Industrial_1": found["types"][1], "Industrial_2": found["types"][2],
                      "Industrial_1_summary": found["summaries"][1], "Industrial_2_summary": found["summaries"][2]}
            for table in TABLES:
                check_like_r(self, f"{label}: {table}", as_r_values(frames[table]), read_r_frame(out / f"{table}.csv"))
            self.check_equal(f"{label}: sites reaching the threshold", found["extracted"].height, count)
            folder = self.root / f"py_{number}"
            write_industrial_areas(found["extracted"], folder)
            self.check_areas_like_r(label, folder, out / "Industrial_sites_areas")
            selected = r_selected(out / "selected.csv")
            self.check_equal(f"{label}: default selection (R without its missing positions)", found["selection"],
                             [position for position in selected if position is not None])
            if count == 58:
                self.check_equal(f"{label}: sites selected", len(found["selection"]), 44)
            if count < 20:
                self.check_equal(f"{label}: R adds a missing position", selected.count(None), 1)

        extracted = found["extracted"]
        names = extracted["name"].to_list()
        allocation = (self.root / f"py_{number}" / "YELT_areas_allocation.csv").read_text().splitlines()
        self.check_equal("FAKE rows: first allocation column", allocation[0].split(",")[1], "AUT")
        ties = extracted.filter(pl.col("Id").is_in([990000311, 990000312]))
        self.check_equal("FAKE rows: tie of NIV ordered by Id", (ties["NIV"].n_unique(), ties["Id"].to_list()),
                         (1, [990000311.0, 990000312.0]))
        located = typed_sites(portfolio["SITE"], referentials()).filter(_located())
        self.check_equal("FAKE rows: same order of the sites when the rows come in the reverse order",
                         sites_of_type(located.reverse(), 2)["Id"].to_list(), found["types"][2]["Id"].to_list())
        twice = found["types"][2].filter(pl.col("Id") == 990000313)
        self.check_equal("FAKE rows: id written twice: one row, first latitude", (twice.height, twice["Latitude"][0]),
                         (1, 47.3))
        self.check_equal("FAKE rows: site without coordinates left out", 990000314.0 in found["types"][2]["Id"], False)
        self.check_equal("FAKE rows: CHK-INDUSTRIAL-COORD", [issue.code for issue in log.issues
                                                             if issue.code.startswith("CHK-INDUSTRIAL")],
                         ["CHK-INDUSTRIAL-COORD"])
        self.check_true("FAKE rows: names", "AUT-IndustrialSite" in " ".join(names), str(names[:12]))

    def test_industrial_runs_and_warnings(self):
        """[IMP-013] The industrial import run writes areas the ELT and the YELT read, and reports what R hides or
        stops on

        Purpose: the areas written by the import go to the ELT and, with the allocation renamed by the entity, to
            the YELT: they must pass their checks. R stops when no site reaches the threshold (KNOWN_ISSUES IMP-11)
            and leaves out without message the sites that can fail but have no coordinates.
        Source: tc.exposure.run.run_import through tc.run.orchestration.run on the industrial o-files of the R tests
            (parameters.xlsx written by the test: Conflagration, industrial site failure, threshold 10,000,000; gas
            leak), and on the same o-files with a site that can fail, without coordinates (NO_COORDINATES);
            tc.inputs.areas (read_areas, read_allocation).
        Expected: industrial run: exit 0, industrial_sites_areas/ with 58 areas and YELT_areas_allocation.csv,
            industrial_sites_selection.csv with 44 rows (first: CHE-IndustrialSite1), run_info outputs.
            industrial_sites (58 areas, 44 selected); the 58 areas read by the ELT checks with no error; the
            allocation read with the single error CHK-ALLOC-SEVXX (the entity renames SevXX before the YELT);
            gas leak: no industrial folder; threshold 200,000,000: exit 0, no area, one CHK-INDUSTRIAL-NONE warning;
            the site without coordinates: one CHK-INDUSTRIAL-COORD warning (1 row), 58 areas still.
        """
        inputs = self.root / "inputs"
        inputs.mkdir()
        shutil.copytree(INDUSTRIAL_OFILES, inputs / "ofiles")

        def run(name, kind="Industrial site failure", threshold=10_000_000, ofiles="ofiles"):
            build_parameters_workbook(inputs / PARAMETERS_FILE, values={
                "General": {"entity": "CHE", "peril": "Conflagration", "conflagration_type": kind},
                "Import": {"ofiles_folder": ofiles, "industrial_threshold": threshold}})
            run_dir = self.root / "outputs" / name
            code = orchestration.run(inputs, run_dir.parent, "import", run_dir=run_dir)
            info = json.loads((run_dir / RUN_INFO_FILE).read_text(encoding="utf-8"))
            checks = (run_dir / "logs" / "input_checks.csv").read_text(encoding="utf-8")
            return code, info, run_dir, checks

        code, info, run_dir, _ = run("industrial")
        self.check_equal("industrial: exit code", code, orchestration.EXIT_DONE)
        areas_dir = run_dir / INDUSTRIAL_AREAS_DIR
        self.check_equal("industrial: area files", len(list(areas_dir.glob("*-IndustrialSite*.csv"))), 58)
        selection = pl.read_csv(run_dir / INDUSTRIAL_SELECTION_FILE)
        self.check_equal("industrial: selection rows", selection.height, 44)
        self.check_equal("industrial: first selected", selection["name"][0], "CHE-IndustrialSite1")
        self.check_equal("industrial: run_info", info["outputs"].get("industrial_sites"),
                         {"folder": INDUSTRIAL_AREAS_DIR, "areas": 58, "selected": 44})
        log = IssueLog()
        areas = read_areas(areas_dir, log, terrorism=False, industrial=True)
        self.check_equal("industrial: areas read by the ELT checks", len(areas), 58)
        self.check_equal("industrial: errors of the area files", [issue.code for issue in log.errors], [])
        log = IssueLog()
        read_allocation(areas_dir, log)
        self.check_equal("industrial: errors of the allocation", sorted({issue.code for issue in log.errors}),
                         ["CHK-ALLOC-SEVXX"])

        code, info, run_dir, _ = run("gas_leak", kind="Gas leak")
        self.check_equal("gas leak: exit code", code, orchestration.EXIT_DONE)
        self.check_equal("gas leak: no industrial folder", (run_dir / INDUSTRIAL_AREAS_DIR).exists(), False)

        code, info, run_dir, checks = run("none", threshold=200_000_000)
        self.check_equal("threshold 200,000,000: exit code", code, orchestration.EXIT_DONE)
        self.check_equal("threshold 200,000,000: no area folder", (run_dir / INDUSTRIAL_AREAS_DIR).exists(), False)
        self.check_equal("threshold 200,000,000: CHK-INDUSTRIAL-NONE", checks.count("CHK-INDUSTRIAL-NONE"), 1)

        shutil.copytree(INDUSTRIAL_OFILES, inputs / "ofiles_fake")
        add_rows(inputs / "ofiles_fake", NO_COORDINATES)
        code, info, run_dir, checks = run("no_coordinates", ofiles="ofiles_fake")
        self.check_equal("site without coordinates: exit code", code, orchestration.EXIT_DONE)
        self.check_equal("site without coordinates: CHK-INDUSTRIAL-COORD", checks.count("CHK-INDUSTRIAL-COORD"), 1)
        self.check_true("site without coordinates: 1 row named", "1 rows of industrial sites" in checks, checks)
        self.check_equal("site without coordinates: areas", info["outputs"]["industrial_sites"]["areas"], 58)


class IndustrialBenchmarkTest(TraceableTestCase):
    def test_real_industrial_parity_and_speed(self):
        """[BEN-005] On the real o-files of an entity, the industrial sites and areas are R's, faster

        Purpose: the industrial sites are searched among every site of the entity (millions): the areas must be
            R's on real data, the search faster than R, with no more memory. Nothing in the tool or in this test is
            specific to one entity.
        Source: the real Clymene o-files of paths.BENCHMARK_OFILES (as BEN-001; TC_BENCHMARK_OFILES gives another
            entity); R 3.5.2 running the import until line 294 then the industrial block of assess_exposure (lines
            688-727 and 763-825; dump_r_industrial.R, default threshold 10,000,000, doubles written with 17 digits);
            the tool's tc.exposure.industrial (validation/parity/run_tool_industrial.py); each side in its own
            process. Conflagration.
        Expected: Industrial_1, Industrial_2 and their summaries equal to R (values within 0.01 EUR or relative
            1e-9); the area files and the allocation of R (as IMP-012); the default selection of R without its
            missing positions; Python industrial_sites and write_industrial_areas faster than R's lines 688-727
            and 763-825; Python peak memory (whole process) not above R's.
        """
        if not BENCHMARK_OFILES.is_dir():
            self.skipTest(f"real o-files not found: {BENCHMARK_OFILES} (set TC_BENCHMARK_OFILES)")
        if rscript() is None:
            self.skipTest("Rscript of R 3.5.2 not found (set TC_RSCRIPT)")
        helper = IndustrialTest("test_industrial_parity_with_r")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            r_out = helper.r_industrial(10_000_000, root / "r", folder=BENCHMARK_OFILES, decimal=True)
            py_out = root / "py"
            _, python_peak, process = measured([sys.executable, PARITY_DIR / "run_tool_industrial.py", BENCHMARK_OFILES,
                                                "10000000", py_out])
            self.assertEqual(process.returncode, 0, process.stderr[-2000:])
            lines = [line for line in process.stdout.splitlines() if line and not line.startswith("__")]
            python_seconds = float(next(line for line in lines if line.startswith("seconds")).split()[1])
            for table in TABLES:
                check_like_r(self, f"CF: {table}", as_r_values(pl.read_parquet(py_out / f"{table}.parquet")),
                             read_r_frame(r_out / f"{table}.csv"))
            areas = py_out / "Industrial_sites_areas"
            self.check_true(f"{BENCHMARK_OFILES.parent.name} CF: areas written",
                            areas.is_dir(), str(len(list(areas.glob("*.csv"))) if areas.is_dir() else 0))
            if areas.is_dir():
                IndustrialTest.check_areas_like_r(self, "CF", areas, r_out / "Industrial_sites_areas")
                self.check_equal("CF: default selection (R without its missing positions)",
                                 pl.read_csv(py_out / "selection.csv")["selected"].to_list(),
                                 [p for p in r_selected(r_out / "selected.csv") if p is not None])

            timing_env = r_environment()
            timing_env["TC_TIMING_ONLY"] = "1"
            _, r_peak, process = measured([rscript(), PARITY_DIR / "dump_r_industrial.R", R_TOOL_DIR,
                                           root / "r_timing", BENCHMARK_OFILES, "10000000"], env=timing_env)
            self.assertEqual(process.returncode, 0, process.stderr[-2000:])
            r_seconds = float(pl.read_csv(root / "r_timing" / "timing.csv")["seconds"].sum())
            self.check_true("CF: Python seconds below R seconds (industrial sites and areas only)",
                            python_seconds < r_seconds, f"Python {python_seconds:.2f} s, R {r_seconds:.2f} s")
            if python_peak is not None:
                self.check_true("CF: Python peak memory not above R", r_peak is not None and python_peak <= r_peak,
                                f"Python {python_peak / 1e9:.2f} GB, R {r_peak / 1e9:.2f} GB")
