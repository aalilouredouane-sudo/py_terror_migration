"""What a run leaves for the runs that read it: run_info.json and inputs_snapshot/.

run_info.json (written at the end of every run, whatever its end):

    tool_version, run_type, second_pass (import mapping=yes), started, finished, exit_code
    status          completed (exit 0), input_errors (1), failed (2), not_available (3)
    identity        entity, peril, conflagration_type, currency of parameters.xlsx (None when not read)
    snapshot        {"<sheet>.<key>": folder or file of inputs_snapshot/ holding the copy of that input}
    outputs         what the step wrote for the next runs (filled by the step in settings.outputs):
                    import: waiting_for_mapping (custom mapping: the second pass is needed); exposure
                            {folder, sites, tiv, niv}; first_pass_run (second pass: the first pass used);
                            industrial_sites {folder, areas, selected} (industrial site failure); reports
                            (the files written in import_reports/)
                    elt: areas {area: {file, lobs, largest_tnt}} (file relative to the run folder)

inputs_snapshot/ holds parameters.xlsx and a copy of the small inputs of the run (files of the folders and
files given in parameters.xlsx, not their subfolders): area, hazard and supplementation folders, mapping and
weights files. The o-files, the Notus cube and the previous run folders are not copied (several gigabytes,
or already kept in their own run). A run reads its inputs from where parameters.xlsx points; the next runs
read the copy (e.g. the YELT takes the areas of the ELT run when its area folder is empty).
"""

import json
import shutil
from datetime import datetime
from pathlib import Path

from tc.common.layout import PARAMETERS_FILE, RUN_INFO_FILE, SNAPSHOT_DIR
from tc.inputs.parameters import GENERAL_SHEET, SHEET_SPECS

STATUSES = {0: "completed", 1: "input_errors", 2: "failed", 3: "not_available"}
COMPLETED = STATUSES[0]
IDENTITY_KEYS = ("entity", "peril", "conflagration_type", "currency")
# Inputs not copied: several gigabytes (o-files, Notus cube) or a previous run folder (kept as it is).
NOT_COPIED = {("Import", "ofiles_folder"), ("Import", "notus_folder"), ("ELT", "import_run"), ("YELT", "elt_run")}


def snapshot_key(sheet, key):
    return f"{sheet}.{key}"


def snapshot_inputs(settings, inputs_dir, run_dir, log):
    """Copy parameters.xlsx and the small inputs of the run into inputs_snapshot/; {snapshot key: relative
    path}. A copy that fails is a warning (CHK-SNAPSHOT): the run goes on, the next runs cannot use it."""
    target = Path(run_dir) / SNAPSHOT_DIR
    target.mkdir(exist_ok=True)
    copied = {}
    try:
        shutil.copy2(Path(inputs_dir) / PARAMETERS_FILE, target / PARAMETERS_FILE)
    except OSError as error:
        log.warning("CHK-SNAPSHOT", f"parameters.xlsx not copied to {SNAPSHOT_DIR}: {error}", PARAMETERS_FILE)
    if settings is None:
        return copied
    for sheet, values in settings.values.items():
        for spec in SHEET_SPECS.get(sheet, ()):
            source = values.get(spec.key)
            if spec.kind not in ("folder", "file") or source is None or (sheet, spec.key) in NOT_COPIED:
                continue
            destination = target / sheet / spec.key
            try:
                destination.mkdir(parents=True, exist_ok=True)
                files = [source] if spec.kind == "file" else [path for path in Path(source).iterdir() if path.is_file()]
                for path in files:
                    shutil.copy2(path, destination / path.name)
            except OSError as error:
                log.warning("CHK-SNAPSHOT", f"{spec.label} not copied to {SNAPSHOT_DIR}: {error}", PARAMETERS_FILE,
                            f"sheet {sheet}, {spec.label}", hint="the next runs cannot use the copy of this input")
                continue
            relative = destination.relative_to(run_dir)
            copied[snapshot_key(sheet, spec.key)] = str(
                (relative / Path(source).name).as_posix() if spec.kind == "file" else relative.as_posix())
    return copied


def write_run_info(run_dir, run_type, settings, exit_code, started, version, second_pass=False, snapshot=None):
    """Write run_info.json of the run folder (see the module docstring)."""
    identity = {key: (settings.get(GENERAL_SHEET, key) if settings is not None else None) for key in IDENTITY_KEYS}
    info = {
        "tool_version": version,
        "run_type": run_type,
        "second_pass": second_pass,
        "started": started.isoformat(timespec="seconds"),
        "finished": datetime.now().isoformat(timespec="seconds"),
        "exit_code": exit_code,
        "status": STATUSES.get(exit_code, "failed"),
        "identity": identity,
        "snapshot": snapshot or {},
        "outputs": dict(getattr(settings, "outputs", {}) or {}),
    }
    with open(Path(run_dir) / RUN_INFO_FILE, "w", encoding="utf-8") as handle:
        json.dump(info, handle, indent=2, default=str)
    return info
