"""Tests of phase 5: the YELT run (tc/yelt/run.py) on the cases of the R campaign."""

import atexit
import csv
import json
import math
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import openpyxl
from openpyxl.utils import get_column_letter

from paths import BENCHMARK_OFILES, PARITY_DIR, R_REFERENCE_DIR, R_TOOL_DIR, TOOL_DIR, r_environment, rscript
from tc.common.issues import IssueLog
from tc.common.layout import CHECKS_FILE, PARAMETERS_FILE, RUN_INFO_FILE, WEIGHTED_ELTS_DIR, YELT_DETAILS_DIR
from tc.inputs.parameters import build_parameters_workbook
from tc.inputs.referentials import default_referentials_path, read_referentials
from tc.run import orchestration
from tc.yelt.draws import NumpyDraws
from tc.yelt.run import correlation_csv
from tc.yelt.simulation import simulate
from tests.evidence import TraceableTestCase
from tests.test_import import measured
from tests.test_yelt_elts import same_or_15th_digit
from tests.test_yelt_simulation import compare_runs
from tests.yelt_cases import (DUMP_COLUMNS, dump_case, expected_yearly_loss, patched_workbook, r_draws, r_params,
                              r_run_folder, run_r_dump, run_yelt_case, simulation_inputs, yelt_inputs)

# Cases whose run files are compared with R's, with R's draws (one per kind of run: osm weights, two RunIDs, High
# profiles, weights file, PGF / PEA / DQR, first event ID, equiprobable, gas leak, industrial).
FILE_CASES = ("YLT-01", "YLT-02", "YLT-13", "YLT-21", "YLT-22", "YLT-28", "YLT-32", "YLT-41", "YLT-45")
YELT_CASES = tuple(f"YLT-{number:02d}" for number in range(1, 47))
# Cases the tool does not run as R: R behaviour, exit code and errors of the tool.
NOT_AS_R = {
    "YLT-07": ("frequency 0: R simulates no event, stops in the reporting (YELT-16)", 1, {"CHK-FREQ-VALUE"}),
    "YLT-10": ("cap 100,000 kg above the largest TNT of the ELTs: R stops \"column(s) not found: NA\" (YELT-17)", 1,
               {"CHK-CHAIN-TNT"}),
    "YLT-12": ("severity floor 50,000 kg above the cap: R stops before the KPI (YELT-17)", 1, {"CHK-SEV-FLOOR"}),
    "YLT-14": ("weights of the macro zone CHE summing to 0.82: R loses events", 1, {"CHK-ALLOC-SUM"}),
    "YLT-17": ("weights summing to less than 1: R loses events", 1, {"CHK-ALLOC-SUM"}),
    "YLT-18": ("macro zone without frequency: R stops after the simulation (YELT-18)", 1,
               {"CHK-ALLOC-SUM", "CHK-ALLOC-ZONE", "CHK-HAZARD-ZONE"}),
    "YLT-19": ("area Lausanne without file nor ELT: R stops (YELT-19)", 1, {"CHK-ALLOC-MAP", "CHK-CHAIN-AREA"}),
    "YLT-20": ("area that is not a city of the weight referential: R stops (YELT-19)", 1, {"CHK-AREA-CITY"}),
    "YLT-24": ("a LoB missing from the ELT of one area: R stops (YELT-20)", 1, {"CHK-CHAIN-LOBS"}),
    "YLT-25": ("a LoB of the mapping missing from the ELTs: R stops after the simulation (YELT-01)", 1,
               {"CHK-MAP-UNKNOWN"}),
    "YLT-26": ("a LoB of the ELTs missing from the mapping: R drops its losses without message (YELT-25)", 1,
               {"CHK-MAP-MISSING"}),
    "YLT-34": ("12,345 years: R stops at the downsizing (YELT-21)", 1, {"CHK-PARAM-RANGE"}),
    "YLT-35": ("1,000 years: R stops at the downsizing (YELT-21)", 1, {"CHK-PARAM-RANGE"}),
    "YLT-37": ("weighting 2: R stops (YELT-11, DEC-01: not offered)", 1, {"CHK-PARAM-CHOICE"}),
    "YLT-38": ("weighting 2: R stops (YELT-11, DEC-01: not offered)", 1, {"CHK-PARAM-CHOICE"}),
    "YLT-39": ("weighting 2: R stops (YELT-12, DEC-01: not offered)", 1, {"CHK-PARAM-CHOICE"}),
    "YLT-40": ("weighting 2: R stops (YELT-12, DEC-01: not offered)", 1, {"CHK-PARAM-CHOICE"}),
    "YLT-44": ("weights of the macro zone CHE summing to 0.74: R loses events", 1, {"CHK-ALLOC-SUM"}),
    "YLT-46": ("SevXX of the industrial allocation not renamed: R stops (YELT-22)", 1, {"CHK-ALLOC-SEVXX"}),
}
SPLINE_CASE = "YLT-43"       # spline interpolation in R; the tool interpolates linearly (DEC-03): means not compared
Z_LIMIT = 4.0                 # gap of the means of the yearly losses, in standard errors of the difference
KPI_SEEDS = range(1, 21)      # BEN-008: 20 YELT of the tool (numpy draws), the spread of its KPI


