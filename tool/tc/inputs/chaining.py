"""Chaining of the runs: an ELT run reads an import run, a YELT run reads an ELT run.

The run read is checked from its run_info.json (tc/run/run_info.py): only the run folders written by this
tool are read (decision of 2026-12-27: no folder of the R tool). R reads the previous step from RData files
and ELT file names, without checking that they belong together: an ELT of another peril or entity is
simulated without message, and the entity, peril, currency and area are cut out of the ELT file name on "_"
(YELT-26: the entity AXA_GIE gives the area "EUR").

Checks (every problem is added to the IssueLog):

    CHK-CHAIN-RUN       the folder is not a run folder of the tool (no run_info.json, unreadable), or a run of
                        another type (e.g. a YELT run given as ELT run)
    CHK-CHAIN-STATUS    the run read did not complete (input errors, unexpected error, step not available), or
                        the import waits for the second pass of the custom mapping
    CHK-CHAIN-MATCH     entity, peril, conflagration type or currency differ from parameters.xlsx
    CHK-CHAIN-VERSION   the run read was made by another version of the tool (warning)
    CHK-CHAIN-AREAS     the YELT area folder is empty and the ELT run has no copy of its area folder
    CHK-CHAIN-AREA      an area allocated in the YELT has no ELT in the ELT run (R stops: YELT-18)
    CHK-CHAIN-FILE      the ELT file of an allocated area, recorded by the ELT run, is not in its folder (moved or
                        deleted after the run)
    CHK-CHAIN-LOBS      the ELTs of the allocated areas do not have the same LoB columns (R stops: YELT-20)
    CHK-CHAIN-TNT       the largest charge of a severity type is above the largest TNT of the ELT of an area it
                        is allocated to (R stops "column(s) not found: NA": YELT-17)
    CHK-CHAIN-LOB       a LoB of the supplementation has the name of a LoB of the ELTs (their losses would be
                        added under one name)
"""

import json
from pathlib import Path

from tc import __version__
from tc.common.layout import PARAMETERS_FILE, RUN_INFO_FILE
from tc.inputs.parameters import GENERAL_SHEET
from tc.run.run_info import COMPLETED, IDENTITY_KEYS, snapshot_key

QUOTED = 5


def _shown(values):
    values = [str(value) for value in values]
    more = f" and {len(values) - QUOTED} more" if len(values) > QUOTED else ""
    return ", ".join(values[:QUOTED]) + more


def read_run_info(folder):
    """run_info.json of a run folder. Raises OSError / ValueError."""
    with open(Path(folder) / RUN_INFO_FILE, encoding="utf-8") as handle:
        info = json.load(handle)
    if not isinstance(info, dict) or "run_type" not in info:
        raise ValueError(f"{RUN_INFO_FILE} does not describe a run")
    return info


def check_previous_run(settings, sheet, key, expected_type, log):
    """The run folder given in parameters.xlsx (sheet, key) checked as a run of expected_type that belongs to
    this run; its run_info, or None when it cannot be used."""
    folder = settings.get(sheet, key)
    if folder is None:
        return None
    where = f"sheet {sheet}, {key.replace('_', ' ')}"
    try:
        info = read_run_info(folder)
    except FileNotFoundError:
        log.error("CHK-CHAIN-RUN", f"{folder} is not a run folder of the tool (no {RUN_INFO_FILE})", PARAMETERS_FILE,
                  where, hint=f"give the folder {expected_type}_<date> written by the {expected_type} run of this "
                              "tool (the folders of the R tool are not read)")
        return None
    except (OSError, ValueError) as error:
        log.error("CHK-CHAIN-RUN", f"{RUN_INFO_FILE} of {folder} cannot be read: {error}", PARAMETERS_FILE, where,
                  hint=f"run the {expected_type} step again")
        return None
    if info["run_type"] != expected_type:
        log.error("CHK-CHAIN-RUN", f"{folder} is a {info['run_type']} run, not a {expected_type} run", PARAMETERS_FILE,
                  where, hint=f"give the folder {expected_type}_<date> of the {expected_type} run")
        return None
    ok = True
    if info.get("status") != COMPLETED:
        log.error("CHK-CHAIN-STATUS", f"the {expected_type} run {Path(folder).name} did not complete (status "
                  f"{info.get('status')})", PARAMETERS_FILE, where,
                  hint=f"see logs/input_checks.csv and logs/run.log of that run, run it again, give its new folder")
        ok = False
    elif (info.get("outputs") or {}).get("waiting_for_mapping"):
        log.error("CHK-CHAIN-STATUS", f"the import run {Path(folder).name} waits for the second pass of the custom "
                  "mapping", PARAMETERS_FILE, where,
                  hint="edit its custom_mapping files and run import mapping=yes, then give the folder of that run")
        ok = False
    identity = info.get("identity") or {}
    different = [f"{name} {identity.get(name)!r} instead of {settings.get(GENERAL_SHEET, name)!r}"
                 for name in IDENTITY_KEYS if identity.get(name) != settings.get(GENERAL_SHEET, name)]
    if different:
        log.error("CHK-CHAIN-MATCH", f"the {expected_type} run {Path(folder).name} was made with "
                  f"{', '.join(different)}", PARAMETERS_FILE, where,
                  hint="give a run of the same entity, peril and currency, or correct the sheet General")
        ok = False
    if info.get("tool_version") != __version__:
        log.warning("CHK-CHAIN-VERSION", f"the {expected_type} run {Path(folder).name} was made by version "
                    f"{info.get('tool_version')} of the tool, this is version {__version__}", PARAMETERS_FILE, where,
                    hint=f"run the {expected_type} step again with this version if its method changed")
    return info if ok else None


