"""Tests of phase 5: the simulation of the YELT (tc.yelt.simulation)."""

import csv
import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

from paths import PARITY_DIR, R_REFERENCE_DIR, R_TEST_INPUTS, R_TOOL_DIR, TOOL_DIR, r_environment, rscript
from tc.common.issues import ERROR, IssueLog
from tc.inputs.areas import read_allocation, read_areas
from tc.inputs.hazard import read_hazard
from tc.inputs.referentials import default_referentials_path, read_referentials
from tc.inputs.weights import read_weights_file, referential_weights
from tc.yelt.draws import GivenDraws, NumpyDraws
from tc.yelt.elts import yelt_elts
from tc.yelt.laws import q_sev
from tc.yelt.simulation import SimulationSettings, adjustment_factor, frequency_correlation_of, simulate
from tests.evidence import TraceableTestCase

# Cases of the R campaign whose YELT the tool can simulate, one per distinct set of simulation inputs: YLT-03, 04,
# 26, 27, 31, 33 simulate as YLT-01; YLT-36 too, with 500,000 years (left out for time); left out: inputs the tool
# refuses (YLT-07 frequency 0, YLT-10 cap above the ELT, YLT-14, 17, 44 allocations not summing to 1), YLT-43
# (spline interpolation, not migrated: DEC-03) and the cases where R stops.
CAMPAIGN_CASES = ("YLT-01", "YLT-02", "YLT-05", "YLT-06", "YLT-08", "YLT-09", "YLT-11", "YLT-13", "YLT-15",
                  "YLT-16", "YLT-21", "YLT-22", "YLT-23", "YLT-28", "YLT-29", "YLT-30", "YLT-32", "YLT-34",
                  "YLT-35", "YLT-41", "YLT-42", "YLT-45")
CASE_COLUMNS = ("case", "peril_type", "weighting", "elt_folder", "area_folder", "hazard_folder", "weights_file",
                "years", "severity_floor", "dqr_factor", "materiality", "start_event_id")
VALUE_TOLERANCE = 1e-12        # relative, every value of the YELT (R's arithmetic is the same, in another order)
KPI_TOLERANCE = 1e-9           # relative, the KPI (means of 50,000 yearly losses, summed in another order)


def campaign_case(case):
    """Row of cases.csv of dump_r_yelt.R from the parameters of a case of the R campaign."""
    with open(R_REFERENCE_DIR / "cases" / case / "params_headless.csv", newline="", encoding="utf-8") as handle:
        params = {row["PARAMETER"]: row["VALUE"] for row in csv.DictReader(handle)}

    def number(key, default):
        return float(params.get(key) or default)

    factor = adjustment_factor(number("pgf", 0), number("pea", 0), number("dqr", 0))
    return {"case": case, "peril_type": "TE" if params["peril"] == "Terrorism" else "CF",
            "weighting": params["weighting"], "elt_folder": params["elt_folder"],
            "area_folder": params["area_folder"], "hazard_folder": params["hazard_folder"],
            "weights_file": params.get("weight_referential_file", ""), "years": params["yelt_trials"],
            "severity_floor": params.get("severity_floor") or "0", "dqr_factor": repr(factor),
            "materiality": params.get("loss_materiality_threshold") or "50000",
            "start_event_id": params.get("start_event_id") or "1"}


def r_numbers(values):
    return np.array([np.nan if value == "<NA>" else float.fromhex(value) for value in values], dtype=float)


def relative_gap(mine, theirs):
    if len(mine) == 0:
        return 0.0
    scale = np.maximum(np.abs(mine), np.abs(theirs))
    gap = np.where(mine == theirs, 0.0, np.abs(mine - theirs) / np.where(scale > 0, scale, 1.0))
    return float(np.max(gap))


