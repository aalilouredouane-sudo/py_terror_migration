"""Shared helpers of the ELT tests (no test here): the ELT cases of the frozen R reference, the import runs of the tool
they start from, the ELT runs of the tool and the comparison of two ELT files.

An ELT case of the R reference (cases/ELT-xx) ran R on a frozen exposure RData that is the RData of an import case
(same md5): exposure_te = IMP-01, exposure_cf_gas = IMP-02, exposure_cf_industrial = IMP-03 (also IMP-02's), and
ELT-20 the import IMP-14 (custom mapping, two passes). The tool starts from its own import run of the same import case
(IMP-016: the same exposure as R), as an entity does.
"""

import atexit
import csv
import json
import shutil
import tempfile
from pathlib import Path

from build_r_reference import CASES_DIR
from tc.common.layout import CHECKS_FILE, CUSTOM_MAPPING_DIR, PARAMETERS_FILE, RUN_INFO_FILE
from tc.inputs.parameters import build_parameters_workbook
from tc.run import orchestration
from tests.test_r_reference_import import import_cases, parameters_of

IMPORT_OF = {"exposure_te": "IMP-01", "exposure_cf_gas": "IMP-02", "exposure_cf_industrial": "IMP-03"}
RELATIVE_TOLERANCE = 1e-9
ABSOLUTE_TOLERANCE = 0.01          # an amount (NIV, losses): 0.01 EUR
COORDINATES = ("LAT", "LON", "TNT")

_ROOT = None
_IMPORTS = {}


def _root():
    global _ROOT
    if _ROOT is None:
        _ROOT = tempfile.TemporaryDirectory(prefix="tc_elt_tests_")
        atexit.register(_ROOT.cleanup)
    return Path(_ROOT.name)


