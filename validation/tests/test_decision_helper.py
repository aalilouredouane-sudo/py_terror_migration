"""Tests of phase 7: the decision helper (python main.py <inputs> <outputs> decision-helper, tc/decision).

R has no decision helper for the TC tool (the Shiny tab "Severity choice" showed the fitting errors for the first
RunID): the tool must fit the laws exactly as the yelt run does (same YELT, same frequency, same fits), propose a
law the yelt run accepts, raise the flags of the multiline decision helper, and write self-contained outputs.
"""

import csv
import json
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from openpyxl import load_workbook

from paths import BENCHMARK_OFILES, rscript
from tc.common.issues import ERROR, WARNING, IssueLog
from tc.common.layout import (CHECKS_FILE, DECISION_EXCEL_FILE, DECISION_LAWS_TABLE, DECISION_LOBS_TABLE,
                              DECISION_REPORT_FILE, PARAMETERS_FILE, PROPOSED_INPUTS_DIR, RUN_INFO_FILE,
                              SUPPLEMENTATION_DIR)
from tc.decision.analysis import KEY_RETURN_PERIOD, SPREAD_LIMIT, advise_runs
from tc.inputs.parameters import cell_addresses
from tc.inputs.supplementation import DISTRIBUTIONS_FILE, LAW_NAMES, Supplementation
from tc.run import orchestration
from tc.supplementation.fitting import FITTED_LAWS
from tc.supplementation.frequency import FrequencyModel
from tests.evidence import TraceableTestCase
from tests.test_supplementation_run import half_years, supplementation_benchmark
from tests.yelt_cases import run_yelt_case, yelt_inputs

VALUE_COLUMN = 4          # column D of the sheets of parameters.xlsx


def run_decision_helper(inputs, run_dir):
    """(exit code, [rows of logs/input_checks.csv]) of a decision helper run of the tool."""
    exit_code = orchestration.run(inputs, run_dir.parent, "decision-helper", run_dir=run_dir)
    with open(run_dir / CHECKS_FILE, newline="", encoding="utf-8") as handle:
        return exit_code, list(csv.DictReader(handle))


