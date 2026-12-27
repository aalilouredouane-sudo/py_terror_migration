"""Build the evidence package of the completed migration phases.

Runs the whole test suite once, then writes one folder per phase with everything needed to show
that the phase is migrated correctly:

    ../o_py_terror_migration/evidence/<timestamp>/
        README.md                       verdict of every phase and contents of the package
        test_results_summary.docx       Word summary of the test results of every phase
        evidence_index.xlsx             verdict of every phase (sheet Phases) and of every test (sheet Tests)
        full_test_run/                  report of the whole run (report.md, results.csv, evidence.csv,
                                        environment.txt) + test catalogue
        phase_<N>_<name>/
            README.md                   scope, verdict, how to regenerate
            phase_<N>_test_results.docx Word summary of the test results of the phase
            phase_<N>_evidence.xlsx     sheets Summary, Tests, Evidence (every recorded check), R evidence
                                        (R elements replaced and the tests proving them), R coverage (every R
                                        section and function of the inventory that names the phase), and for
                                        phase 0 R reference (what the frozen R reference holds)

The phases, their tests and their R evidence come from tests/phases.py; the R coverage from the
inventory (validation/inventory/r_classification.py). A phase is completed when it lists tests.

Usage:
    python3 validation/build_evidence_package.py                  every completed phase
    python3 validation/build_evidence_package.py --phases 0 1     only the given phases
"""

import argparse
import csv
import hashlib
import re
import shutil
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

import paths  # noqa: E402  (tool and validation folders on sys.path)
REPO_DIR = paths.REPO_DIR

from openpyxl import Workbook  # noqa: E402
from openpyxl.styles import Alignment, Font, PatternFill  # noqa: E402
from openpyxl.utils import get_column_letter  # noqa: E402

import run_tests  # noqa: E402
from tests.evidence import EVIDENCE  # noqa: E402
from tests.phases import PHASES, r_coverage  # noqa: E402

OUTPUT_ROOT = paths.OUTPUT_ROOT
EVIDENCE_ROOT = OUTPUT_ROOT / "evidence"
TITLE = "Terrorism & Conflagration migration"

TITLE_FONT = Font(bold=True, size=14, color="00008F")
HEADER_FONT = Font(bold=True, color="FFFFFF")
HEADER_FILL = PatternFill("solid", fgColor="00008F")
GREEN, RED, AMBER, GREY = "C6EFCE", "FFC7CE", "FFEB9C", "EDEDED"
STATUS_COLORS = {
    "PASS": GREEN, "PROVEN": GREEN, "True": GREEN,
    "FAIL": RED, "ERROR": RED, "NOT RUN": RED, "NOT PROVEN": RED, "False": RED,
    "Dropped (dead code)": GREY, "Dropped (decision)": GREY, "Not migrated (debug)": GREY,
}


# ------------------------------------------------------------------------------------ helpers

def slug(text):
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def status_color(value):
    text = str(value)
    if text in STATUS_COLORS:
        return STATUS_COLORS[text]
    if text.startswith("Replaced") or text.startswith("Migrated"):
        return GREEN
    return AMBER if text.startswith("Planned") else None


def write_table(sheet, start_row, headers, rows, color_columns=()):
    """Write a header row and data rows; colour the cells of the given columns by status."""
    for column, header in enumerate(headers, start=1):
        cell = sheet.cell(start_row, column, header)
        cell.font, cell.fill = HEADER_FONT, HEADER_FILL
        cell.alignment = Alignment(wrap_text=True, vertical="center")
    for offset, row in enumerate(rows, start=1):
        for column, value in enumerate(row, start=1):
            if value is not None and not isinstance(value, (str, int, float, bool)):
                value = str(value)
            cell = sheet.cell(start_row + offset, column, value)
            cell.alignment = Alignment(wrap_text=True, vertical="top")
            if headers[column - 1] in color_columns:
                color = status_color(value)
                if color:
                    cell.fill = PatternFill("solid", fgColor=color)
    return start_row + len(rows) + 2


def size_columns(sheet, widths=None):
    for column in range(1, sheet.max_column + 1):
        letter = get_column_letter(column)
        if widths and letter in widths:
            sheet.column_dimensions[letter].width = widths[letter]
            continue
        longest = max((len(str(sheet.cell(row, column).value or "")) for row in range(1, min(sheet.max_row, 300) + 1)),
                      default=8)
        sheet.column_dimensions[letter].width = min(max(10, longest + 2), 60)


