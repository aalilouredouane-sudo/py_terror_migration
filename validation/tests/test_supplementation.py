"""Supplementation files (tc/inputs/supplementation.py): read as R reads them, checked."""

import csv
import shutil
import subprocess
import tempfile
from pathlib import Path
from unittest import mock

from paths import PARITY_DIR, R_TEST_INPUTS, R_TOOL_DIR, r_environment, rscript
from tc.common.issues import ERROR, WARNING, IssueLog
from tc.common.layout import CHECKS_FILE, PARAMETERS_FILE
from tc.inputs.parameters import build_parameters_workbook
from tc.inputs.supplementation import (CORRELATION_FILE, CUSTOM_FILE, DISTRIBUTIONS_FILE, GPD, LOGNORMAL,
                                       MISS_FACTORS_FILE, PARETO_RT, SCENARIOS_FILE, WEIBULL, read_supplementation)
from tc.run import orchestration
from tests.evidence import TraceableTestCase
from tests.runs import completed_step, write_elt_run
from tests.test_areas import ALLOCATION_OK, GENEVA_MAP, MAPPING_OK

FIT_LAWS = R_TEST_INPUTS / "supplementation_FAKE_fit_distributions.csv"     # LoBName,Dist of the R tests
MISS = "LoBName,MissFactor\nSupp_A,0\nSupp_B,0.2\n"
CORRELATION = ",Supp_A,Supp_B\nSupp_A,1,0.4\nSupp_B,0.4,1\n"
SCENARIOS = "LoBName,Threshold,RP1,Loss_RP1,RP2,Loss_RP2,Limit\nSupp_A,100,500,2000,2000,15000,50000\n" \
            "Supp_B,50,600,1000,2500,8000,30000\n"
LAWS = "LoBName,Dist\nSupp_A,Weibull\nSupp_B,Lognormale\n"
CUSTOM = "Percentile,Supp_C\n0,100\n0.5,500\n1,2000\n"
SUPP_MAPPING_ROWS = "GS,Health,AXA_GIE,AGENT,GE_83000,HEALTH,Supp_A\nGS,Life,AXA_GIE,AGENT,GE_83000,LIFE,Supp_B\n"

# Supplementation folders of the R tests read by R and by the tool: folder, format of the R run (SUP-001).
PARITY_CASES = (
    ("supplementation_FAKE_fit", "English"), ("supplementation_FAKE_custom", "English"),
    ("supplementation_FAKE_mixed", "English"), ("cases/supp_fit_french/supp", "French"),
    ("cases/supp_fit_german/supp", "German"), ("cases/supp_fit_no_miss_factor/supp", "English"),
    ("cases/supp_custom_two_lobs/supp", "English"), ("cases/supp_fit_rp_below_frequency/supp", "English"),
)
# Written by hand: every file in another LoB order than the correlation matrix, semicolons (SUP-001).
REORDERED = {
    MISS_FACTORS_FILE: "LoBName;MissFactor\nSupp_C;0.5\nSupp_B;0.2\nSupp_A;0\n",
    CORRELATION_FILE: ";Supp_B;Supp_C;Supp_A\nSupp_A;0.4;0.2;1\nSupp_B;1;0.1;0.4\nSupp_C;0.1;1;0.2\n",
    SCENARIOS_FILE: "LoBName;Threshold;RP1;Loss_RP1;RP2;Loss_RP2;Limit\nSupp_A;100;500;2000;2000;15000;50000\n"
                    "Supp_B;50;600;1000;2500;8000;30000\n",
    DISTRIBUTIONS_FILE: "LoBName;Dist\nSupp_B;Weibull\nSupp_A;Weibull\n",
    CUSTOM_FILE: "Percentile;Supp_C\n0;100\n0.5;500\n1;2000\n",
}
# Two LoBs correlated at 1 with the same rows: R keeps one of them (reduce_correlation_matrix) (SUP-002).
FULLY_CORRELATED = {
    MISS_FACTORS_FILE: MISS, CORRELATION_FILE: ",Supp_A,Supp_B\nSupp_A,1,1\nSupp_B,1,1\n",
    SCENARIOS_FILE: SCENARIOS, DISTRIBUTIONS_FILE: LAWS,
}
PROPERTY_CORRELATIONS = (0.0, 0.5, 0.75, 0.8, 0.85, 0.9, 1.0)

