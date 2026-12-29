"""Import run of the tool on an input folder, in its own process: the Python side of the benchmark of the whole
import (BEN-004).

Usage: python3 run_tool_import.py <input folder (with parameters.xlsx)> <run folder> [mapping=yes]
Runs tc.run.orchestration.run as python main.py <inputs> <outputs> import does, with the given run folder; exits
with the exit code of the run. Run in its own process, so that its time and peak memory can be measured alone.
"""

import sys
from pathlib import Path

TOOL = Path(__file__).resolve().parents[2] / "tool"
sys.path.insert(0, str(TOOL))

from tc.run import orchestration  # noqa: E402

inputs, run_dir = Path(sys.argv[1]), Path(sys.argv[2])
sys.exit(orchestration.run(inputs, run_dir.parent, "import", mapping_done=sys.argv[3:] == ["mapping=yes"],
                           run_dir=run_dir))
