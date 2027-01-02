"""Tests of phase 7: the supplementation of the YELT (tc/supplementation, step yelt of tc/yelt/run.py).

With R's draws (validation only), the tool must write R's supplemented YELT, R's supplementation files and R's
catfiles. R computes the quantile of the Pareto right truncated law in a form that loses up to 1e-5 (relative) for
the tiny alphas its fits reach; the tool computes it exactly, so the parity runs replace it with R's formula
(yelt_cases.r_arithmetic) and SPL-004 measures the difference.
"""

import atexit
import csv
import filecmp
import json
import math
import tempfile
from decimal import Decimal, getcontext
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd

import sys

from paths import BENCHMARK_OFILES, PARITY_DIR, R_TOOL_DIR, r_environment, rscript
from tc.common.issues import ERROR, WARNING, IssueLog
from tc.common.layout import CHECKS_FILE, PARAMETERS_FILE, RUN_INFO_FILE, SUPPLEMENTATION_DIR
from tc.inputs.parameters import build_parameters_workbook
from tc.inputs.supplementation import DISTRIBUTIONS_FILE, MISS_FACTORS_FILE, SCENARIOS_FILE, read_supplementation
from tc.run import orchestration
from tc.supplementation.calibration import calibrate_run
from tc.supplementation.frequency import POISSON
from tc.supplementation.laws import ParetoRightTruncated
from tc.supplementation.outputs import share_above_pml
from tc.supplementation.run import supplement
from tc.supplementation.simulation import ID_COLUMNS, supplement_run
from tc.yelt.draws import GivenDraws, NumpyDraws
from tests.evidence import TraceableTestCase
from tests.test_downsizing import check_downsizing, check_figures, read_r_dump
from tests.test_import import measured
from tests.test_yelt_run import benchmark_runs
from tests.test_yelt_elts import same_or_15th_digit
from tests.yelt_cases import (DUMP_COLUMNS, dump_case, r_arithmetic, r_draws, r_numbers, r_params,
                              r_pareto_rt_quantile, r_run_folder, run_r_dump, run_yelt_case, supplementation_columns,
                              supplementation_folder, yelt_inputs)

# Cases of the R campaign R supplements (laws, formats, correlations, miss factors, custom, Conflagration).
PARITY_CASES = ("SUP-01", "SUP-02", "SUP-03", "SUP-04", "SUP-05", "SUP-06", "SUP-07", "SUP-08", "SUP-10", "SUP-11",
                "SUP-12", "SUP-14", "SUP-17", "SUP-18", "SUP-24", "SUP-25", "SUP-26")
# Cases R stops or gets wrong in the campaign, run by dump_r_yelt.R with the R driver corrected (decisions of phase 7).
CORRECTED_CASES = {
    "SUP-13": "two RunIDs: R never fits the second RunID (YELT-07)",
    "SUP-15": "two custom LoBs: R loads one LoB of two (YELT-24)",
    "SUP-16": "fitted and custom LoBs: R starts the simulation before the custom LoB (YELT-06)",
}
# Warnings of the supplementation in the runs of the tool (CHK-SUPP-LAW: Shiny labels or law names of R).
EXPECTED_WARNINGS = {
    "SUP-01": {"CHK-SUPP-LAW", "CHK-SUPP-SCENARIO-GAP"}, "SUP-02": set(), "SUP-03": {"CHK-SUPP-BOUNDED-LAW"},
    "SUP-04": set(), "SUP-12": {"CHK-SUPP-LAW", "CHK-SUPP-RP", "CHK-SUPP-SCENARIO-GAP"}, "SUP-14": set(),
    "SUP-15": set(), "SUP-18": {"CHK-SUPP-LAW", "CHK-SUPP-LOB-SETS", "CHK-SUPP-SCENARIO-GAP"}, "SUP-26": set(),
}
# R's conv_checks field the tool does not write as R, with the reason.
NOT_AS_R_FIELDS = {
    ("SUP-03", "Loss_RP_Criterion"): "GPD, RP 200 below the return period of the first event of the LoB: the "
                                     "DistributionS4 reconstruction gives a negative loss, the tool NA as R gives "
                                     "for the other laws",
}
R_PROCEDURE = " - Supp procedure"
# Scenarios of Supp_Health whose Weibull cannot be fitted at the frequency 0.5 (RP 500 at 2,000, RP 501 near the PML).
FAILING_WEIBULL = "Supp_Health,100,500,2000,501,49999,50000"


def within_cent(mine, theirs):
    """0.01 or 1e-9"""
    if same_or_15th_digit(mine, theirs):
        return True
    try:
        a, b = float(mine), float(theirs)
    except ValueError:
        return False
    return abs(a - b) <= 0.01 or abs(a - b) <= 1e-9 * max(abs(a), abs(b))


def csv_rows(path):
    with open(path, newline="", encoding="utf-8") as handle:
        return list(csv.reader(handle))


def compare_csv(mine, theirs, same=within_cent, skip=()):
    """(fields, gaps) of two CSV files read as text: [(column, mine, R's)], the columns of skip left out."""
    a, b = csv_rows(mine), csv_rows(theirs)
    if len(a) != len(b) or a[0] != b[0]:
        return 0, [("shape", len(a), len(b), a[0], b[0])]
    fields, gaps = 0, []
    for row_a, row_b in zip(a[1:], b[1:]):
        for column, x, y in zip(b[0], row_a, row_b):
            fields += 1
            if column not in skip and not same(x, y):
                gaps.append((column, x, y))
    return fields, gaps


def custom_severity(path):
    """True for the files of a custom law R writes with the time of the run: "Custom Distribution-<time>.csv" and
    the Severity_<LoB>.csv naming it (the tool: Severity_<LoB>_table.csv)."""
    return path.name.startswith("Custom Distribution-") or (
        path.name.startswith("Severity_") and "Custom Distribution-" in path.read_text(encoding="utf-8"))


