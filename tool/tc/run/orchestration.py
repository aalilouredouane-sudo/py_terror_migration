"""Run of one step: python main.py <inputs> <outputs> <type> [mapping=yes].

Order of a run:
    1. create the run folder <outputs>/<type>_<date> and start the run log (logs/run.log);
    2. say on the console what is run, from where, to where;
    3. check the input folder (exists, holds parameters.xlsx) and read the sheets of parameters.xlsx
       of the run type (tc/inputs/settings.py), then read and check the input files of the run type
       (tc/inputs/run_inputs.py, with referentials.xlsx): every problem is listed, the run stops before
       the step;
    4. run the step (filled phase by phase: import in phase 2 (tc/exposure/run.py), elt in phase 4 (tc/elt/run.py), yelt in phases 5 to 7 (tc/yelt/run.py: simulation in phase 5),
       decision-helper in phase 7 (tc/decision/run.py));
    5. write logs/input_checks.csv and run_info.json (read by the next runs, with inputs_snapshot/ copied
       after the settings: tc/run/run_info.py) and say how the run ended.

Exit codes (returned to the command prompt, used by scripts that chain runs):
    0  the run is complete
    1  the inputs have errors: nothing was calculated, logs/input_checks.csv lists every problem
    2  the run stopped on an unexpected error (written to logs/run.log)
    3  the step is not available yet in this version of the tool
"""

import csv
import platform
import sys
import traceback
from datetime import datetime
from pathlib import Path

from tc import __version__
from tc.common.issues import IssueLog
from tc.common.layout import CHECKS_FILE, PARAMETERS_FILE, RUN_LOG_FILE
from tc.common.logs import close_logging, log_issues, setup_logging
from tc.decision.run import run_decision_helper
from tc.elt.run import run_elt
from tc.exposure.run import run_import
from tc.yelt.run import run_yelt
from tc.inputs.referentials import ReferentialsError, default_referentials_path, read_referentials
from tc.inputs.run_inputs import load_run_inputs
from tc.inputs.settings import load_settings
from tc.run.run_info import snapshot_inputs, write_run_info

RUN_TYPES = ("import", "elt", "yelt", "decision-helper")
TOOL_DIR = Path(__file__).resolve().parents[2]          # the folder of main.py and referentials.xlsx

EXIT_DONE = 0
EXIT_INPUT_ERRORS = 1
EXIT_RUN_ERROR = 2
EXIT_NOT_AVAILABLE = 3

# Step of each run type: a function (settings, run_dir, log, mapping_done) -> exit code,
# settings being the checked parameters of the run (tc.inputs.settings.Settings).
# None: not migrated yet; the phase that brings it is given in the message.
STEPS = {
    "import": run_import,
    "elt": run_elt,
    "yelt": run_yelt,
    "decision-helper": run_decision_helper,
}
PLANNED_PHASE = {"import": 2, "elt": 4, "yelt": "5 to 7", "decision-helper": 7}


def resolve_run_dir(outputs_dir, run_type, now=None):
    """Run folder: <outputs>/<run type>_<YYYYmmdd_HHMMSS>; a suffix _2, _3... if it already exists
    (two runs started in the same second)."""
    now = now or datetime.now()
    base = Path(outputs_dir) / f"{run_type.replace('-', '_')}_{now:%Y%m%d_%H%M%S}"
    candidate, number = base, 1
    while candidate.exists():
        number += 1
        candidate = base.with_name(f"{base.name}_{number}")
    return candidate


def check_input_folder(inputs_dir, log):
    """Errors when the input folder does not exist or does not hold parameters.xlsx."""
    inputs_dir = Path(inputs_dir)
    if not inputs_dir.is_dir():
        log.error("CHK-INPUT-FOLDER", f"the input folder does not exist: {inputs_dir}", "command line",
                  hint="give the folder that holds parameters.xlsx as first argument")
        return
    if not (inputs_dir / PARAMETERS_FILE).is_file():
        log.error("CHK-PARAMETERS-FILE", f"{PARAMETERS_FILE} is missing from the input folder {inputs_dir}",
                  PARAMETERS_FILE, hint=f"copy templates/{PARAMETERS_FILE} into the input folder and fill it in")


