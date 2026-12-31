"""Run folders written for the tests of the inputs and of the chaining: an import or ELT run as the steps leave it.

These folders hold the run_info.json the steps write (tc/run/run_info.py), with the outputs the next runs read, and
an empty file for each ELT it records (CHK-CHAIN-FILE), not the exposure nor the ELTs: a test of the inputs that
starts a run on them replaces its step with completed_step (the inputs are read and checked before the step).
"""

from datetime import datetime
from pathlib import Path

from tc import __version__
from tc.run.run_info import write_run_info

MAPPED_LOB = "Property_AXA_GIE#PROPERTY_PER#GE_83000#AGENT"         # Clymene LoB of MAPPING_OK (test_areas)
IDENTITY = {"entity": "AXA_GIE", "peril": "Terrorism", "conflagration_type": None, "currency": "EUR"}


class _Settings:
    """What write_run_info reads of the settings: the sheet General and the outputs of the step."""

    def __init__(self, identity, outputs):
        self.identity, self.outputs = identity, outputs

    def get(self, sheet, key):
        return self.identity.get(key)


def write_run(folder, run_type, outputs=None, exit_code=0, identity=None, snapshot=None, version=__version__):
    """A run folder with its run_info.json; returns the folder."""
    folder.mkdir(parents=True, exist_ok=True)
    settings = _Settings({**IDENTITY, **(identity or {})}, outputs or {})
    write_run_info(folder, run_type, settings, exit_code, datetime(2027, 1, 15, 9, 0, 0), version,
                   snapshot=snapshot)
    for area in (outputs or {}).get("areas", {}).values():
        path = Path(area["file"])        # absolute: the files of another run (R's ELTs), left as they are
        if not path.is_absolute() and not (folder / path).exists():
            (folder / path).parent.mkdir(parents=True, exist_ok=True)
            (folder / path).touch()
    return folder


def elt_outputs(areas=("Geneva", "Zurich"), lobs=(MAPPED_LOB,), largest_tnt=25000.0):
    """outputs of an ELT run: one ELT per area with its LoB columns and its largest TNT (kg)."""
    return {"areas": {area: {"file": f"elt/{area}.csv", "lobs": list(lobs), "largest_tnt": largest_tnt}
                      for area in areas}}


def write_elt_run(folder, **outputs):
    return write_run(folder, "elt", elt_outputs(**outputs))


def write_import_run(folder):
    return write_run(folder, "import")


def completed_step(settings, run_dir, log, mapping_done=False):
    """A step that completes without computing anything (for orchestration.STEPS in the tests of the inputs)."""
    return 0
