"""Clymene STEC LoB mapping (tc/inputs/catfile_mapping.py): read as R reads it, checked, matched with the LoBs."""

import csv
import subprocess
import tempfile
from pathlib import Path
from unittest import mock

from paths import PARITY_DIR, R_TEST_INPUTS, R_TOOL_DIR, r_environment, rscript
from tc.common.issues import ERROR, WARNING, IssueLog
from tc.common.layout import CHECKS_FILE, PARAMETERS_FILE
from tc.inputs.catfile_mapping import check_mapping_lobs, read_catfile_mapping
from tc.inputs.parameters import build_parameters_workbook
from tc.run import orchestration
from tests.evidence import TraceableTestCase
from tests.runs import completed_step, write_elt_run
from tests.test_areas import ALLOCATION_OK, GENEVA_MAP

MAPPING_FILE = "Mapping_Clymene_STECLoB.csv"
PARITY_FILES = ("terrorism/mapping", "terrorism/mapping_supp_fit", "conflagration_mapping",
                "cases/mapping_te_two_keys_one_lob", "cases/mapping_te_elt_lob_not_mapped",
                "cases/mapping_te_lob_not_in_elt")
ELT_BASE_COLUMNS = {"LAT", "LON", "TNT", "WEIGHT", "PROFILE", "NIV_AXA", "NIV_200", "NIV_1000"}
SUPPLEMENTATION_LOBS = ("Supp_Health", "Supp_WorkersComp")       # LoBName of supplementation_FAKE_fit

# Mapping of the R test cases, ELTs, supplementation, R result, errors of the tool (MAP-003).
R_CASES = (
    ("terrorism/mapping", "frozen/elt_te", (), "YLT-01: runs", set()),
    ("cases/mapping_te_two_keys_one_lob", "frozen/elt_te", (), "YLT-27 two keys to one catfile LoB: runs", set()),
    ("terrorism/mapping_supp_fit", "frozen/elt_te", SUPPLEMENTATION_LOBS, "SUP-01 fitted LoBs: runs", set()),
    ("conflagration_mapping", "frozen/elt_cf_gas", (), "YLT-41 gas leak: runs", set()),
    ("cases/mapping_te_lob_not_in_elt", "frozen/elt_te", (), "YLT-25 LoB XX_00000 not in the ELTs: stops 'Some items "
     "of .SDcols are not column names'", {"CHK-MAP-UNKNOWN"}),
    ("cases/mapping_te_elt_lob_not_mapped", "frozen/elt_te", (), "YLT-26 ELT LoB WS_52010 not mapped: runs, its "
     "losses left out of the catfiles (-31,102 on the Property catfile)", {"CHK-MAP-MISSING"}),
    ("terrorism/mapping", "frozen/elt_cf_gas", (), "not run in R: the Terrorism mapping on the gas leak ELTs "
     "(LoB TEC_77016 missing, HA2_94000 and MV_SAC_95000 not mapped)", {"CHK-MAP-UNKNOWN", "CHK-MAP-MISSING"}),
)

HEADER = "LobSTEC,Segment,Entity,Network,BusinessUnit,LoBName,Harp_Clymene_Lob\n"


def elt_lobs(folder):
    """LoB columns of the ELTs of a folder (every column but the coordinates, TNT, weight and NIV)."""
    lobs = []
    for path in sorted(Path(folder).glob("*_ELT_*.csv")):
        with open(path, encoding="utf-8") as handle:
            header = handle.readline().strip().split(",")
        lobs += [column for column in header if column not in ELT_BASE_COLUMNS and column not in lobs]
    return lobs


