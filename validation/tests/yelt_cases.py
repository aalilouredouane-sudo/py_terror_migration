"""YELT runs of the tool on the cases of the R campaign (tests of phase 5): parameters.xlsx from the parameters of an
R case, and an ELT run of the tool made of the ELT files R used (run_info.json only, the files stay where they are).
"""

import csv
import re
import shutil
import subprocess
import zipfile
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

from paths import PARITY_DIR, R_REFERENCE_DIR, R_TEST_INPUTS, R_TOOL_DIR, r_environment, rscript
from tc.common.issues import ERROR
from tc.common.layout import CHECKS_FILE, PARAMETERS_FILE
from tc.inputs.areas import read_allocation, read_areas
from tc.inputs.hazard import read_hazard
from tc.inputs.parameters import build_parameters_workbook
from tc.inputs.weights import read_weights_file, referential_weights
from tc.run import orchestration
from tc.supplementation.laws import ParetoRightTruncated
from tc.yelt.draws import GivenDraws
from tc.yelt.elts import yelt_elts
from tc.yelt.laws import p_sev, q_sev
from tc.yelt.run import yelt_step
from tc.yelt.simulation import AreaTable, SimulationSettings, adjustment_factor, frequency_correlation_of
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
            "dqr": float(params.get("dqr") or 0), "first_event_id": int(params.get("start_event_id") or 1),
            "full_size_yelt": "Yes" if full_yelt(params) else "No"}
    if params.get("weight_referential_file"):
        yelt["weights_file"] = params["weight_referential_file"]
    values = {"General": identity(params), "YELT": yelt}
    if supplemented(params):
        yelt["supplementation"] = "Yes"
        values["Supplementation"] = {
            "supplementation_folder": str(supplementation_folder(root / f"supp_{case}", params)),
            "property_correlation": float(params.get("supplementation_correlation") or 0.75),
            "miss_factor_correlation": float(params.get("mf_correlation") or 0)}
    build_parameters_workbook(inputs / PARAMETERS_FILE, values=values)
    return inputs


def supplemented(params):
    """True when the R case runs the supplementation."""
    return str(params.get("run_supplementation", "")).strip().upper() == "TRUE" and \
        bool(params.get("supplementation_folder"))


def supplementation_folder(folder, params):
    """The supplementation folder of an R case for the tool: a copy of its CSV files, the law file of the case
    (R: the separate file supplementation_distributions) as Distributions_LoB.csv."""
    folder.mkdir(parents=True)
    for path in Path(params["supplementation_folder"]).glob("*.csv"):
        shutil.copy(path, folder / path.name)
    if params.get("supplementation_distributions"):
        shutil.copy(params["supplementation_distributions"], folder / "Distributions_LoB.csv")
    return folder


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
                "years", "severity_floor", "dqr_factor", "materiality", "start_event_id", "mapping_file", "entity",
                "currency", "full_yelt", "supplementation_folder", "supplementation_format",
                "supplementation_correlation", "mf_correlation", "distributions_file")


def full_yelt(params):
    """save_full_yelt of an R case (TRUE, yes...)."""
    return str(params.get("save_full_yelt", "")).strip().lower() in ("true", "yes", "1")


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
            "start_event_id": params.get("start_event_id") or "1",
            "mapping_file": params.get("mapping_clymene_file", ""), "entity": params.get("entity_name", ""),
            "currency": params.get("currency", ""), "full_yelt": "TRUE" if full_yelt(params) else "FALSE",
            **supplementation_columns(params)}


def supplementation_columns(params):
    """The supplementation columns of cases.csv of dump_r_yelt.R (empty without supplementation)."""
    if not supplemented(params):
        return {name: "" for name in DUMP_COLUMNS[-5:]}
    return {"supplementation_folder": params["supplementation_folder"],
            "supplementation_format": params.get("supplementation_format") or "English",
            "supplementation_correlation": params.get("supplementation_correlation") or "0.75",
            "mf_correlation": params.get("mf_correlation") or "0",
            "distributions_file": params.get("supplementation_distributions", "")}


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
    """GivenDraws of the draws R made in a case of dump_r_yelt.R: the normals of the YELT, then those of the
    supplementation when R made it."""
    normals = [r_numbers(pd.read_csv(folder / "normals.csv", dtype=str)["value"])]
    if (folder / "normals_supplementation.csv").exists():
        normals.append(r_numbers(pd.read_csv(folder / "normals_supplementation.csv", dtype=str)["value"]))
    return GivenDraws(r_numbers(pd.read_csv(folder / "uniforms.csv", dtype=str)["value"]), np.concatenate(normals))