def read_rows(path):
    with open(path, newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def yelt_variance(row):
    """Variance of a row of lob_freq_info_<LoB>.csv of the yelt run (Poisson: no variance column, the mean)."""
    return float(row.get("Frequency var") or row["Frequency mean"])


def outputs_of(run_dir):
    return json.loads((run_dir / RUN_INFO_FILE).read_text(encoding="utf-8"))["outputs"]


def supplementation_dir(inputs):
    """The supplementation folder of an input folder of yelt_inputs (root/supp_<case>)."""
    return next(inputs.parent.glob("supp_*"))


def set_setting(inputs, sheet, key, value):
    """Change one value of parameters.xlsx of an input folder."""
    workbook = load_workbook(inputs / PARAMETERS_FILE)
    _, row = cell_addresses()[(sheet, key)]
    workbook[sheet].cell(row=row, column=VALUE_COLUMN, value=value)
    workbook.save(inputs / PARAMETERS_FILE)


def synthetic_supplementation(scenarios, laws=None):
    """Supplementation of fitted LoBs {LoB: (threshold, RP1, loss 1, RP2, loss 2, PML)}, miss factors 0."""
    keys = ("threshold", "return_period_1", "loss_1", "return_period_2", "loss_2", "limit")
    return Supplementation(Path("supp"), lobs=list(scenarios), miss_factors={lob: 0.0 for lob in scenarios},
                           scenarios={lob: dict(zip(keys, values)) for lob, values in scenarios.items()},
                           laws=laws or {})


def rare_years(years, every):
    """A YELT of years years with one event of loss 1,000,000 every `every` years (the YEAR of every year present)."""
    table = half_years(years)
    hit = (table["YEAR"] - 1) % every == 0
    table.loc[:, "TOTAL_LOSS"] = hit * 1e6
    table.loc[:, "Property_A"] = hit * 1e6
    return table


class DecisionHelperTest(TraceableTestCase):

    def setUp(self):
        self._holder = tempfile.TemporaryDirectory(prefix="tc_decision_helper_")
        self.root = Path(self._holder.name)

    def tearDown(self):
        self._holder.cleanup()

    def case(self, case, name=None):
        """Input folder of an R case (its own root, so that one test can use a case twice)."""
        root = self.root / (name or case)
        root.mkdir()
        return yelt_inputs(root, case)

    def test_same_frequency_and_fits_as_yelt(self):
        """[DHL-001] The decision helper fits the laws with the frequency and the fits of the yelt run

        Purpose: the frequency of a supplemented LoB comes from the YELT of its RunID; the decision helper must
            simulate the same YELT as the yelt run (same ELTs, settings and draws) and fit the laws as it does,
            or its advice would be for another frequency than the one of the catfiles.
        Source: SUP-01 (one RunID, miss factors 0 and 0.2) and SUP-13 (two RunIDs) of the R campaign; the tool:
            decision-helper and yelt (Supplementation = Yes, numpy draws from the seed 0) on the same inputs;
            details/supplementation/RunID_<run>/lob_freq_info_<LoB>.csv and fitting_errors_<LoB>.csv of the yelt run.
        Expected: exit code 0 for both; for every RunID and LoB, the frequency of the YELT (mean, variance) and of the
            LoB (mean) within 1e-12 of the yelt run's (written with 15 digits), R's fitting error of the four laws
            equal to the yelt run's (rounded to 0.01 as R) and their share of losses above the PML within 1e-12.
        """
        for case in ("SUP-01", "SUP-13"):
            inputs = self.case(case)
            exit_code, _ = run_decision_helper(inputs, self.root / f"dh_{case}")
            self.check_equal(f"{case}: decision helper exit code", exit_code, orchestration.EXIT_DONE)
            yelt_exit = run_yelt_case(inputs, self.root / f"yelt_{case}")
            self.check_equal(f"{case}: yelt exit code and errors", yelt_exit, (orchestration.EXIT_DONE, set()))
            frequency = outputs_of(self.root / f"dh_{case}")["decision_helper"]["frequency"]
            lobs = read_rows(self.root / f"dh_{case}" / DECISION_LOBS_TABLE)
            laws = read_rows(self.root / f"dh_{case}" / DECISION_LAWS_TABLE)
            checked = 0
            for run_id, values in frequency.items():
                folder = self.root / f"yelt_{case}" / SUPPLEMENTATION_DIR / f"RunID_{run_id}"
                for lob in [row for row in lobs if row["run_id"] == run_id and row["type"] == "scenarios"]:
                    info = {row["Basis or LoB"]: row for row in read_rows(folder / f"lob_freq_info_{lob['lob']}.csv")}
                    self.check_close(f"{case} {run_id}: mean of the YELT", values["mean"],
                                     float(info["Basis"]["Frequency mean"]), rel_tol=1e-12)
                    self.check_close(f"{case} {run_id}: variance of the YELT", values["variance"],
                                     yelt_variance(info["Basis"]), rel_tol=1e-12)
                    self.check_close(f"{case} {run_id} {lob['lob']}: frequency of the LoB", float(lob["frequency"]),
                                     float(info["LoB"]["Frequency mean"]), rel_tol=1e-12)
                    errors = {LAW_NAMES[row["model"].split(" - ", 1)[1].lower()]: row for row in
                              read_rows(folder / f"fitting_errors_{lob['lob']}.csv")}
                    mine = {row["law"]: row for row in laws if row["run_id"] == run_id and row["lob"] == lob["lob"]}
                    self.check_equal(f"{case} {run_id} {lob['lob']}: laws", sorted(mine), sorted(errors))
                    for law, row in mine.items():
                        self.check_equal(f"{case} {run_id} {lob['lob']} {law}: fitting error",
                                         float(row["fitting_error"]), float(errors[law]["fitting error"]))
                        self.check_close(f"{case} {run_id} {lob['lob']} {law}: share above the PML",
                                         float(row["share_above_pml"]),
                                         float(errors[law]["Share of losses above PML"]), rel_tol=1e-12,
                                         abs_tol=1e-300)
                    checked += 1
            self.check_true(f"{case}: RunID x LoB compared (information)", checked > 0, f"{checked}")

    def test_proposed_laws_accepted_by_yelt(self):
        """[DHL-002] The proposed Distributions_LoB.csv is read by the yelt run and its laws reproduce the scenarios

        Purpose: the entity copies proposed_inputs/Distributions_LoB.csv into the supplementation folder; the yelt
            run must accept it as is and fit the proposed law without scenario gap. Without proposal, the file
            keeps the current law.
        Source: SUP-01 (current laws Weibull and Pareto Right Truncated, the second missing the scenarios: the yelt
            run warns CHK-SUPP-SCENARIO-GAP) and SUP-12 (scenario return periods below 1 / frequency: no proposal).
        Expected: SUP-01: Lognormal proposed for both LoBs (columns LoBName, Distribution, the LoBs in the order of
            the correlation matrix); the yelt run with that file: exit code 0, no CHK-SUPP-SCENARIO-GAP or
            CHK-SUPP-LAW, Severity_<LoB>.csv of every RunID a Lognormal (LogNormal, the ReMetrica name). SUP-12: the file keeps the current laws.
        """
        inputs = self.case("SUP-01")
        exit_code, _ = run_decision_helper(inputs, self.root / "dh")
        self.check_equal("exit code", exit_code, orchestration.EXIT_DONE)
        proposed = self.root / "dh" / PROPOSED_INPUTS_DIR / DISTRIBUTIONS_FILE
        self.check_equal("proposed file", proposed.read_text(encoding="utf-8").splitlines(),
                         ["LoBName,Distribution", "Supp_Health,Lognormal", "Supp_WorkersComp,Lognormal"])
        shutil.copyfile(proposed, supplementation_dir(inputs) / DISTRIBUTIONS_FILE)
        run_dir = self.root / "yelt"
        self.check_equal("yelt with the proposed laws: exit code and errors", run_yelt_case(inputs, run_dir),
                         (orchestration.EXIT_DONE, set()))
        warnings = {row["code"] for row in read_rows(run_dir / CHECKS_FILE) if row["severity"] == WARNING}
        self.check_equal("warnings of the laws", warnings & {"CHK-SUPP-SCENARIO-GAP", "CHK-SUPP-LAW"}, set())
        for path in sorted((run_dir / SUPPLEMENTATION_DIR).glob("RunID_*/Severity_*.csv")):
            law = path.read_text(encoding="utf-8").splitlines()[1].split(",")[0]
            self.check_equal(f"{path.parent.name}/{path.name}: law (ReMetrica name)", law, "LogNormal")

        inputs = self.case("SUP-12")
        run_decision_helper(inputs, self.root / "dh_12")
        self.check_equal("SUP-12: proposed file keeps the current laws",
                         (self.root / "dh_12" / PROPOSED_INPUTS_DIR / DISTRIBUTIONS_FILE).read_text(
                             encoding="utf-8").splitlines(),
                         ["LoBName,Distribution", "Supp_Health,Weibull", "Supp_WorkersComp,Pareto Right Truncated"])

    def test_flags(self):
        """[DHL-003] Each flag is raised where the scenarios call for it, and only there

        Purpose: the flags point the entity at the LoBs whose law must be looked at (the choice matters, the
            scenarios look inconsistent, the PML is reached early, no proposal); a flag raised everywhere or nowhere
            would be useless.
        Source: tc/decision/analysis.py advise_runs on a synthetic YELT of Poisson frequency 0.5 (one event every
            other year) and scenarios (threshold, RP1, loss 1, RP2, loss 2, PML) built for each flag; a second
            RunID with one event every 100 years; SUP-12 and SUP-13 of the R campaign through the decision helper
            run.
        Expected: (100, 5, 1000, 150, 6000, 1e7): no flag; (100, 5, 1000, 150, 2500, 1e7): DH-GPD-BOUNDED only;
            (100, 5, 1000, 50, 1e6, 1e9): DH-GPD-HEAVY and DH-LAW-MATTERS (spread above 10 % at RP 200);
            (100, 10, 1000, 100, 10000, 12000) with the current law Weibull: DH-PML-REACHED naming the Lognormal
            (proposed) and the Weibull (current); RP1 = 5 with a second RunID of frequency 0.01: the Lognormal
            reproduces the scenarios in the first RunID only, no proposal, DH-NO-PROPOSAL in both RunIDs;
            SUP-12: DH-NO-PROPOSAL and CHK-SUPP-RP for both LoBs; SUP-13: DH-GPD-HEAVY for Supp_Health in RunID2
            only.
        """
        frequent = {"R1": SimpleNamespace(table=half_years(1000))}
        self.check_equal("synthetic YELT: frequency", advise_runs(frequent, synthetic_supplementation({}),
                                                                  IssueLog())["R1"].frequency,
                         FrequencyModel("Poisson", 0.5, 0.5))
        cases = {"quiet": ((100, 5, 1000, 150, 6000, 1e7), None, []),
                 "bounded": ((100, 5, 1000, 150, 2500, 1e7), None, ["DH-GPD-BOUNDED"]),
                 "heavy": ((100, 5, 1000, 50, 1e6, 1e9), None, ["DH-LAW-MATTERS", "DH-GPD-HEAVY"]),
                 "pml": ((100, 10, 1000, 100, 10000, 12000), "Weibull", ["DH-PML-REACHED"])}
        for name, (scenario, law, expected) in cases.items():
            log = IssueLog()
            advice = advise_runs(frequent, synthetic_supplementation({"A": scenario}, {"A": law} if law else None),
                                 log)["R1"].lobs["A"]
            self.check_equal(f"{name}: flags", advice.flags, expected)
            self.check_equal(f"{name}: proposed", advice.proposed_law.value, "Lognormal")
            self.check_equal(f"{name}: flags in the log, warnings of the LoB",
                             sorted((i.code, i.severity, i.location) for i in log.issues),
                             sorted((code, WARNING, "A") for code in expected))
            if name == "heavy":
                self.check_true("heavy: spread at RP 200 above the limit", advice.spread_key > SPREAD_LIMIT,
                                f"{advice.spread_key:.3f}")
            if name == "pml":
                message = log.issues[0].message
                self.check_true("pml: proposed and current laws named", "Lognormal (proposed)" in message
                                and "Weibull (current)" in message
                                and f"before RP {KEY_RETURN_PERIOD}" in message, message)

        two = {"R1": SimpleNamespace(table=half_years(1000)), "R2": SimpleNamespace(table=rare_years(10000, 100))}
        log = IssueLog()
        advices = advise_runs(two, synthetic_supplementation({"A": (100, 5, 1000, 150, 6000, 1e7)}), log)
        lognormal = [advices[run].lobs["A"].laws[FITTED_LAWS[0]].reproduces for run in ("R1", "R2")]
        self.check_equal("two RunIDs: Lognormal reproduces the scenarios (R1, R2)", lognormal, [True, False])
        self.check_equal("two RunIDs: proposed", [advices[run].lobs["A"].proposed_law for run in ("R1", "R2")],
                         [None, None])
        self.check_equal("two RunIDs: flags", sorted((i.code, i.message.split(":")[0]) for i in log.issues
                                                     if i.code.startswith("DH-")),
                         [("DH-NO-PROPOSAL", "RunID R1"), ("DH-NO-PROPOSAL", "RunID R2")])

        exit_code, rows = run_decision_helper(self.case("SUP-12"), self.root / "dh_12")
        self.check_equal("SUP-12: exit code", exit_code, orchestration.EXIT_DONE)
        self.check_equal("SUP-12: flags", sorted((row["code"], row["location"]) for row in rows),
                         [("CHK-SUPP-RP", "Supp_Health"), ("CHK-SUPP-RP", "Supp_WorkersComp"),
                          ("DH-NO-PROPOSAL", "Supp_Health"), ("DH-NO-PROPOSAL", "Supp_WorkersComp")])
        exit_code, rows = run_decision_helper(self.case("SUP-13"), self.root / "dh_13")
        self.check_equal("SUP-13: flags", [(row["code"], row["location"], row["message"].split(":")[0])
                                           for row in rows], [("DH-GPD-HEAVY", "Supp_Health", "RunID RunID2")])

    def test_runs_custom_and_mixed(self):
        """[DHL-004] Several RunIDs, custom LoBs and fitted and custom LoBs together

        Purpose: R fits the first RunID only (YELT-07), stops with fitted and custom LoBs (YELT-06) and reads one
            custom LoB of two (YELT-24); the decision helper must advise every RunID, show the custom LoBs without
            law to choose and propose a law for the fitted LoBs only.
        Source: SUP-13 (two RunIDs), SUP-15 (two custom LoBs), SUP-16 (two fitted LoBs and a custom LoB).
        Expected: exit code 0 for all; SUP-13: one row per RunID and LoB (4), one law per LoB in the proposed file
            (2 rows), 16 law rows; SUP-15: rows of type custom only, no law row, no proposed file; SUP-16: 3 LoB rows (the
            custom one without law), 8 law rows, the proposed file with the 2 fitted LoBs.
        """
        expected = {"SUP-13": (4, 16, 2), "SUP-15": (2, 0, None), "SUP-16": (3, 8, 2)}
        for case, (lob_rows, law_rows, proposed_rows) in expected.items():
            run_dir = self.root / f"dh_{case}"
            exit_code, _ = run_decision_helper(self.case(case), run_dir)
            self.check_equal(f"{case}: exit code", exit_code, orchestration.EXIT_DONE)
            lobs = read_rows(run_dir / DECISION_LOBS_TABLE)
            self.check_equal(f"{case}: LoB rows", len(lobs), lob_rows)
            self.check_equal(f"{case}: law rows", len(read_rows(run_dir / DECISION_LAWS_TABLE)), law_rows)
            proposed = run_dir / PROPOSED_INPUTS_DIR / DISTRIBUTIONS_FILE
            self.check_equal(f"{case}: proposed rows", len(read_rows(proposed)) if proposed.exists() else None,
                             proposed_rows)
            custom = [row for row in lobs if row["type"] == "custom"]
            self.check_true(f"{case}: custom LoBs without law", all(not row["proposed_law"] and not row["current_law"]
                                                                   for row in custom), str(custom))
        runs = {row["run_id"] for row in read_rows(self.root / "dh_SUP-13" / DECISION_LOBS_TABLE)}
        self.check_equal("SUP-13: RunIDs", sorted(runs), ["RunID1", "RunID2"])

    def test_outputs_self_contained(self):
        """[DHL-005] The page, the workbook and the tables hold the same content, the page needs nothing else

        Purpose: the page is sent to people without the tool nor internet access; the workbook and the tables are
            read by other tools: they must agree.
        Source: the decision helper run of SUP-13 (two RunIDs, one flag).
        Expected: decision_helper.html one file without external resource (no src= or href= to another file or
            site) nor placeholder left, its data (JSON) with the two RunIDs and the LoBs of the tables;
            decision_helper.xlsx with the sheets Read me, LoBs, Laws whose rows are those of details/ (same RunIDs,
            LoBs, laws and proposed laws); run_info.json outputs.decision_helper with the frequency of each RunID,
            the proposed laws of the proposed file and the flag.
        """
        run_dir = self.root / "dh"
        run_decision_helper(self.case("SUP-13"), run_dir)
        html = (run_dir / DECISION_REPORT_FILE).read_text(encoding="utf-8")
        for token in ("src=", "href=\"http", "href='http", "__DATA__", "__STYLE__", "__SCRIPT__", "__TITLE__"):
            self.check_true(f"page: no {token}", token not in html, token)
        data = json.loads(html.split('<script id="report-data" type="application/json">', 1)[1].split("</script>")[0])
        self.check_equal("page: RunIDs", [run["run_id"] for run in data["runs"]], ["RunID1", "RunID2"])
        lobs, laws = read_rows(run_dir / DECISION_LOBS_TABLE), read_rows(run_dir / DECISION_LAWS_TABLE)
        self.check_equal("page: LoBs of the table", [(run["run_id"], lob["name"], lob["proposed"]) for run in data["runs"]
                                                     for lob in run["lobs"]],
                         [(row["run_id"], row["lob"], row["proposed_law"]) for row in lobs])
        workbook = load_workbook(run_dir / DECISION_EXCEL_FILE, read_only=True)
        self.check_equal("workbook: sheets", workbook.sheetnames, ["Read me", "LoBs", "Laws"])
        for sheet, rows in (("LoBs", lobs), ("Laws", laws)):
            values = list(workbook[sheet].iter_rows(values_only=True))
            header = list(values[0])
            self.check_equal(f"workbook {sheet}: rows", len(values) - 1, len(rows))
            key = ["run_id", "lob"] + (["law"] if sheet == "Laws" else ["proposed_law"])
            self.check_equal(f"workbook {sheet}: {', '.join(key)}",
                             [tuple(str(v[header.index(k)] or "") for k in key) for v in values[1:]],
                             [tuple(row[k] for k in key) for row in rows])
        info = outputs_of(run_dir)["decision_helper"]
        self.check_equal("run_info: RunIDs", sorted(info["frequency"]), ["RunID1", "RunID2"])
        self.check_equal("run_info: proposed laws", info["proposed"],
                         {row["LoBName"]: row["Distribution"] for row in
                          read_rows(run_dir / PROPOSED_INPUTS_DIR / DISTRIBUTIONS_FILE)})
        self.check_equal("run_info: flags", info["flags"], {"RunID2": {"Supp_Health": ["DH-GPD-HEAVY"]}})

    def test_laws_file_optional(self):
        """[DHL-006] Distributions_LoB.csv is optional: it only gives the current laws

        Purpose: the decision helper is run before the laws are chosen: it must not ask for them, and a wrong law
            file must not stop it (the yelt run stops on it). It reads the supplementation folder whatever the
            choice Supplementation of the sheet YELT.
        Source: SUP-01 without Distributions_LoB.csv and Supplementation = No in the sheet YELT; SUP-01 with an
            unknown law for Supp_Health and no row for Supp_WorkersComp, through the decision helper and the yelt
            run.
        Expected: without the file: exit code 0, no warning, no current law, the Lognormal proposed; with the wrong
            file: exit code 0 and DH-CURRENT-LAW for both LoBs (warnings), no current law; the yelt run on the same
            folder stops with CHK-SUPP-LAW and CHK-SUPP-LOB-SETS.
        """
        inputs = self.case("SUP-01", "without")
        (supplementation_dir(inputs) / DISTRIBUTIONS_FILE).unlink()
        set_setting(inputs, "YELT", "supplementation", "No")
        exit_code, rows = run_decision_helper(inputs, self.root / "dh_without")
        self.check_equal("without the file: exit code and checks", (exit_code, rows), (orchestration.EXIT_DONE, []))
        lobs = read_rows(self.root / "dh_without" / DECISION_LOBS_TABLE)
        self.check_equal("without the file: current and proposed laws",
                         [(row["current_law"], row["proposed_law"]) for row in lobs], [("", "Lognormal")] * 2)

        inputs = self.case("SUP-01", "wrong")
        (supplementation_dir(inputs) / DISTRIBUTIONS_FILE).write_text("LoBName,Dist\nSupp_Health,Lognormol\n",
                                                                      encoding="utf-8")
        exit_code, rows = run_decision_helper(inputs, self.root / "dh_wrong")
        self.check_equal("wrong file: exit code", exit_code, orchestration.EXIT_DONE)
        self.check_equal("wrong file: checks", sorted((row["severity"], row["code"]) for row in rows),
                         [(WARNING, "DH-CURRENT-LAW")] * 2)
        lobs = read_rows(self.root / "dh_wrong" / DECISION_LOBS_TABLE)
        self.check_equal("wrong file: no current law", [row["current_law"] for row in lobs], ["", ""])
        yelt_exit, errors = run_yelt_case(inputs, self.root / "yelt_wrong")
        self.check_equal("wrong file: the yelt run stops", (yelt_exit, errors),
                         (orchestration.EXIT_INPUT_ERRORS, {"CHK-SUPP-LAW", "CHK-SUPP-LOB-SETS"}))


class DecisionHelperBenchmarkTest(TraceableTestCase):

    def test_real_entity_decision_helper(self):
        """[BEN-011] On the ELTs of a real entity at the production size, the decision helper is quick and fits the
        laws with the frequency of the yelt run

        Purpose: the decision helper simulates the property YELT of 500,000 years before fitting the laws: it must
            stay quick at that size, and give the frequency of the yelt run the entity will make next.
        Source: the inputs of BEN-010 (real o-files of paths.BENCHMARK_OFILES, default CHE; supplementation of
            SUP-01; 500,000 years) and its yelt run of the tool alone (numpy draws from the seed 0).
        Expected: exit code 0; the frequency of the YELT and of each LoB within 1e-12 of the yelt run's
            (lob_freq_info_<LoB>.csv); the decision helper faster than the yelt run of the tool (no
            supplementation, downsizing nor catfile).
        """
        if not BENCHMARK_OFILES.is_dir():
            self.skipTest(f"real o-files not found: {BENCHMARK_OFILES} (set TC_BENCHMARK_OFILES)")
        if rscript() is None:
            self.skipTest("Rscript of R 3.5.2 not found (set TC_RSCRIPT)")
        runs = supplementation_benchmark()
        run_dir = runs["root"] / "py" / "decision_helper"
        started = time.perf_counter()
        exit_code, rows = run_decision_helper(runs["inputs"], run_dir)
        seconds = time.perf_counter() - started
        self.check_equal("exit code", exit_code, orchestration.EXIT_DONE)
        self.check_equal("errors", [row["code"] for row in rows if row["severity"] == ERROR], [])
        info = outputs_of(run_dir)["decision_helper"]
        for run_id, values in info["frequency"].items():
            folder = runs["run_dir"] / SUPPLEMENTATION_DIR / f"RunID_{run_id}"
            for lob in [row for row in read_rows(run_dir / DECISION_LOBS_TABLE)
                        if row["run_id"] == run_id and row["type"] == "scenarios"]:
                yelt = {row["Basis or LoB"]: row for row in read_rows(folder / f"lob_freq_info_{lob['lob']}.csv")}
                self.check_close(f"{run_id}: mean of the YELT", values["mean"], float(yelt["Basis"]["Frequency mean"]),
                                 rel_tol=1e-12)
                self.check_close(f"{run_id}: variance of the YELT", values["variance"], yelt_variance(yelt["Basis"]),
                                 rel_tol=1e-12)
                self.check_close(f"{run_id} {lob['lob']}: frequency of the LoB", float(lob["frequency"]),
                                 float(yelt["LoB"]["Frequency mean"]), rel_tol=1e-12)
        self.check_true("decision helper faster than the yelt run of the tool", seconds < runs["python_seconds"],
                        f"decision helper {seconds:,.1f} s (simulation {info['seconds']['simulation']:,.1f} s), "
                        f"yelt run {runs['python_seconds']:,.1f} s")
        self.check_true("proposed laws and flags (information)", True, f"{info['proposed']} {info['flags']}")


if __name__ == "__main__":
    unittest.main()
