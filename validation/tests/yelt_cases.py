"""YELT runs of the tool on the cases of the R campaign (tests of phase 5): parameters.xlsx from the parameters of an
R case, and an ELT run of the tool made of the ELT files R used (run_info.json only, the files stay where they are).
"""

import csv
import subprocess
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

from paths import PARITY_DIR, R_REFERENCE_DIR, R_TOOL_DIR, r_environment, rscript
from tc.common.issues import ERROR
from tc.common.layout import CHECKS_FILE, PARAMETERS_FILE
from tc.inputs.parameters import build_parameters_workbook
from tc.run import orchestration
from tc.yelt.draws import GivenDraws
from tc.yelt.run import yelt_step
from tc.yelt.simulation import adjustment_factor
from tests.runs import write_run

ELT_BASE_COLUMNS = ("LAT", "LON", "TNT", "WEIGHT", "PROFILE", "NIV_AXA", "NIV_200", "NIV_1000", "TIV", "NIV",
                    "NIV_100", "RISKS", "RADIUS")
INDUSTRIAL_HAZARD = "conflagration_industrial"
WEIGHTING = {"0": "Equiprobable", "1": "Predefined weights"}     # R weighting 2: not offered (DEC-01)


def r_params(case):
    """Parameters of a case of the R campaign (params_headless.csv)."""
    with open(R_REFERENCE_DIR / "cases" / case / "params_headless.csv", newline="", encoding="utf-8") as handle:
        return {row["PARAMETER"]: row["VALUE"] for row in csv.DictReader(handle)}


def r_run_folder(case):
    """Output folder of the R run of a case (headless/<date>)."""
    return next((R_REFERENCE_DIR / "cases" / case / "headless").iterdir())


def identity(params):
    terrorism = params["peril"] == "Terrorism"
    general = {"entity": params["entity_name"], "peril": params["peril"], "currency": params["currency"]}
    if not terrorism:
        general["conflagration_type"] = ("Industrial site failure" if INDUSTRIAL_HAZARD in params["hazard_folder"]
                                         else "Gas leak")
    return general


def elt_run_from_r(folder, params):
    """An ELT run of the tool whose ELTs are the ELT files of the R case (absolute paths in run_info.json)."""
    areas = {}
    for path in sorted(Path(params["elt_folder"]).glob("*_ELT_*.csv")):
        with open(path, newline="", encoding="utf-8") as handle:
            reader = csv.DictReader(handle)
            columns = reader.fieldnames
            largest = max(float(row["TNT"]) for row in reader)
        areas[path.stem.split("_")[5]] = {"file": str(path), "lobs": [c for c in columns if c not in ELT_BASE_COLUMNS],
                                          "largest_tnt": largest}
    general = identity(params)
    run_identity = {"entity": general["entity"], "peril": general["peril"], "currency": general["currency"],
                    "conflagration_type": {"Gas leak": 1, "Industrial site failure": 2}.get(
                        general.get("conflagration_type"))}
    return write_run(folder, "elt", {"areas": areas}, identity=run_identity)


def yelt_inputs(root, case, params=None, **changes):
    """Input folder of a YELT run of the tool for an R case: parameters.xlsx (sheets General and YELT, the values of
    the R case, changes over them) and the ELT run made of R's ELTs."""
    params = dict(params or r_params(case), **changes)
    inputs = root / f"inputs_{case}"
    inputs.mkdir(parents=True)
    elt_run = elt_run_from_r(root / f"elt_{case}", params)
    yelt = {"elt_run": str(elt_run), "area_folder": params["area_folder"], "hazard_folder": params["hazard_folder"],
            "clymene_mapping_file": params["mapping_clymene_file"],
            "weighting": WEIGHTING.get(params.get("weighting", "0"), params.get("weighting")),
            "simulated_years": int(float(params["yelt_trials"])),
            "severity_floor": float(params.get("severity_floor") or 0),
            "loss_materiality_threshold": float(params.get("loss_materiality_threshold") or 50000),
            "pgf": float(params.get("pgf") or 0), "pea": float(params.get("pea") or 0),
            "dqr": float(params.get("dqr") or 0), "first_event_id": int(params.get("start_event_id") or 1)}
    if params.get("weight_referential_file"):
        yelt["weights_file"] = params["weight_referential_file"]
    build_parameters_workbook(inputs / PARAMETERS_FILE, values={"General": identity(params), "YELT": yelt})
    return inputs


def run_yelt_case(inputs, run_dir, draws=None):
    """(exit code, error codes) of a YELT run of the tool; draws: the source of draws of the step (default numpy)."""
    steps = {}
    if draws is not None:
        steps["yelt"] = lambda settings, folder, log, mapping_done=False: yelt_step(settings, folder, log, draws)
    with mock.patch.dict(orchestration.STEPS, steps):
        exit_code = orchestration.run(inputs, run_dir.parent, "yelt", run_dir=run_dir)
    with open(run_dir / CHECKS_FILE, newline="", encoding="utf-8") as handle:
        errors = {row["code"] for row in csv.DictReader(handle) if row["severity"] == ERROR}
    return exit_code, errors


# ------------------------------------------------------------------------- R's simulation (dump_r_yelt.R)
DUMP_COLUMNS = ("case", "peril_type", "weighting", "elt_folder", "area_folder", "hazard_folder", "weights_file",
                "years", "severity_floor", "dqr_factor", "materiality", "start_event_id")


def dump_case(case):
    """Row of cases.csv of dump_r_yelt.R from the parameters of a case of the R campaign."""
    params = r_params(case)

    def number(key, default):
        return float(params.get(key) or default)

    factor = adjustment_factor(number("pgf", 0), number("pea", 0), number("dqr", 0))
    return {"case": case, "peril_type": "TE" if params["peril"] == "Terrorism" else "CF",
            "weighting": params["weighting"], "elt_folder": params["elt_folder"],
            "area_folder": params["area_folder"], "hazard_folder": params["hazard_folder"],
            "weights_file": params.get("weight_referential_file", ""), "years": params["yelt_trials"],
            "severity_floor": params.get("severity_floor") or "0", "dqr_factor": repr(factor),
            "materiality": params.get("loss_materiality_threshold") or "50000",
            "start_event_id": params.get("start_event_id") or "1"}


def run_r_dump(rows, out):
    """Run dump_r_yelt.R on rows (DUMP_COLUMNS); returns the CompletedProcess."""
    out.mkdir(parents=True, exist_ok=True)
    cases = out / "cases.csv"
    with open(cases, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=DUMP_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    return subprocess.run([str(part) for part in (rscript(), PARITY_DIR / "dump_r_yelt.R", R_TOOL_DIR, cases, out)],
                          capture_output=True, text=True, env=r_environment())


def r_numbers(values):
    return np.array([np.nan if value == "<NA>" else float.fromhex(value) for value in values], dtype=float)


def r_draws(folder):
    """GivenDraws of the draws R made in a case of dump_r_yelt.R."""
    return GivenDraws(r_numbers(pd.read_csv(folder / "uniforms.csv", dtype=str)["value"]),
                      r_numbers(pd.read_csv(folder / "normals.csv", dtype=str)["value"]))