def load_referentials(log, path=None):
    """referentials.xlsx of the tool (next to main.py); None and an error when it cannot be read."""
    path = path or default_referentials_path(TOOL_DIR)
    try:
        return read_referentials(path)
    except (ReferentialsError, OSError, ValueError) as error:
        log.error("CHK-REFERENTIALS", f"the referentials of the tool cannot be read: {error}", path.name,
                  hint="put back the referentials.xlsx delivered with the tool, next to main.py")
        return None


def write_checks(path, log):
    """logs/input_checks.csv: one row per error or warning, in the order they were found."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["severity", "code", "file", "location", "message", "hint"])
        for issue in log.issues:
            writer.writerow([issue.severity, issue.code, issue.file, issue.location, issue.message, issue.hint])


def run(inputs_dir, outputs_dir, run_type, mapping_done=False, run_dir=None):
    """Run one step and return its exit code (see the module docstring).

    run_dir: exact run folder (tests); by default a new dated folder in outputs_dir.
    """
    if run_type not in RUN_TYPES:
        raise ValueError(f"unknown run type {run_type!r}: expected one of {', '.join(RUN_TYPES)}")
    inputs_dir, outputs_dir = Path(inputs_dir), Path(outputs_dir)
    run_dir = Path(run_dir) if run_dir else resolve_run_dir(outputs_dir, run_type)
    try:
        run_dir.mkdir(parents=True, exist_ok=False)
    except OSError as error:
        print(f"ERROR   the run folder cannot be created: {run_dir} ({error})\n"
              "        check the output folder (second argument): its drive, its rights, the free disk space")
        return EXIT_RUN_ERROR

    logger = setup_logging(run_dir / RUN_LOG_FILE)
    log = IssueLog()
    label = f"{run_type} (second pass of the custom mapping)" if mapping_done else run_type
    code = EXIT_RUN_ERROR     # until the run says otherwise (also on Ctrl+C)
    started, settings, snapshot = datetime.now(), None, {}
    try:
        logger.info(f"TC tool {__version__} - run type: {label}")
        logger.info(f"Inputs : {inputs_dir}")
        logger.info(f"Outputs: {run_dir}")
        logger.debug(f"Python {platform.python_version()} on {platform.system()} {platform.release()}; "
                     f"command: {' '.join(sys.argv)}")

        check_input_folder(inputs_dir, log)
        settings = None if log.has_errors else load_settings(inputs_dir, run_type, log)
        if (inputs_dir / PARAMETERS_FILE).is_file():
            snapshot = snapshot_inputs(settings, inputs_dir, run_dir, log)
        if settings is not None and mapping_done and settings.get("Import", "mapping_mode") != "custom":
            log.error("CHK-MAPPING-MODE", "import mapping=yes is the second pass of the custom mapping, but the "
                      "mapping of the sites is not Custom", PARAMETERS_FILE, "sheet Import, Mapping of the sites",
                      hint="choose Custom (then run import, edit the mapping files, run import mapping=yes), "
                           "or run import without mapping=yes")
        if not log.has_errors:
            referentials = load_referentials(log)
            if referentials is not None:
                settings.referentials = referentials
                settings.files = load_run_inputs(settings, referentials, log)
        if log.has_errors:
            code = EXIT_INPUT_ERRORS
        elif STEPS[run_type] is None:
            log.error("RUN-NOT-AVAILABLE", f"the run type {run_type} is not available yet in this version "
                      f"(migration phase {PLANNED_PHASE[run_type]})", "command line")
            code = EXIT_NOT_AVAILABLE
        else:
            code = STEPS[run_type](settings, run_dir, log, mapping_done)
    except Exception:     # noqa: BLE001 - every unexpected error ends in run.log with its traceback
        logger.debug(traceback.format_exc())
        logger.error("Unexpected error: the run stopped. The detail is at the end of "
                     f"{run_dir / RUN_LOG_FILE}")
        code = EXIT_RUN_ERROR
    finally:
        log_issues(logger, "Check", log)
        write_checks(run_dir / CHECKS_FILE, log)
        write_run_info(run_dir, run_type, settings, code, started, __version__, mapping_done, snapshot)
        endings = {
            EXIT_DONE: "Run complete.",
            EXIT_INPUT_ERRORS: f"Run stopped: {len(log.errors)} input error(s), nothing was calculated. "
                               f"Every problem is listed in {run_dir / CHECKS_FILE}",
            EXIT_RUN_ERROR: "Run stopped on an unexpected error.",
            EXIT_NOT_AVAILABLE: "Run stopped: step not available.",
        }
        logger.info(endings[code])
        close_logging()
    return code
