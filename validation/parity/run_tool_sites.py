"""Sites of the tool on an o-file folder, timed: the Python side of the benchmark of the site attributes (BEN-002).

Usage: python3 run_tool_sites.py <o-file folder> <peril code> [<output folder>]
Reads the portfolio (tc.exposure.portfolio.read_portfolio), then prints the seconds of
tc.exposure.sites.add_site_attributes alone, and the issues; writes SITE as <output folder>/SITE.parquet when an
output folder is given. Run in its own process, so that its peak memory can be measured alone.
"""

import sys
import time
from pathlib import Path

TOOL = Path(__file__).resolve().parents[2] / "tool"
sys.path.insert(0, str(TOOL))

from tc.common.issues import IssueLog  # noqa: E402
from tc.exposure.portfolio import read_portfolio  # noqa: E402
from tc.exposure.sites import add_site_attributes  # noqa: E402
from tc.inputs.ofiles import check_ofile_columns, find_ofiles  # noqa: E402
from tc.inputs.perils import run_peril_ids  # noqa: E402
from tc.inputs.referentials import REFERENTIALS_FILE, read_referentials  # noqa: E402

folder, code = sys.argv[1], sys.argv[2]
log = IssueLog()
referentials = read_referentials(TOOL / REFERENTIALS_FILE)
portfolio = read_portfolio(check_ofile_columns(find_ofiles(folder, log), log), run_peril_ids(code), log)
if portfolio is not None:
    started = time.perf_counter()
    add_site_attributes(portfolio, referentials, log)
    print(f"seconds {time.perf_counter() - started:.3f}")
for issue in log.issues:
    print(issue.describe())
if portfolio is not None and len(sys.argv) > 3:
    out = Path(sys.argv[3])
    out.mkdir(parents=True, exist_ok=True)
    portfolio["SITE"].write_parquet(out / "SITE.parquet")