def read_csv(path):
    with open(path, newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def elt_cases():
    """{case id: row of index.csv} of the ELT cases of the R reference."""
    return {row["id"]: row for row in read_csv(CASES_DIR / "index.csv") if row["step"] == "elt"}


def r_settings(case):
    """{R setting: value} of an R case (params_headless.csv)."""
    return {row["PARAMETER"]: row["VALUE"] for row in read_csv(CASES_DIR / case / "params_headless.csv")}


def r_run_folder(case):
    """The run folder of an R case; None when R stopped before creating it (the parameter checks)."""
    folders = sorted(path for path in (CASES_DIR / case / "headless").iterdir() if path.is_dir())
    return folders[-1] if folders else None


def r_area_folder(case):
    """The copy of the area folder of an R case in the reference (Inputs/Areas/Areas_Central/<folder>); the folder
    of its parameters when R stopped before copying it."""
    folder = Path(r_settings(case)["area_folder"])
    run = r_run_folder(case)
    copy = run / "Inputs" / "Areas" / "Areas_Central" / folder.name if run is not None else None
    return copy if copy is not None and copy.is_dir() else folder


def r_exposure_folder(case):
    """The copy of the exposure RData of an R case in the reference (Inputs/Exposures)."""
    return r_run_folder(case) / "Inputs" / "Exposures"


def r_elt_files(case):
    """{file name: path} of the ELTs written by an R case."""
    folder = r_run_folder(case) / "ELT" / "ELT_Central"
    return {path.name: path for path in sorted(folder.glob("*.csv"))} if folder.is_dir() else {}


def import_case_of(case):
    """The import case whose exposure an ELT case of R used."""
    folder = Path(r_settings(case)["mapped_exposure_folder"])
    if folder.name in IMPORT_OF:
        return IMPORT_OF[folder.name]
    return folder.parts[folder.parts.index("headless") - 1]          # an import case of the campaigns (ELT-20)


def python_import(import_case):
    """The import run of the tool for an import case of the R reference (cached for the process): the folder of the
    run the ELT reads (the second pass for a custom mapping)."""
    if import_case in _IMPORTS:
        return _IMPORTS[import_case]
    settings = dict(import_cases())[import_case]
    root = _root() / import_case
    inputs = root / "inputs"
    inputs.mkdir(parents=True)
    build_parameters_workbook(inputs / PARAMETERS_FILE, values=parameters_of(settings))
    outputs = root / "outputs"
    edited = settings.get("mapping_folder", "")
    if settings.get("mapping_mode") == "custom" and edited:
        first = outputs / "import_1_first"
        code = orchestration.run(inputs, outputs, "import", run_dir=first)
        if code != orchestration.EXIT_DONE:
            raise RuntimeError(f"import {import_case} (first pass) ended with {code}")
        for path in Path(edited).glob("*.csv"):
            shutil.copyfile(path, first / CUSTOM_MAPPING_DIR / path.name)
        run_dir = outputs / "import_2_second"
        code = orchestration.run(inputs, outputs, "import", mapping_done=True, run_dir=run_dir)
    else:
        run_dir = outputs / "import_1"
        code = orchestration.run(inputs, outputs, "import", run_dir=run_dir)
    if code != orchestration.EXIT_DONE:
        raise RuntimeError(f"import {import_case} ended with {code}")
    _IMPORTS[import_case] = run_dir
    return run_dir


def elt_values(settings, import_run, area_folder, **overrides):
    """{sheet: {key: value}} of parameters.xlsx for the R settings of an ELT case, reading the import run of the tool
    and the area folder given."""
    settings = dict(settings, mapped_exposure_folder=str(import_run), area_folder=str(area_folder))
    values = parameters_of(settings)
    for key, value in overrides.items():
        sheet = "General" if key in ("entity", "currency", "peril", "conflagration_type") else "ELT"
        values.setdefault(sheet, {})[key] = value
    return values


def run_elt(values, folder, name="elt"):
    """An ELT run of the tool with these parameters: (exit code, run folder, run_info, input checks rows)."""
    inputs = Path(folder) / f"{name}_inputs"
    inputs.mkdir(parents=True, exist_ok=True)
    build_parameters_workbook(inputs / PARAMETERS_FILE, values=values)
    run_dir = Path(folder) / f"{name}_run"
    code = orchestration.run(inputs, Path(folder), "elt", run_dir=run_dir)
    info = json.loads((run_dir / RUN_INFO_FILE).read_text(encoding="utf-8"))
    checks = read_csv(run_dir / CHECKS_FILE) if (run_dir / CHECKS_FILE).is_file() else []
    return code, run_dir, info, checks


def run_case(case, folder, **overrides):
    """The ELT case of the R reference run by the tool (its import run, R's copy of the area folder)."""
    import_run = python_import(import_case_of(case))
    return run_elt(elt_values(r_settings(case), import_run, r_area_folder(case), **overrides), folder, case)


def read_elt(path):
    """(header, rows as lists of texts, lines) of an ELT file."""
    text = Path(path).read_text(encoding="utf-8")
    rows = list(csv.reader(text.splitlines()))
    return rows[0], rows[1:], text.splitlines()


def compare_elt(ours, theirs):
    """An ELT of the tool against R's: {"columns": same header, "rows": (ours, R's), "beyond": [(line, column, ours,
    R's)] beyond the tolerance (first 5), "count_beyond", "inexact": numbers within the tolerance but not written
    the same, "largest": largest relative gap among them, "values", "lines_differ": lines not written the same}.

    Tolerance: the same text; or numbers within relative 1e-9; or, for an amount (not LAT, LON, TNT), within 0.01."""
    header, rows, lines = read_elt(ours)
    r_header, r_rows, r_lines = read_elt(theirs)
    result = {"columns": header == r_header, "rows": (len(rows), len(r_rows)), "beyond": [], "count_beyond": 0,
              "inexact": 0, "largest": 0.0, "values": 0,
              "lines_differ": sum(a != b for a, b in zip(lines, r_lines)) + abs(len(lines) - len(r_lines))}
    if header != r_header or len(rows) != len(r_rows):
        return result
    for line, (row, r_row) in enumerate(zip(rows, r_rows), start=2):
        for column, ours_text, r_text in zip(header, row, r_row):
            result["values"] += 1
            if ours_text == r_text:
                continue
            try:
                value, r_value = float(ours_text), float(r_text)
            except ValueError:
                value = r_value = None
            if value is not None:
                gap, scale = abs(value - r_value), max(abs(value), abs(r_value))
                if gap <= RELATIVE_TOLERANCE * scale or (column not in COORDINATES and gap <= ABSOLUTE_TOLERANCE):
                    result["inexact"] += 1
                    result["largest"] = max(result["largest"], gap / scale if scale else 0.0)
                    continue
            result["count_beyond"] += 1
            if len(result["beyond"]) < 5:
                result["beyond"].append((line, column, ours_text, r_text))
    return result
