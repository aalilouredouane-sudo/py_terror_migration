"""Industrial sites of the tool on an o-file folder, timed: the Python side of the benchmark of industrial site failure
(BEN-005).

Usage: python3 run_tool_industrial.py <o-file folder> <extraction threshold> [<output folder>]
Reads the portfolio of Conflagration, the site attributes and the NIV (as run_tool_niv.py), then prints the seconds of
tc.exposure.industrial (industrial_sites, write_industrial_areas) alone, and the issues; writes the tables
Industrial_1, Industrial_2, Industrial_1_summary, Industrial_2_summary (Parquet), selection.csv (positions) and the
area folder Industrial_sites_areas/ in the output folder when one is given.
"""

import sys
import tempfile
import time
from pathlib import Path

TOOL = Path(__file__).resolve().parents[2] / "tool"
sys.path.insert(0, str(TOOL))

import polars as pl  # noqa: E402

from tc.common.issues import IssueLog  # noqa: E402
from tc.exposure.industrial import industrial_sites, write_industrial_areas  # noqa: E402
from tc.exposure.niv import add_niv  # noqa: E402
from tc.exposure.portfolio import read_portfolio  # noqa: E402
from tc.exposure.sites import add_site_attributes  # noqa: E402
from tc.inputs.ofiles import check_ofile_columns, find_ofiles  # noqa: E402
from tc.inputs.perils import run_peril_ids  # noqa: E402
from tc.inputs.referentials import REFERENTIALS_FILE, read_referentials  # noqa: E402

folder, threshold = sys.argv[1], float(sys.argv[2])
out = Path(sys.argv[3]) if len(sys.argv) > 3 else Path(tempfile.mkdtemp())
log = IssueLog()
referentials = read_referentials(TOOL / REFERENTIALS_FILE)
portfolio = read_portfolio(check_ofile_columns(find_ofiles(folder, log), log), run_peril_ids("CF"), log)
add_site_attributes(portfolio, referentials, log)
add_niv(portfolio, log)
started = time.perf_counter()
found = industrial_sites(portfolio["SITE"], referentials, threshold, log)
if found["extracted"].height:
    write_industrial_areas(found["extracted"], out / "Industrial_sites_areas")
print(f"seconds {time.perf_counter() - started:.3f}")
for issue in log.issues:
    print(issue.describe())
if len(sys.argv) > 3:
    for kind in (1, 2):
        found["types"][kind].write_parquet(out / f"Industrial_{kind}.parquet")
        found["summaries"][kind].write_parquet(out / f"Industrial_{kind}_summary.parquet")
    pl.DataFrame({"selected": found["selection"]}).write_csv(out / "selection.csv")