# Law files of the R tests (cases/supp_dist_*), R campaign final_20261226, laws or checks of the tool (SUP-003).
LAW_CASES = (
    ("supplementation_FAKE_fit_distributions.csv", "SUP-01: runs", {"Supp_Health": WEIBULL,
                                                                     "Supp_WorkersComp": PARETO_RT}, set()),
    ("cases/supp_dist_lognormale/distributions.csv", "SUP-02: runs", {"Supp_Health": LOGNORMAL,
                                                                      "Supp_WorkersComp": LOGNORMAL}, set()),
    ("cases/supp_dist_generalized_pareto/distributions.csv", "SUP-03: runs", {"Supp_Health": GPD,
                                                                              "Supp_WorkersComp": GPD}, set()),
    ("cases/supp_dist_weibull/distributions.csv", "SUP-04: runs", {"Supp_Health": WEIBULL,
                                                                   "Supp_WorkersComp": WEIBULL}, set()),
    ("cases/supp_dist_pareto_right_truncated/distributions.csv", "SUP-05: runs",
     {"Supp_Health": PARETO_RT, "Supp_WorkersComp": PARETO_RT}, set()),
    ("cases/supp_dist_errors/shiny_labels.csv", "SUP-17 Shiny labels: runs", {"Supp_Health": WEIBULL,
                                                                              "Supp_WorkersComp": PARETO_RT}, set()),
    ("cases/supp_dist_errors/extra_lob.csv", "SUP-18 extra LoB: runs, ignored", {"Supp_Health": WEIBULL,
                                                                                 "Supp_WorkersComp": PARETO_RT}, set()),
    ("cases/supp_dist_errors/duplicated.csv", "SUP-19 LoB twice: stops", None, {"CHK-SUPP-LOB"}),
    ("cases/supp_dist_errors/unknown_law.csv", "SUP-20 law Gamma: stops", None, {"CHK-SUPP-LAW"}),
    ("cases/supp_dist_errors/missing_lob.csv", "SUP-21 fitted LoB without law: stops", None, {"CHK-SUPP-LOB-SETS"}),
    ("cases/supp_dist_errors/wrong_columns.csv", "SUP-22 columns LoB, Law: stops; the tool accepts these names",
     {"Supp_Health": WEIBULL, "Supp_WorkersComp": WEIBULL}, set()),
    (None, "SUP-23 no law file: stops", None, {"CHK-SUPP-FILE"}),
)


def read_r_values(path):
    """{(table, LoB, column): float} of values_<i>.csv written by dump_r_supplementation.R."""
    with open(path, newline="", encoding="utf-8") as handle:
        return {(row["table"], row["lob"], float.fromhex(row["column"]) if row["table"] == "custom" else row["column"]):
                float.fromhex(row["value"]) for row in csv.DictReader(handle)}


