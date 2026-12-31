"""Chaining of the runs (tc/run/run_info.py, tc/inputs/chaining.py): what a run leaves, what the next one checks."""

import csv
import json
import shutil
import tempfile
from pathlib import Path
from unittest import mock

from paths import R_TEST_INPUTS
from tc.common.issues import ERROR, WARNING, IssueLog
from tc.common.layout import CHECKS_FILE, PARAMETERS_FILE, RUN_INFO_FILE, SNAPSHOT_DIR
from tc.inputs.areas import read_allocation
from tc.inputs.catfile_mapping import check_mapping_lobs, read_catfile_mapping
from tc.inputs.chaining import (check_elt_areas, check_previous_run, check_supplementation_names, elt_lobs,
                                read_run_info)
from tc.inputs.hazard import read_hazard
from tc.inputs.parameters import build_parameters_workbook
from tc.inputs.settings import Settings
from tc.inputs.supplementation import read_supplementation
from tc.run import orchestration
from tests.evidence import TraceableTestCase
from tests import elt_cases
from tests.runs import IDENTITY, MAPPED_LOB, completed_step, elt_outputs, write_run
from tests.test_areas import ALLOCATION_OK, GENEVA_MAP, MAPPING_OK

ELT_BASE_COLUMNS = ("LAT", "LON", "TNT", "WEIGHT", "PROFILE", "NIV_AXA", "NIV_200", "NIV_1000")
ELT_PREFIX = "MM_CHE_TE_ELT_CHF_"                     # file names of the frozen R ELTs (area after the prefix)
FREQUENCY = '"","mean","var"\n"1",0.09,0.1027\n'
SEVERITY = '"","sev_param1","sev_param2","sev_param3","size","b1"\n"1",0,250,NA,0.7,NA\n"2",0.8,250,150,0.3,20001\n'

# YELT inputs of the R tests against the frozen R ELTs: hazard, areas, R result, errors of the tool (CHN-003).
R_CASES = (
    ("terrorism/hazard_FAKE", "terrorism/areas", "YLT-01: runs (cap 20,001 kg = largest TNT of the ELTs)", set()),
    ("cases/hazard_te_cap_above_elt/hazard", "terrorism/areas", "YLT-10 cap 100,000 kg: stops \"column(s) not found: "
     "NA\"", {"CHK-CHAIN-TNT"}),
    ("terrorism/hazard_FAKE", "cases/areas_te_unknown_area/areas", "YLT-19 area Lausanne without ELT: stops "
     "\"argument is of length zero\"", {"CHK-CHAIN-AREA"}),
)