def r_pareto_rt_quantile(law, p):
    """R's quantile of the Pareto right truncated law (DistributionS4): u (1 - p (1 - (u/T)^alpha))^(-1/alpha) in
    the power form, which loses up to 1e-5 (relative) for a tiny alpha where the tool computes it exactly."""
    return law.threshold * (1 - p * (1 - (law.threshold / law.pml) ** law.alpha)) ** (-1 / law.alpha)


def r_arithmetic():
    """Patch making the tool compute the Pareto RT quantile as R does: with R's draws, the supplemented YELT of R to
    the 15th digit (validation only, the tool keeps its exact formula: r_differences.md)."""
    return mock.patch.object(ParetoRightTruncated, "_quantile", r_pareto_rt_quantile)


def simulation_inputs(row, referentials, log):
    """(allocation, elts, hazard, correlation, settings, weights, terrorism) of a row of DUMP_COLUMNS, as a YELT run
    reads them; correlation is None when the frequency correlation is refused."""
    terrorism, weighting = row["peril_type"] == "TE", int(row["weighting"])
    countries = list(referentials.frequency_correlation.columns)
    allocation = read_allocation(Path(row["area_folder"]), log, frequency_countries=countries if terrorism else None)
    predefined = terrorism and weighting == 1
    areas = read_areas(Path(row["area_folder"]), log, terrorism=True,
                       known_profiles=set(referentials["AREA_PROFILES"]["PROFILE"])) if predefined else None
    weights = None
    if predefined:
        weights = read_weights_file(Path(row["weights_file"]), log) if row["weights_file"] \
            else referential_weights(referentials)
    files = {path.stem.split("_")[5]: path for path in sorted(Path(row["elt_folder"]).glob("*_ELT_*.csv"))}
    files = {area: path for area, path in files.items() if area in allocation.allocated_areas()}
    elts = yelt_elts(files, weighting=weighting, terrorism=terrorism, referentials=referentials, log=log,
                     areas=areas, weights=weights)
    hazard = read_hazard(Path(row["hazard_folder"]), log)
    correlation, errors = frequency_correlation_of(referentials, allocation.macro_zones, terrorism)
    settings = SimulationSettings(years=int(row["years"]), severity_floor=float(row["severity_floor"]),
                                  factor=float(row["dqr_factor"]), materiality=float(row["materiality"]),
                                  first_event_id=int(row["start_event_id"]))
    return allocation, elts, hazard, correlation if not errors else None, settings, weights, terrorism


QUADRATURE_POINTS = 4000       # charges of the expectation: midpoints of the probabilities above the severity floor


def area_tables(elts, weights):
    """{area: AreaTable} as the simulation builds them."""
    columns = (list(weights.class_columns) if weights else []) + ["WEIGHT"]
    return {area: AreaTable(elt, columns) for area, elt in elts.items() if elt is not None}


def event_loss_moments(table, severity, settings, weights):
    """(E[g], E[g^2]) of the loss g of one event of an area, without draws: the charge at QUADRATURE_POINTS
    midpoints of its probability above the severity floor, its weight class, every point of the class with its
    weight, the charge raised to the TNT_SECONDARY_FLOOR of the point above the severity floor, the losses
    interpolated in the ELT (their sum: the interpolation is linear), times the factor, 0 below the materiality
    threshold."""
    count = QUADRATURE_POINTS
    totals = table.losses.sum(axis=1)
    floor = p_sev(np.array([float(settings.severity_floor)]), severity)[0]
    charges = q_sev(floor + (np.arange(count) + 0.5) / count * (1 - floor), severity)
    classes = table.class_of(charges, weights.class_columns if weights else [], weights.bounds if weights else [])
    first = second = 0.0
    for name in pd.unique(classes):
        chosen = charges[classes == name]
        weight = table.weights[name][table.first_rows]
        with np.errstate(invalid="ignore"):
            points = table.first_rows[weight > 0]
        probability = table.weights[name][points] / table.weights[name][points].sum()
        floors = table.floor[points]
        for start in range(0, len(chosen), 100):
            block = chosen[start:start + 100]
            rows = np.repeat(points, len(block))
            point_floors = np.repeat(floors, len(block))
            block_charges = np.tile(block, len(points))
            block_charges = np.where((point_floors > settings.severity_floor) & (block_charges < point_floors),
                                     point_floors, block_charges)
            low = rows + np.searchsorted(table.grid, block_charges, side="left") - 1
            t_low, t_high = table.tnt[low], table.tnt[low + 1]
            loss = (totals[low] + (totals[low + 1] - totals[low]) / (t_high - t_low) * (block_charges - t_low)) \
                * settings.factor
            loss[loss < settings.materiality] = 0.0
            loss = loss.reshape(len(points), len(block))
            first += float((loss * probability[:, None]).sum())
            second += float((loss ** 2 * probability[:, None]).sum())
    return first / count, second / count