def finish_list_sheet(sheet, widths=None):
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    size_columns(sheet, widths)


# ------------------------------------------------------------------------------------ phase content

def phase_rows(phase, infos, records):
    by_id = {info["id"]: info for info in infos}
    tests, checks = [], []
    for test_id in phase["tests"]:
        info = by_id.get(test_id)
        if info is None:
            tests.append([test_id, "(test not found)", "NOT RUN", "", "", "", "", "", "", ""])
            continue
        record = records.get(info["test"], {"status": "NOT RUN", "duration_s": "", "message": ""})
        recorded = EVIDENCE.get(info["test"], [])
        tests.append([test_id, info["title"], record["status"], len(recorded), record["duration_s"],
                      info["purpose"], info["source"], info["expected"], record["message"], info["test"]])
        for check in recorded:
            checks.append([test_id, check["quantity"], check["expected"], check["actual"], check["abs_diff"],
                           check["rel_diff"], check["tolerance"], str(check["passed"])])
    return tests, checks


def r_reference_rows():
    """What the frozen R reference holds: one row per part (files, bytes) and its description file."""
    manifest = paths.R_REFERENCE_DIR / "manifest.csv"
    if not manifest.is_file():
        return []
    parts = Counter()
    sizes = Counter()
    with open(manifest, newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            part = row["path"].split("/")[0]
            parts[part] += 1
            sizes[part] += int(row["bytes"])
    rows = [[f"r_reference/{part}/", parts[part], sizes[part]] for part in sorted(parts)]
    rows.append(["manifest.csv (SHA-256 of every file)", "", hashlib.sha256(manifest.read_bytes()).hexdigest()])
    info = paths.R_REFERENCE_DIR / "reference.txt"
    if info.is_file():
        rows += [[line, "", ""] for line in info.read_text(encoding="utf-8").splitlines()]
    return rows


def write_phase_workbook(path, phase, tests, checks, coverage, environment, extra):
    workbook = Workbook()
    summary = workbook.active
    summary.title = "Summary"
    failed = [row[0] for row in tests if row[2] != "PASS"]
    status_counts = Counter(row[3] for row in coverage)
    summary["A1"] = f"Phase {phase['id']} - {phase['name']}: evidence of the migration"
    summary["A1"].font = TITLE_FONT
    items = [
        ("Verdict", extra["verdict"]),
        ("Scope", phase["scope"]),
        ("Tests", f"{len(tests)} tests: {len(tests) - len(failed)} PASS"
                  + (f", not passed: {', '.join(failed)}" if failed else "")),
        ("Recorded checks", f"{len(checks)} (sheet Evidence: expected, actual, deviation, tolerance)"),
        ("R evidence", f"{len(phase['r_evidence'])} R elements replaced, each with its tests (sheet R evidence)"),
        ("R coverage", (", ".join(f"{name} {count}" for name, count in status_counts.items()) or "none")
                       + " (sheet R coverage, from validation/docs/r_inventory.md)"),
        ("Python modules", "\n".join(phase["python"])),
        ("Branch", phase["branch"]),
        *extra.get("summary_items", []),
        *environment,
        ("Regenerate", "python3 validation/build_evidence_package.py"),
    ]
    write_table(summary, 3, ["item", "value"], items, color_columns=("value",))
    summary["B4"].fill = PatternFill("solid", fgColor=GREEN if extra["verdict"] == "PROVEN" else RED)
    summary["B4"].font = Font(bold=True)
    size_columns(summary, {"A": 30, "B": 110})

    sheet = workbook.create_sheet("Tests")
    write_table(sheet, 1, ["ID", "Title", "Status", "Recorded checks", "Duration (s)", "Purpose", "Source",
                           "Expected", "Message", "Test"], tests, color_columns=("Status",))
    finish_list_sheet(sheet, {"B": 50, "F": 60, "G": 45, "H": 60, "I": 40, "J": 40})

    sheet = workbook.create_sheet("Evidence")
    write_table(sheet, 1, ["ID", "Quantity", "Expected", "Actual", "Absolute deviation", "Relative deviation",
                           "Tolerance", "Passed"], checks, color_columns=("Passed",))
    finish_list_sheet(sheet, {"B": 60, "C": 40, "D": 40})

    sheet = workbook.create_sheet("R evidence")
    write_table(sheet, 1, ["R element", "Python", "Evidence tests"], phase["r_evidence"])
    finish_list_sheet(sheet, {"A": 70, "B": 60, "C": 30})

    sheet = workbook.create_sheet("R coverage")
    write_table(sheet, 1, ["Kind", "R file", "R element", "Status", "Python", "Note"], coverage,
                color_columns=("Status",))
    finish_list_sheet(sheet, {"B": 40, "C": 60, "D": 20, "E": 45, "F": 60})

    if extra.get("reference_rows"):
        sheet = workbook.create_sheet("R reference")
        write_table(sheet, 1, ["Part of the R reference (../o_py_terror_migration)", "Files", "Bytes / SHA-256"],
                    extra["reference_rows"])
        finish_list_sheet(sheet, {"A": 90, "C": 70})
    workbook.save(path)


def write_phase_readme(path, phase, tests, checks, extra):
    lines = [
        f"# Phase {phase['id']} - {phase['name']}",
        "",
        f"**Verdict: {extra['verdict']}**",
        "",
        phase["scope"],
        "",
        f"- Tests: {len(tests)} ({sum(row[2] == 'PASS' for row in tests)} PASS)",
        f"- Recorded checks: {len(checks)}",
        *(f"- {name}: {value}" for name, value in extra.get("summary_items", [])),
        "",
        "## Contents",
        "",
        f"- `phase_{phase['id']}_test_results.docx`: summary of the test results (Word)",
        f"- `phase_{phase['id']}_evidence.xlsx`: sheets Summary, Tests (purpose, source, expected, status of each "
        "test), Evidence (every recorded check), R evidence (R elements replaced and their tests), R coverage "
        "(every R section and function planned for, replaced in or migrated by this phase)"
        + (", R reference (what the frozen R reference holds)" if extra.get("reference_rows") else ""),
        "",
        "Regenerate: `python3 validation/build_evidence_package.py`",
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


# ------------------------------------------------------------------------------------ Word summary

DOCX_COLORS = {"PROVEN": GREEN, "NOT PROVEN": RED, "PASS": GREEN}


def _shade(cell, color):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    shading = OxmlElement("w:shd")
    shading.set(qn("w:val"), "clear")
    shading.set(qn("w:color"), "auto")
    shading.set(qn("w:fill"), color)
    cell._tc.get_or_add_tcPr().append(shading)


def _docx_table(document, headers, rows, widths=None, color_column=None):
    from docx.shared import Cm, Pt, RGBColor

    table = document.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    for cell, header in zip(table.rows[0].cells, headers):
        cell.text = ""
        run = cell.paragraphs[0].add_run(str(header))
        run.bold, run.font.size, run.font.color.rgb = True, Pt(8.5), RGBColor(0xFF, 0xFF, 0xFF)
        _shade(cell, "00008F")
    for row in rows:
        cells = table.add_row().cells
        for index, (cell, value) in enumerate(zip(cells, row)):
            cell.text = ""
            run = cell.paragraphs[0].add_run("" if value is None else str(value))
            run.font.size = Pt(8.5)
            if color_column is not None and index == color_column:
                color = DOCX_COLORS.get(str(value)) or (RED if str(value) in ("FAIL", "ERROR", "NOT RUN") else None)
                if color:
                    _shade(cell, color)
    if widths:
        table.autofit = False
        for row in table.rows:
            for cell, width in zip(row.cells, widths):
                cell.width = Cm(width)
    document.add_paragraph()
    return table


def write_summary_docx(path, title, results, counts, environment):
    """Word summary of the test results of the given phases (results: list of phase results)."""
    from docx import Document
    from docx.enum.section import WD_ORIENT
    from docx.shared import Cm, Pt, RGBColor

    document = Document()
    section = document.sections[0]
    section.orientation = WD_ORIENT.LANDSCAPE
    section.page_width, section.page_height = Cm(29.7), Cm(21.0)
    for side in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
        setattr(section, side, Cm(1.8))
    document.styles["Normal"].font.name = "Calibri"
    document.styles["Normal"].font.size = Pt(10)

    heading = document.add_heading(title, level=0)
    for run in heading.runs:
        run.font.color.rgb = RGBColor(0x00, 0x00, 0x8F)
    proven = all(result["verdict"] == "PROVEN" for result in results)
    paragraph = document.add_paragraph()
    run = paragraph.add_run("Overall verdict: " + ("every phase is PROVEN" if proven else "at least one phase is NOT PROVEN"))
    run.bold = True
    run.font.color.rgb = RGBColor(0x00, 0x61, 0x00) if proven else RGBColor(0x9C, 0x00, 0x06)
    document.add_paragraph(
        "A phase is PROVEN when every test of the phase passes and, for the phases compared with the R tool, "
        "when the comparison has no unexplained difference. The full detail of each test (purpose, source, "
        "expected result, every recorded check) is in the Excel workbook of the phase.")

    document.add_heading("Results by phase", level=1)
    _docx_table(document, ["Phase", "Name", "Verdict", "Tests", "PASS", "Recorded checks"],
                [[r["phase"]["id"], r["phase"]["name"], r["verdict"], len(r["tests"]),
                  sum(row[2] == "PASS" for row in r["tests"]), len(r["checks"])]
                 for r in results], widths=[1.5, 6, 3, 2, 2, 3], color_column=2)
    document.add_heading("Environment", level=1)
    _docx_table(document, ["Item", "Value"],
                [*environment, ("Whole test suite", ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))],
                widths=[5, 20])

    for result in results:
        phase = result["phase"]
        document.add_page_break()
        document.add_heading(f"Phase {phase['id']} - {phase['name']}: {result['verdict']}", level=1)
        document.add_paragraph(phase["scope"])
        for name, value in result["summary_items"]:
            paragraph = document.add_paragraph(style="List Bullet")
            paragraph.add_run(f"{name}: ").bold = True
            paragraph.add_run(str(value))
        document.add_heading("Tests", level=2)
        _docx_table(document, ["ID", "Title", "Status", "Checks", "Expected"],
                    [[row[0], row[1], row[2], row[3], row[7]] for row in result["tests"]],
                    widths=[2, 8, 1.8, 1.5, 12.7], color_column=2)
        document.add_heading("R elements replaced and their evidence", level=2)
        _docx_table(document, ["R element", "Python", "Evidence tests"], phase["r_evidence"], widths=[11, 10, 5])
        counts_by_status = Counter(row[3] for row in result["coverage"])
        document.add_heading("Coverage of the R tool", level=2)
        document.add_paragraph("R sections and functions naming this phase in the inventory "
                               "(validation/docs/r_inventory.md): "
                               + (", ".join(f"{k} {v}" for k, v in counts_by_status.items()) or "none") + ".")
    document.add_paragraph("Generated by validation/build_evidence_package.py.").runs[0].italic = True
    document.save(path)


# ------------------------------------------------------------------------------------ main

def environment_items(elapsed):
    commit, dirty = run_tests.git_state()
    import platform

    return [
        ("Date", f"{datetime.now():%Y-%m-%d %H:%M}"),
        ("Python", platform.python_version()),
        ("Packages", ", ".join(f"{name} {version}" for name, version in run_tests.package_versions().items())),
        ("Git commit", f"{commit} (uncommitted changes: {dirty})"),
        ("Test run duration", f"{elapsed:.1f} s for the whole suite"),
    ]


def build_package(phase_ids, output_root=EVIDENCE_ROOT):
    package = Path(output_root) / f"{datetime.now():%Y%m%d_%H%M%S}"
    package.mkdir(parents=True)
    print(f"Evidence package: {package}\n\n=== Running the whole test suite ===")
    infos, records, elapsed, _ = run_tests.run_suite(verbosity=1)
    run_tests.write_catalogue(infos)
    full_run = package / "full_test_run"
    counts = run_tests.write_report(full_run, infos, records, elapsed)
    shutil.copy(run_tests.CATALOGUE_PATH, full_run / "test_catalogue.md")
    print("Whole suite: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    environment = environment_items(elapsed)

    index, results = [], []
    for phase in (p for p in PHASES if p["id"] in phase_ids):
        phase_dir = package / f"phase_{phase['id']}_{slug(phase['name'])}"
        phase_dir.mkdir()
        tests, checks = phase_rows(phase, infos, records)
        coverage = r_coverage(phase["id"])
        extra = {"summary_items": []}
        if phase["id"] == 0:
            extra["reference_rows"] = r_reference_rows()
            extra["summary_items"].append(("R reference", f"{paths.R_REFERENCE_DIR} (sheet R reference)"))
        extra["verdict"] = "PROVEN" if tests and all(row[2] == "PASS" for row in tests) else "NOT PROVEN"
        workbook_path = phase_dir / f"phase_{phase['id']}_evidence.xlsx"
        write_phase_workbook(workbook_path, phase, tests, checks, coverage, environment, extra)
        write_phase_readme(phase_dir / "README.md", phase, tests, checks, extra)
        results.append({"phase": phase, "tests": tests, "checks": checks, "verdict": extra["verdict"],
                        "summary_items": extra["summary_items"], "coverage": coverage})
        write_summary_docx(phase_dir / f"phase_{phase['id']}_test_results.docx",
                           f"Phase {phase['id']} - {phase['name']}: test results", results[-1:], counts, environment)
        status_counts = Counter(row[3] for row in coverage)
        index.append([phase["id"], phase["name"], extra["verdict"], len(tests),
                      sum(row[2] == "PASS" for row in tests), len(checks),
                      ", ".join(f"{k} {v}" for k, v in status_counts.items()) or "-",
                      str(workbook_path.relative_to(package))])
        print(f"Phase {phase['id']} - {phase['name']}: {extra['verdict']} ({len(tests)} tests, {len(checks)} checks)")

    headers = ["Phase", "Name", "Verdict", "Tests", "PASS", "Recorded checks", "R coverage", "Evidence workbook"]
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Phases"
    sheet["A1"] = f"{TITLE}: evidence package"
    sheet["A1"].font = TITLE_FONT
    next_row = write_table(sheet, 3, headers, index, color_columns=("Verdict",))
    write_table(sheet, next_row, ["item", "value"],
                [("Whole test suite", ", ".join(f"{k} {v}" for k, v in sorted(counts.items()))), *environment])
    size_columns(sheet, {"G": 45, "H": 50})
    sheet = workbook.create_sheet("Tests")
    write_table(sheet, 1, ["Phase", "ID", "Title", "Status", "Recorded checks", "Purpose", "Source", "Expected"],
                [[r["phase"]["id"], *row[:4], *row[5:8]] for r in results for row in r["tests"]],
                color_columns=("Status",))
    finish_list_sheet(sheet, {"C": 50, "F": 60, "G": 45, "H": 60})
    workbook.save(package / "evidence_index.xlsx")
    write_summary_docx(package / "test_results_summary.docx", f"{TITLE}: test results", results, counts, environment)

    lines = [f"# {TITLE}: evidence package", "",
             *(f"- {name}: {value}" for name, value in environment),
             f"- Whole test suite: {', '.join(f'{k} {v}' for k, v in sorted(counts.items()))}", "",
             "| " + " | ".join(headers) + " |", "|" + "---|" * len(headers),
             *("| " + " | ".join(str(cell) for cell in row) + " |" for row in index), "",
             "- `test_results_summary.docx`: summary of the test results of every phase (Word)",
             "- `evidence_index.xlsx`: verdict of every phase (sheet Phases) and every test (sheet Tests)",
             "- `phase_<N>_<name>/`: evidence workbook, Word summary and README of each phase",
             "- `full_test_run/`: report of the whole test run and test catalogue", "",
             "Regenerate: `python3 validation/build_evidence_package.py`"]
    (package / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\nEvidence package written: {package}")
    return package, all(row[2] == "PROVEN" for row in index)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    completed = [p["id"] for p in PHASES if p["tests"]]
    parser.add_argument("--phases", type=int, nargs="+", default=completed)
    parser.add_argument("--output", type=Path, default=EVIDENCE_ROOT)
    args = parser.parse_args()
    unknown = set(args.phases) - {p["id"] for p in PHASES}
    if unknown:
        sys.exit(f"Unknown phase(s): {sorted(unknown)}")
    _, proven = build_package(args.phases, args.output)
    return 0 if proven else 1


if __name__ == "__main__":
    sys.exit(main())
