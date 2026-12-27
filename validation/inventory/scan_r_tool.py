"""Scan of the R tool: every R file, whether the runners source it, every function it defines and
where each function is called.

This is the factual base of the inventory (docs/r_inventory.md): the classification of each file
and function (r_classification.py) is checked against it by the tests, so that no R file and no R
function is forgotten by the migration.

What is measured, by reading the R code as text (no R needed):
    file       path relative to the R tool, number of lines, number of code lines (not blank,
               not comment), the R files that load it (a non-commented string naming the file:
               source(), hl_source(), sys.source(), file.path()), and whether it is live: loaded,
               directly or not, by one of the runners run_*.R
    function   name, file, first and last line (brace matching), the function it is nested in,
               the R files that call it (name followed by '(' or passed by name to lapply /
               sapply / do.call...), outside its own definition, and whether it is live: called
               from a live file (nested functions: live when their parent is)

Limits (written in the inventory): a function called only through a string built at run time,
or only from a file that is itself never sourced, shows as called; the classification says why
it is or is not migrated.

Usage:
    python3 validation/inventory/scan_r_tool.py [R tool folder]     prints a summary
"""

import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paths import R_TOOL_DIR  # noqa: E402

FUNCTION_DEFINITION = re.compile(r"^\s*([A-Za-z_.][A-Za-z0-9_.]*)\s*(?:<<-|<-|=)\s*function\s*\(", re.MULTILINE)
FILE_REFERENCE = re.compile(r"""["']([^"'\n]*\.R)["']""")
RUNNERS = ("run_import.R", "run_elt.R", "run_yelt.R", "run_visualisation.R")


@dataclass
class RFunction:
    name: str
    file: str
    first_line: int
    last_line: int
    callers: set = field(default_factory=set)       # R files that call the function
    parent: str = ""                                 # enclosing function, for a nested function
    live: bool = False                               # reached when the runners run

    @property
    def n_lines(self):
        return self.last_line - self.first_line + 1


@dataclass
class RFile:
    path: str                  # relative to the R tool, with '/'
    n_lines: int
    n_code_lines: int
    sourced_by: set = field(default_factory=set)
    functions: list = field(default_factory=list)
    live: bool = False


def strip_comments_and_strings(text):
    """R code with comments and string contents blanked (same length and line breaks), so that
    braces and names inside them are not counted."""
    out, i, n = [], 0, len(text)
    while i < n:
        char = text[i]
        if char == "#":
            end = text.find("\n", i)
            end = n if end == -1 else end
            out.append(" " * (end - i))
            i = end
        elif char in "\"'`":
            j = i + 1
            while j < n and text[j] != char:
                j += 2 if text[j] == "\\" else 1
            j = min(j, n - 1)
            segment = text[i:j + 1]
            out.append(char + re.sub(r"[^\n]", " ", segment[1:-1]) + char if len(segment) > 1 else segment)
            i = j + 1
        else:
            out.append(char)
            i += 1
    return "".join(out)


def function_end(code, start):
    """Index of the closing brace of the function whose definition starts at start (code without
    comments and strings); a function without braces ends at the end of its line."""
    paren = code.find("(", code.find("function", start))
    depth, i = 0, paren
    while i < len(code):                       # skip the argument list
        depth += {"(": 1, ")": -1}.get(code[i], 0)
        if depth == 0:
            break
        i += 1
    j = i + 1
    while j < len(code) and code[j] in " \t\r\n":
        j += 1
    if j >= len(code) or code[j] != "{":
        end = code.find("\n", j)
        return len(code) - 1 if end == -1 else end
    depth = 0
    for k in range(j, len(code)):
        depth += {"{": 1, "}": -1}.get(code[k], 0)
        if depth == 0:
            return k
    return len(code) - 1


def line_of(text, index):
    return text.count("\n", 0, index) + 1


