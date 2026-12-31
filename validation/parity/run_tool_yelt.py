"""YELT run of the tool on an input folder, in its own process: the Python side of the benchmark of the YELT (BEN-008).

Usage: python3 run_tool_yelt.py <input folder (with parameters.xlsx)> <run folder>
Runs tc.run.orchestration.run as python main.py <inputs> <outputs> yelt does, with the given run folder; exits with
the exit code of the run. Run in its own process, so that its time and peak memory can be measured alone.
"""

import sys
from pathlib import Path

TOOL = Path(__file__).resolve().parents[2] / "tool"
sys.path.insert(0, str(TOOL))

from tc.run import orchestration  # noqa: E402

if __name__ == "__main__":
    inputs, run_dir = Path(sys.argv[1]), Path(sys.argv[2])
    sys.exit(orchestration.run(inputs, run_dir.parent, "yelt", run_dir=run_dir))