def r_kpi(case):
    """{(run, zone): mean or None} of the KPI files R wrote for a case (YELT_full_size/Macro_Zones)."""
    folder = r_run_folder(case) / "YELT" / "YELT_Central" / "YELT_full_size" / "Macro_Zones"
    means = {}
    for path in sorted(folder.glob("*_YELT_PureProperty_full_size_simulated_KPI.csv")):
        for line in path.read_text(encoding="utf-8").splitlines()[1:]:
            area, _, mean = line.split(",")[:3]
            _, run, zone = area.split("_", 2)
            means[(run, zone)] = float(mean) if mean else None      # NA: R simulated no loss (YLT-10)
    return means


class YeltRunTest(TraceableTestCase):

    def setUp(self):
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()
        super().tearDown()

    def test_run_files_like_r(self):
        """[YLT-006] With R's draws, the YELT run writes the files R writes after the simulation

        Purpose: a YELT run is started from parameters.xlsx and the ELT run it is given; it must read and weight
            the ELTs, simulate every RunID and write the KPI, the 99.5 % scenario and the simulated correlation of
            the frequencies of each macro zone as R does, which the next phases and the users read.
        Source: the R campaign (R 3.5.2, tag headless-v1.0-evidence), YELT/YELT_Central/YELT_full_size/Macro_Zones
            and Inputs/Weighted_ELTs of 9 cases (osm weights, equiprobable, two RunIDs, High profiles, weights file,
            PGF / PEA / DQR, first event ID 1000, gas leak, industrial); R's draws of each case recorded by
            dump_r_yelt.R; the tool: python main.py <inputs> <outputs> yelt (tc.run.orchestration) on
            parameters.xlsx with the values of the R case and an ELT run made of the ELT files of the R case, the
            draws given to the step (tc.yelt.run.yelt_step).
        Expected: exit code 0 and no error; the same files as R (names) in details/yelt_full_size/macro_zones and
            details/weighted_elts (Terrorism, predefined weights); every field the same text or within one unit of
            its 15th significant digit (R sums the means in long double); run_info.json records the years and the
            KPI of each RunID and macro zone; a correlation rounded to -0 written 0, as write.csv (no R campaign
            file holds one).
        """
        if rscript() is None:
            self.skipTest("Rscript of R 3.5.2 not found (set TC_RSCRIPT)")
        out = self.root / "r"
        process = run_r_dump([dump_case(case) for case in FILE_CASES], out)
        self.assertEqual(process.returncode, 0, process.stderr[-3000:])
        fields = exact = 0
        for case in FILE_CASES:
            inputs = yelt_inputs(self.root, case)
            run_dir = self.root / f"run_{case}"
            self.check_equal(f"{case}: exit code and errors", run_yelt_case(inputs, run_dir, r_draws(out / case)),
                             (orchestration.EXIT_DONE, set()))
            r_folder = r_run_folder(case)
            for mine_dir, r_dir in ((YELT_DETAILS_DIR, "YELT/YELT_Central/YELT_full_size/Macro_Zones"),
                                    (WEIGHTED_ELTS_DIR, "Inputs/Weighted_ELTs/Run_Central")):
                compared, same = compare_folders(self, f"{case} {mine_dir}", run_dir / mine_dir, r_folder / r_dir)
                fields, exact = fields + compared, exact + same
            info = json.loads((run_dir / RUN_INFO_FILE).read_text(encoding="utf-8"))["outputs"]["yelt"]
            self.check_equal(f"{case}: run_info.json, RunIDs and macro zones of the KPI",
                             {(run, zone) for run, zones in info["kpi"].items() for zone in zones}, set(r_kpi(case)))
        self.check_equal("correlation rounded to -0: written as write.csv", correlation_csv(["A", "B"], [[1.0, -0.0],
                         [-0.0, 1.0]]), '"","A","B"\n"A",1,0\n"B",0,1\n')
        self.check_true("fields compared, the same text (information)", fields > 3_000_000,
                        f"{exact:,} of {fields:,}")

    def test_yelt_cases_of_r(self):
        """[YLT-007] The 46 YELT cases of the R campaign: the same runs as R, or a clear stop where R goes wrong

        Purpose: every YELT case of the R test campaign (laws, allocations, weights, profiles, LoBs, mapping,
            adjustments, materiality, numbers of years, weighting 2, interpolations, Conflagration) run by the
            tool: where R runs, the tool runs and simulates the same losses in law; where R stops, loses events or
            drops losses without message, the tool stops before the simulation with a clear error.
        Source: the 46 cases YLT-01 to YLT-46 of the R campaign (R 3.5.2, tag headless-v1.0-evidence: parameters,
            KPI files of the macro zones); the tool: python main.py <inputs> <outputs> yelt with the values of
            each R case, numpy draws from the seed 0 (R's generator is not reproduced).
        Expected: NOT_AS_R: exit code 1 and exactly the errors given (R's behaviour given with each); YLT-43
            (spline in R, linear in the tool, DEC-03): exit 0; every other case: exit 0, no error, the same RunIDs
            and macro zones as R, the mean yearly loss of each within 4 standard errors of R's (standard error of
            the difference of two independent means, from the yearly losses of the tool); the cases where R stops
            before its KPI (YLT-12, 19, 20, 24, 37 to 40, 46) have no KPI file in the R campaign.
        """
        if not (R_REFERENCE_DIR / "cases" / "YLT-01").is_dir():
            self.skipTest("R reference not built")
        compared = 0
        for case in YELT_CASES:
            r_means = r_kpi(case)
            run_dir = self.root / f"run_{case}"
            exit_code, errors = run_yelt_case(yelt_inputs(self.root, case), run_dir)
            if case in NOT_AS_R:
                behaviour, exit_expected, codes = NOT_AS_R[case]
                self.check_equal(f"{case} ({behaviour}): exit code and errors", (exit_code, errors),
                                 (exit_expected, codes))
                if case in ("YLT-12", "YLT-19", "YLT-20", "YLT-24", "YLT-37", "YLT-38", "YLT-39", "YLT-40", "YLT-46"):
                    self.check_equal(f"{case}: R stopped before its KPI (KPI files)", r_means, {})
                continue
            self.check_equal(f"{case}: exit code and errors", (exit_code, errors), (orchestration.EXIT_DONE, set()))
            info = json.loads((run_dir / RUN_INFO_FILE).read_text(encoding="utf-8"))["outputs"]["yelt"]
            mine = {(run, zone): kpi for run, zones in info["kpi"].items() for zone, kpi in zones.items()}
            self.check_equal(f"{case}: RunIDs and macro zones", set(mine), set(r_means))
            if case == SPLINE_CASE:
                continue
            for key, r_mean in r_means.items():
                kpi = mine[key]
                error = kpi["yearly_sd"] / math.sqrt(info["years"]) * math.sqrt(2)
                z = (kpi["mean"] - r_mean) / error if error else 0.0
                self.check_true(f"{case} {key[0]} {key[1]}: mean yearly loss, tool against R (in standard errors)",
                                abs(z) <= Z_LIMIT, f"tool {kpi['mean']:,.1f}, R {r_mean:,.1f}, z {z:+.2f}")
                compared += 1
        self.check_true("macro zones compared in law", compared >= 25, f"{compared}")


    def test_weight_classes(self):
        """[YLT-010] Weight classes the charges reach without a weighted point, or charges beyond the classes: a clear
        stop where R stops in the simulation

        Purpose: with the predefined weights, the epicentre of an event is drawn among the points of the map with a
            weight in the class of its charge. In the weights of the referential some classes have a weight for
            one or two targets only (e.g. Over 600kg: GOV in NorthAmerica, TRA in EastAsia), so a map without such
            a point has no point for these charges; a weights file can also stop its classes below the cap of
            the severity. R stops in the simulation in both cases; the tool must stop before it, saying which
            area, class and targets. Points without weight among weighted points are only left out, in R and in
            the tool.
        Source: the R case YLT-22 (Terrorism, predefined weights, weights file WEIGHTS_DISTRIBUTION_FAKE.xlsx, Bern,
            Geneva and Zurich in WesternEurope) with: the class Over 600kg at 0 for every target of WesternEurope;
            the last class up to 1,000 kg (cap of Terror: 20,001 kg); the Geneva map with the weight 2 on one point
            in two and no weight on the others (entity weights); R 3.5.2: dump_r_yelt.R (the lines of the R tool
            up to get_YELT); the tool: python main.py <inputs> <outputs> yelt (tc.inputs.weights
            check_class_weights).
        Expected: class at 0: R stops ("invalid number of intervals"); the tool: exit 1, CHK-AREA-CLASS-WEIGHT for
            each of the 3 areas. Classes up to 1,000 kg: R stops ("column(s) not found: NA"); the tool: exit 1,
            CHK-WEIGHTS-RANGE. Points without weight: R runs; the tool with R's draws: exit 0, R's files of the
            simulation to the 15th digit.
        """
        if rscript() is None:
            self.skipTest("Rscript of R 3.5.2 not found (set TC_RSCRIPT)")
        base = dump_case("YLT-22")
        source = Path(base["weights_file"])
        book = openpyxl.load_workbook(source, read_only=True)
        region = list(book["WesternEurope"].iter_rows(values_only=True))
        column = get_column_letter(list(region[0]).index("Over 600kg") + 1)
        classes = list(book["CLASSES_mapping"].iter_rows(values_only=True))
        last = next(row for row, values in enumerate(classes, start=1) if values[0] == "Over 600kg")
        book.close()
        empty = patched_workbook(source, self.root / "weights_empty.xlsx", "WesternEurope",
                                 {f"{column}{row}": 0 for row in range(2, len(region) + 1)})
        short = patched_workbook(source, self.root / "weights_short.xlsx", "CLASSES_mapping", {f"C{last}": 1000})
        partial = self.root / "areas_partial"
        shutil.copytree(base["area_folder"], partial)
        with open(Path(base["area_folder"]) / "Geneva.csv", newline="", encoding="utf-8") as handle:
            lines = list(csv.reader(handle))
        weight = lines[0].index("WEIGHT")
        for index, line in enumerate(lines[1:]):
            line[weight] = "2" if index % 2 == 0 else ""
        with open(partial / "Geneva.csv", "w", newline="", encoding="utf-8") as handle:
            csv.writer(handle).writerows(lines)
        cases = {"class_empty": {"weights_file": str(empty)}, "class_short": {"weights_file": str(short)},
                 "partial_weights": {"area_folder": str(partial)}}
        out = self.root / "r"
        process = run_r_dump([dict(base, case=case, **changes) for case, changes in cases.items()], out)
        self.assertEqual(process.returncode, 0, process.stderr[-3000:])

        def r_error(case):
            error = out / case / "error.txt"
            return error.read_text(encoding="utf-8").strip() if error.exists() else ""

        def tool(case, draws=None):
            changes = cases[case]
            params = dict(r_params("YLT-22"), **{{"weights_file": "weight_referential_file"}.get(key, key): value
                                               for key, value in changes.items()})
            run_dir = self.root / f"run_{case}"
            return run_yelt_case(yelt_inputs(self.root, case, params=params), run_dir, draws), run_dir

        self.check_true("class at 0: R stops", "invalid number of intervals" in r_error("class_empty"),
                        r_error("class_empty"))
        (exit_code, errors), run_dir = tool("class_empty")
        self.check_equal("class at 0: exit code and errors of the tool", (exit_code, errors),
                         (orchestration.EXIT_INPUT_ERRORS, {"CHK-AREA-CLASS-WEIGHT"}))
        with open(run_dir / CHECKS_FILE, newline="", encoding="utf-8") as handle:
            files = sorted(row["file"] for row in csv.DictReader(handle) if row["code"] == "CHK-AREA-CLASS-WEIGHT")
        self.check_equal("class at 0: areas reported", files, ["Bern.csv", "Geneva.csv", "Zurich.csv"])
        self.check_true("classes up to 1,000 kg: R stops", "column(s) not found: NA" in r_error("class_short"),
                        r_error("class_short"))
        self.check_equal("classes up to 1,000 kg: exit code and errors of the tool", tool("class_short")[0],
                         (orchestration.EXIT_INPUT_ERRORS, {"CHK-WEIGHTS-RANGE"}))
        self.check_equal("points without weight: R runs", r_error("partial_weights"), "")
        (exit_code, errors), run_dir = tool("partial_weights", r_draws(out / "partial_weights"))
        self.check_equal("points without weight: exit code and errors of the tool with R's draws",
                         (exit_code, errors), (orchestration.EXIT_DONE, set()))
        compare_folders(self, "points without weight, files of the simulation", run_dir / YELT_DETAILS_DIR,
                        out / "partial_weights" / "YELT_full_size" / "Macro_Zones")