def r_runs(r_dir):
    """[(k, RunID)] of the supplementation of a case of dump_r_yelt.R (RunID without the prefix RunID_)."""
    return [(int(row["k"]), row["run"].removeprefix("RunID_")) for row in
            csv.DictReader(open(r_dir / "supp_runs.csv", newline="", encoding="utf-8"))]


def supplementation_of(root, case, files=None):
    """(Supplementation read by the tool, parameters) of a case; files: {name: text} replacing files of the folder."""
    params = r_params(case)
    folder = supplementation_folder(root / f"supp_{case}_{len(list(root.glob('supp_*')))}", params)
    for name, text in (files or {}).items():
        (folder / name).write_text(text, encoding="utf-8")
    log = IssueLog()
    supplementation = read_supplementation(folder, log, property_correlation(params))
    return supplementation, params, log


def half_years(years):
    """A YELT of years years with one event of loss 1,000,000 in every other year: Poisson frequency 0.5."""
    return pd.DataFrame({"EVENTID": np.arange(1, years + 1), "YEAR": np.arange(1, years + 1),
                         "Property_A": np.where(np.arange(years) % 2 == 0, 1e6, 0.0),
                         "TOTAL_LOSS": np.where(np.arange(years) % 2 == 0, 1e6, 0.0)})


def property_correlation(params):
    return float(params.get("supplementation_correlation") or 0.75)


def miss_factor_correlation(params):
    return float(params.get("mf_correlation") or 0)


def supplementation_draws(r_dir):
    return GivenDraws(np.array([]), r_numbers(pd.read_csv(r_dir / "normals_supplementation.csv", dtype=str)["value"]))


def supplemented_runs(r_dir, supplementation, params, log, draws):
    """{RunID: (calibration, SupplementedRun)} of R's YELT of each RunID (run_<k>.csv), the RunIDs in R's order."""
    runs = {}
    for k, run_id in r_runs(r_dir):
        table = read_r_dump(r_dir / f"run_{k}.csv")
        calibration = calibrate_run(run_id, table, supplementation, log)
        runs[run_id] = (calibration, supplement_run(table, calibration, supplementation.correlation,
                                                    property_correlation(params), miss_factor_correlation(params),
                                                    draws))
    return runs


def table_gaps(mine, theirs, same=within_cent):
    """[(column, row, mine, R's)] of two tables (the first ones), [("columns", ...)] when the columns differ."""
    if list(mine.columns) != list(theirs.columns) or len(mine) != len(theirs):
        return [("columns", list(mine.columns), list(theirs.columns), len(mine), len(theirs))]
    gaps = []
    for column in theirs.columns:
        if pd.api.types.is_float_dtype(theirs[column]):
            a, b = mine[column].to_numpy(dtype=float), theirs[column].to_numpy(dtype=float)
            gap = np.abs(a - b)
            bad = ~((a == b) | (gap <= 0.01) | (gap <= 1e-9 * np.maximum(np.abs(a), np.abs(b))))
        else:
            bad = mine[column].astype(str).to_numpy() != theirs[column].astype(str).to_numpy()
        gaps += [(column, int(row), mine[column].iloc[row], theirs[column].iloc[row]) for row in np.flatnonzero(bad)]
    return gaps[:3]


def max_relative_gap(mine, theirs, columns):
    gap = 0.0
    for column in columns:
        a, b = mine[column].to_numpy(dtype=float), theirs[column].to_numpy(dtype=float)
        scale = np.maximum(np.abs(a), np.abs(b))
        with np.errstate(invalid="ignore", divide="ignore"):
            gap = max(gap, float(np.nanmax(np.where(scale > 0, np.abs(a - b) / scale, 0.0), initial=0.0)))
    return gap


_RUNS = {}


def supplementation_runs():
    """The R dump of the parity and corrected cases and the tool runs with R's draws and R's Pareto RT quantile,
    made once: {"cases", "process", "root", "r_dir", "run_dir", "exit"}."""
    if not _RUNS:
        root = tempfile.TemporaryDirectory(prefix="tc_supplementation_tests_")
        atexit.register(root.cleanup)
        root = Path(root.name)
        cases = list(PARITY_CASES) + list(CORRECTED_CASES)
        process = run_r_dump([dump_case(case) for case in cases], root / "r")
        runs = {"cases": cases, "process": process, "root": root, "r_dir": {}, "run_dir": {}, "exit": {}}
        for case in cases:
            r_dir = runs["r_dir"][case] = root / "r" / case
            if process.returncode or any((r_dir / name).exists() for name in
                                         ("error.txt", "supplementation_error.txt", "downsizing_error.txt")):
                continue
            run_dir = runs["run_dir"][case] = root / f"run_{case}"
            with r_arithmetic():
                runs["exit"][case] = run_yelt_case(yelt_inputs(root, case), run_dir, r_draws(r_dir))
        _RUNS.update(runs)
    return _RUNS


def check_supplementation_files(test, case, r_dir, run_dir):
    """The files of details/supplementation of each RunID against R's; returns (files, fields) compared."""
    files = fields = 0
    for procedure in sorted((r_dir / "Supp" / "Supp_Central").iterdir()):
        run_name = procedure.name.removesuffix(R_PROCEDURE)
        mine = run_dir / SUPPLEMENTATION_DIR / run_name
        outputs = procedure / "Outputs"
        theirs = [path for path in sorted(outputs.glob("[12].*/Supp_Central/*.csv"))
                  if not path.name.startswith("option_choices") and not custom_severity(path) and path.name not in
                  ("fitting_errors.csv", "lob_freq_info.csv")]
        theirs += sorted((r_dir / "Outputs" / "3.Reporting" / "Supp_Central" / procedure.name).glob("*.csv"))
        for path in theirs:
            skip = {column for (name, column) in NOT_AS_R_FIELDS if name == case} \
                if path.name.endswith("conv_checks.csv") else set()
            compared, gaps = compare_csv(mine / path.name, path, skip=skip)
            test.check_equal(f"{case} {run_name} {path.name}: fields beyond 0.01 or 1e-9", gaps[:3], [])
            files, fields = files + 1, fields + compared
    return files, fields


