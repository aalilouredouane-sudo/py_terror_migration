"""Inventory of the R tool: every file, code section and function, with its Python target and
migration phase or the reason it is not migrated.

Writes validation/docs/r_inventory.md from the scan of the R tool (scan_r_tool.py) and the
classification (r_classification.py). The checks of consistency between the two are the tests
INV-xxx (validation/tests/test_inventory.py); this script also stops when they fail.

Usage:
    python3 validation/inventory/build_r_inventory.py
"""

import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paths import DOCS_DIR, R_REFERENCE_TAG, R_TOOL_DIR  # noqa: E402

from r_classification import FILES, FUNCTIONS, LIVE, SECTIONS  # noqa: E402
from scan_r_tool import scan, strip_comments_and_strings  # noqa: E402

INVENTORY_PATH = DOCS_DIR / "r_inventory.md"


def code_lines_outside_functions(r_tool_dir, rfile):
    """Numbers of the code lines (not blank, not comment) of a file that are outside its functions."""
    text = (Path(r_tool_dir) / rfile.path).read_text(encoding="latin-1")
    code = strip_comments_and_strings(text).splitlines()
    inside = set()
    for function in rfile.functions:
        inside.update(range(function.first_line, function.last_line + 1))
    return [number for number, line in enumerate(code, 1) if line.strip() and number not in inside]


def problems(r_tool_dir=R_TOOL_DIR):
    """Every inconsistency between the scan and the classification (empty list: consistent)."""
    files, functions = scan(r_tool_dir)
    found = []
    for path in files:
        if path not in FILES:
            found.append(f"file without status: {path}")
    for path in FILES:
        if path not in files:
            found.append(f"classified file not found in the R tool: {path}")

    for path, rfile in files.items():
        status = FILES.get(path, (None,))[0]
        if status == LIVE and not rfile.live:
            found.append(f"file classified live but never loaded by the runners: {path}")
        if status != LIVE and rfile.live:
            found.append(f"file loaded by the runners but classified {status}: {path}")
        if status != LIVE:
            continue
        sections = SECTIONS.get(path, [])
        if not sections:
            found.append(f"live file without sections: {path}")
            continue
        ordered = sorted(sections)
        for (first, last, *_), (next_first, *_) in zip(ordered, ordered[1:]):
            if next_first <= last:
                found.append(f"overlapping sections in {path}: {first}-{last} and from {next_first}")
        covered = set()
        for first, last, *_ in sections:
            covered.update(range(first, last + 1))
        missing = [line for line in code_lines_outside_functions(r_tool_dir, rfile) if line not in covered]
        if missing:
            found.append(f"code lines of {path} in no section: {missing[:10]}{'...' if len(missing) > 10 else ''}")

    top_level = {(f.file, f.name): f for f in functions if not f.parent}
    for key, function in top_level.items():
        if key not in FUNCTIONS:
            found.append(f"function without status: {key[1]} ({key[0]}, line {function.first_line})")
    for key, (status, *_) in FUNCTIONS.items():
        if key not in top_level:
            found.append(f"classified function not found in the R tool: {key[1]} ({key[0]})")
            continue
        if status.startswith(("Planned", "Migrated")) and not top_level[key].live:
            found.append(f"dead function classified {status}: {key[1]} ({key[0]})")
    return found


def git_commit(folder):
    result = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=folder, capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else "unknown"


def _cell(text):
    return str(text).replace("|", "\\|").replace("\n", " ")