def compare_folders(test, label, mine_dir, r_dir):
    """Same CSV files in two folders, every field the same text or within one unit of its 15th digit; returns the
    numbers of fields compared and of fields the same text."""
    r_files = sorted(path.name for path in r_dir.glob("*.csv"))
    test.check_equal(f"{label}: files", sorted(path.name for path in mine_dir.glob("*.csv")), r_files)
    fields, exact, far = 0, 0, []
    for name in r_files:
        theirs = (r_dir / name).read_text(encoding="utf-8").splitlines()
        mine = (mine_dir / name).read_text(encoding="utf-8").splitlines()
        if len(mine) != len(theirs):
            far.append((name, "lines", len(mine), len(theirs)))
            continue
        for a, b in zip(mine, theirs):
            for x, y in zip(a.split(","), b.split(",")):
                fields += 1
                exact += x == y
                if not same_or_15th_digit(x, y):
                    far.append((name, x, y))
    test.check_equal(f"{label}: fields beyond one unit of the 15th digit", far[:3], [])
    return fields, exact


_BENCHMARK = {}


def benchmark_runs():
    """The runs of BEN-008 and BEN-009, made once: the ELTs of the real entity of paths.BENCHMARK_OFILES made by the
    import and ELT runs of the tool on the areas of YLT-01, a mapping of its LoBs (segment Property, STEC LoB GS),
    R (validation/parity/dump_r_yelt.R, with the downsizing) plain and timed, then recording its draws, the tool
    with R's draws, and the tool alone timed (validation/parity/run_tool_yelt.py). Returns {"root", "inputs",
    "row" (of cases.csv), "plain" and "recorded" (R's folders), "r_seconds" (ELTs read and simulation), "r_peak",
    "r_downsizing_seconds", "r_draws_exit" (exit code and errors of the tool with R's draws), "python_seconds",
    "python_peak", "run_dir" (the tool alone)}."""
    if _BENCHMARK:
        return _BENCHMARK
    holder = tempfile.TemporaryDirectory(prefix="tc_benchmark_yelt_")
    atexit.register(holder.cleanup)
    root = Path(holder.name)
    params = r_params("YLT-01")
    general = {"entity": "BENCHMARK", "peril": "Terrorism", "currency": params["currency"]}
    # the ELTs of the real entity, made by the tool
    inputs = root / "inputs"
    inputs.mkdir()
    build_parameters_workbook(inputs / PARAMETERS_FILE, values={
        "General": general, "Import": {"ofiles_folder": str(BENCHMARK_OFILES)}})
    import_run, elt_run = root / "py" / "import_run", root / "py" / "elt_run"
    for script, run_dir in (("run_tool_import.py", import_run), ("run_tool_elt.py", elt_run)):
        if script == "run_tool_elt.py":
            build_parameters_workbook(inputs / PARAMETERS_FILE, values={
                "General": general, "ELT": {"import_run": str(import_run), "area_folder": params["area_folder"]}})
        process = subprocess.run([sys.executable, str(PARITY_DIR / script), str(inputs), str(run_dir)],
                                 capture_output=True, text=True)
        if process.returncode:
            raise RuntimeError(f"{script}: {process.stdout[-2000:]}{process.stderr[-2000:]}")
    lobs = json.loads((elt_run / RUN_INFO_FILE).read_text(encoding="utf-8"))["outputs"]["areas"]
    lobs = list(dict.fromkeys(lob for area in lobs.values() for lob in area["lobs"]))
    mapping = root / "mapping.csv"
    mapping.write_text("LobSTEC,Segment,Entity,Network,BusinessUnit,LoBName,Harp_Clymene_Lob\n" + "".join(
        f"GS,Property,BENCHMARK,AGENT,BU,LOB_{n},{lob}\n" for n, lob in enumerate(lobs, start=1)), encoding="utf-8")
    build_parameters_workbook(inputs / PARAMETERS_FILE, values={"General": general, "YELT": {
        "elt_run": str(elt_run), "area_folder": params["area_folder"], "hazard_folder": params["hazard_folder"],
        "clymene_mapping_file": str(mapping), "weighting": "Predefined weights", "simulated_years": 500_000,
        "severity_floor": 250}})
    row = {"case": "BEN-008", "peril_type": "TE", "weighting": "1", "elt_folder": str(elt_run / "elt"),
           "area_folder": params["area_folder"], "hazard_folder": params["hazard_folder"], "weights_file": "",
           "years": "500000", "severity_floor": "250", "dqr_factor": "1.0", "materiality": "50000",
           "start_event_id": "1", "mapping_file": str(mapping), "entity": "BENCHMARK",
           "currency": params["currency"], "full_yelt": "FALSE"}
    # R: plain (time, memory), then recording its draws
    plain = root / "r_plain"
    plain.mkdir()
    with open(plain / "cases.csv", "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=DUMP_COLUMNS)
        writer.writeheader()
        writer.writerow(row)
    _, r_peak, process = measured([rscript(), PARITY_DIR / "dump_r_yelt.R", R_TOOL_DIR, plain / "cases.csv", plain,
                                   "plain"], env=r_environment())
    errors = [path for path in (plain / "BEN-008" / "error.txt", plain / "BEN-008" / "downsizing_error.txt")
              if path.exists()]
    if process.returncode or errors:
        raise RuntimeError(f"R stopped: {' '.join(path.read_text(encoding='utf-8') for path in errors)}"
                           f"{process.stdout[-2000:]}{process.stderr[-2000:]}")
    seconds = lambda name: float((plain / "BEN-008" / name).read_text(encoding="utf-8").splitlines()[1])  # noqa
    recorded = root / "r_recorded"
    process = run_r_dump([row], recorded)
    if process.returncode:
        raise RuntimeError(f"R recording its draws: {process.stderr[-3000:]}")
    r_draws_exit = run_yelt_case(inputs, root / "py" / "yelt_r_draws", r_draws(recorded / "BEN-008"))
    # the tool alone: time and memory
    run_dir = root / "py" / "yelt_run"
    python_seconds, python_peak, process = measured([sys.executable, PARITY_DIR / "run_tool_yelt.py", inputs,
                                                     run_dir])
    if process.returncode:
        raise RuntimeError(f"run_tool_yelt.py: {process.stdout[-2000:]}{process.stderr[-2000:]}")
    _BENCHMARK.update({"root": root, "inputs": inputs, "row": row, "plain": plain, "recorded": recorded,
                       "r_seconds": seconds("seconds.csv"), "r_peak": r_peak,
                       "r_downsizing_seconds": seconds("downsizing_seconds.csv"), "r_draws_exit": r_draws_exit,
                       "python_seconds": python_seconds, "python_peak": python_peak, "run_dir": run_dir})
    return _BENCHMARK


class YeltBenchmarkTest(TraceableTestCase):

    def test_real_entity_yelt_parity_and_speed(self):
        """[BEN-008] On the ELTs of a real entity, at the production size, the YELT run is R's with R's draws, faster

        Purpose: the YELT of an entity simulates hundreds of thousands of years on ELTs of many LoBs: with R's
            draws it must give R's results on a real exposure and at the production size, and run faster than R
            with no more memory, so that an entity runs it on its PC. Nothing in the tool or in this test is
            specific to one entity.
        Source: the ELTs of the real Clymene o-files of paths.BENCHMARK_OFILES (default: CHE; TC_BENCHMARK_OFILES
            gives another entity) on the areas, allocation and hazard of the R case YLT-01 (Bern, Geneva, Zurich,
            Terrorism, predefined weights), made by the import and ELT runs of the tool (equal to R's: BEN-007);
            500,000 years, severity floor 250 kg (defaults of the tool); R 3.5.2: validation/parity/dump_r_yelt.R,
            the lines of the R tool from the reading of the ELTs to get_YELT, once recording R's draws and once
            plain (timed from the reading of the ELTs to the end of get_YELT, peak memory of the process, its
            downsizing included since phase 6); the tool: python main.py <inputs> <outputs> yelt
            (validation/parity/run_tool_yelt.py, own process, timed whole, downsizing included since phase 6, peak
            memory), and the same run with R's draws (tests.test_yelt_run.benchmark_runs, shared with BEN-009).
        Expected: with R's draws, the YELT of R (every event, every LoB, within relative 1e-12) and the files R
            writes after the simulation (KPI, 99.5 % scenario, simulated correlation) to the 15th digit; the whole
            Python YELT run faster than R's reading of the ELTs and simulation alone; Python peak memory not above
            R's. Information: the mean yearly loss of R, of the tool (numpy draws) and the one the inputs give
            (tests/yelt_cases.py expected_yearly_loss); the mean, 99.5 % VaR and TVaR of R against those of 20
            YELT of the tool (numpy draws, seeds 1 to 20: average, standard deviation, range, gap of R in
            standard deviations).
        """
        if not BENCHMARK_OFILES.is_dir():
            self.skipTest(f"real o-files not found: {BENCHMARK_OFILES} (set TC_BENCHMARK_OFILES)")
        if rscript() is None:
            self.skipTest("Rscript of R 3.5.2 not found (set TC_RSCRIPT)")
        runs = benchmark_runs()
        root, inputs, row, plain, recorded = (runs[key] for key in ("root", "inputs", "row", "plain", "recorded"))
        r_seconds, r_peak = runs["r_seconds"], runs["r_peak"]
        python_seconds, python_peak, run_dir = runs["python_seconds"], runs["python_peak"], runs["run_dir"]
        # the tool with R's draws: R's files
        self.check_equal("YELT run with R's draws: exit code and errors", runs["r_draws_exit"],
                         (orchestration.EXIT_DONE, set()))
        compare_folders(self, "with R's draws, files of the simulation",
                        root / "py" / "yelt_r_draws" / YELT_DETAILS_DIR,
                        recorded / "BEN-008" / "YELT_full_size" / "Macro_Zones")
        referentials = read_referentials(default_referentials_path(TOOL_DIR))
        allocation, elts, hazard, correlation, settings, weights, _ = simulation_inputs(row, referentials,
                                                                                        IssueLog())
        draws = r_draws(recorded / "BEN-008")
        result = simulate(allocation, elts, hazard=hazard, correlation=correlation, settings=settings,
                          weights=weights, draws=draws, terrorism=True)
        values, exact = compare_runs(self, "with R's draws, YELT", result, recorded / "BEN-008")
        self.check_true("values of the YELT compared with R, equal to the bit", values > 1_000_000,
                        f"{exact:,} of {values:,}")

        # the tool alone: time and memory
        self.check_true("Python YELT run seconds (whole run) below R's (ELTs read and simulation only)",
                        python_seconds < r_seconds, f"Python {python_seconds:,.1f} s, R {r_seconds:,.1f} s")
        if python_peak is not None:
            self.check_true("Python peak memory not above R", r_peak is not None and python_peak <= r_peak,
                            f"Python {python_peak / 1e9:.2f} GB, R {(r_peak or 0) / 1e9:.2f} GB")

        # information: the mean yearly loss
        expected = expected_yearly_loss(allocation, elts, hazard, settings, weights)
        kpi = json.loads((run_dir / RUN_INFO_FILE).read_text(encoding="utf-8"))["outputs"]["yelt"]["kpi"]
        r_kpi_file = next((plain / "BEN-008" / "YELT_full_size" / "Macro_Zones").glob("*_simulated_KPI.csv"))
        r_values = {line.split(",")[0]: line.split(",")[2:5]
                    for line in r_kpi_file.read_text(encoding="utf-8").splitlines()[1:]}
        r_means = {area: values[0] for area, values in r_values.items()}
        for (run_id, zone), (mean, sd) in expected.items():
            self.check_true(f"{run_id} {zone}: mean yearly loss (information)", True,
                            f"expected {mean:,.0f} (one year: standard deviation {sd:,.0f}), tool "
                            f"{kpi[run_id][zone]['mean']:,.0f}, R {float(r_means[f'RunID_{run_id}_{zone}']):,.0f}")

        # information: the KPI of R within the spread of the tool's own draws
        seeded = [simulate(allocation, elts, hazard=hazard, correlation=correlation, settings=settings,
                           weights=weights, draws=NumpyDraws(seed), terrorism=True) for seed in KPI_SEEDS]
        for run_id, zone in expected:
            zones = [result[run_id].macro_zones[zone] for result in seeded]
            r_mean, r_var, r_tvar = (float(value) for value in r_values[f"RunID_{run_id}_{zone}"])
            for name, tool_values, r_value in (
                    ("mean", [z.mean for z in zones], r_mean),
                    ("99.5 % VaR", [z.scenario_loss for z in zones], r_var),
                    ("99.5 % TVaR", [z.tail_mean for z in zones], r_tvar)):
                tool_values = np.array(tool_values)
                sd = tool_values.std(ddof=1)
                self.check_true(f"{run_id} {zone}: {name} of R against {len(KPI_SEEDS)} YELT of the tool "
                                "(information)", True,
                                f"tool {tool_values.mean():,.0f} (standard deviation {sd:,.0f}, "
                                f"{tool_values.min():,.0f} to {tool_values.max():,.0f}), R {r_value:,.0f}, "
                                f"gap {(r_value - tool_values.mean()) / sd:+.2f} standard deviations")
