"""Catalogue of the input checks for the users (tool/checks.md) against the checks of the tool."""

import ast
import re
import unittest

import paths
from tests.evidence import TraceableTestCase

CHECKS_DOC = paths.TOOL_DIR / "checks.md"
DOC_ROW = re.compile(r"^\| ((?:CHK|DH)-[A-Z0-9-]+) \| (error|warning) \|")
CODE_PREFIXES = ("CHK-", "DH-")


def tool_checks():
    """{(code, level)} of every error / warning call of the tool whose code is written in the call, and of the flags
    of the decision helper (warnings raised by tc/decision/analysis.py _flag(advice, log, code, ...))."""
    found = set()
    for path in sorted((paths.TOOL_DIR / "tc").rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            if (isinstance(node.func, ast.Attribute) and node.func.attr in ("error", "warning") and node.args
                    and isinstance(node.args[0], ast.Constant) and str(node.args[0].value).startswith(CODE_PREFIXES)):
                found.add((node.args[0].value, node.func.attr))
            if (isinstance(node.func, ast.Name) and node.func.id == "_flag" and len(node.args) > 2
                    and isinstance(node.args[2], ast.Constant) and str(node.args[2].value).startswith("DH-")):
                found.add((node.args[2].value, "warning"))
    return found


def documented_checks():
    """[(code, level)] of the rows of tool/checks.md, in their order."""
    return [match.groups() for line in CHECKS_DOC.read_text(encoding="utf-8").splitlines()
            if (match := DOC_ROW.match(line))]


class ChecksDocTest(TraceableTestCase):
    def test_every_check_documented(self):
        """[DOC-001] Every check code of the tool is in tool/checks.md, with its level, and only those

        Purpose: the entity reads a code in logs/input_checks.csv and looks it up in tool/checks.md; a code
            missing from the page, a wrong level (error stops the run, warning does not) or a code the tool
            no longer has would mislead it.
        Source: every log.error / log.warning call of tool/tc whose first argument is a CHK- or DH- code, and the
            flags of the decision helper (_flag calls of tc/decision/analysis.py), read with the Python parser;
            the tables of tool/checks.md.
        Expected: the same (code, level) pairs on both sides (129 codes: 123 CHK- and 6 DH-, a code that is both
            an error and a warning on two rows); no row given twice.
        """
        documented = documented_checks()
        in_tool = tool_checks()
        self.check_equal("rows given twice", sorted({row for row in documented if documented.count(row) > 1}), [])
        self.check_equal("in the tool, not in checks.md", sorted(in_tool - set(documented)), [])
        self.check_equal("in checks.md, not in the tool", sorted(set(documented) - in_tool), [])
        self.check_equal("number of codes", len({code for code, _ in in_tool}), 129)


if __name__ == "__main__":
    unittest.main()