_BENCHMARK = {}
BENCHMARK_CASE = "SUP-01"      # the supplementation of the benchmark: that of SUP-01 (two fitted LoBs)
BENCHMARK_MAPPING_ROWS = ("HEALTH,Health,BENCHMARK,AGENT,NA,HEALTH,Supp_Health\n"
                          "WC,Casualty,BENCHMARK,AGENT,NA,WORKERS_COMP,Supp_WorkersComp\n")


def supplementation_benchmark():
    """The runs of BEN-010, made once, from the ELTs of the real entity of BEN-008 (tests.test_yelt_run
    benchmark_runs) with the supplementation of SUP-01: R plain and timed, R recording its draws, the tool with R's
    draws (and R's Pareto RT quantile), the tool alone timed. Returns {"root", "inputs", "plain", "recorded",
    "r_seconds" (simulation, supplementation, downsizing), "r_peak", "r_draws_exit", "r_draws_run",
    "python_seconds", "python_peak", "run_dir"}."""
    if _BENCHMARK:
        return _BENCHMARK
    base = benchmark_runs()
    root = base["root"] / "supplementation"
    root.mkdir()
    params = r_params(BENCHMARK_CASE)
    mapping = root / "mapping.csv"
    mapping.write_text(Path(base["row"]["mapping_file"]).read_text(encoding="utf-8") + BENCHMARK_MAPPING_ROWS,
                       encoding="utf-8")
    yelt = r_params("YLT-01")
    inputs = root / "inputs"
    inputs.mkdir()
    build_parameters_workbook(inputs / PARAMETERS_FILE, values={
        "General": {"entity": "BENCHMARK", "peril": "Terrorism", "currency": yelt["currency"]},
        "YELT": {"elt_run": str(Path(base["row"]["elt_folder"]).parent), "area_folder": yelt["area_folder"],
                 "hazard_folder": yelt["hazard_folder"], "clymene_mapping_file": str(mapping),
                 "weighting": "Predefined weights", "simulated_years": 500_000, "severity_floor": 250,
                 "supplementation": "Yes"},
        "Supplementation": {"supplementation_folder": str(supplementation_folder(root / "supp", params)),
                            "property_correlation": property_correlation(params),
                            "miss_factor_correlation": miss_factor_correlation(params)}})
    row = dict(base["row"], case="BEN-010", mapping_file=str(mapping), **supplementation_columns(params))
    plain = root / "r_plain"
    plain.mkdir()
    with open(plain / "cases.csv", "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=DUMP_COLUMNS)
        writer.writeheader()
        writer.writerow(row)
    _, r_peak, process = measured([rscript(), PARITY_DIR / "dump_r_yelt.R", R_TOOL_DIR, plain / "cases.csv", plain,
                                   "plain"], env=r_environment())
    errors = [path for path in (plain / "BEN-010").glob("*error.txt")]
    if process.returncode or errors:
        raise RuntimeError(f"R stopped: {' '.join(path.read_text(encoding='utf-8') for path in errors)}"
                           f"{process.stdout[-2000:]}{process.stderr[-2000:]}")
    seconds = {name: float((plain / "BEN-010" / f"{file}.csv").read_text(encoding="utf-8").splitlines()[1])
               for name, file in (("simulation", "seconds"), ("supplementation", "supplementation_seconds"),
                                  ("downsizing", "downsizing_seconds"))}
    recorded = root / "r_recorded"
    process = run_r_dump([row], recorded)
    if process.returncode:
        raise RuntimeError(f"R recording its draws: {process.stderr[-3000:]}")
    r_draws_run = root / "py" / "yelt_r_draws"
    with r_arithmetic():
        r_draws_exit = run_yelt_case(inputs, r_draws_run, r_draws(recorded / "BEN-010"))
    run_dir = root / "py" / "yelt_run"
    python_seconds, python_peak, process = measured([sys.executable, PARITY_DIR / "run_tool_yelt.py", inputs,
                                                     run_dir])
    if process.returncode:
        raise RuntimeError(f"run_tool_yelt.py: {process.stdout[-2000:]}{process.stderr[-2000:]}")
    _BENCHMARK.update({"root": root, "inputs": inputs, "plain": plain, "recorded": recorded, "r_seconds": seconds,
                       "r_peak": r_peak, "r_draws_exit": r_draws_exit, "r_draws_run": r_draws_run,
                       "python_seconds": python_seconds, "python_peak": python_peak, "run_dir": run_dir})
    return _BENCHMARK


class SupplementationRunTest(TraceableTestCase):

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

    def test_run_files_like_r(self):
        """[SPL-001] With R's draws, the supplementation files and the catfiles of R in the supplementation cases

        Purpose: the supplemented YELT feeds the catfiles of ReMetrica: with the draws of R, a YELT run of the
            tool with the supplementation must write the supplementation files of R (frequency, fitting errors,
            frequency of each LoB, AEP and OEP of each LoB, scenario checks) and its catfiles, for every kind of
            supplementation of the R campaign.
        Source: the 17 cases of the R campaign R supplements (four laws, French and German formats, correlations
            0 and 0.75, miss factors and their correlation 0.5, return periods below the frequency, custom LoB,
            Shiny labels, extra law, Conflagration gas and industrial) and SUP-13, SUP-15, SUP-16 that R stops in
            the campaign (YELT-07, YELT-24, YELT-06), all run by validation/parity/dump_r_yelt.R (R driver with
            these three bugs corrected, draws recorded); the tool: python main.py <inputs> <outputs> yelt with R's
            draws and R's Pareto RT quantile (SPL-004).
        Expected: exit code 0, no error; in the 17 cases R's dump equals the campaign file by file; every file of
            R under Outputs of each RunID and the catfiles, full-size KPI and convergence file (DWN-001 rules:
            EVENTID + 1, a STEC row more) and the Severity_<LoB>.csv of the campaign (custom LoB: its table, R names
            it with the time of the run), every field within 0.01 or 1e-9 relative (the Weibull quantile differs
            from R's at the 15th digit in Conflagration: counted as information), except the field of
            NOT_AS_R_FIELDS.
        """
        self.require_r()
        runs = supplementation_runs()
        self.assertEqual(runs["process"].returncode, 0, runs["process"].stderr[-3000:])
        files = fields = 0
        beyond = []
        for case in runs["cases"]:
            r_dir = runs["r_dir"][case]
            for name in ("error.txt", "supplementation_error.txt", "downsizing_error.txt"):
                self.assertFalse((r_dir / name).exists(), f"{case}: R stopped ({name})")
            run_dir = runs["run_dir"][case]
            if case in PARITY_CASES:
                campaign = r_run_folder(case)
                pairs = [(path, campaign / path.relative_to(r_dir)) for path in r_dir.glob("Outputs/**/*.csv")
                         if not custom_severity(path)]
                pairs += [(path, campaign / "YELT" / "YELT_Central" / path.relative_to(r_dir))
                          for folder in ("YELT_downsized_final", "YELT_full_size") for path in
                          (r_dir / folder).glob("**/*.csv") if "Macro_Zones" not in path.parts]
                self.check_true(f"{case}: R's dump equals the campaign", all(
                    filecmp.cmp(mine, theirs, shallow=False) for mine, theirs in pairs), f"{len(pairs)} files")
                severities = sorted((campaign / "Outputs" / "2.Severity" / "Supp_Central").glob("Severity_*.csv"))
                run_name = next((r_dir / "Supp" / "Supp_Central").iterdir()).name.removesuffix(R_PROCEDURE)
                for path in severities:
                    mine = run_dir / SUPPLEMENTATION_DIR / run_name / path.name
                    if custom_severity(path):       # R: the table in "Custom Distribution-<time>.csv"
                        path = next(path.parent.glob("Custom Distribution-*.csv"))
                        mine = mine.with_name(mine.stem + "_table.csv")
                    compared, gaps = compare_csv(mine, path)
                    self.check_equal(f"{case} {path.name} (campaign): fields beyond 0.01 or 1e-9", gaps[:3], [])
                    files, fields = files + 1, fields + compared
            self.check_equal(f"{case}: exit code and errors", runs["exit"][case], (orchestration.EXIT_DONE, set()))
            compared = check_supplementation_files(self, case, r_dir, run_dir)
            files, fields = files + compared[0], fields + compared[1]
            compared = check_downsizing(self, case, r_dir, run_dir, same=within_cent, beyond=beyond)
            files, fields = files + compared[0], fields + compared[1]
        self.check_equal("cases compared", len(runs["cases"]), 20)
        self.check_true("files and fields compared with R (information)", True, f"{files} files, {fields:,} fields")
        self.check_true("catfile fields beyond the 15th digit, within 0.01 (information: first ones of each file)",
                        True, f"{len(beyond)}: {beyond[:2]}")

    def test_calibration_like_r(self):
        """[SPL-002] From R's YELT, the frequency and the fit of every law of every LoB of R

        Purpose: the laws of the supplemented LoBs come from the frequency of the YELT and the scenarios: every
            law R fits (not only the chosen one) must get R's parameters, fitting error and share above the PML.
        Source: R's YELT of each RunID and R's frequencies and fits recorded by dump_r_yelt.R (supp_frequency.csv,
            supp_fits.csv, hexadecimal) in the 20 cases of SPL-001; the tool: calibrate_run
            (tc/supplementation/calibration.py) on the same YELT, R's Pareto RT quantile.
        Expected: per RunID the distribution, mean and variance of the events with a loss per year; per LoB its
            distribution and parameters (Poisson: lambda; negative binomial: size, prob); per fitted LoB and law:
            failed where R fails, the same parameters, fitting error (rounded to 0.01 as R) and share above the PML,
            within 1e-9 relative; the chosen law is R's.
        """
        self.require_r()
        runs = supplementation_runs()
        laws = fits = 0
        for case in runs["cases"]:
            r_dir = runs["r_dir"][case]
            supplementation, params, log = supplementation_of(self.root, case)
            frequency = pd.read_csv(r_dir / "supp_frequency.csv", dtype=str, keep_default_na=False)
            r_fits = pd.read_csv(r_dir / "supp_fits.csv", dtype=str, keep_default_na=False) \
                if (r_dir / "supp_fits.csv").stat().st_size else pd.DataFrame(columns=["run"])   # custom LoBs only
            with r_arithmetic():
                for k, run_id in r_runs(r_dir):
                    calibration = calibrate_run(run_id, read_r_dump(r_dir / f"run_{k}.csv"), supplementation, log)
                    rows = frequency[frequency["run"] == f"RunID_{run_id}"]
                    base = rows[rows["lob"] == ""].iloc[0]
                    self.check_equal(f"{case} {run_id}: frequency of the YELT", calibration.frequency.distribution,
                                     base["distribution"])
                    self.check_close(f"{case} {run_id}: mean events per year", calibration.frequency.mean,
                                     float.fromhex(base["mean"]), rel_tol=1e-9)
                    for _, row in rows[rows["lob"] != ""].iterrows():
                        lob = calibration.lobs[row["lob"]]
                        mine = [lob.frequency.mean] if lob.frequency.distribution == POISSON else \
                            [lob.frequency.r, lob.frequency.p]
                        theirs = [float.fromhex(row["p1"])] + ([] if row["p2"] == "<NA>" else
                                                               [float.fromhex(row["p2"])])
                        self.check_equal(f"{case} {run_id} {row['lob']}: frequency",
                                         lob.frequency.distribution, row["distribution"])
                        for index, (a, b) in enumerate(zip(mine, theirs, strict=True)):
                            self.check_close(f"{case} {run_id} {row['lob']}: frequency parameter {index + 1}", a, b,
                                             rel_tol=1e-9)
                    for _, row in r_fits[r_fits["run"] == f"RunID_{run_id}"].iterrows():
                        lob = calibration.lobs[row["lob"]]
                        law, fit = list(lob.fits.items())[int(row["index"]) - 1]
                        label = f"{case} {run_id} {row['lob']} {law.value}"
                        self.check_equal(f"{label}: chosen", row["chosen"] == "TRUE", law is lob.law)
                        self.check_equal(f"{label}: fitted", fit.ok, row["error"] != "Error")
                        fits += 1
                        if not fit.ok:
                            continue
                        parameters = fit.severity.parameters()
                        self.check_equal(f"{label}: parameters", list(parameters), row["names"].split("|"))
                        for name, value in zip(row["names"].split("|"), row["values"].split("|")):
                            self.check_close(f"{label}: {name}", parameters[name], float.fromhex(value), rel_tol=1e-9)
                        self.check_close(f"{label}: fitting error (R: rounded to 0.01)", fit.rounded_error,
                                         float.fromhex(row["error"]), rel_tol=1e-9, abs_tol=1e-12)
                        if row["share"] != "<NA>":
                            self.check_close(f"{label}: share above the PML", share_above_pml(law, fit, lob.pml),
                                             float.fromhex(row["share"]), rel_tol=1e-9, abs_tol=1e-15)
                        laws += 1
        self.check_true("fits compared with R (information)", fits > 0, f"{fits} fits, {laws} fitted laws")

    def test_supplemented_yelt_like_r(self):
        """[SPL-003] From R's YELT and draws, R's supplemented YELT and empirical correlations

        Purpose: the losses of the supplemented LoBs are drawn with a copula with the property losses, ranked on
            them, then thinned by the miss factors drawn with their own copula: from the same YELT and normals,
            the tool must get R's supplemented YELT, event by event.
        Source: R's YELT, supplementation normals and supplemented YELT (supp_run_<k>.csv, yearly_sim of
            supplementation/3 - random_loss_generator.R) and the empirical correlations of the normals, recorded by
            dump_r_yelt.R in the 20 cases of SPL-001; the tool: calibrate_run and supplement_run
            (tc/supplementation/simulation.py), R's Pareto RT quantile.
        Expected: every RunID: R's columns and rows, every loss within 0.01 or 1e-9 relative, the empirical
            correlations (severities with the property, miss factors) within 1e-9.
        """
        self.require_r()
        runs = supplementation_runs()
        rows = 0
        for case in runs["cases"]:
            r_dir = runs["r_dir"][case]
            supplementation, params, log = supplementation_of(self.root, case)
            with r_arithmetic():
                results = supplemented_runs(r_dir, supplementation, params, log, supplementation_draws(r_dir))
            for k, run_id in r_runs(r_dir):
                run = results[run_id][1]
                theirs = read_r_dump(r_dir / f"supp_run_{k}.csv")
                self.check_equal(f"{case} {run_id}: supplemented YELT beyond 0.01 or 1e-9",
                                 table_gaps(run.table, theirs), [])
                rows += len(theirs)
                for name, names, matrix in (("supp_empirical", run.reduced_names, run.empirical),
                                            ("supp_empirical_mf", run.reduced_miss_names, run.empirical_miss)):
                    r_matrix = read_r_dump(r_dir / f"{name}_{k}.csv")
                    self.check_equal(f"{case} {run_id} {name}: names", names, list(r_matrix["name"]))
                    gap = float(np.max(np.abs(matrix - r_matrix[names].to_numpy(dtype=float))))
                    self.check_close(f"{case} {run_id} {name}: largest gap", gap, 0.0, abs_tol=1e-9)
        self.check_true("rows compared with R (information)", rows > 0, f"{rows:,} rows")

    def test_pareto_rt_quantile(self):
        """[SPL-004] The Pareto right truncated quantile is exact; R's loses up to 1e-5 for a tiny alpha

        Purpose: the supplementation fits of the R campaign reach alpha = 9.3e-12 (SUP-01, Supp_WorkersComp):
            R's quantile u (1 - p (1 - (u/T)^alpha))^(-1/alpha) raises a number near 1 to the power 1e11 and
            loses up to 1e-5 of the loss; the tool computes it in log space there. Measured, not hidden.
        Source: tc/supplementation/laws.py ParetoRightTruncated._quantile against the formula computed with 50
            digits (decimal), R's formula (DistributionS4, yelt_cases.r_pareto_rt_quantile); SUP-01 of SPL-001
            (R's dump, tool run with R's draws, without R's formula).
        Expected: the tool within 1e-14 relative of the 50-digit value for alphas 9.3e-12 to 40, at p from 0 to
            1; R's formula beyond 1e-7 for alpha 9.3e-12 (information); in SUP-01 the supplemented YELT of the tool
            equals R's except the Pareto RT LoB, within 1e-4 relative.
        """
        getcontext().prec = 50
        worst = {"tool": 0.0, "R": 0.0}
        for threshold, pml, alpha in ((50000.0, 30e6, 9.30936717090307e-12), (1e5, 1e8, 1.5), (1e5, 2e5, 40.0),
                                      (1e6, 1e9, 0.3), (1e5, 1e6, 1e-3)):
            law = ParetoRightTruncated(threshold, pml, alpha)
            p = np.array([0.0, 1e-9, 0.001, 0.3, 0.6, 0.9, 0.999999, 1.0])
            u, t, a = Decimal(threshold), Decimal(pml), Decimal(alpha)
            exact = []
            for q in p:
                remaining = 1 - Decimal(q) * (1 - (a * (u / t).ln()).exp())
                exact.append(float(u * (-remaining.ln() / a).exp()))
            tool = law.quantile(p)
            r = r_pareto_rt_quantile(law, p)
            gap = max(abs(x - e) / e for x, e in zip(tool, exact))
            self.check_close(f"alpha {alpha:g}: largest relative gap of the tool", gap, 0.0, abs_tol=1e-14)
            worst["tool"] = max(worst["tool"], gap)
            if alpha < 1e-6:
                worst["R"] = max(abs(x - e) / e for x, e in zip(r, exact))
        self.check_true("R's formula loses precision at alpha 9.3e-12 (information)", worst["R"] > 1e-7,
                        f"R: {worst['R']:.2e}, tool: {worst['tool']:.2e}")
        self.require_r()
        runs = supplementation_runs()
        r_dir = runs["r_dir"]["SUP-01"]
        supplementation, params, log = supplementation_of(self.root, "SUP-01")
        run_id = r_runs(r_dir)[0][1]
        calibration, run = supplemented_runs(r_dir, supplementation, params, log, supplementation_draws(r_dir))[run_id]
        pareto = [name for name, lob in calibration.lobs.items() if isinstance(lob.severity, ParetoRightTruncated)]
        self.check_equal("SUP-01: LoBs fitted by a Pareto RT", pareto, ["Supp_WorkersComp"])
        theirs = read_r_dump(r_dir / "supp_run_1.csv")
        others = theirs.drop(columns=pareto + ["TOTAL_LOSS"])
        self.check_equal("SUP-01: other columns as R's", table_gaps(run.table[others.columns], others), [])
        gap = max_relative_gap(run.table, theirs, pareto)
        self.check_true("SUP-01: Pareto RT losses within 1e-4 of R's", 0 < gap <= 1e-4, f"largest gap {gap:.2e}")

    def test_lob_order(self):
        """[SPL-005] The LoBs follow the correlation matrix whatever the order of the other files

        Purpose: in the multiline tool the severities were permuted when the law file was not in the order of the
            correlation matrix (multiline BUG-006). R's TC reorders the miss factors, the scenarios and the PML on
            the matrix and takes the law of a LoB by its name: the tool must give R's results whatever the order
            of the rows of the other files.
        Source: SUP-01 of SPL-001 with the rows of the miss factors, the scenarios and the law file reversed
            (Supp_WorkersComp first, the matrix unchanged); the tool: read_supplementation, calibrate_run,
            supplement_run with R's draws and R's Pareto RT quantile.
        Expected: the LoBs in the order of the matrix; R's supplemented YELT of SUP-01 within 0.01 or 1e-9.
        """
        self.require_r()
        runs = supplementation_runs()
        r_dir = runs["r_dir"]["SUP-01"]
        params = r_params("SUP-01")
        source = Path(params["supplementation_folder"])

        def reversed_rows(path):
            lines = path.read_text(encoding="utf-8").splitlines()
            return "\n".join([lines[0]] + lines[:0:-1]) + "\n"

        files = {name: reversed_rows(source / name) for name in (MISS_FACTORS_FILE, SCENARIOS_FILE)}
        files[DISTRIBUTIONS_FILE] = reversed_rows(Path(params["supplementation_distributions"]))
        self.check_true("rows reversed", files[MISS_FACTORS_FILE].splitlines()[1].startswith("Supp_WorkersComp"),
                        files[MISS_FACTORS_FILE].splitlines()[1])
        supplementation, params, log = supplementation_of(self.root, "SUP-01", files)
        self.check_equal("LoBs in the order of the matrix", supplementation.lobs, ["Supp_Health", "Supp_WorkersComp"])
        with r_arithmetic():
            run = supplemented_runs(r_dir, supplementation, params, log, supplementation_draws(r_dir))
        theirs = read_r_dump(r_dir / "supp_run_1.csv")
        self.check_equal("supplemented YELT beyond 0.01 or 1e-9", table_gaps(next(iter(run.values()))[1].table,
                                                                              theirs), [])

    def test_checks(self):
        """[SPL-006] The checks of the supplementation: warnings of the fits, errors stopping the run

        Purpose: a fit R accepts without a word can be unusable (scenarios not reproduced, bounded law below the
            PML, return periods below the frequency: YELT-09) and some supplementations cannot be calibrated: the
            tool must warn on the first and stop on the second, before any catfile.
        Source: the runs of SPL-001 (input_checks of each run); calibrate_run on R's YELT of SUP-01 without any
            loss; the supplementation of SUP-01 with the scenarios of Supp_Health changed so that its Weibull cannot
            be fitted (FAILING_WEIBULL) on a YELT of 1,000 years with one event in every other year (frequency
            0.5); supplement (tc/supplementation/run.py).
        Expected: the warnings of EXPECTED_WARNINGS; no loss: CHK-SUPP-FREQUENCY and no calibration; the Weibull
            of Supp_Health not fitted: CHK-SUPP-FIT, the LoB without law, supplement returns None (the run stops).
        """
        self.require_r()
        runs = supplementation_runs()
        for case, expected in EXPECTED_WARNINGS.items():
            checks = csv_rows(runs["run_dir"][case] / CHECKS_FILE)
            header = checks[0]
            codes = {row[header.index("code")] for row in checks[1:] if row[header.index("severity")] == WARNING
                     and row[header.index("code")].startswith("CHK-SUPP")}
            self.check_equal(f"{case}: warnings of the supplementation", codes, expected)
        r_dir = runs["r_dir"]["SUP-01"]
        table = read_r_dump(r_dir / "run_1.csv")
        supplementation, params, log = supplementation_of(self.root, "SUP-01")
        empty = table.assign(TOTAL_LOSS=0.0)
        self.check_equal("YELT without loss: calibration", calibrate_run("RunID1", empty, supplementation, log), None)
        self.check_equal("YELT without loss: errors", log.codes(ERROR), {"CHK-SUPP-FREQUENCY"})
        text = (Path(params["supplementation_folder"]) / SCENARIOS_FILE).read_text(encoding="utf-8").splitlines()
        changed = [text[0]] + [FAILING_WEIBULL if row.startswith("Supp_Health,") else row for row in text[1:]]
        supplementation, params, log = supplementation_of(self.root, "SUP-01", {SCENARIOS_FILE: "\n".join(changed)})
        self.check_equal("changed scenarios read without error", log.codes(ERROR), set())
        table = half_years(1000)
        calibration = calibrate_run("RunID1", table, supplementation, log)
        self.check_equal("Weibull not fitted: errors", log.codes(ERROR), {"CHK-SUPP-FIT"})
        self.check_equal("Weibull not fitted: law of Supp_Health", calibration.lobs["Supp_Health"].severity, None)
        log = IssueLog()
        result = supplement({"RunID1": SimpleNamespace(table=table)}, supplementation,
                            property_correlation=0.75, miss_factor_correlation=0.0, draws=NumpyDraws(),
                            run_dir=self.root / "run", log=log, entity="CHE", peril="TE", currency="CHF")
        self.check_equal("Weibull not fitted: supplement", (result, log.codes(ERROR)), (None, {"CHK-SUPP-FIT"}))
        self.check_equal("Weibull not fitted: no supplementation file", (self.root / "run").exists(), False)

    def test_numpy_draws(self):
        """[SPL-007] With the draws of the tool, the supplementation of every RunID is reproducible

        Purpose: the tool draws with numpy from seed 0 (decision of phase 5); the supplementation has its own
            stream ("supplementation", k) per RunID: the same inputs must give the same files, every RunID
            supplemented.
        Source: SUP-13 (two RunIDs) run twice by the tool (numpy draws); the property part of the YELT is
            checked with R's in SPL-003 (the columns of the YELT before the supplemented LoBs).
        Expected: exit code 0 and the same files of details/supplementation and catfiles in both runs; both
            RunIDs supplemented with both LoBs (run_info.json).
        """
        inputs = yelt_inputs(self.root, "SUP-13")
        first, second = self.root / "first", self.root / "second"
        for run_dir in (first, second):
            self.check_equal(f"{run_dir.name}: exit code and errors", run_yelt_case(inputs, run_dir),
                             (orchestration.EXIT_DONE, set()))
        for folder in (SUPPLEMENTATION_DIR, "catfiles"):
            names = sorted(path.relative_to(first / folder) for path in (first / folder).glob("**/*.csv"))
            self.check_true(f"{folder}: same files in both runs", names and all(
                filecmp.cmp(first / folder / name, second / folder / name, shallow=False) for name in names),
                f"{len(names)} files")
        runs = sorted(path.name for path in (first / SUPPLEMENTATION_DIR).iterdir())
        self.check_equal("RunIDs supplemented", runs, ["RunID_RunID1", "RunID_RunID2"])
        with open(first / "run_info.json", encoding="utf-8") as handle:
            recorded = json.load(handle)["outputs"]["yelt"]["supplementation"]
        self.check_equal("run_info.json: LoBs of each RunID", {run: info["lobs"] for run, info in recorded.items()},
                         {"RunID1": ["Supp_Health", "Supp_WorkersComp"], "RunID2": ["Supp_Health", "Supp_WorkersComp"]})

    def test_miss_factor_correlation_one(self):
        """[SPL-008] Miss factors correlated at 1: each LoB keeps its own miss factor (R: YELT-40)

        Purpose: with a miss factor correlation of 1, R reduces the matrix of the miss factors to one column and
            applies the miss factor of the first LoB to every LoB, without message (YELT-40, checked with R 3.5.2:
            SUP-01 with mf_correlation 1, Supp_WorkersComp of miss factor 0.2 never missed). The tool draws one
            uniform for all the LoBs and compares it to the miss factor of each LoB (decision of phase 7).
        Source: SUP-01 of SPL-001 (miss factors 0 and 0.2) with the miss factor correlation 1: calibrate_run and
            supplement_run with numpy draws.
        Expected: a run without error; Supp_Health (miss factor 0) has a loss for every event with a property
            loss; Supp_WorkersComp misses about 20 % of them (within 4 standard errors); the reduced matrix of the
            miss factors has one column.
        """
        self.require_r()
        runs = supplementation_runs()
        r_dir = runs["r_dir"]["SUP-01"]
        table = read_r_dump(r_dir / "run_1.csv")
        supplementation, params, log = supplementation_of(self.root, "SUP-01")
        calibration = calibrate_run("RunID1", table, supplementation, log)
        run = supplement_run(table, calibration, supplementation.correlation, 0.75, 1.0,
                             NumpyDraws().stream(("supplementation", 0)))
        property_columns = [c for c in table.columns if c not in ID_COLUMNS and c != "TOTAL_LOSS"]
        events = run.table[run.table[property_columns].sum(axis=1) > 0]
        health, workers = events["Supp_Health"].to_numpy(), events["Supp_WorkersComp"].to_numpy()
        self.check_equal("Supp_Health: events with a loss", int((health > 0).sum()), run.events)
        share = float((workers == 0).mean())
        self.check_true("Supp_WorkersComp: share of events missed near 0.2", abs(share - 0.2) < 4 * math.sqrt(
            0.2 * 0.8 / run.events), f"{share:.3f} of {run.events} events")
        self.check_equal("reduced matrix of the miss factors", run.reduced_miss_names, ["Supp_Health"])

    def test_figures_like_r(self):
        """[SPL-009] With R's draws, the AEP, OEP and STEC of R's result workbook split into property and supplement

        Purpose: with the supplementation, R's result workbook gives the figures of the property part, of the
            supplement and of the whole YELT, at the return periods the supplementation sets (YELT-41): the
            figures the tool writes before the workbook (phase 8) must be R's.
        Source: the 17 parity cases of SPL-001 (tool runs with R's draws and R's Pareto RT quantile) and the
            campaign's RenYY_<entity>_<peril>_<currency>_Results_template_RunID_<run>.xlsx; the comparison of
            DWN-003 (tests/test_downsizing.py check_figures).
        Expected: every value of Summary (property, supplement, complete), Detail_per_lobs and YELT_Convergence
            within 0.01 or 1e-9 relative, as DWN-003 expects.
        """
        self.require_r()
        runs = supplementation_runs()
        workbooks = values = 0
        for case in PARITY_CASES:
            counted = check_figures(self, case, runs["run_dir"][case])
            workbooks, values = workbooks + counted[0], values + counted[1]
        self.check_equal("workbooks compared", workbooks, len(PARITY_CASES))
        self.check_true("values compared with R (information)", True, f"{values:,} values")


class SupplementationBenchmarkTest(TraceableTestCase):

    def test_real_entity_supplementation_parity_and_speed(self):
        """[BEN-010] On the ELTs of a real entity at the production size, the supplemented run is R's, faster

        Purpose: an entity supplements a YELT of 500,000 years built on its real exposure: with R's draws the
            tool must write R's supplementation files and catfiles at that size, and the whole run must be faster
            than R with no more memory. Nothing in the tool or in this test is specific to one entity.
        Source: the ELTs of BEN-008 (real o-files of paths.BENCHMARK_OFILES, default CHE; areas, allocation and
            hazard of YLT-01; 500,000 years, severity floor 250 kg), its mapping with the rows of the supplemented
            LoBs (BENCHMARK_MAPPING_ROWS), the supplementation of SUP-01; R 3.5.2: validation/parity/dump_r_yelt.R
            with the supplementation and the downsizing, once plain (timed: simulation, supplementation,
            downsizing; peak memory) and once recording its draws; the tool: python main.py <inputs> <outputs>
            yelt with R's draws and R's Pareto RT quantile, and alone (validation/parity/run_tool_yelt.py, own
            process, timed whole, peak memory).
        Expected: with R's draws, exit code 0 without error, R's supplementation files, catfiles, KPI and
            convergence file (SPL-001 rules, within 0.01 or 1e-9); the whole Python run faster than R's
            simulation, supplementation and downsizing; Python's supplementation faster than R's; Python peak
            memory not above R's.
        """
        if not BENCHMARK_OFILES.is_dir():
            self.skipTest(f"real o-files not found: {BENCHMARK_OFILES} (set TC_BENCHMARK_OFILES)")
        if rscript() is None:
            self.skipTest("Rscript of R 3.5.2 not found (set TC_RSCRIPT)")
        runs = supplementation_benchmark()
        r_dir = runs["recorded"] / "BEN-010"
        for name in ("error.txt", "supplementation_error.txt", "downsizing_error.txt"):
            self.assertFalse((r_dir / name).exists(), f"R stopped ({name})")
        self.check_equal("with R's draws: exit code and errors", runs["r_draws_exit"], (orchestration.EXIT_DONE, set()))
        files, fields = check_supplementation_files(self, "BEN-010", r_dir, runs["r_draws_run"])
        beyond = []
        compared = check_downsizing(self, "BEN-010", r_dir, runs["r_draws_run"], same=within_cent, beyond=beyond)
        self.check_true("files and fields compared with R (information)", True,
                        f"{files + compared[0]} files, {fields + compared[1]:,} fields; beyond the 15th digit: "
                        f"{len(beyond)} {beyond[:2]}")
        r_seconds = runs["r_seconds"]
        info = json.loads((runs["run_dir"] / RUN_INFO_FILE).read_text(encoding="utf-8"))["outputs"]["yelt"]
        python_supplementation = info["seconds"]["supplementation"]
        r_total = sum(r_seconds.values())
        self.check_true("Python whole run faster than R (simulation, supplementation, downsizing)",
                        runs["python_seconds"] < r_total, f"Python {runs['python_seconds']:,.1f} s, R {r_total:,.1f} s "
                        f"({', '.join(f'{name} {value:,.1f} s' for name, value in r_seconds.items())})")
        self.check_true("Python supplementation faster than R's", python_supplementation < r_seconds["supplementation"],
                        f"Python {python_supplementation:,.2f} s, R {r_seconds['supplementation']:,.2f} s")
        if runs["python_peak"] is not None:
            self.check_true("Python peak memory not above R", runs["r_peak"] is not None and
                            runs["python_peak"] <= runs["r_peak"],
                            f"Python {runs['python_peak'] / 1e9:.2f} GB, R {(runs['r_peak'] or 0) / 1e9:.2f} GB")
        events = {run: value["events"] for run, value in info["supplementation"].items()}
        self.check_true("events with a property loss supplemented (information)", True, str(events))
