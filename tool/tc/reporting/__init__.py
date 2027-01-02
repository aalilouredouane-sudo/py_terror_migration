"""Reports of the runs: self-contained HTML pages, Excel workbooks and CSV tables.

    html.py     the page of a report (assets/), its data inlined as JSON (copy of the multiline tool)
    excel.py    styles of the workbooks (copy of the multiline tool)
    tables.py   the CSV tables of details/ (copy of the multiline tool)
    assets/     report.html, report.css, common.js (copies of the multiline tool, header of the TC tool) and the
                script of each page: decision_helper.js (decision helper run, adapted to the RunIDs of the TC tool)

Phase 7 brings what the decision helper page needs; phase 8 adds the report of the runs (report.html) on the same
base, so that both tools show the same things the same way.
"""
