"""Outputs of a decision helper run (layout in tc.common.layout).

Copy of the multiline tool (multiline/decision/outputs.py), adapted to the RunIDs of the TC tool (one section per
RunID instead of one per peril, the fitting error of R and the share of the events above the PML added):

    decision_helper.html        one self-contained page: method, summary of every LoB, then one section per RunID
                                with a card per LoB (OEP of every law against the scenarios and the PML, what each
                                law implies, flags)
    decision_helper.xlsx        Read me, LoBs (one row per RunID and LoB), Laws (one row per RunID, LoB and law)
    proposed_inputs/Distributions_LoB.csv   law proposed for each fitted LoB (columns LoBName, Distribution)
    details/decision_helper_lobs.csv, details/decision_helper_laws.csv   the two tables of the workbook

The content is built once (build_content) as plain dictionaries, shared by the page and the workbook.
"""

import math
from pathlib import Path

import numpy as np
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter

from tc import __version__
from tc.common.issues import ERROR
from tc.common.layout import (DECISION_LAWS_TABLE, DECISION_LOBS_TABLE, PROPOSED_INPUTS_DIR)
from tc.decision.analysis import (COMPARED_LAWS, DEFAULT_LAW, KEY_RETURN_PERIOD, RETURN_PERIODS, SPREAD_LIMIT,
                                  TAIL_RETURN_PERIOD)
from tc.inputs.supplementation import DISTRIBUTIONS_FILE
from tc.reporting.excel import AMOUNT, HEADER_FILL, HEADER_FONT, NOTE_FONT, RATIO
from tc.reporting.html import _json, template
from tc.reporting.tables import write_csv
from tc.supplementation.frequency import minimum_return_period
from tc.supplementation.oep import oep_loss

CHART_POINTS = 60          # return periods drawn on the chart of a LoB
CHART_MAX_RP = 2000
TITLE = "Man-made terrorism & conflagration - decision helper (severity laws of the supplementation)"
FLAG_PREFIX = "DH-"

LOB_COLUMNS = ["entity", "peril", "run_id", "lob", "type", "miss_factor", "frequency", "events_per_exceedance_loss_1",
               "events_per_exceedance_loss_2", "current_law", "proposed_law", "change",
               f"spread_rp_{KEY_RETURN_PERIOD}", f"spread_rp_{TAIL_RETURN_PERIOD}", "flags"]
LAW_COLUMNS = (["entity", "peril", "run_id", "lob", "law", "fitted", "reproduces_scenarios", "fitting_error",
                "current", "proposed", "mean_event_loss", "mean_annual_loss", "pml_return_period", "share_above_pml",
                "gpd_shape", "message"]
               + [f"oep_{rp}" for rp in RETURN_PERIODS])

