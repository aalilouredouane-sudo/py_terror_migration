"""Tests of phase 5: the YELT run (tc/yelt/run.py) on the cases of the R campaign."""

import json
import math
import tempfile
from pathlib import Path

from paths import R_REFERENCE_DIR, rscript
from tc.common.layout import RUN_INFO_FILE, WEIGHTED_ELTS_DIR, YELT_DETAILS_DIR
from tc.run import orchestration
from tc.yelt.run import correlation_csv
from tests.evidence import TraceableTestCase
from tests.test_yelt_elts import same_or_15th_digit
from tests.yelt_cases import dump_case, r_draws, r_run_folder, run_r_dump, run_yelt_case, yelt_inputs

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
        Expected: exit code 0 and no error; the same files as R (names) in details/yelt_full_size and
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
                r_files = sorted(path.name for path in (r_folder / r_dir).glob("*.csv"))
                mine_files = sorted(path.name for path in (run_dir / mine_dir).glob("*.csv"))
                self.check_equal(f"{case} {mine_dir}: files", mine_files, r_files)
                far = []
                for name in r_files:
                    theirs = (r_folder / r_dir / name).read_text(encoding="utf-8").splitlines()
                    mine = (run_dir / mine_dir / name).read_text(encoding="utf-8").splitlines()
                    if len(mine) != len(theirs):
                        far.append((name, "lines", len(mine), len(theirs)))
                        continue
                    for a, b in zip(mine, theirs):
                        for x, y in zip(a.split(","), b.split(",")):
                            fields += 1
                            exact += x == y
                            if not same_or_15th_digit(x, y):
                                far.append((name, x, y))
                self.check_equal(f"{case} {mine_dir}: fields beyond one unit of the 15th digit", far[:3], [])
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
