"""Entry point and run orchestration: command line, run folder, logs, exit codes, packages."""

import csv
import importlib.util
import io
import logging
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

import paths
from tc.common.layout import CHECKS_FILE, PARAMETERS_FILE, RUN_LOG_FILE
from tc.inputs.ofiles import OFILE_TABLES
from tc.inputs.parameters import build_parameters_workbook
from tc.common.logs import get_logger
from tc.run import orchestration
from tests.evidence import TraceableTestCase
from tests.runs import write_import_run

_spec = importlib.util.spec_from_file_location("tc_main", paths.TOOL_DIR / "main.py")
main = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(main)


def read_checks(run_dir):
    with open(run_dir / CHECKS_FILE, newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


class RunFolderTest(TraceableTestCase):
    def setUp(self):
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.inputs = self.root / "inputs"
        self.inputs.mkdir()
        for folder in ("ofiles", "areas"):
            (self.inputs / folder).mkdir()
        write_import_run(self.inputs / "import_run")
        (self.inputs / "areas" / "Geneva.csv").write_text(
            "V1,lon,lat,PROFILE,WEIGHT\n1,6.1,46.2,Neutral,_EDU_0.006\n", encoding="utf-8")
        for suffix, columns in OFILE_TABLES.values():          # o-files with their header only
            (self.inputs / "ofiles" / f"output.{suffix}").write_text(";".join(columns) + "\n", encoding="utf-8")
        build_parameters_workbook(self.inputs / PARAMETERS_FILE, values={
            "General": {"entity": "AXA_GIE", "peril": "Terrorism"},
            "Import": {"ofiles_folder": "ofiles", "mapping_mode": "Custom"},
            "ELT": {"import_run": "import_run", "area_folder": "areas"},
        })
        self.outputs = self.root / "outputs"
        self._console = io.StringIO()
        patcher = mock.patch("sys.stderr", self._console)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        self._tmp.cleanup()
        super().tearDown()

    def test_command_line(self):
        """[APP-001] The command line accepts the four run types and mapping=yes with import only

        Purpose: the only option of the command line is the second pass of the custom mapping
            (decision of 2026-12-26: parameters.xlsx filled once); any other word, or mapping=yes
            with another run type, must be refused before anything runs.
        Source: migration plan, section 2.1 (validation/migration_plan.md); R runners run_*.R
            (one parameter file per step).
        Expected: import / elt / yelt / decision-helper accepted, mapping_done False; "import mapping=yes"
            (also "Mapping = YES") gives mapping_done True; mapping=yes with elt, an unknown option and an
            unknown run type exit with the argparse code 2.
        """
        for run_type in main.RUN_TYPES:
            options = main.parse_arguments(["in", "out", run_type])
            self.check_equal(f"{run_type}: type", options.type, run_type)
            self.check_equal(f"{run_type}: mapping_done", options.mapping_done, False)
            self.check_true(f"{run_type}: absolute input folder", options.inputs.is_absolute())
        for option in ("mapping=yes", "Mapping = YES"):
            self.check_equal(f"import {option}", main.parse_arguments(["in", "out", "import", option]).mapping_done, True)
        for label, arguments in (("mapping=yes with elt", ["in", "out", "elt", "mapping=yes"]),
                                 ("unknown option", ["in", "out", "import", "mapping=no"]),
                                 ("unknown run type", ["in", "out", "full"])):
            with self.assertRaises(SystemExit) as stop:
                main.parse_arguments(arguments)
            self.check_equal(f"refused: {label}", stop.exception.code, 2)
        self.check_equal("run types of main.py and of the orchestration", main.RUN_TYPES, orchestration.RUN_TYPES)

    def test_run_folder_and_input_errors(self):
        """[APP-002] A run writes its dated folder, run.log and input_checks.csv, and stops on input errors

        Purpose: every run, even a failed one, must leave a trace the entity can send for support:
            the log and the list of problems, in a new folder that never overwrites a previous run.
        Source: R runners (hl_create_output, hl_start_log: dated folder and log); migration plan,
            section 2.4.
        Expected: missing input folder and missing parameters.xlsx give exit code 1 with the checks
            CHK-INPUT-FOLDER and CHK-PARAMETERS-FILE in input_checks.csv; the run folder is named
            <type>_<YYYYmmdd_HHMMSS> and holds logs/run.log.
        """
        cases = (("missing input folder", self.root / "nowhere", "CHK-INPUT-FOLDER"),
                 ("missing parameters.xlsx", self.root, "CHK-PARAMETERS-FILE"))
        for label, inputs, code in cases:
            run_dir = self.outputs / label.replace(" ", "_")
            exit_code = orchestration.run(inputs, self.outputs, "elt", run_dir=run_dir)
            self.check_equal(f"{label}: exit code", exit_code, orchestration.EXIT_INPUT_ERRORS)
            self.check_equal(f"{label}: checks", [row["code"] for row in read_checks(run_dir)], [code])
            self.check_true(f"{label}: run.log written", (run_dir / RUN_LOG_FILE).is_file())
        name = orchestration.resolve_run_dir(self.outputs, "decision-helper", datetime(2027, 1, 15, 9, 5, 7)).name
        self.check_equal("run folder name", name, "decision_helper_20270115_090507")

    def test_packages(self):
        """[APP-003] The packages of requirements.txt are the ones main.py checks and installs

        Purpose: a package missing from the PC of an entity must be installed at the first run, from
            the packages folder without internet when it is there.
        Source: R runner headless/common.R (hl_load_packages); main.py of the multiline tool.
        Expected: requirements.txt names exactly the packages of REQUIRED_PACKAGES; none is missing in
            the test environment; the install command uses --no-index and the packages folder when it
            holds wheels, the internet otherwise; the folder of the tool is the folder of main.py.
        """
        names = [line.split(">=")[0].strip() for line in (paths.TOOL_DIR / "requirements.txt").read_text().splitlines()
                 if line.strip() and not line.startswith("#")]
        self.check_equal("requirements.txt", sorted(names), sorted(main.REQUIRED_PACKAGES))
        self.check_equal("missing packages", main.missing_packages(), [])
        offline = main.install_command([Path("numpy-2.0-cp312-cp312-win_amd64.whl")])
        self.check_true("offline: --no-index", "--no-index" in offline and str(main.OFFLINE_PACKAGES_DIR) in offline)
        self.check_true("online: no --no-index", "--no-index" not in main.install_command([]))
        self.check_equal("tool folder", main.PROJECT_DIR, paths.TOOL_DIR)

    def test_unexpected_error(self):
        """[APP-004] An unexpected error ends the run with exit code 2 and its traceback in run.log

        Purpose: a crash must never leave the entity with a bare Python traceback and no log: the
            console says where the detail is, run.log holds the traceback.
        Source: R tool behaviour (stop() inside a Shiny observer: message lost); migration plan,
            principle "no obscure crash".
        Expected: a step raising an error returns 2; run.log holds the traceback with the error text;
            input_checks.csv is still written.
        """
        def failing_step(settings, run_dir, log, mapping_done):
            raise RuntimeError("boom in the step")

        run_dir = self.outputs / "crash"
        with mock.patch.dict(orchestration.STEPS, {"elt": failing_step}):
            exit_code = orchestration.run(self.inputs, self.outputs, "elt", run_dir=run_dir)
        log_text = (run_dir / RUN_LOG_FILE).read_text(encoding="utf-8")
        self.check_equal("exit code", exit_code, orchestration.EXIT_RUN_ERROR)
        self.check_true("traceback in run.log", "Traceback" in log_text and "boom in the step" in log_text)
        self.check_true("input_checks.csv written", (run_dir / CHECKS_FILE).is_file())

    def test_run_folder_never_overwritten(self):
        """[APP-005] Two runs started in the same second get two folders

        Purpose: a run must never write into the folder of a previous run (two runs launched by a
            script in the same second).
        Source: R runner hl_create_output (dated folder, one per run).
        Expected: the second folder gets the suffix _2, the third _3.
        """
        now = datetime(2027, 1, 15, 9, 5, 7)
        first = orchestration.resolve_run_dir(self.outputs, "import", now)
        first.mkdir(parents=True)
        second = orchestration.resolve_run_dir(self.outputs, "import", now)
        second.mkdir()
        third = orchestration.resolve_run_dir(self.outputs, "import", now)
        self.check_equal("second folder", second.name, f"{first.name}_2")
        self.check_equal("third folder", third.name, f"{first.name}_3")

    def test_step_not_available(self):
        """[APP-006] A run type not migrated yet stops with exit code 3 and says which phase brings it

        Purpose: during the migration, a run type that is not there yet must say so plainly; a step,
            once there, receives the checked parameters, its run folder and mapping=yes.
        Source: migration plan, section 6 (phases).
        Expected: import returns 3 with RUN-NOT-AVAILABLE naming phase 2 while its step is missing;
            a step put in place receives the settings read from parameters.xlsx (entity AXA_GIE, o-files
            folder resolved from the input folder), mapping_done True for "import mapping=yes", and its exit
            code is returned.
        """
        run_dir = self.outputs / "not_available"
        with mock.patch.dict(orchestration.STEPS, {"import": None}):
            exit_code = orchestration.run(self.inputs, self.outputs, "import", run_dir=run_dir)
        checks = read_checks(run_dir)
        self.check_equal("exit code", exit_code, orchestration.EXIT_NOT_AVAILABLE)
        self.check_equal("check", [row["code"] for row in checks], ["RUN-NOT-AVAILABLE"])
        self.check_true("phase named", "phase 2" in checks[0]["message"], checks[0]["message"])

        received = {}

        def step(settings, run_dir, log, mapping_done):
            received.update(settings=settings, run_dir=run_dir, mapping_done=mapping_done)
            return orchestration.EXIT_DONE

        run_dir = self.outputs / "pass2"
        with mock.patch.dict(orchestration.STEPS, {"import": step}):
            exit_code = orchestration.run(self.inputs, self.outputs, "import", mapping_done=True, run_dir=run_dir)
        self.check_equal("exit code of the step", exit_code, orchestration.EXIT_DONE)
        self.check_equal("mapping_done received", received["mapping_done"], True)
        self.check_equal("run folder received", received["run_dir"], run_dir)
        self.check_equal("entity received", received["settings"].get("General", "entity"), "AXA_GIE")
        self.check_equal("o-files folder received", received["settings"].get("Import", "ofiles_folder"),
                         (self.inputs / "ofiles").resolve())


class LogsTest(TraceableTestCase):
    def setUp(self):
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()
        super().tearDown()

    def test_console_and_run_log(self):
        """[LOG-001] The console shows the progress, run.log keeps every detail with its time

        Purpose: entities read the console, support reads run.log: the console stays short, the log
            keeps the detail (rows read, dropped and why) needed to find an input mistake.
        Source: R headless layer (hl_step on the console, hl_source sends the model messages to the
            log); user requirement "code bien commenté et printé" (2026-12-26).
        Expected: an INFO message goes to both; a DEBUG message only to run.log; a warning keeps its
            level in front on the console; run.log lines carry the time.
        """
        from tc.common.logs import close_logging, setup_logging

        console = io.StringIO()
        with mock.patch("sys.stderr", console):
            logger = setup_logging(self.folder / "run.log")
            logger.info("Reading the o-files")
            logger.debug("SITE: 1103 rows kept, 0 dropped")
            logger.warning("2 sites without coordinates")
            close_logging()
        text = console.getvalue()
        log = (self.folder / "run.log").read_text(encoding="utf-8")
        self.check_true("INFO on the console", "Reading the o-files" in text)
        self.check_true("DEBUG not on the console", "1103 rows" not in text)
        self.check_true("warning level shown", "WARNING 2 sites without coordinates" in text)
        self.check_true("DEBUG in run.log", "SITE: 1103 rows kept" in log)
        self.check_true("time in run.log", log[:4].isdigit() and log[4] == "-", log.splitlines()[0])

    def test_console_encoding(self):
        """[LOG-002] A character the console cannot show never stops the run

        Purpose: a Windows console in cp1252 cannot show every character of a site or client name;
            the message must be shown with '?' instead of raising an error.
        Source: multiline tool (SafeStreamHandler, test WIN of the multiline validation).
        Expected: a message with a Chinese name written to a cp1252 stream comes out with '?' and no
            exception.
        """
        from tc.common.logs import SafeStreamHandler

        raw = io.BytesIO()
        stream = io.TextIOWrapper(raw, encoding="cp1252")
        handler = SafeStreamHandler(stream)
        logger = get_logger("encoding_test")
        logger.addHandler(handler)
        logger.propagate = False
        try:
            logger.warning("Site 北京 without structure")
        finally:
            logger.removeHandler(handler)
        stream.flush()
        shown = raw.getvalue().decode("cp1252")
        self.check_true("shown with '?'", "Site ?? without structure" in shown, shown.strip())
        logging.getLogger("tc.encoding_test").handlers.clear()


if __name__ == "__main__":
    unittest.main()