METHOD = [
    "The frequency of a supplemented LoB is the one of the events with a property loss of the YELT of the RunID, "
    "thinned by the miss factor of the LoB: the decision helper simulates the YELT of every RunID as the yelt run "
    "does (same settings, same draws) and fits every law on the scenarios of every LoB with that frequency.",
    "For a fitted LoB, the Lognormal, the Weibull and the Generalized Pareto (GPD) have two parameters for two "
    "scenario points: each of them goes exactly through both scenarios. Their fitting error (the one the R tool "
    "shows) is 0: it cannot tell them apart.",
    "The laws differ outside the two points: below RP1, beyond RP2 and on the mean. This page shows what each law "
    "implies, so that the choice is made on what matters: the losses in the tail, at RP "
    f"{KEY_RETURN_PERIOD} (STEC) and beyond, against the PML.",
    "The frequency matters: the scenarios are points of the OEP (largest loss of the year), so the frequency of the "
    "LoB decides which share of its events exceeds each scenario loss (shown on each LoB) and the shape of the "
    "severity. With the same scenarios, a lower frequency implies a shorter tail, a higher one a heavier tail: run "
    "the decision helper again after a change of the ELTs, the allocation, the hazard or a miss factor.",
    f"The {DEFAULT_LAW.value} is proposed by default when it reproduces the scenarios in every RunID (one law per "
    "LoB for all the RunIDs): it is the middle law of the three in about half of the LoBs, it never degenerates "
    "(no upper bound, finite mean) and its tail moves less than the GPD one when a scenario moves. Another law is "
    "possible with a justification (knowledge of the risk, loss history, expert view).",
    f"Flags: the laws differ by more than {SPREAD_LIMIT:.0%} at RP {KEY_RETURN_PERIOD} (the choice matters); the "
    "scenarios imply an infinite mean or losses that stop before the PML (review the scenarios); the proposed or "
    f"current law reaches the PML before RP {KEY_RETURN_PERIOD}. A LoB without flag: any of the three laws gives "
    "close results.",
]
DEFAULT_RULE = [
    "Flag DH-GPD-HEAVY or DH-GPD-BOUNDED: review the scenarios first (no law fixes inconsistent scenarios).",
    "Otherwise take the Lognormal (the proposed law).",
    "Change it only with a reason: a tail heavier than the Lognormal one is expected beyond the second scenario "
    "(risk known for extreme losses, Lognormal loss at RP 1000 judged too low against the PML) -> Generalized "
    "Pareto, if its shape is between 0 and 1; a lighter tail is expected -> Weibull.",
]
HOW_TO = [
    "Look first at the LoBs with flags (summary below), then at the curves of their card.",
    f"Copy {PROPOSED_INPUTS_DIR}/{DISTRIBUTIONS_FILE} into the supplementation folder, or edit the "
    f"{DISTRIBUTIONS_FILE} of the supplementation folder, and change a law where you have a reason to.",
    "Run the YELT with Supplementation = Yes (python main.py <inputs> <outputs> yelt): the files of "
    "details/supplementation/ give the law used and its fit for every RunID.",
]


def _number(value):
    if value is None:
        return None
    value = float(value)
    return value if math.isfinite(value) else None


def _law_name(law):
    return law.value if law is not None else None


def describe_issue(issue):
    return {"severity": issue.severity, "code": issue.code, "file": issue.file, "location": issue.location,
            "message": issue.message, "hint": issue.hint}


def _lob_content(advice):
    lob = {"name": advice.name, "custom": advice.custom, "miss_factor": advice.miss_factor,
           "frequency_mean": _number(advice.frequency.mean),
           "minimum_return_period": _number(minimum_return_period(advice.frequency)),
           "current": _law_name(advice.current_law), "proposed": _law_name(advice.proposed_law),
           "changes": advice.changes, "flags": list(advice.flags),
           "spread_key": _number(advice.spread_key), "spread_tail": _number(advice.spread_tail),
           "events_per_exceedance": [_number(v) for v in advice.events_per_exceedance]}
    if advice.custom:
        return lob
    s = advice.scenario
    lob.update({"threshold": s.threshold, "pml": s.pml,
                "scenarios": [[s.return_period_1, s.loss_1], [s.return_period_2, s.loss_2]], "laws": []})
    start = max(1.0, lob["minimum_return_period"] or 1.0) * 1.0001
    chart_rps = np.geomspace(start, CHART_MAX_RP, CHART_POINTS)
    chart = {}
    for law, view in advice.laws.items():
        lob["laws"].append({
            "law": law.value, "ok": view.ok, "reproduces": view.reproduces, "message": view.message,
            "compared": law in COMPARED_LAWS, "current": law is advice.current_law,
            "proposed": law is advice.proposed_law, "fitting_error": _number(view.fitting_error),
            "mean_event_loss": _number(view.mean_event_loss), "mean_annual_loss": _number(view.mean_annual_loss),
            "pml_return_period": None if not view.ok else ("inf" if math.isinf(view.pml_return_period)
                                                           else _number(view.pml_return_period)),
            "share_above_pml": _number(view.share_above_pml),
            "shape": _number(view.shape), "oep": [_number(v) for v in view.oep]})
        if view.ok:
            with np.errstate(divide="ignore", invalid="ignore"):
                values = np.atleast_1d(oep_loss(advice.frequency, view.severity, chart_rps, s.pml))
            chart[law.value] = [_number(float(f"{v:.4g}")) for v in values]
    lob["chart"] = {"return_periods": [float(f"{rp:.4g}") for rp in chart_rps], "laws": chart}
    return lob


def _run_issues(issues, run_id):
    prefix = f"RunID {run_id}:"
    return [describe_issue(issue) for issue in issues if issue.message.startswith(prefix)]