def frozen_elt_outputs(folder):
    """outputs of an ELT run made from the ELT files of the R tool: area, LoB columns, largest TNT."""
    areas = {}
    for path in sorted(Path(folder).glob(f"{ELT_PREFIX}*.csv")):
        with open(path, newline="", encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        area = path.stem[len(ELT_PREFIX):]
        areas[area] = {"file": f"elt/{path.name}", "lobs": [c for c in rows[0] if c not in ELT_BASE_COLUMNS],
                       "largest_tnt": max(float(row["TNT"]) for row in rows)}
    return {"areas": areas}


def settings_for(values):
    """Settings of the sheet General (and the run folders of the test) for check_previous_run."""
    return Settings(inputs_dir=Path("."), run_type="yelt", values={"General": dict(IDENTITY), **values})


class ChainingTest(TraceableTestCase):
    def setUp(self):
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()
        super().tearDown()

    def inputs(self, name, values, areas=None, hazard=True, mapping=MAPPING_OK, general=None):
        """Input folder with parameters.xlsx and the files of a YELT or ELT run (sheet General: entity AXA_GIE,
        Terrorism, or general)."""
        inputs = self.root / name
        (inputs / "areas").mkdir(parents=True)
        for file_name, text in (areas or {}).items():
            (inputs / "areas" / file_name).write_text(text, encoding="utf-8")
        if hazard:
            (inputs / "hazard").mkdir()
            (inputs / "hazard" / "MM_X_Frequency_CHE.csv").write_text(FREQUENCY, encoding="utf-8")
            (inputs / "hazard" / "MM_X_Severity_Terror.csv").write_text(SEVERITY, encoding="utf-8")
        (inputs / "Clymene_LoB.csv").write_text(mapping, encoding="utf-8")
        build_parameters_workbook(inputs / PARAMETERS_FILE, values={
            "General": general or {"entity": "AXA_GIE", "peril": "Terrorism"}, **values})
        return inputs

    def run_errors(self, inputs, run_type, run_dir, steps=None):
        with mock.patch.dict(orchestration.STEPS, steps or {}):
            exit_code = orchestration.run(inputs, self.root, run_type, run_dir=run_dir)
        with open(run_dir / CHECKS_FILE, newline="", encoding="utf-8") as handle:
            errors = {row["code"] for row in csv.DictReader(handle)
                      if row["severity"] == ERROR and row["code"] != "RUN-NOT-AVAILABLE"}
        return exit_code, errors

    def test_run_info_and_snapshot(self):
        """[CHN-001] Every run writes run_info.json and a copy of its small inputs

        Purpose: the next runs must know what a run folder is (type, entity, peril, currency, whether it
            completed, what it wrote) without guessing from file names as R does (YELT-26), and must find the
            inputs it used (the YELT takes the areas of the ELT run when its area folder is empty).
        Source: tc/run/run_info.py, tc/run/orchestration.py.
        Expected: an ELT run (its step replaced by one that completes: the import run is a stub without exposure)
            writes run_info.json with type elt, status completed, exit code 0, the identity of parameters.xlsx; inputs_snapshot/ holds parameters.xlsx and the files
            of the area folder; an import run does not copy its o-file folder; a run with input errors has the
            status input_errors; a run whose input folder has no parameters.xlsx still writes run_info.json.
        """
        write_run(self.root / "import_run", "import")
        inputs = self.inputs("elt_inputs", {"ELT": {"import_run": str(self.root / "import_run"),
                                                    "area_folder": "areas"}}, areas={"Geneva.csv": GENEVA_MAP})
        run_dir = self.root / "elt_run"
        exit_code, errors = self.run_errors(inputs, "elt", run_dir, {"elt": completed_step})
        info = read_run_info(run_dir)
        self.check_equal("ELT run: exit code and errors", (exit_code, errors), (orchestration.EXIT_DONE, set()))
        self.check_equal("ELT run: type, status, exit code", (info["run_type"], info["status"], info["exit_code"]),
                         ("elt", "completed", 0))
        self.check_equal("ELT run: identity", info["identity"], IDENTITY)
        self.check_equal("ELT run: snapshot of the area folder", info["snapshot"],
                         {"ELT.area_folder": f"{SNAPSHOT_DIR}/ELT/area_folder"})
        self.check_equal("ELT run: files copied", sorted(p.relative_to(run_dir / SNAPSHOT_DIR).as_posix()
                                                         for p in (run_dir / SNAPSHOT_DIR).rglob("*") if p.is_file()),
                         ["ELT/area_folder/Geneva.csv", PARAMETERS_FILE])

        (inputs / "ofiles").mkdir()
        (inputs / "ofiles" / "output.FILE_SITE.txt").write_text("Id\n", encoding="utf-8")
        build_parameters_workbook(inputs / PARAMETERS_FILE, values={
            "General": {"entity": "AXA_GIE", "peril": "Terrorism"}, "Import": {"ofiles_folder": "ofiles"}})
        run_dir = self.root / "import_run_2"
        exit_code, errors = self.run_errors(inputs, "import", run_dir)
        info = read_run_info(run_dir)
        self.check_equal("import run with o-file errors: status", (exit_code, info["status"]),
                         (orchestration.EXIT_INPUT_ERRORS, "input_errors"))
        self.check_equal("import run: o-files not copied", sorted(p.name for p in (run_dir / SNAPSHOT_DIR).rglob("*")),
                         [PARAMETERS_FILE])

        empty = self.root / "no_parameters"
        empty.mkdir()
        run_dir = self.root / "run_without_parameters"
        self.run_errors(empty, "yelt", run_dir)
        info = json.loads((run_dir / RUN_INFO_FILE).read_text(encoding="utf-8"))
        self.check_equal("input folder without parameters.xlsx: status, identity",
                         (info["status"], info["identity"]["peril"]), ("input_errors", None))

    def test_previous_run_checks(self):
        """[CHN-002] A run folder given as previous run is refused when it is not a completed run that belongs to
        this run

        Purpose: R reads whatever it finds (RData, ELT files) and cuts the entity, peril, currency and area out
            of the ELT file name: an ELT of another peril or entity is simulated without message, an entity with
            "_" breaks the YELT (YELT-26). Only run folders of this tool are read (decision of 2026-12-27).
        Source: tc/inputs/chaining.py check_previous_run.
        Expected: each run folder gives exactly the checks of the test table; a valid ELT run none.
        """
        r_elt = self.root / "r_elt_run" / "ELT" / "ELT_Central"
        r_elt.mkdir(parents=True)
        (r_elt / "MM_CHE_TE_ELT_CHF_Geneva.csv").write_text("LAT,LON,TNT\n", encoding="utf-8")
        broken = self.root / "broken"
        broken.mkdir()
        (broken / RUN_INFO_FILE).write_text("{not json", encoding="utf-8")
        cases = (
            ("valid ELT run", write_run(self.root / "valid", "elt", elt_outputs()), []),
            ("empty folder", self.root / "empty", [("CHK-CHAIN-RUN", ERROR)]),
            ("run folder of the R tool", self.root / "r_elt_run", [("CHK-CHAIN-RUN", ERROR)]),
            ("run_info.json unreadable", broken, [("CHK-CHAIN-RUN", ERROR)]),
            ("YELT run given as ELT run", write_run(self.root / "yelt", "yelt"), [("CHK-CHAIN-RUN", ERROR)]),
            ("ELT run stopped on input errors", write_run(self.root / "stopped", "elt", exit_code=1),
             [("CHK-CHAIN-STATUS", ERROR)]),
            ("ELT run not available", write_run(self.root / "not_available", "elt", exit_code=3),
             [("CHK-CHAIN-STATUS", ERROR)]),
            ("ELT run of another peril", write_run(self.root / "peril", "elt", identity={
                "peril": "Conflagration", "conflagration_type": 1}), [("CHK-CHAIN-MATCH", ERROR)]),
            ("ELT run of another entity", write_run(self.root / "entity", "elt", identity={"entity": "CHE"}),
             [("CHK-CHAIN-MATCH", ERROR)]),
            ("ELT run in another currency", write_run(self.root / "currency", "elt", identity={"currency": "CHF"}),
             [("CHK-CHAIN-MATCH", ERROR)]),
            ("ELT run of another version", write_run(self.root / "version", "elt", version="0.0.1"),
             [("CHK-CHAIN-VERSION", WARNING)]),
        )
        (self.root / "empty").mkdir()
        for label, folder, expected in cases:
            log = IssueLog()
            info = check_previous_run(settings_for({"YELT": {"elt_run": folder}}), "YELT", "elt_run", "elt", log)
            self.check_equal(f"{label}: checks", [(issue.code, issue.severity) for issue in log.issues], expected)
            self.check_equal(f"{label}: run used", info is not None, all(s == WARNING for _, s in expected))
        log = IssueLog()
        waiting = write_run(self.root / "waiting", "import", {"waiting_for_mapping": True})
        check_previous_run(settings_for({"ELT": {"import_run": waiting}}), "ELT", "import_run", "import", log)
        self.check_equal("import run waiting for the custom mapping: checks", log.codes(), {"CHK-CHAIN-STATUS"})

    def test_yelt_against_r_elts(self):
        """[CHN-003] The YELT inputs of the R tests are checked against the ELTs of the R tests as R fails

        Purpose: R stops in the middle of the simulation when an allocated area has no ELT (YELT-18) or when a
            severity type reaches beyond the largest TNT of the ELTs (YELT-17); it drops without message the
            losses of an ELT LoB missing from the mapping (YELT-25). The tool checks them when the YELT starts.
        Source: ELTs of the R tests (frozen/elt_te: Bern, Geneva, Zurich, TNT up to 20,001 kg, their LoB
            columns), hazard and area folders of the R tests; R campaign final_20261226 YLT-01, YLT-10, YLT-19;
            mapping of the R tests (terrorism/mapping, YLT-01: runs).
        Expected: the errors of R_CASES; the mapping of the R tests matches the ELT LoBs; a supplementation LoB
            named as an ELT LoB: CHK-CHAIN-LOB.
        """
        info = {"outputs": frozen_elt_outputs(R_TEST_INPUTS / "frozen" / "elt_te")}
        self.check_equal("ELTs of the R tests: areas and largest TNT",
                         {area: entry["largest_tnt"] for area, entry in info["outputs"]["areas"].items()},
                         {"Bern": 20001.0, "Geneva": 20001.0, "Zurich": 20001.0})
        for hazard_folder, area_folder, r_behaviour, expected in R_CASES:
            log = IssueLog()
            allocation = read_allocation(R_TEST_INPUTS / area_folder, IssueLog())
            hazard = read_hazard(R_TEST_INPUTS / hazard_folder, IssueLog())
            check_elt_areas(info, allocation, hazard, log, "frozen/elt_te")
            self.check_equal(f"{hazard_folder} with {area_folder} (R {r_behaviour}): errors", log.codes(ERROR),
                             expected)
        log = IssueLog()
        mapping = read_catfile_mapping(R_TEST_INPUTS / "terrorism" / "mapping" / "Mapping_Clymene_STECLoB.csv", log)
        check_mapping_lobs(mapping, elt_lobs(info), log)
        self.check_equal("mapping of the R tests against the ELT LoBs of the run: issues", log.codes(), set())

        supplementation = self.root / "supp"
        supplementation.mkdir()
        lob = elt_lobs(info)[0]
        for name, text in (("Multiline_miss_factors.csv", f"LoBName,MissFactor\n{lob},0\n"),
                           ("Multiline_severity_correlation_matrix.csv", f",{lob}\n{lob},1\n"),
                           ("Multiline_loss_custom.csv", f"Percentile,{lob}\n0,1\n1,2\n")):
            (supplementation / name).write_text(text, encoding="utf-8")
        log = IssueLog()
        check_supplementation_names(read_supplementation(supplementation, log, 0.5), elt_lobs(info), log)
        self.check_equal("supplementation LoB named as an ELT LoB: checks", log.codes(), {"CHK-CHAIN-LOB"})

    def test_yelt_run_chained_to_elt_run(self):
        """[CHN-004] A YELT run reads the ELT run it is given, and its areas when its area folder is empty

        Purpose: the chaining end to end: an import run and an ELT run made by the tool, then YELT runs pointing
            to the ELT run.
        Source: tc/run/orchestration.py, tc/inputs/run_inputs.py, tc/inputs/chaining.py; the import run of the
            tool for the import case IMP-01 of the R reference (tests/elt_cases.py), ELT runs of the tool on two
            small maps (Geneva and Zurich, then Geneva alone); a Clymene mapping of the LoBs the ELT run records.
        Expected: the ELT runs complete (exit 0) and record their areas; YELT with its own area folder: exit 0
            (the simulation runs on the ELTs of the ELT run), no input error; YELT with an empty area folder: reads
            the allocation of the copy kept by the ELT run, exit 0, no input error; ELT run without the area Zurich of the allocation: exit 1, CHK-CHAIN-AREA; ELT
            run without its copy of the area folder and an empty YELT area folder: CHK-CHAIN-AREAS; mapping
            without one of the ELT LoBs: CHK-MAP-UNKNOWN and CHK-MAP-MISSING; ELT run stopped: CHK-CHAIN-STATUS; copy of the ELT run without
            the ELT file of Zurich: CHK-CHAIN-FILE.
        """
        if not elt_cases.elt_cases():
            self.skipTest("R reference not built")
        import_run = elt_cases.python_import("IMP-01")
        identity = json.loads((import_run / RUN_INFO_FILE).read_text(encoding="utf-8"))["identity"]
        general = {key: value for key, value in identity.items() if value is not None}
        elt_values = {"ELT": {"import_run": str(import_run), "area_folder": "areas", "threads": 1}}
        elt_inputs = self.inputs("elt_inputs", elt_values, areas={
            "Geneva.csv": GENEVA_MAP, "Zurich.csv": GENEVA_MAP, "YELT_areas_allocation.csv": ALLOCATION_OK},
            hazard=False, general=general)
        geneva_inputs = self.inputs("geneva_inputs", elt_values, areas={"Geneva.csv": GENEVA_MAP}, hazard=False,
                                    general=general)
        elt_full, elt_geneva = self.root / "elt_full", self.root / "elt_geneva"
        self.check_equal("ELT run completed", self.run_errors(elt_inputs, "elt", elt_full),
                         (orchestration.EXIT_DONE, set()))
        self.check_equal("ELT run of Geneva completed", self.run_errors(geneva_inputs, "elt", elt_geneva),
                         (orchestration.EXIT_DONE, set()))
        recorded = read_run_info(elt_full)["outputs"]["areas"]
        self.check_equal("ELT run: areas recorded", sorted(recorded), ["Geneva", "Zurich"])
        lobs = recorded["Geneva"]["lobs"]
        header = "LobSTEC,Segment,Entity,Network,BusinessUnit,LoBName,Clymene_LoB\n"
        mapping = header + "".join(f"GS,Property,{general['entity']},AGENT,BU,LOB_{n},{lob}\n"
                                   for n, lob in enumerate(lobs, start=1))
        no_copy = write_run(self.root / "elt_no_copy", "elt", elt_outputs(lobs=lobs), identity=identity)
        stopped = write_run(self.root / "elt_stopped", "elt", exit_code=1, identity=identity)
        zurich_elt = Path(recorded["Zurich"]["file"]).name
        moved = self.root / "elt_moved"
        shutil.copytree(elt_full, moved, ignore=lambda folder, names: [name for name in names if name == zurich_elt])

        def yelt(name, elt_run, area_folder="areas", mapping=mapping):
            values = {"YELT": {"elt_run": str(elt_run), "hazard_folder": "hazard", "clymene_mapping_file":
                               "Clymene_LoB.csv", "weighting": "Equiprobable"}}
            if area_folder:
                values["YELT"]["area_folder"] = area_folder
            return self.inputs(name, values, areas={"YELT_areas_allocation.csv": ALLOCATION_OK}, mapping=mapping,
                               general=general)

        other_mapping = mapping.replace(f",{lobs[0]}\n", ",Property_OTHER\n")
        cases = (
            ("own area folder", yelt("y1", elt_full), orchestration.EXIT_DONE, set()),
            ("empty area folder: areas of the ELT run", yelt("y2", elt_full, area_folder=None),
             orchestration.EXIT_DONE, set()),
            ("ELT run without Zurich", yelt("y3", elt_geneva), orchestration.EXIT_INPUT_ERRORS, {"CHK-CHAIN-AREA"}),
            ("empty area folder, ELT run without copy", yelt("y4", no_copy, area_folder=None),
             orchestration.EXIT_INPUT_ERRORS, {"CHK-CHAIN-AREAS"}),
            ("mapping without the ELT LoB", yelt("y5", elt_full, mapping=other_mapping),
             orchestration.EXIT_INPUT_ERRORS, {"CHK-MAP-UNKNOWN", "CHK-MAP-MISSING"}),
            ("ELT run stopped", yelt("y6", stopped), orchestration.EXIT_INPUT_ERRORS, {"CHK-CHAIN-STATUS"}),
            ("ELT file of Zurich not in the ELT run", yelt("y7", moved), orchestration.EXIT_INPUT_ERRORS,
             {"CHK-CHAIN-FILE"}),
        )
        for number, (label, inputs, exit_expected, codes) in enumerate(cases, start=1):
            exit_code, errors = self.run_errors(inputs, "yelt", self.root / f"yelt_run_{number}")
            self.check_equal(f"{label}: exit code and input errors", (exit_code, errors), (exit_expected, codes))