def build(r_tool_dir=R_TOOL_DIR, output=INVENTORY_PATH):
    """Write the inventory; return the list of problems (nothing is written when there are some)."""
    found = problems(r_tool_dir)
    if found:
        return found
    files, functions = scan(r_tool_dir)
    by_file = defaultdict(list)
    for function in functions:
        if not function.parent:
            by_file[function.file].append(function)

    # counts of code lines per status (sections) and of functions per status
    line_status, function_status = Counter(), Counter()
    for path, rfile in files.items():
        status = FILES[path][0]
        if status != LIVE:
            line_status[status] += rfile.n_code_lines
            continue
        outside = code_lines_outside_functions(r_tool_dir, rfile)
        for first, last, _, section_status, *_ in SECTIONS[path]:
            line_status[section_status] += sum(1 for line in outside if first <= line <= last)
        for function in by_file[path]:
            line_status[FUNCTIONS[(path, function.name)][0]] += _function_code_lines(r_tool_dir, function)
    for key, (status, *_) in FUNCTIONS.items():
        function_status[status] += 1

    lines = [
        "# Inventory of the R tool",
        "",
        "Generated by `validation/inventory/build_r_inventory.py`. Do not edit by hand: change",
        "`validation/inventory/r_classification.py` and run the script again.",
        "",
        f"R tool: `{Path(r_tool_dir).name}`, commit {git_commit(r_tool_dir)} (model code of the tag "
        f"`{R_REFERENCE_TAG}`). {len(files)} R files, {sum(f.n_lines for f in files.values())} lines, "
        f"{sum(f.n_code_lines for f in files.values())} code lines, "
        f"{sum(1 for f in functions if not f.parent)} top-level functions.",
        "",
        "Every R file has a status; every code line outside the functions of a live file belongs to one "
        "section; every top-level function has a status. The tests INV-001 to INV-004 check it.",
        "",
        "## How the dead code is found",
        "",
        "The scan reads the R code as text (comments and strings blanked). A file is **live** when one of the "
        "runners (`run_*.R`) loads it, directly or through another live file. A function is **live** when a "
        "live file calls it (name followed by `(`, or passed by name to `lapply`, `do.call`...) outside its "
        "own definition; a nested function lives with its parent. A function defined twice is classified "
        "on each copy: the copy loaded last is the one R runs.",
        "",
        "Branches that the runners never take (AoC steps, weighting 2, spline interpolation) are inside live "
        "files: they are found by reading, and classified as sections or functions with the decision.",
        "",
        "## Summary",
        "",
        "| Status | Code lines | Functions |",
        "|---|---|---|",
    ]
    for status in sorted(set(line_status) | set(function_status)):
        lines.append(f"| {status} | {line_status.get(status, 0)} | {function_status.get(status, 0)} |")
    lines += ["", "## Files", "", "| File | Lines | Code lines | Status | Note |", "|---|---|---|---|---|"]
    for path, rfile in files.items():
        status, note = FILES[path]
        lines.append(f"| `{path}` | {rfile.n_lines} | {rfile.n_code_lines} | {status} | {_cell(note)} |")

    lines += ["", "## Sections of the live files", "",
              "Code outside the functions, by line range.", "",
              "| File | Lines | What | Status | Python | Note |", "|---|---|---|---|---|---|"]
    for path in files:
        for first, last, what, status, target, note in SECTIONS.get(path, []):
            lines.append(f"| `{path}` | {first}-{last} | {_cell(what)} | {status} | {_cell(target)} | {_cell(note)} |")

    lines += ["", "## Functions", "", "| File | Function | Lines | Live | Status | Python | Note |",
              "|---|---|---|---|---|---|---|"]
    for path in files:
        for function in by_file[path]:
            status, target, note = FUNCTIONS[(path, function.name)]
            lines.append(f"| `{path}` | `{function.name}` | {function.first_line}-{function.last_line} | "
                         f"{'yes' if function.live else 'no'} | {status} | {_cell(target)} | {_cell(note)} |")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return []


def _function_code_lines(r_tool_dir, function):
    text = (Path(r_tool_dir) / function.file).read_text(encoding="latin-1")
    code = strip_comments_and_strings(text).splitlines()
    return sum(1 for line in code[function.first_line - 1:function.last_line] if line.strip())


if __name__ == "__main__":
    issues = build()
    if issues:
        print("The inventory is not consistent with the R tool:")
        print("\n".join(f"  - {issue}" for issue in issues))
        sys.exit(1)
    print(f"Inventory written: {INVENTORY_PATH}")