def snapshot_folder(info, run_folder, sheet, key):
    """The copy of an input of a previous run (inputs_snapshot/), None if the run has none."""
    relative = (info.get("snapshot") or {}).get(snapshot_key(sheet, key))
    return None if relative is None else Path(run_folder) / relative


def elt_areas(info):
    """{area: {"file", "lobs", "largest_tnt"}} of an ELT run."""
    return (info.get("outputs") or {}).get("areas") or {}


def elt_lobs(info):
    """LoB columns of the ELTs of an ELT run, in the order of the areas and of their columns."""
    lobs = []
    for area in elt_areas(info).values():
        lobs += [lob for lob in area.get("lobs", ()) if lob not in lobs]
    return lobs


def check_elt_areas(info, allocation, hazard, log, elt_run_name):
    """Every allocated area has an ELT (YELT-18), the ELTs of the allocated areas have the same LoB columns
    (YELT-20); no severity type allocated to an area reaches beyond the largest TNT of its ELT (YELT-17)."""
    areas = elt_areas(info)
    missing = [area for area in allocation.allocated_areas() if area not in areas]
    if missing:
        log.error("CHK-CHAIN-AREA", f"{len(missing)} allocated area(s) without ELT in the ELT run {elt_run_name}: "
                  f"{_shown(missing)} (R stops: YELT-18)", allocation.file.name,
                  hint=f"ELTs of the run: {_shown(areas) or 'none'}; run the ELT with these areas, or give them a "
                       "weight of 0")
    allocated = [area for area in allocation.allocated_areas() if area in areas]
    lob_sets = {area: list(areas[area].get("lobs") or ()) for area in allocated}
    if allocated and any(set(lobs) != set(lob_sets[allocated[0]]) for lobs in lob_sets.values()):
        first = allocated[0]
        other = next(area for area in allocated if set(lob_sets[area]) != set(lob_sets[first]))
        differ = sorted(set(lob_sets[first]) ^ set(lob_sets[other]))
        log.error("CHK-CHAIN-LOBS", f"the ELTs of {first} and {other} do not have the same LoB columns ("
                  f"{_shown(differ)} in one of them only) (R stops: YELT-20)", allocation.file.name,
                  hint="the ELTs of the areas of a YELT come from one ELT run of the tool; run the ELT again "
                       "with every area")
    if hazard is None:
        return
    too_large = {}
    for run_id in allocation.run_ids:
        for entries in allocation.zones(run_id).values():
            for area, severity_type, _ in entries:
                severity = hazard.severities.get(severity_type)
                largest_tnt = (areas.get(area) or {}).get("largest_tnt")
                if severity is not None and largest_tnt is not None and severity.largest_charge > largest_tnt:
                    too_large[(area, severity_type)] = (severity.largest_charge, largest_tnt)
    for (area, severity_type), (charge, largest_tnt) in sorted(too_large.items()):
        log.error("CHK-CHAIN-TNT", f"the largest charge {charge:g} kg of {severity_type} is above the largest TNT "
                  f"{largest_tnt:g} kg of the ELT of {area} (R stops \"column(s) not found: NA\": YELT-17)",
                  allocation.file.name, f"area {area}",
                  hint="lower the cap of the severity file, or run the ELT of this area with larger charges")


def check_elt_files(info, allocation, elt_run, log):
    """The ELT file of every allocated area is still in the ELT run folder."""
    areas = elt_areas(info)
    missing = [area for area in allocation.allocated_areas()
               if area in areas and not (Path(elt_run) / areas[area]["file"]).is_file()]
    if missing:
        log.error("CHK-CHAIN-FILE", f"the ELT file of {len(missing)} allocated area(s) is not in the ELT run "
                  f"{Path(elt_run).name}: {_shown(areas[area]['file'] for area in missing)}", allocation.file.name,
                  hint="the ELT files must stay in the ELT run folder as the run wrote them; run the ELT again")


def check_supplementation_names(supplementation, elt_lob_names, log):
    """A LoB of the supplementation must not have the name of a LoB of the ELTs."""
    same = [lob for lob in supplementation.lobs if lob in set(elt_lob_names)]
    if same:
        log.error("CHK-CHAIN-LOB", f"LoB(s) of the supplementation with the name of a LoB of the ELTs: {_shown(same)}",
                  supplementation.folder.name, hint="rename the supplemented LoBs (e.g. Supp_<name>)")
