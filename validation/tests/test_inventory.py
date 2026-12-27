"""Inventory of the R tool: no R file, code line or function forgotten by the migration."""

import tempfile
import unittest
from pathlib import Path

import paths
from build_r_inventory import INVENTORY_PATH, build, problems
from r_classification import DEAD, DECISION, FILES, FUNCTIONS, LIVE, SECTIONS
from scan_r_tool import scan
from tests.evidence import TraceableTestCase

# never loaded by the runners: 2 AoC files, 2 older copies of live files
DEAD_FILES = sorted(["start/0 - niv_aoc_last_year.R", "supplementation/3 - aoc_supplementation.R",
                     "icd/1- functions_load_gross_clymene_exposure.R", "supplementation/3 - random_loss_generatorF.R"])


@unittest.skipUnless(paths.R_TOOL_DIR.is_dir(), f"R tool not found: {paths.R_TOOL_DIR}")
class InventoryTest(TraceableTestCase):
    @classmethod
    def setUpClass(cls):
        cls.files, cls.functions = scan(paths.R_TOOL_DIR)
        cls.problems = problems(paths.R_TOOL_DIR)

    def problems_about(self, *words):
        return [problem for problem in self.problems if any(word in problem for word in words)]

    def test_every_file_classified(self):
        """[INV-001] Every R file has a status, live files are exactly the files the runners load

        Purpose: no R file is forgotten; a file the R tool never loads is not migrated by mistake,
            a file it loads is not dropped by mistake.
        Source: scan of the R tool (validation/inventory/scan_r_tool.py: files loaded from run_*.R);
            classification (validation/inventory/r_classification.py).
        Expected: no file without status, no classified file missing, status Live exactly for the
            loaded files; the 4 dead files are the 2 AoC files and the 2 older copies.
        """
        self.check_equal("file problems", self.problems_about("file without status", "classified file",
                                                              "classified live", "loaded by the runners"), [])
        dead = sorted(path for path, (status, _) in FILES.items() if status != LIVE)
        self.check_equal("dead files", dead, DEAD_FILES)

    def test_every_code_line_in_a_section(self):
        """[INV-002] Every code line outside the functions of a live file belongs to exactly one section

        Purpose: the inventory covers every line of the R code, not only the functions: the scripts
            of the R tool hold most of the model outside functions (ELT, YELT, downsizing).
        Source: scan of the R tool (code lines: not blank, not comment); sections of
            r_classification.py.
        Expected: no live file without sections, no overlapping sections, no code line in no section.
        """
        self.check_equal("section problems", self.problems_about("section", "sections"), [])
        n_sections = sum(len(sections) for sections in SECTIONS.values())
        self.check_true("sections defined", n_sections > 0, f"{n_sections} sections")

    def test_every_function_classified(self):
        """[INV-003] Every top-level R function has a status, and no dead function is planned

        Purpose: every function is either migrated in a named phase (with its Python target) or left
            out with its reason; code the R tool never runs is never migrated.
        Source: scan of the R tool (functions, callers, live or dead); r_classification.py.
        Expected: no function without status, no classified function missing from the R tool, no
            dead function with a status "Planned".
        """
        self.check_equal("function problems", self.problems_about("function"), [])
        top_level = sum(1 for function in self.functions if not function.parent)
        self.check_true("functions classified", len(FUNCTIONS) > 0,
                        f"{len(FUNCTIONS)} classified, {top_level} top-level functions in the R tool (copies included)")

    def test_known_dead_code(self):
        """[INV-004] The scan finds the dead code known from reading the R tool

        Purpose: the scan is the base of the inventory: it must find what reading the code shows,
            otherwise it could hide dead code or call live code dead.
        Source: reading of the R tool: start/0 - niv_aoc_last_year.R and supplementation/3 -
            aoc_supplementation.R are never sourced; destruction_radius, DRArnaud, rasterSpatial and
            cleanOutliers (start/0 - functions_vulnerability.R) are never called; get_YELT,
            stochLossCalculation and restrict_exposure are called.
        Expected: the 2 AoC files and the 2 older copies dead; the 4 old functions dead; the 3 engine
            functions live; every function classified dead by reading (Dropped (dead code)) that the
            scan finds live has a note explaining why (copy overwritten).
        """
        dead_files = sorted(path for path, rfile in self.files.items() if not rfile.live)
        self.check_equal("dead files", dead_files, DEAD_FILES)
        live = {(f.file, f.name): f.live for f in self.functions if not f.parent}
        vulnerability = "start/0 - functions_vulnerability.R"
        for name in ("destruction_radius", "DRArnaud", "rasterSpatial", "cleanOutliers"):
            self.check_equal(f"{name} dead", live[(vulnerability, name)], False)
        for key in ((vulnerability, "stochLossCalculation"), (vulnerability, "restrict_exposure"),
                    ("yelt/3 - yelt_functions.R", "get_YELT")):
            self.check_equal(f"{key[1]} live", live[key], True)
        unexplained = [key for key, (status, _, note) in FUNCTIONS.items()
                       if status == DEAD and live.get(key) and "overwritten" not in note]
        self.check_equal("dead by reading, live for the scan, without reason", unexplained, [])
        n_dead = sum(1 for status, *_ in FUNCTIONS.values() if status in (DEAD, DECISION))
        self.check_true("functions left out", n_dead > 0, f"{n_dead} functions left out")

    def test_inventory_document_up_to_date(self):
        """[INV-005] docs/r_inventory.md is the one generated from the current classification

        Purpose: the inventory document given with the migration evidence must match the
            classification and the R tool, never an older state.
        Source: validation/inventory/build_r_inventory.py.
        Expected: the document rebuilt now is identical to validation/docs/r_inventory.md.
        """
        with tempfile.TemporaryDirectory() as folder:
            rebuilt = Path(folder) / "r_inventory.md"
            self.check_equal("build problems", build(paths.R_TOOL_DIR, rebuilt), [])
            self.check_true("document up to date", rebuilt.read_text(encoding="utf-8")
                            == INVENTORY_PATH.read_text(encoding="utf-8"),
                            "run python3 validation/inventory/build_r_inventory.py")


if __name__ == "__main__":
    unittest.main()