def build_content(settings, run_dir, log, supplementation, advices, run_ids, started):
    """Content of the page and of the workbook. advices: {RunID: RunAdvice} of the RunIDs analysed; run_ids: every
    RunID of the allocation (a RunID without advice had no event with a loss)."""
    general = lambda key: settings.get("General", key)       # noqa: E731
    runs = []
    for run_id in run_ids:
        item = {"run_id": str(run_id), "issues": _run_issues(log.issues, run_id)}
        advice = advices.get(run_id)
        errors = any(issue["severity"] == ERROR for issue in item["issues"])
        flagged = advice is not None and any(lob.flags for lob in advice.lobs.values())
        item["status"] = "ERROR" if errors or advice is None else "WARNING" if flagged else "OK"
        if advice is not None:
            f = advice.frequency
            item.update({"frequency": {"distribution": f.distribution, "mean": _number(f.mean),
                                       "variance": _number(f.variance)},
                         "years": advice.years, "events_with_loss": advice.events_with_loss,
                         "lobs": [_lob_content(lob) for lob in advice.lobs.values()]})
        runs.append(item)
    prefixes = tuple(f"RunID {run_id}:" for run_id in run_ids)
    return {"title": TITLE, "version": __version__, "date": f"{started:%Y-%m-%d %H:%M}",
            "inputs_dir": str(settings.inputs_dir), "output_dir": str(run_dir),
            "entity": general("entity"), "peril": settings.peril, "currency": general("currency"),
            "supplementation_folder": str(supplementation.folder), "laws_file": supplementation.laws_file,
            "default_law": DEFAULT_LAW.value, "key_rp": KEY_RETURN_PERIOD, "tail_rp": TAIL_RETURN_PERIOD,
            "spread_limit": SPREAD_LIMIT, "return_periods": list(RETURN_PERIODS),
            "method": METHOD, "default_rule": DEFAULT_RULE, "how_to": HOW_TO,
            "distributions_file": DISTRIBUTIONS_FILE, "proposed_dir": PROPOSED_INPUTS_DIR,
            "run_issues": [describe_issue(i) for i in log.issues if not i.message.startswith(prefixes)],
            "runs": runs}


# ------------------------------------------------------------------------------- tables

def lob_rows(content):
    for run in content["runs"]:
        for lob in run.get("lobs", []):
            per = lob["events_per_exceedance"] or [None, None]
            yield [content["entity"], content["peril"], run["run_id"], lob["name"],
                   "custom" if lob["custom"] else "scenarios", lob["miss_factor"], lob["frequency_mean"], per[0],
                   per[1], lob["current"], lob["proposed"], "yes" if lob["changes"] else "no", lob["spread_key"],
                   lob["spread_tail"], " ".join(lob["flags"])]


def law_rows(content):
    """One row per RunID, LoB and law."""
    for run in content["runs"]:
        for lob in run.get("lobs", []):
            for law in lob.get("laws", []):
                pml_rp = law["pml_return_period"]
                yield ([content["entity"], content["peril"], run["run_id"], lob["name"], law["law"],
                        "yes" if law["ok"] else "no", "yes" if law["reproduces"] else "no", law["fitting_error"],
                        "yes" if law["current"] else "no", "yes" if law["proposed"] else "no",
                        law["mean_event_loss"], law["mean_annual_loss"], math.inf if pml_rp == "inf" else pml_rp,
                        law["share_above_pml"], law["shape"], law["message"]]
                       + (law["oep"] or [None] * len(RETURN_PERIODS)))


def write_tables(run_dir, content):
    write_csv(Path(run_dir) / DECISION_LOBS_TABLE, LOB_COLUMNS, lob_rows(content))
    write_csv(Path(run_dir) / DECISION_LAWS_TABLE, LAW_COLUMNS, law_rows(content))


