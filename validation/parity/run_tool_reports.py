"""Import reports of the tool on an o-file folder, timed: the Python side of the benchmark of the import reports
(BEN-006).

Usage: python3 run_tool_reports.py <o-file folder> <peril TE or CF> [<output folder>]
Reads the portfolio of the peril, then the site attributes and the NIV (as run_tool_niv.py); prints the seconds of
tc.exposure.reports alone (non_empty_fields on the portfolio as read, exposure_summary on the sites with their NIV),
and the issues. Writes in the output folder, when one is given: non_empty_fields.csv, one Parquet file per sheet of
the summary, cities.parquet (Id and city of the located sites) and the two workbooks of the run.
"""

import sys
import tempfile
import time
from pathlib import Path

TOOL = Path(__file__).resolve().parents[2] / "tool"
sys.path.insert(0, str(TOOL))

from tc.common.issues import IssueLog  # noqa: E402
from tc.exposure.niv import add_niv  # noqa: E402
from tc.exposure.portfolio import read_portfolio  # noqa: E402
from tc.exposure.reports import (exposure_summary, non_empty_fields, write_exposure_summary,  # noqa: E402
                                 write_non_empty_fields)
from tc.exposure.sites import add_site_attributes  # noqa: E402
from tc.inputs.ofiles import check_ofile_columns, find_ofiles  # noqa: E402
from tc.inputs.perils import run_peril_ids  # noqa: E402
from tc.inputs.referentials import REFERENTIALS_FILE, read_referentials  # noqa: E402

folder, code = sys.argv[1], sys.argv[2]
out = Path(sys.argv[3]) if len(sys.argv) > 3 else Path(tempfile.mkdtemp())
log = IssueLog()
referentials = read_referentials(TOOL / REFERENTIALS_FILE)
portfolio = read_portfolio(check_ofile_columns(find_ofiles(folder, log), log), run_peril_ids(code), log)
started = time.perf_counter()
fields = non_empty_fields(portfolio)
seconds = time.perf_counter() - started
if len(sys.argv) > 3:
    out.mkdir(parents=True, exist_ok=True)
    fields.write_csv(out / "non_empty_fields.csv")
    write_non_empty_fields(portfolio, out)
add_site_attributes(portfolio, referentials, log)
add_niv(portfolio, log)
started = time.perf_counter()
sheets, located = exposure_summary(portfolio["SITE"], referentials)
seconds += time.perf_counter() - started
print(f"seconds {seconds:.3f}")
for issue in log.issues:
    print(issue.describe())
if len(sys.argv) > 3:
    for sheet, table in sheets.items():
        table.write_parquet(out / f"{sheet}.parquet")
    located.select("Id", "city").write_parquet(out / "cities.parquet")
    write_exposure_summary(portfolio["SITE"], referentials, out)