class CatfileMappingTest(TraceableTestCase):
    def setUp(self):
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()
        super().tearDown()

    def write(self, text, name=MAPPING_FILE):
        path = self.root / f"case_{len(list(self.root.iterdir()))}" / name
        path.parent.mkdir()
        path.write_text(text, encoding="utf-8")
        return path

    def test_parity_with_r(self):
        """[MAP-001] The catfile LoBs and the Clymene LoBs added into each are those of R

        Purpose: the mapping decides into which catfile LoB the loss of each Clymene LoB goes; a difference
            would move losses from one catfile to another.
        Source: R 3.5.2 running yelt/3 - report_downsizing.R lines 35-36 and from_clymene_to_lob_catfile
            (report_downsizing_functions.R lines 171-196) itself (validation/parity/dump_r_mapping.R) on the 6
            mappings of the R tests (Terrorism, supplementation, Conflagration, two keys to one LoB, LoB not
            mapped, LoB not in the ELT) and a mapping giving one Clymene LoB twice: the k-th Clymene LoB of
            the file has the loss 2^(k-1), the loss of a catfile LoB tells which Clymene LoBs R added.
        Expected: same catfile LoBs in the same order; the loss of each equals the sum of 2^(k-1) over the
            Clymene LoBs the tool gives it; R mapping one Clymene LoB twice: the catfile LoBs add up to more
            than the total loss and R only prints "LoB mapping is not valid" (the tool refuses it: MAP-002).
        """
        if rscript() is None:
            self.skipTest("Rscript of R 3.5.2 not found (set TC_RSCRIPT)")
        twice = self.write(HEADER + "GS,Property,E,N,B,L,K1\nUS,Property,E,N,B,L,K2\nUS,Property,E,N,B,L,K1\n")
        files = [R_TEST_INPUTS / folder / MAPPING_FILE for folder in PARITY_FILES] + [twice]
        out = self.root / "r_dump"
        process = subprocess.run([str(rscript()), str(PARITY_DIR / "dump_r_mapping.R"), str(R_TOOL_DIR), str(out)]
                                 + [str(path) for path in files], capture_output=True, text=True, env=r_environment())
        self.assertEqual(process.returncode, 0, process.stderr)

        for index, (label, path) in enumerate(zip(PARITY_FILES, files), start=1):
            mapping = read_catfile_mapping(path, IssueLog())
            power = {lob: 2 ** k for k, lob in enumerate(dict.fromkeys(mapping.clymene_lobs()))}
            tool = [(lob, float(sum(power[key] for key in mapping.clymene_lobs(lob)))) for lob in mapping.catfile_lobs()]
            with open(out / f"catfile_lobs_{index}.csv", newline="", encoding="utf-8") as handle:
                r_rows = [(row["catfile_lob"], float(row["loss"])) for row in csv.DictReader(handle)]
            self.check_equal(f"{label}: catfile LoBs and Clymene LoBs added", tool, r_rows)
            message = (out / f"message_{index}.txt").read_text(encoding="utf-8")
            self.check_true(f"{label}: no R message", "not valid" not in message, message.strip())

        index = len(files)
        with open(out / f"catfile_lobs_{index}.csv", newline="", encoding="utf-8") as handle:
            r_losses = {row["catfile_lob"]: float(row["loss"]) for row in csv.DictReader(handle)}
        self.check_equal("one Clymene LoB twice: R catfile LoBs", r_losses, {"Property_GS": 1.0, "Property_US": 3.0})
        self.check_true("one Clymene LoB twice: R adds up to more than the total loss 3",
                        sum(r_losses.values()) > 3, str(sum(r_losses.values())))
        message = (out / f"message_{index}.txt").read_text(encoding="utf-8")
        self.check_true("one Clymene LoB twice: R only prints a message", "LoB mapping is not valid" in message, message)
        log = IssueLog()
        self.check_equal("one Clymene LoB twice: refused by the tool", read_catfile_mapping(twice, log), None)
        self.check_equal("one Clymene LoB twice: check", log.codes(), {"CHK-MAP-TWICE"})

    def test_mapping_checks(self):
        """[MAP-002] Every problem of the mapping file gets its check, a valid file none

        Purpose: R reads the mapping with fread and no check: a missing column stops it at the end of the
            simulation, an empty cell gives a catfile LoB "Property_", a Clymene LoB on two rows counts its loss
            twice with a printed message only.
        Source: yelt/3 - report_downsizing.R lines 35-36, from_clymene_to_lob_catfile and
            from_ManMade_to_pool_catfile (columns other than lobstec, segment, harp_clymene_lob copied to the
            pool catfile); template of the mapping (decision of 2026-12-27: Clymene_LoB or Harp_Clymene_Lob).
        Expected: R column name, tool column name, other case, semicolons: no issue, same catfile LoBs; each
            wrong file gives exactly its checks (table in the test).
        """
        rows = "GS,Property,E,N,B,L,K1\nUS,Property,E,N,B,L,K2\nGS,Property,E,N,B,L,K3\n"
        for label, text in (("R name Harp_Clymene_Lob", HEADER + rows),
                            ("tool name Clymene_LoB", HEADER.replace("Harp_Clymene_Lob", "Clymene_LoB") + rows),
                            ("other case", HEADER.lower() + rows),
                            ("semicolons", (HEADER + rows).replace(",", ";"))):
            log = IssueLog()
            mapping = read_catfile_mapping(self.write(text), log)
            self.check_equal(f"{label}: issues", [issue.describe() for issue in log.issues], [])
            self.check_equal(f"{label}: catfile LoBs", mapping.catfile_lobs(), ["Property_GS", "Property_US"])
            self.check_equal(f"{label}: Clymene LoBs of Property_GS", mapping.clymene_lobs("Property_GS"), ["K1", "K3"])
        wrong = (
            ("Clymene LoB column missing", "LobSTEC,Segment,Entity,Network,BusinessUnit,LoBName\nGS,P,E,N,B,L\n",
             [("CHK-MAP-COLUMNS", ERROR)]),
            ("Segment missing", "LobSTEC,Entity,Network,BusinessUnit,LoBName,Clymene_LoB\nGS,E,N,B,L,K1\n",
             [("CHK-MAP-COLUMNS", ERROR)]),
            ("both names", HEADER.replace("\n", ",Clymene_LoB\n") + "GS,P,E,N,B,L,K1,K1\n", [("CHK-MAP-COLUMNS", ERROR)]),
            ("pool columns missing", "LobSTEC,Segment,Clymene_LoB\nGS,Property,K1\n", [("CHK-MAP-COLUMNS", WARNING)]),
            ("Segment empty", HEADER + "GS,,E,N,B,L,K1\n", [("CHK-MAP-EMPTY", ERROR)]),
            ("Clymene LoB twice", HEADER + "GS,Property,E,N,B,L,K1\nUS,Property,E,N,B,L,K1\n", [("CHK-MAP-TWICE", ERROR)]),
            ("not a CSV", "one column only\nK1\n", [("CHK-MAP-READ", ERROR)]),
        )
        for label, text, expected in wrong:
            log = IssueLog()
            read_catfile_mapping(self.write(text), log)
            self.check_equal(f"{label}: checks", [(issue.code, issue.severity) for issue in log.issues], expected)

    def test_r_cases(self):
        """[MAP-003] The Clymene LoBs of the mapping match the LoBs of the ELTs and of the supplementation

        Purpose: a Clymene LoB of the mapping missing from the ELTs stops R at the end of the simulation
            (YELT-01); a LoB of the ELTs missing from the mapping silently drops its losses from the catfiles
            (YELT-25). Both are refused before the run; the LoBs of the supplementation count as known.
        Source: mappings and frozen ELTs of the R tests (o_r_terrorism_shiny_deletion/inputs), R campaign
            final_20261226: YLT-01, 25, 26, 27, 41, SUP-01; KNOWN_ISSUES.md YELT-01, YELT-25.
        Expected: the errors of each case are exactly those of R_CASES; the space-to-dot hint of the import.
        """
        for mapping_folder, elt_folder, supplementation, r_behaviour, expected in R_CASES:
            log = IssueLog()
            mapping = read_catfile_mapping(R_TEST_INPUTS / mapping_folder / MAPPING_FILE, log)
            check_mapping_lobs(mapping, elt_lobs(R_TEST_INPUTS / elt_folder), log, supplementation)
            self.check_equal(f"{mapping_folder} with {elt_folder} (R: {r_behaviour}): errors", log.codes(ERROR), expected)
        log = IssueLog()
        mapping = read_catfile_mapping(self.write(HEADER + "GS,Property,E,N,B,L,Property_A#TEC 77010\n"), log)
        check_mapping_lobs(mapping, ["Property_A#TEC.77010"], log)
        self.check_true("space written instead of the dot of the import: hint",
                        any("Property_A#TEC.77010" in issue.hint for issue in log.errors), log.errors[0].hint)

    def test_run_stops_on_mapping_errors(self):
        """[MAP-004] A YELT run reads the mapping before the step and stops on its errors

        Purpose: the mapping is checked when the YELT starts, not after the simulation.
        Source: tc/inputs/run_inputs.py; exit codes of tc/run/orchestration.py.
        Expected: mapping without its Clymene LoB column: exit 1, CHK-MAP-COLUMNS in input_checks.csv; valid
            mapping: no input error, exit 0 (the YELT step replaced by one that completes: the ELT run is a stub
            without ELTs).
        """
        for number, (text, exit_expected, codes) in enumerate((
                ("LobSTEC,Segment,Entity\nGS,Property,E\n", orchestration.EXIT_INPUT_ERRORS, {"CHK-MAP-COLUMNS"}),
                (HEADER + "GS,Property,E,N,B,L,K1\n", orchestration.EXIT_DONE, set())), start=1):
            inputs = self.root / f"inputs_{number}"
            for folder in ("hazard", "areas"):
                (inputs / folder).mkdir(parents=True)
            write_elt_run(inputs / "elt_run", lobs=("K1",))
            (inputs / "areas" / "Geneva.csv").write_text(GENEVA_MAP, encoding="utf-8")
            (inputs / "areas" / "YELT_areas_allocation.csv").write_text(ALLOCATION_OK, encoding="utf-8")
            (inputs / "hazard" / "MM_X_Frequency_CHE.csv").write_text('"","mean","var"\n"1",0.09,0.1027\n',
                                                                     encoding="utf-8")
            (inputs / "hazard" / "MM_X_Severity_Terror.csv").write_text(
                '"","sev_param1","sev_param2","sev_param3","size","b1"\n"1",0,250,NA,0.7,NA\n'
                '"2",0.8,250,150,0.3,20001\n', encoding="utf-8")
            (inputs / MAPPING_FILE).write_text(text, encoding="utf-8")
            build_parameters_workbook(inputs / PARAMETERS_FILE, values={
                "General": {"entity": "AXA_GIE", "peril": "Terrorism"},
                "YELT": {"elt_run": "elt_run", "area_folder": "areas", "hazard_folder": "hazard",
                         "clymene_mapping_file": MAPPING_FILE},
            })
            run_dir = self.root / f"run_{number}"
            with mock.patch.dict(orchestration.STEPS, {"yelt": completed_step}):
                exit_code = orchestration.run(inputs, self.root, "yelt", run_dir=run_dir)
            with open(run_dir / CHECKS_FILE, newline="", encoding="utf-8") as handle:
                errors = {row["code"] for row in csv.DictReader(handle)
                          if row["severity"] == ERROR and row["code"] != "RUN-NOT-AVAILABLE"}
            self.check_equal(f"case {number}: exit code", exit_code, exit_expected)
            self.check_equal(f"case {number}: input errors", errors, codes)
