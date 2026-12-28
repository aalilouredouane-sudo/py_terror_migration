"""Folders of the repository and of the R reference, for the validation scripts and tests.

    tool/          the tool (package tc, main.py)
    templates/     the input templates
    validation/    this folder: tests (tests/), comparisons with the R tool (parity/), inventory of
                   the R tool (inventory/), documentation (docs/)

Outside the repository, in the work folder (the folder that holds the repository):
    r_terror_shiny_cancellation/     the R tool without interface: the R reference
                                     (tag headless-v1.0-evidence, model code unchanged since)
    o_r_terrorism_shiny_deletion/    its test inputs (inputs/) and its test campaigns
                                     (outputs/test_campaigns/: R outputs of the 145 test cases)
    o_py_terror_migration/           outputs of this validation (test reports, R references,
                                     parity reports, evidence packages)

R 3.5.2 is needed for the R reference runs (a later R gives different results). Its Rscript is
taken from the environment variable TC_RSCRIPT, else from the usual install folders below.
TC_R_LIBS (library folder of the packages of the R tool) and TC_PANDOC (folder of pandoc, for the
html maps) are optional.

LibreOffice recalculates the check formulas of the generated workbooks in the tests (Excel
cannot be driven from a test). Its soffice is taken from TC_SOFFICE, else from the usual
install folders below.

Importing this module puts the tool and every validation folder on sys.path, so that a script
of any validation folder imports tc and the other validation scripts by their name.
A script of a validation sub-folder starts with:

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from paths import ...
"""

import os
import sys
from pathlib import Path

VALIDATION_DIR = Path(__file__).resolve().parent
REPO_DIR = VALIDATION_DIR.parent
TOOL_DIR = REPO_DIR / "tool"
TEMPLATES_DIR = REPO_DIR / "templates"
TESTS_DIR = VALIDATION_DIR / "tests"
TEST_DATA_DIR = TESTS_DIR / "data"
DOCS_DIR = VALIDATION_DIR / "docs"
PARITY_DIR = VALIDATION_DIR / "parity"
INVENTORY_DIR = VALIDATION_DIR / "inventory"

WORK_DIR = REPO_DIR.parent
OUTPUT_ROOT = WORK_DIR / f"o_{REPO_DIR.name}"                    # outputs of the validation
R_REFERENCE_DIR = OUTPUT_ROOT / "r_reference"                     # R reference runs and dumps

R_TOOL_DIR = WORK_DIR / "r_terror_shiny_cancellation"
R_REFERENCE_TAG = "headless-v1.0-evidence"
R_TEST_ROOT = WORK_DIR / "o_r_terrorism_shiny_deletion"
R_TEST_INPUTS = R_TEST_ROOT / "inputs"
R_TEST_CAMPAIGNS = R_TEST_ROOT / "outputs" / "test_campaigns"
# Real o-files of one entity for the parity and the benchmark of the import on real volumes (BEN-001). Default:
# the Clymene extract of CHE (2.4 GB, 6.2 million sites), the only one available so far; TC_BENCHMARK_OFILES gives
# the folder of another entity (to run on the heaviest ones). The tests that need it are skipped when it is absent.
BENCHMARK_OFILES = Path(os.environ.get("TC_BENCHMARK_OFILES", WORK_DIR.parent / "tc" / "inputs" / "che" / "ofiles"))
# Campaigns of the R test cases kept as reference, latest first: a case is taken from the first
# campaign that ran it (the other campaigns of the same day are superseded).
R_REFERENCE_CAMPAIGNS = ("final_20261226", "elt20_20261226", "elt09_20261226", "night_20261226")

R_VERSION_REQUIRED = "3.5"
_RSCRIPT_CANDIDATES = (
    r"C:\Program Files\R\R-3.5.2\bin\Rscript.exe",
    "/Library/Frameworks/R.framework/Versions/3.5/Resources/bin/Rscript",
    "/opt/R/3.5.2/bin/Rscript",
)


def rscript():
    """Path of the Rscript of R 3.5.2 (TC_RSCRIPT, else the first usual install folder found), or None."""
    configured = os.environ.get("TC_RSCRIPT")
    if configured:
        return Path(configured)
    for candidate in _RSCRIPT_CANDIDATES:
        if Path(candidate).is_file():
            return Path(candidate)
    return None


_SOFFICE_CANDIDATES = (
    r"C:\Program Files\LibreOffice\program\soffice.exe",
    "/Applications/LibreOffice.app/Contents/MacOS/soffice",
    "/usr/bin/soffice",
)


def soffice():
    """Path of LibreOffice's soffice (TC_SOFFICE, else the first usual install folder found), or None."""
    configured = os.environ.get("TC_SOFFICE")
    if configured:
        return Path(configured)
    for candidate in _SOFFICE_CANDIDATES:
        if Path(candidate).is_file():
            return Path(candidate)
    return None


def r_binary():
    """The R executable next to the Rscript of R 3.5.2 (the R test runner used R --vanilla --slave -f), or None."""
    script = rscript()
    if script is None:
        return None
    return script.with_name("R.exe" if script.suffix.lower() == ".exe" else "R")


def r_environment():
    """Environment of the R reference runs: R_LIBS and RSTUDIO_PANDOC when configured."""
    environment = dict(os.environ)
    defaults = {
        "TC_R_LIBS": Path(str(rscript() or "")).parent.parent / "library_dplyr1" if rscript() else None,
        "TC_PANDOC": WORK_DIR.parent / "tc" / "tools" / "pandoc" / "pandoc-3.1.11.1-arm64" / "bin",
    }
    for variable, target in (("TC_R_LIBS", "R_LIBS"), ("TC_PANDOC", "RSTUDIO_PANDOC")):
        value = os.environ.get(variable) or defaults[variable]
        if value and Path(value).is_dir():
            environment[target] = str(value)
    return environment


for _folder in (INVENTORY_DIR, PARITY_DIR, VALIDATION_DIR, TOOL_DIR):
    if str(_folder) not in sys.path:
        sys.path.insert(0, str(_folder))
