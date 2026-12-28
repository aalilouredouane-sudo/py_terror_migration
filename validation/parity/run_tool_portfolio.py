"""Portfolio of the tool on an o-file folder, timed: the Python side of the import benchmark (BEN-001).

Usage: python3 run_tool_portfolio.py <o-file folder> <peril code> [<output folder>]
Prints the seconds of tc.exposure.portfolio.read_portfolio (o-files found, checked, read and filtered) and
writes each table as <output folder>/<TABLE>.parquet when an output folder is given. Run in its own process, so
that its peak memory can be measured alone.
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tool"))

from tc.common.issues import IssueLog  # noqa: E402
from tc.inputs.ofiles import check_ofile_columns, find_ofiles  # noqa: E402
from tc.inputs.perils import run_peril_ids  # noqa: E402
from tc.exposure.portfolio import read_portfolio  # noqa: E402

folder, code = sys.argv[1], sys.argv[2]
log = IssueLog()
started = time.perf_counter()
portfolio = read_portfolio(check_ofile_columns(find_ofiles(folder, log), log), run_peril_ids(code), log)
print(f"seconds {time.perf_counter() - started:.3f}")
for issue in log.issues:
    print(issue.describe())
if portfolio is not None and len(sys.argv) > 3:
    out = Path(sys.argv[3])
    out.mkdir(parents=True, exist_ok=True)
    for table, data in portfolio.tables.items():
        data.write_parquet(out / f"{table}.parquet")
