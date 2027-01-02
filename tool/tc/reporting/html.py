"""Page of a report: assets/report.html with its style sheet and script inlined, and its data as JSON.

Copy of the multiline tool (multiline/reporting/html.py, template and _json; decision of 2026-12-25: no link
between the two tools). One file that needs no internet access: the script is assets/common.js (helpers and
charts shared by the pages) followed by the script of the page (decision_helper.js for the decision helper).
"""

import json
from pathlib import Path

ASSETS_DIR = Path(__file__).resolve().parent / "assets"


def _json(data):
    """JSON safe inside a <script> element."""
    return (json.dumps(data, allow_nan=False, separators=(",", ":"))
            .replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026"))


def template(script):
    """Page of a report (assets/report.html) with its style sheet and script inlined (one file); __TITLE__ and
    __DATA__ are left for the caller."""
    def asset(name):
        return (ASSETS_DIR / name).read_text(encoding="utf-8")
    return (asset("report.html").replace("__STYLE__", asset("report.css"))
            .replace("__SCRIPT__", asset("common.js") + asset(script)))