class YeltSimulationTest(TraceableTestCase):

    def setUp(self):
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.referentials = read_referentials(default_referentials_path(TOOL_DIR))

    def tearDown(self):
        self._tmp.cleanup()
        super().tearDown()

    def inputs(self, row, log):
        """(allocation, elts, hazard, correlation, settings, weights, terrorism) of a case, as a YELT run reads them."""
        terrorism, weighting = row["peril_type"] == "TE", int(row["weighting"])
        countries = list(self.referentials.frequency_correlation.columns)
        allocation = read_allocation(Path(row["area_folder"]), log, frequency_countries=countries if terrorism else None)
        predefined = terrorism and weighting == 1
        areas = read_areas(Path(row["area_folder"]), log, terrorism=True,
                           known_profiles=set(self.referentials["AREA_PROFILES"]["PROFILE"])) if predefined else None
        weights = None
        if predefined:
            weights = read_weights_file(Path(row["weights_file"]), log) if row["weights_file"] \
                else referential_weights(self.referentials)
        files = {path.stem.split("_")[5]: path for path in sorted(Path(row["elt_folder"]).glob("*_ELT_*.csv"))}
        files = {area: path for area, path in files.items() if area in allocation.allocated_areas()}
        elts = yelt_elts(files, weighting=weighting, terrorism=terrorism, referentials=self.referentials, log=log,
                         areas=areas, weights=weights)
        hazard = read_hazard(Path(row["hazard_folder"]), log)
        correlation, errors = frequency_correlation_of(self.referentials, allocation.macro_zones, terrorism)
        self.assertEqual(errors, [])
        settings = SimulationSettings(years=int(row["years"]), severity_floor=float(row["severity_floor"]),
                                      factor=float(row["dqr_factor"]), materiality=float(row["materiality"]),
                                      first_event_id=int(row["start_event_id"]))
        return allocation, elts, hazard, correlation, settings, weights, terrorism

    def run_tool(self, row, draws):
        log = IssueLog()
        allocation, elts, hazard, correlation, settings, weights, terrorism = self.inputs(row, log)
        if log.codes(ERROR):
            return None, log
        return simulate(allocation, elts, hazard=hazard, correlation=correlation, settings=settings,
                        weights=weights, draws=draws, terrorism=terrorism), log

    def run_r(self, rows, out):
        cases = self.root / f"{out.name}.csv"
        with open(cases, "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=CASE_COLUMNS)
            writer.writeheader()
            writer.writerows(rows)
        process = subprocess.run([str(part) for part in (rscript(), PARITY_DIR / "dump_r_yelt.R", R_TOOL_DIR, cases,
                                                         out)], capture_output=True, text=True, env=r_environment())
        self.assertEqual(process.returncode, 0, process.stderr[-3000:])

    def edge_inputs(self):
        """Area folders of the synthetic cases: an area with almost no weight (no event in 300 years) and a tag map
        of 2 points (with the ELT of these 2 points)."""
        inputs = R_TEST_INPUTS
        zero = self.root / "areas_zero"
        small = self.root / "areas_small"
        small_elt = self.root / "elt_small"
        for folder in (zero, small, small_elt):
            folder.mkdir()
        for area in ("Bern", "Geneva", "Zurich"):
            shutil.copy(inputs / "terrorism" / "areas" / f"{area}.csv", zero)
        header = "MACRO_zone,CHE,CHE,CHE\nArea,Bern,Geneva,Zurich\nSev_type,Terror,Terror,Terror\n"
        (zero / "YELT_areas_allocation.csv").write_text(header + "RunID1,0.4999,0.0001,0.5\n", encoding="utf-8")
        for area in ("Bern", "Zurich"):
            shutil.copy(inputs / "terrorism" / "areas" / f"{area}.csv", small)
            shutil.copy(inputs / "frozen" / "elt_te" / f"MM_CHE_TE_ELT_CHF_{area}.csv", small_elt)
        lines = (inputs / "terrorism" / "areas" / "Geneva.csv").read_text(encoding="utf-8").splitlines()
        (small / "Geneva.csv").write_text("\n".join(lines[:3]) + "\n", encoding="utf-8")
        (small / "YELT_areas_allocation.csv").write_text(header + "RunID1,0.3,0.4,0.3\n", encoding="utf-8")
        points = {(row[2], row[1]) for row in csv.reader(lines[1:3])}       # (lat, lon) of the 2 points
        elt = (inputs / "frozen" / "elt_te" / "MM_CHE_TE_ELT_CHF_Geneva.csv").read_text(encoding="utf-8").splitlines()
        kept = [elt[0]] + [line for line in elt[1:] if tuple(line.split(",")[:2]) in points]
        (small_elt / "MM_CHE_TE_ELT_CHF_Geneva.csv").write_text("\n".join(kept) + "\n", encoding="utf-8")
        common = {"peril_type": "TE", "hazard_folder": str(inputs / "terrorism" / "hazard_FAKE"), "weights_file": "",
                  "years": "300", "severity_floor": "0", "dqr_factor": "1.0", "materiality": "50000",
                  "start_event_id": "1"}
        elt_te = str(inputs / "frozen" / "elt_te")
        two_zones = []
        for peril, severity, source, hazard in (
                ("TE", "Terror", "areas_te_two_zones", "hazard_te_two_zones"),
                ("CF", "GasLeak", "areas_cf_gas_two_zones", "hazard_cf_gas_two_zones")):
            folder = self.root / f"two_zones_{peril}"
            shutil.copytree(inputs / "cases" / source / "areas", folder)
            (folder / "YELT_areas_allocation.csv").write_text(
                f"MACRO_zone,CHE,FRA,CHE\nArea,Bern,Geneva,Zurich\nSev_type,{severity},{severity},{severity}\n"
                "RunID1,0.323809524,1,0.676190476\nRunID2,0.5,1,0.5\n", encoding="utf-8")
            two_zones.append(dict(common, case=f"two_zones_{peril}", peril_type=peril,
                                  weighting="1" if peril == "TE" else "0", years="50000",
                                  elt_folder=str(inputs / "frozen" / ("elt_te" if peril == "TE" else "elt_cf_gas")),
                                  area_folder=str(folder), hazard_folder=str(inputs / "cases" / hazard / "hazard")))
        return two_zones + [dict(common, case="zero_event_osm", weighting="1", elt_folder=elt_te, area_folder=str(zero)),
                dict(common, case="zero_event_entity", weighting="0", elt_folder=elt_te, area_folder=str(zero)),
                dict(common, case="small_tag_map", weighting="1", elt_folder=str(small_elt), area_folder=str(small))]

    def test_simulation_like_r(self):
        """[YLT-005] With the draws R made, the YELT of the tool is R's, event by event

        Purpose: the simulation turns the draws into the events of the YELT (number per year, area, TNT charge,
            weight class, epicentre, secondary floor, interpolated losses, years without event, adjustments,
            materiality, event IDs, KPI); with the same draws as R, any gap is a gap of the computation, which
            no statistical test would see when it is small.
        Source: R 3.5.2 running get_YELT of the R tool (yelt/3 - yelt_functions.R lines 95-462 and get_sim_QT, as
            yelt/3 - yelt_generation.R line 296, seed 0) after its own reading lines (dump_r_yelt.R), runif and
            rnorm wrapped to record every draw; 22 cases of the R campaign (Terrorism with osm and equiprobable
            weights, Poisson, high frequency, uniform only, GPD only, floor 100, two RunIDs, two severity types,
            an area of weight 0, High profiles, weights file, two segments, PGF / PEA / DQR, materiality 0 and
            1e12, first event ID 1000, 12,345 and 1,000 years; gas leak and industrial Conflagration), 50,000
            years for most; synthetic cases: two macro zones (CHE, FRA) and two RunIDs in Terrorism and gas leak
            (the allocations of YLT-14 and YLT-44 summing to 1), an area that gets no event; the tool: tc.yelt.simulation
            with GivenDraws of R's draws (tc.yelt.draws).
        Expected: R's dump is R's real run (its KPI files equal to those of the R campaign); every draw of R used
            once by the tool; for each RunID the same rows, columns, areas and every value within relative
            1e-12; the KPI of each macro zone within relative 1e-9, the same 99.5 % year. Where R stops, the tool
            goes on or stops before: an area with no event and entity weights (R: "non-numeric argument to binary
            operator"; the tool skips the area) and a tag map of 2 points (R: "invalid number of intervals"; the
            tool: CHK-YELT-WEIGHT). Independent of R: numpy draws reproducible from the seed, another seed another
            YELT, each stream started again at each call (R's set.seed), one stream per country; a uniform drawn
            above a floor stays below 1 (q_sev finite).
        """
        if rscript() is None:
            self.skipTest("Rscript of R 3.5.2 not found (set TC_RSCRIPT)")
        rows = [campaign_case(case) for case in CAMPAIGN_CASES]
        edges = self.edge_inputs()
        out = self.root / "r"
        self.run_r(rows + edges, out)
        values = exact = 0
        for row in rows + edges[:3]:
            case = row["case"]
            folder = out / case
            error = folder / "error.txt"
            self.check_equal(f"{case}: R stops", error.read_text().strip() if error.exists() else "", "")
            if case.startswith("YLT-"):
                campaign = next((R_REFERENCE_DIR / "cases" / case / "headless").iterdir())
                r_kpi = sorted((campaign / "YELT" / "YELT_Central" / "YELT_full_size" / "Macro_Zones").glob("*KPI.csv"))
                self.check_equal(f"{case}: KPI files of the dump equal to the R campaign's",
                                 [(path.name, path.read_bytes() == (folder / "YELT_full_size" / "Macro_Zones" /
                                                                    path.name).read_bytes()) for path in r_kpi],
                                 [(path.name, True) for path in r_kpi])
            uniforms = r_numbers(pd.read_csv(folder / "uniforms.csv", dtype=str)["value"])
            normals = r_numbers(pd.read_csv(folder / "normals.csv", dtype=str)["value"])
            draws = GivenDraws(uniforms, normals)
            result, log = self.run_tool(row, draws)
            self.check_equal(f"{case}: errors of the tool", log.codes(ERROR), set())
            self.check_equal(f"{case}: draws used (uniforms, normals)", (draws.used_uniforms, draws.used_normals),
                             (len(uniforms), len(normals)))
            runs = pd.read_csv(folder / "runs.csv", dtype=str)
            self.check_equal(f"{case}: RunIDs", [f"RunID_{run}" for run in result], list(runs["run"]))
            for k, run in zip(runs["k"], result):
                theirs = pd.read_csv(folder / f"run_{k}.csv", dtype=str, keep_default_na=False)
                mine = result[run].table
                self.check_equal(f"{case} {run}: columns", list(mine.columns), list(theirs.columns))
                self.check_equal(f"{case} {run}: rows", len(mine), len(theirs))
                self.check_equal(f"{case} {run}: areas", list(mine["AREA"]), list(theirs["AREA"]))
                gaps = {}
                for column in theirs.columns.drop("AREA"):
                    a, b = mine[column].to_numpy(dtype=float), r_numbers(theirs[column])
                    values += len(a)
                    exact += int((a == b).sum())
                    gap = relative_gap(a, b)
                    if gap > VALUE_TOLERANCE:
                        gaps[column] = gap
                self.check_equal(f"{case} {run}: columns beyond relative {VALUE_TOLERANCE:g}", gaps, {})
            kpi = pd.read_csv(folder / "kpi.csv", dtype=str)
            zones = [zone for run in result.values() for zone in run.macro_zones.values()]
            self.check_equal(f"{case}: macro zones simulated", len(zones), len(kpi))
            for (_, r_row), zone in zip(kpi.iterrows(), zones):
                for name, mine in (("mean", zone.mean), ("var", zone.scenario_loss), ("tvar", zone.tail_mean)):
                    self.check_close(f"{case} {zone.zone}: KPI {name}", mine, float.fromhex(r_row[name]),
                                     rel_tol=KPI_TOLERANCE, abs_tol=1e-6)
                self.check_equal(f"{case} {zone.zone}: year of the 99.5 %", zone.scenario_year,
                                 int(r_row["scenario_year"]))
        self.check_true("values compared, equal to the bit (information)", values > 10_000_000,
                        f"{exact:,} of {values:,}")

        # where R stops
        entity, small = edges[3], edges[4]
        self.check_true("area without event, entity weights: R stops",
                        "non-numeric argument" in (out / entity["case"] / "error.txt").read_text())
        result, log = self.run_tool(entity, NumpyDraws(0))
        areas = set(result["RunID1"].table["AREA"])
        self.check_equal("area without event, entity weights: the tool goes on, no Geneva event",
                         (log.codes(ERROR), "Geneva" in areas, {"Bern", "Zurich"} <= areas), (set(), False, True))
        self.check_true("tag map of 2 points: R stops",
                        "invalid number of intervals" in (out / small["case"] / "error.txt").read_text())
        _, log = self.run_tool(small, NumpyDraws(0))
        self.check_equal("tag map of 2 points: errors of the tool", log.codes(ERROR), {"CHK-YELT-WEIGHT"})

        # draws of the tool
        row = campaign_case("YLT-13")
        first, _ = self.run_tool(row, NumpyDraws(0))
        again, _ = self.run_tool(row, NumpyDraws(0))
        other, _ = self.run_tool(row, NumpyDraws(1))
        self.check_true("numpy draws: the same seed gives the same YELT",
                        all(first[run].table.equals(again[run].table) for run in first))
        self.check_true("numpy draws: another seed another YELT", not first["RunID1"].table.equals(other["RunID1"].table))
        source = NumpyDraws(0)
        restart = [np.array_equal(source.stream(key).uniform(5), source.stream(key).uniform(5))
                   for key in (("frequency",), ("zones", 1))]
        self.check_equal("numpy draws: each stream starts again at each call, as R's set.seed (frequency, zones)",
                         restart + [not np.array_equal(source.stream(("zones", 1)).uniform(5),
                                                       source.stream(("zones", 2)).uniform(5))], [True, True, True])
        severity = read_hazard(R_TEST_INPUTS / "terrorism" / "hazard_FAKE", IssueLog()).severities["Terror"]
        top = GivenDraws([1 - 2.0 ** -53]).uniform(1, low=0.7, high=1.0)
        self.check_true("uniform above a floor of 0.7 stays below 1, q_sev finite",
                        top[0] < 1 and np.isfinite(q_sev(top, severity)).all(), f"{top[0]!r}")