def expected_yearly_loss(allocation, elts, hazard, settings, weights):
    """{(RunID, macro zone): (mean, standard deviation)} of the yearly loss, without draws: E[N] E[g] and
    E[N] Var[g] + Var[N] E[g]^2 with N the number of events of a year (Poisson when its variance is not above its
    mean, as q_freq) and g the loss of an event (event_loss_moments, areas by their allocated weight)."""
    tables = area_tables(elts, weights)
    moments = {}
    result = {}
    for run_id in allocation.run_ids:
        for zone, entries in allocation.zones(run_id).items():
            first = second = previous = 0.0
            for area, severity_type, cumulated in entries:
                key = (area, severity_type)
                if key not in moments:
                    moments[key] = event_loss_moments(tables[area], hazard.severities[severity_type], settings,
                                                      weights)
                first += (cumulated - previous) * moments[key][0]
                second += (cumulated - previous) * moments[key][1]
                previous = cumulated
            frequency = hazard.frequencies[zone]
            mean, var = frequency.mean, max(frequency.var, frequency.mean)
            result[(run_id, zone)] = (mean * first, float(np.sqrt(mean * (second - first ** 2) + var * first ** 2)))
    return result


def two_zones_rows(root, **changes):
    """Rows (DUMP_COLUMNS) of the two synthetic YELT of two macro zones (CHE: Bern and Zurich, FRA: Geneva) and two
    RunIDs, from the R test inputs: Terrorism with the predefined weights (negative binomial frequencies) and gas
    leak equiprobable (Poisson frequencies); changes replace values of both rows."""
    rows = []
    for peril, severity, source, hazard, elt in (
            ("TE", "Terror", "areas_te_two_zones", "hazard_te_two_zones", "elt_te"),
            ("CF", "GasLeak", "areas_cf_gas_two_zones", "hazard_cf_gas_two_zones", "elt_cf_gas")):
        folder = root / f"two_zones_{peril}"
        shutil.copytree(R_TEST_INPUTS / "cases" / source / "areas", folder)
        (folder / "YELT_areas_allocation.csv").write_text(
            f"MACRO_zone,CHE,FRA,CHE\nArea,Bern,Geneva,Zurich\nSev_type,{severity},{severity},{severity}\n"
            "RunID1,0.323809524,1,0.676190476\nRunID2,0.5,1,0.5\n", encoding="utf-8")
        rows.append(dict({"case": f"two_zones_{peril}", "peril_type": peril, "weighting": "1" if peril == "TE" else "0",
                          "elt_folder": str(R_TEST_INPUTS / "frozen" / elt), "area_folder": str(folder),
                          "hazard_folder": str(R_TEST_INPUTS / "cases" / hazard / "hazard"), "weights_file": "",
                          "years": "50000", "severity_floor": "0", "dqr_factor": "1.0", "materiality": "50000",
                          "start_event_id": "1"}, **changes))
    return rows


def patched_workbook(source, target, sheet, cells):
    """A copy of an xlsx file with numbers changed in one sheet ({cell reference: number}), written in its XML so
    that both the R tool (openxlsx 4 of R 3.5.2) and the tool read it as the original otherwise."""
    with zipfile.ZipFile(source) as book:
        workbook = book.read("xl/workbook.xml").decode()
        relations = book.read("xl/_rels/workbook.xml.rels").decode()
        relation = re.search(rf'<sheet [^>]*name="{re.escape(sheet)}"[^>]*r:id="([^"]+)"', workbook).group(1)
        part = "xl/" + re.search(rf'<Relationship [^>]*Id="{relation}"[^>]*Target="([^"]+)"', relations).group(1)
        xml = book.read(part).decode()
        for reference, value in cells.items():
            xml, count = re.subn(rf'(<c r="{reference}"[^>]*>)<v>[^<]*</v>', rf"\g<1><v>{value}</v>", xml)
            if count != 1:
                raise ValueError(f"{sheet}!{reference}: not a number cell of {source}")
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as copy:
            for name in book.namelist():
                copy.writestr(name, xml if name == part else book.read(name))
    return target