def scan(r_tool_dir=R_TOOL_DIR):
    """Files and functions of the R tool: (dict path -> RFile, list of RFunction)."""
    r_tool_dir = Path(r_tool_dir)
    files, functions, codes = {}, [], {}
    for path in sorted(r_tool_dir.rglob("*.R")):
        if ".git" in path.parts:
            continue
        relative = path.relative_to(r_tool_dir).as_posix()
        text = path.read_text(encoding="latin-1")
        code = strip_comments_and_strings(text)
        codes[relative] = (text, code)
        n_code = sum(1 for line in code.splitlines() if line.strip())
        files[relative] = RFile(relative, text.count("\n") + (0 if text.endswith("\n") else 1), n_code)
        for match in FUNCTION_DEFINITION.finditer(code):
            start = match.start(1)
            end = function_end(code, match.start())
            function = RFunction(match.group(1), relative, line_of(text, start), line_of(text, end))
            functions.append(function)
            files[relative].functions.append(function)

    # who loads whom: a non-commented string ending in .R that names a file of the tool (its end:
    # folder/file.R, or its name alone in file.path(app_dir, "headless", "file.R"))
    for relative, (text, _) in codes.items():
        for match in FILE_REFERENCE.finditer(text):
            if _is_commented(text, match.start()):
                continue
            target = match.group(1).lstrip("/")
            for candidate in files:
                if candidate == target or candidate.endswith("/" + target):
                    files[candidate].sourced_by.add(relative)

    # nesting: a function defined inside another one of the same file
    for function in functions:
        enclosing = [other for other in files[function.file].functions if other is not function
                     and other.first_line <= function.first_line and function.last_line <= other.last_line
                     and (other.first_line, -other.last_line) != (function.first_line, -function.last_line)]
        if enclosing:
            function.parent = max(enclosing, key=lambda other: other.first_line).name

    # who calls each function, outside its own definition
    for function in functions:
        pattern = re.compile(rf"(?<![A-Za-z0-9_.$@]){re.escape(function.name)}(?![A-Za-z0-9_.])")
        for relative, (text, code) in codes.items():
            for match in pattern.finditer(code):
                line = line_of(code, match.start())
                if relative == function.file and function.first_line <= line <= function.last_line:
                    continue
                after = code[match.end():match.end() + 40].lstrip()
                if after.startswith(("<-", "<<-", "=")) and not after.startswith("=="):
                    continue                     # assignment of a variable of the same name
                if after.startswith("(") or _passed_by_name(code, match.start()):
                    function.callers.add(relative)

    # liveness: files loaded from the runners, then functions called from a live file
    live, frontier = set(), [name for name in RUNNERS if name in files]
    while frontier:
        current = frontier.pop()
        if current not in live:
            live.add(current)
            frontier += [path for path, rfile in files.items() if current in rfile.sourced_by]
    for path in live:
        files[path].live = True
    for function in functions:
        function.live = bool(function.callers & live) and files[function.file].live
    for function in functions:     # a nested function lives and dies with its parent
        if function.parent:
            parent = next(f for f in files[function.file].functions if f.name == function.parent
                          and f.first_line <= function.first_line <= f.last_line)
            function.live = parent.live
    return files, functions


def _is_commented(text, index):
    line_start = text.rfind("\n", 0, index) + 1
    return "#" in text[line_start:index]


def _passed_by_name(code, index):
    """The name is an argument (lapply(x, f), do.call(f, ...), FUN = f), not a call."""
    before = code[max(0, index - 60):index].rstrip()
    return before.endswith((",", "(", "FUN =", "FUN=", "=")) and not before.endswith(("<-", "<<-"))


if __name__ == "__main__":
    tool = Path(sys.argv[1]) if len(sys.argv) > 1 else R_TOOL_DIR
    scanned_files, scanned_functions = scan(tool)
    for rfile in scanned_files.values():
        print(f"{'LIVE' if rfile.live else 'DEAD'} {rfile.path}: {rfile.n_lines} lines, {rfile.n_code_lines} "
              f"code lines, loaded by {sorted(rfile.sourced_by) or '-'}")
        for function in rfile.functions:
            if function.parent:
                continue
            print(f"    {'live' if function.live else 'DEAD'} {function.name} [{function.first_line}-"
                  f"{function.last_line}] called from {sorted(function.callers) or 'nowhere'}")