def read_r_lobs(path):
    lists = {}
    with open(path, newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            lists.setdefault(row["list"], []).append(row["lob"])
    return lists


def tool_values(supplementation):
    """The values of the tool keyed as read_r_values."""
    values = {}
    names = {"threshold": "Threshold", "return_period_1": "RP1", "loss_1": "Loss_RP1", "return_period_2": "RP2",
             "loss_2": "Loss_RP2", "limit": "Limit"}
    for i, lob in enumerate(supplementation.lobs):
        values[("miss_factor", lob, "MissFactor")] = supplementation.miss_factors[lob]
        values[("limit", lob, "Limit")] = supplementation.limit(lob)
        for j, other in enumerate(supplementation.lobs):
            values[("correlation", lob, other)] = float(supplementation.correlation[i, j])
    for lob, scenario in supplementation.scenarios.items():
        for key, column in names.items():
            values[("scenario", lob, column)] = scenario[key]
    for lob, losses in supplementation.custom_losses.items():
        for percentile, loss in zip(supplementation.custom_percentiles, losses):
            values[("custom", lob, float(percentile))] = float(loss)
    return values


class SupplementationTest(TraceableTestCase):
    def setUp(self):
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()
        super().tearDown()

    def folder(self, files=None, copy_of=None, laws=None):
        """New supplementation folder: a copy of an R test folder and/or files {name: text}; laws: a law file of
        the R tests copied as Distributions_LoB.csv."""
        folder = self.root / f"supp_{len(list(self.root.iterdir()))}"
        if copy_of is not None:
            shutil.copytree(copy_of, folder)
        else:
            folder.mkdir()
        for name, text in (files or {}).items():
            (folder / name).write_text(text, encoding="utf-8")
        if laws is not None:
            shutil.copyfile(laws, folder / DISTRIBUTIONS_FILE)
        return folder

    def r_dump(self, cases):
        """cases: [(folder, format, property correlation)]."""
        if rscript() is None:
            self.skipTest("Rscript of R 3.5.2 not found (set TC_RSCRIPT)")
        out = self.root / f"r_dump_{len(list(self.root.iterdir()))}"
        process = subprocess.run([str(rscript()), str(PARITY_DIR / "dump_r_supplementation.R"), str(R_TOOL_DIR),
                                  str(out)] + [f"{folder}|{format_}|{correlation}" for folder, format_, correlation
                                               in cases], capture_output=True, text=True, env=r_environment())
        self.assertEqual(process.returncode, 0, process.stderr)
        return out

    def test_parity_with_r(self):
        """[SUP-001] The supplementation is read with the LoBs, order and values of R

        Purpose: the order of the LoBs ties each LoB to its miss factor, its law, its PML and its row of the
            correlation matrix; R orders every file as the correlation matrix. A value or an order read
            differently would give a LoB the parameters of another (as the multiline bug of the LoB order).
        Source: R 3.5.2 running supplementation/3 - datatreatment.R lines 4 and 13-103 itself
            (validation/parity/dump_r_supplementation.R) in the format of each R run, on the 8 supplementation
            folders of the R tests and a folder written by hand with every file in another LoB order.
        Expected: R reads every folder without message (canrun TRUE); same LoBs in the same order (correlation
            matrix, fitted LoBs, custom LoBs); every miss factor, PML, correlation, scenario value and custom
            loss equal to R to the bit; no issue in the tool (laws given in Distributions_LoB.csv).
        """
        folders = [(self.folder(copy_of=R_TEST_INPUTS / name, laws=FIT_LAWS), name, format_)
                   for name, format_ in PARITY_CASES]
        folders.append((self.folder(REORDERED), "reordered (written by hand)", "German"))
        out = self.r_dump([(folder, format_, 0.0) for folder, _, format_ in folders])
        for index, (folder, label, _) in enumerate(folders, start=1):
            r_text = (out / f"r_{index}.txt").read_text(encoding="utf-8")
            self.check_true(f"{label}: R reads it (canrun TRUE)", r_text.startswith("canrun TRUE"), r_text.strip())
            log = IssueLog()
            tool = read_supplementation(folder, log, 0.0)
            self.check_equal(f"{label}: errors", log.codes(ERROR), set())
            r_lobs = read_r_lobs(out / f"lobs_{index}.csv")
            self.check_equal(f"{label}: LoBs in the order of R", tool.lobs, r_lobs["correlation"])
            self.check_equal(f"{label}: miss factors in the order of R", list(tool.miss_factors),
                             r_lobs["miss_factors"])
            self.check_equal(f"{label}: fitted LoBs", tool.fitted_lobs(), r_lobs.get("fitted", []))
            self.check_equal(f"{label}: custom LoBs", tool.custom_lobs(), r_lobs.get("custom", []))
            self.check_equal(f"{label}: values", tool_values(tool), read_r_values(out / f"values_{index}.csv"))

    def test_property_correlation(self):
        """[SUP-002] The correlation with the property is refused exactly where R stops

        Purpose: R puts the property LoB in the correlation matrix (correlation of the parameters with every
            LoB) just before the simulation and stops when the matrix is not positive semi-definite (SUP-09,
            property correlation 1); the tool refuses it when the run starts.
        Source: dump_r_supplementation.R: supplementation/3 - random_loss_generator.R lines 84-89 and
            reduce_correlation_matrix of the R tool, on the fitted, mixed and two custom LoB folders of the R
            tests and two LoBs correlated at 1 (FULLY_CORRELATED), property correlations 0 to 1.
        Expected: CHK-SUPP-CORR-PROPERTY exactly where R stops, for every folder and correlation; the mixed
            folder of the R tests (SUP-16, never simulated in R: YELT-06; matrix corrected on 2026-12-27, it
            stopped R from 0.75 on) runs up to 0.8 and stops R from 0.85 on.
        """
        folders = [(self.folder(copy_of=R_TEST_INPUTS / name, laws=FIT_LAWS), name) for name in
                   ("supplementation_FAKE_fit", "supplementation_FAKE_mixed", "cases/supp_custom_two_lobs/supp")]
        folders.append((self.folder(FULLY_CORRELATED), "two LoBs correlated at 1"))
        cases = [(folder, label, correlation) for folder, label in folders for correlation in PROPERTY_CORRELATIONS]
        out = self.r_dump([(folder, "English", correlation) for folder, _, correlation in cases])
        stops = {}
        for index, (folder, label, correlation) in enumerate(cases, start=1):
            r_stops = "reduce_correlation_matrix: error" in (out / f"r_{index}.txt").read_text(encoding="utf-8")
            log = IssueLog()
            read_supplementation(folder, log, correlation)
            self.check_equal(f"{label}, property correlation {correlation:g}: refused as R stops "
                             f"(R {'stops' if r_stops else 'runs'})", "CHK-SUPP-CORR-PROPERTY" in log.codes(), r_stops)
            stops[(label, correlation)] = r_stops
        self.check_equal("mixed folder of the R tests: R runs up to 0.8 (0.75 in the R tests), stops from 0.85 on",
                         [correlation for correlation in PROPERTY_CORRELATIONS
                          if stops[("supplementation_FAKE_mixed", correlation)]], [0.85, 0.9, 1.0])

    def test_law_file(self):
        """[SUP-003] The law of each fitted LoB is read as R reads its law file

        Purpose: the law file decides the severity law of each fitted LoB; R (run_yelt.R hl_read_dist_choices)
            accepts the short names and the Shiny labels, ignores a law of a LoB not fitted, stops on a LoB
            twice, an unknown law, a fitted LoB without law, wrong columns or no file.
        Source: law files of the R tests (supplementation_FAKE_fit_distributions.csv, cases/supp_dist_*) with
            the fitted LoBs of supplementation_FAKE_fit; R campaign final_20261226 SUP-01 to 05, 17 to 23.
        Expected: the laws or the errors of LAW_CASES (columns LoB, Law: accepted by the tool); Pareto Right
            Truncated: CHK-SUPP-LAW warning; extra LoB: CHK-SUPP-LOB-SETS warning.
        """
        for law_file, r_behaviour, laws, errors in LAW_CASES:
            folder = self.folder(copy_of=R_TEST_INPUTS / "supplementation_FAKE_fit",
                                 laws=None if law_file is None else R_TEST_INPUTS / law_file)
            log = IssueLog()
            result = read_supplementation(folder, log, 0.75)
            label = f"{law_file or 'no law file'} (R {r_behaviour})"
            self.check_equal(f"{label}: errors", log.codes(ERROR), errors)
            if laws is not None:
                self.check_equal(f"{label}: laws", result.laws, laws)
        log = IssueLog()
        read_supplementation(self.folder(copy_of=R_TEST_INPUTS / "supplementation_FAKE_fit",
                                         laws=R_TEST_INPUTS / "cases/supp_dist_errors/extra_lob.csv"), log, 0.75)
        self.check_equal("extra LoB and Pareto Right Truncated: warnings",
                         sorted((issue.code, issue.file) for issue in log.warnings),
                         [("CHK-SUPP-LAW", DISTRIBUTIONS_FILE), ("CHK-SUPP-LOB-SETS", DISTRIBUTIONS_FILE)])

    def test_checks(self):
        """[SUP-004] Every problem of the supplementation folder gets its check

        Purpose: R reads the files with read.table and few checks: a missing file, a LoB missing from a file
            or a name it changes (read.table turns "Supp A" into "Supp.A" in the first line only) stop the
            supplementation with "the inputs are not coherent"; a wrong value gives a wrong or failed fit.
        Source: supplementation/3 - datatreatment.R; checks of the multiline tool (same files); dump of R on
            the folders of the test marked R.
        Expected: a valid folder has no issue; each wrong folder gives exactly its checks (table in the test);
            the cases marked R: R prints "not coherent" (canrun FALSE) or reads them, as written in the table.
        """
        base = {MISS_FACTORS_FILE: MISS, CORRELATION_FILE: CORRELATION, SCENARIOS_FILE: SCENARIOS,
                DISTRIBUTIONS_FILE: LAWS}
        log = IssueLog()
        self.check_true("valid folder", read_supplementation(self.folder(base), log, 0.75) is not None)
        self.check_equal("valid folder: issues", [issue.describe() for issue in log.issues], [])

        def change(**files):
            changed = dict(base)
            for name, text in files.items():
                name = {"miss": MISS_FACTORS_FILE, "corr": CORRELATION_FILE, "scen": SCENARIOS_FILE,
                        "laws": DISTRIBUTIONS_FILE, "custom": CUSTOM_FILE}[name]
                if text is None:
                    changed.pop(name)
                else:
                    changed[name] = text
            return changed

        spaced = {MISS_FACTORS_FILE: MISS.replace("Supp_A", "Supp A"), CORRELATION_FILE: CORRELATION.replace(
            "Supp_A", "Supp A"), SCENARIOS_FILE: SCENARIOS.replace("Supp_A", "Supp A"),
            DISTRIBUTIONS_FILE: LAWS.replace("Supp_A", "Supp A")}
        cases = (
            # label, files, checks of the tool, R canrun (None: not run in R)
            ("miss factor file missing", change(miss=None), [("CHK-SUPP-FILE", ERROR)], False),
            ("no severity file", change(scen=None, laws=None), [("CHK-SUPP-FILE", ERROR)], False),
            ("LoB missing from the miss factors", change(miss="LoBName,MissFactor\nSupp_A,0\n"),
             [("CHK-SUPP-LOB-SETS", ERROR)] * 2, False),
            ("LoB with a space (R changes it in the first line)", spaced, [], False),
            ("LoB fitted and custom", change(custom="Percentile,Supp_A\n0,1\n1,2\n"),
             [("CHK-SUPP-LOB-BOTH", ERROR)], None),
            ("miss factor 1", change(miss="LoBName,MissFactor\nSupp_A,1\nSupp_B,0.2\n"),
             [("CHK-SUPP-MISS-FACTOR", ERROR)], True),
            ("miss factor not a number", change(miss="LoBName,MissFactor\nSupp_A,x\nSupp_B,0.2\n"),
             [("CHK-SUPP-NUMBER", ERROR)], None),
            ("column MissFactor missing", change(miss="LoBName,Miss\nSupp_A,0\nSupp_B,0.2\n"),
             [("CHK-SUPP-COLUMNS", ERROR)], None),
            ("LoB twice", change(miss=MISS + "Supp_B,0.1\n"), [("CHK-SUPP-LOB", ERROR)], None),
            ("correlation not symmetric", change(corr=",Supp_A,Supp_B\nSupp_A,1,0.4\nSupp_B,0.3,1\n"),
             [("CHK-SUPP-CORR", ERROR)], True),
            ("correlation diagonal 0.9", change(corr=",Supp_A,Supp_B\nSupp_A,0.9,0.4\nSupp_B,0.4,1\n"),
             [("CHK-SUPP-CORR", ERROR)], True),
            ("correlation above 1", change(corr=",Supp_A,Supp_B\nSupp_A,1,1.2\nSupp_B,1.2,1\n"),
             [("CHK-SUPP-CORR", ERROR)], True),
            ("correlation of other LoBs in rows", change(corr=",Supp_A,Supp_B\nSupp_A,1,0.4\nSupp_X,0.4,1\n"),
             [("CHK-SUPP-CORR", ERROR)], None),
            ("RP2 below RP1", change(scen=SCENARIOS.replace(",2000,15000,", ",400,15000,")),
             [("CHK-SUPP-SCENARIO", ERROR)], True),
            ("Limit below Loss_RP2", change(scen=SCENARIOS.replace(",15000,50000", ",15000,10000")),
             [("CHK-SUPP-SCENARIO", ERROR)], True),
            ("Limit equal to Loss_RP2", change(scen=SCENARIOS.replace(",15000,50000", ",15000,15000")),
             [("CHK-SUPP-SCENARIO", WARNING)], True),
            ("decimal comma and dot mixed", change(miss="LoBName;MissFactor\nSupp_A;0,1\nSupp_B;0.2\n"),
             [("CHK-SUPP-READ", ERROR)], None),
            ("custom percentiles not from 0 to 1",
             change(scen=SCENARIOS.split("Supp_B")[0], laws="LoBName,Dist\nSupp_A,Weibull\n",
                    custom="Percentile,Supp_B\n0.1,100\n0.9,500\n"), [("CHK-SUPP-CUSTOM", ERROR)], None),
            ("custom losses decreasing",
             change(scen=SCENARIOS.split("Supp_B")[0], laws="LoBName,Dist\nSupp_A,Weibull\n",
                    custom="Percentile,Supp_B\n0,500\n1,100\n"), [("CHK-SUPP-CUSTOM", ERROR)], None),
        )
        folders = []
        for label, files, expected, r_canrun in cases:
            folder = self.folder(files)
            log = IssueLog()
            read_supplementation(folder, log, 0.75)
            self.check_equal(f"{label}: checks", [(issue.code, issue.severity) for issue in log.issues], expected)
            if r_canrun is not None:
                folders.append((folder, label, r_canrun))
        out = self.r_dump([(folder, "English", 0.0) for folder, _, _ in folders])
        for index, (_, label, r_canrun) in enumerate(folders, start=1):
            r_text = (out / f"r_{index}.txt").read_text(encoding="utf-8")
            self.check_true(f"{label}: R canrun {r_canrun}", r_text.startswith(f"canrun {str(r_canrun).upper()}"),
                            r_text.strip())

    def test_run_stops_on_supplementation_errors(self):
        """[SUP-005] A YELT run with the supplementation reads its folder before the step and stops on its errors

        Purpose: the supplementation files are checked when the YELT starts, not after the simulation (R reads
            them after the simulation of the property losses).
        Source: tc/inputs/run_inputs.py; exit codes of tc/run/orchestration.py.
        Expected: supplementation asked, miss factor file missing: exit 1, CHK-SUPP-FILE; property correlation 1
            with the fitted LoBs: exit 1, CHK-SUPP-CORR-PROPERTY; valid folder: no input error, exit 0 (the
            YELT step replaced by one that completes: the ELT run is a stub without ELTs); supplementation not asked:
            the folder is not read.
        """
        valid = {MISS_FACTORS_FILE: MISS, CORRELATION_FILE: CORRELATION, SCENARIOS_FILE: SCENARIOS,
                 DISTRIBUTIONS_FILE: LAWS}
        broken = {name: text for name, text in valid.items() if name != MISS_FACTORS_FILE}
        for number, (asked, files, correlation, exit_expected, codes) in enumerate((
                ("Yes", broken, 0.75, orchestration.EXIT_INPUT_ERRORS, {"CHK-SUPP-FILE"}),
                ("Yes", valid, 1, orchestration.EXIT_INPUT_ERRORS, {"CHK-SUPP-CORR-PROPERTY"}),
                ("Yes", valid, 0.75, orchestration.EXIT_DONE, set()),
                ("No", broken, 0.75, orchestration.EXIT_DONE, set())), start=1):
            inputs = self.root / f"inputs_{number}"
            for folder in ("hazard", "areas", "supp"):
                (inputs / folder).mkdir(parents=True)
            write_elt_run(inputs / "elt_run")
            (inputs / "areas" / "Geneva.csv").write_text(GENEVA_MAP, encoding="utf-8")
            (inputs / "areas" / "YELT_areas_allocation.csv").write_text(ALLOCATION_OK, encoding="utf-8")
            (inputs / "hazard" / "MM_X_Frequency_CHE.csv").write_text('"","mean","var"\n"1",0.09,0.1027\n',
                                                                     encoding="utf-8")
            (inputs / "hazard" / "MM_X_Severity_Terror.csv").write_text(
                '"","sev_param1","sev_param2","sev_param3","size","b1"\n"1",0,250,NA,0.7,NA\n'
                '"2",0.8,250,150,0.3,20001\n', encoding="utf-8")
            (inputs / "Mapping_Clymene_STECLoB.csv").write_text(
                MAPPING_OK + (SUPP_MAPPING_ROWS if asked == "Yes" else ""), encoding="utf-8")
            for name, text in files.items():
                (inputs / "supp" / name).write_text(text, encoding="utf-8")
            build_parameters_workbook(inputs / PARAMETERS_FILE, values={
                "General": {"entity": "AXA_GIE", "peril": "Terrorism"},
                "YELT": {"elt_run": "elt_run", "area_folder": "areas", "hazard_folder": "hazard",
                         "clymene_mapping_file": "Mapping_Clymene_STECLoB.csv", "supplementation": asked},
                "Supplementation": {"supplementation_folder": "supp", "property_correlation": correlation},
            })
            run_dir = self.root / f"run_{number}"
            with mock.patch.dict(orchestration.STEPS, {"yelt": completed_step}):
                exit_code = orchestration.run(inputs, self.root, "yelt", run_dir=run_dir)
            with open(run_dir / CHECKS_FILE, newline="", encoding="utf-8") as handle:
                errors = {row["code"] for row in csv.DictReader(handle)
                          if row["severity"] == ERROR and row["code"] != "RUN-NOT-AVAILABLE"}
            self.check_equal(f"case {number}: exit code", exit_code, exit_expected)
            self.check_equal(f"case {number}: input errors", errors, codes)