def write_proposed_inputs(run_dir, supplementation, advices):
    """proposed_inputs/Distributions_LoB.csv: the law proposed for each fitted LoB, in the order of the correlation
    matrix (the current law when none is proposed, empty when there is none: the yelt run then asks for one);
    None when there is no fitted LoB or no RunID was analysed."""
    lobs = supplementation.fitted_lobs()
    if not lobs or not advices:
        return None
    first = next(iter(advices.values()))          # the proposed and current laws are the same in every RunID
    rows = [(name, _law_name(first.lobs[name].proposed_law or first.lobs[name].current_law) or "") for name in lobs]
    return write_csv(Path(run_dir) / PROPOSED_INPUTS_DIR / DISTRIBUTIONS_FILE, ["LoBName", "Distribution"], rows)


# ------------------------------------------------------------------------------- workbook

def _sheet_table(ws, first_row, header, rows, formats):
    for column, name in enumerate(header, start=1):
        cell = ws.cell(row=first_row, column=column, value=name)
        cell.font, cell.fill = HEADER_FONT, HEADER_FILL
        cell.alignment = Alignment(wrap_text=True, vertical="top")
    count = 0
    for count, values in enumerate(rows, start=1):
        for column, value in enumerate(values, start=1):
            if isinstance(value, float) and not math.isfinite(value):
                value = "never" if value > 0 else None
            cell = ws.cell(row=first_row + count, column=column, value=value)
            if formats.get(header[column - 1]) and isinstance(value, (int, float)):
                cell.number_format = formats[header[column - 1]]
    ws.freeze_panes = ws.cell(row=first_row + 1, column=5)
    ws.auto_filter.ref = f"A{first_row}:{get_column_letter(len(header))}{first_row + count}"
    for column, name in enumerate(header, start=1):
        ws.column_dimensions[get_column_letter(column)].width = 14 if column != 4 else 28


def write_workbook(path, content):
    """decision_helper.xlsx: Read me, LoBs, Laws."""
    workbook = Workbook()
    readme = workbook.active
    readme.title = "Read me"
    readme.column_dimensions["B"].width = 120
    row = 2
    readme.cell(row=row, column=2, value=content["title"]).font = Font(bold=True, size=13)
    row += 1
    readme.cell(row=row, column=2, value=f"{content['entity']} - {content['peril']} - {content['date']} - "
                                         f"tool v{content['version']}").font = NOTE_FONT
    for title, lines in (("Default choice rule (when you do not know how to choose)", content["default_rule"]),
                         ("Method", content["method"]), ("How to use it", content["how_to"]),
                         ("Sheets", ["LoBs: one row per RunID and LoB, current and proposed law, spread between the "
                                     f"laws at RP {content['key_rp']} and {content['tail_rp']}, flags (see the "
                                     "warnings of logs/input_checks.csv for their message).",
                                     "Laws: one row per RunID, LoB and law: fitted, reproduces the scenarios, R's "
                                     "fitting error, mean event loss capped at the PML, mean annual loss, return "
                                     "period at which the PML is reached, share of the events above the PML, GPD "
                                     "shape xi, OEP loss at the return periods."])):
        row += 2
        readme.cell(row=row, column=2, value=title).font = Font(bold=True)
        for line in lines:
            row += 1
            cell = readme.cell(row=row, column=2, value="- " + line)
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    formats = {f"spread_rp_{KEY_RETURN_PERIOD}": RATIO, f"spread_rp_{TAIL_RETURN_PERIOD}": RATIO,
               "mean_event_loss": AMOUNT, "mean_annual_loss": AMOUNT, "pml_return_period": "#,##0.0",
               "share_above_pml": "0.00E+00", "fitting_error": "0.00", "gpd_shape": "0.000", "frequency": "0.0000",
               "miss_factor": "0.00", "events_per_exceedance_loss_1": "0.0", "events_per_exceedance_loss_2": "0.0",
               **{f"oep_{rp}": AMOUNT for rp in RETURN_PERIODS}}
    _sheet_table(workbook.create_sheet("LoBs"), 1, LOB_COLUMNS, list(lob_rows(content)), formats)
    _sheet_table(workbook.create_sheet("Laws"), 1, LAW_COLUMNS, list(law_rows(content)), formats)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(path)
    return path


# ------------------------------------------------------------------------------- page

def write_page(path, content):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    html = (template("decision_helper.js").replace("__TITLE__", content["title"].replace("&", "&amp;")
                                                   .replace("<", "&lt;"))
            .replace("__DATA__", _json(content)))
    path.write_text(html, encoding="utf-8")
    return path
