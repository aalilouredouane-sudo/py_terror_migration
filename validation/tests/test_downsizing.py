"""Tests of phase 6: the downsizing of the YELT to the catfiles (tc/downsizing, step yelt of tc/yelt/run.py).

The YELT of the tool is R's when it is given R's draws (YLT-005): these tests start from it, so that a gap to R's
catfiles can only come from the downsizing.
"""

import atexit
import filecmp
import json
import re
import subprocess
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

from tc.common.issues import IssueLog, WARNING
from tc.downsizing.catfiles import downsized_rows, no_segment_catfile, pool_catfile
from tc.downsizing.lobs import catfile_lob_yelt, catfile_lobs_of, check_segments, segments_of, stec_lob_groups
from tc.downsizing.metrics import CONVERGENCE_TRIALS_FILE, FIGURES_FILE, run_figures
from tc.inputs.catfile_mapping import read_catfile_mapping
from tc.common.layout import CATFILES_DIR, DOWNSIZING_DIR, RUN_INFO_FILE, YELT_FULL_SIZE_DIR
from tc.run import orchestration
from tests.evidence import TraceableTestCase
from tests.test_yelt_elts import same_or_15th_digit
from tests.test_yelt_run import NOT_AS_R, YELT_CASES, benchmark_runs
from tests.yelt_cases import (dump_case, r_draws, r_numbers, r_params, r_run_folder, run_r_dump, run_yelt_case,
                              yelt_inputs)

from paths import BENCHMARK_OFILES, PARITY_DIR, R_TOOL_DIR, r_environment, rscript

R_DOWNSIZED = Path("YELT_downsized_final")
R_FULL_SIZE = Path("YELT_full_size")
FIRST_EVENT_ID = 1000
# DWN-002: three Clymene LoBs; STEC LoB S is in the names of GS and US (R's grep takes them), segment Non_Life has a "_"
MAPPING = ("LobSTEC,Segment,Entity,Network,BusinessUnit,LoBName,Harp_Clymene_Lob\n"
           "GS,Property,E1,AGENT,BU_1,LOB_1,Clymene_A\nS,Property,E1,AGENT,BU_2,LOB_2,Clymene_B\n"
           "US,Non_Life,E1,BROKER,BU_3,LOB_3,Clymene_C\n")


def small_yelt(zero_loss):
    """YELT of 3 years, 1 or 2 events a year, every Clymene LoB with a loss (zero_loss: Clymene_B 0 in year 2)."""
    losses = np.array([[100.5, 200.25, 300.0], [110.0, 0.0 if zero_loss else 50.0, 70.0], [1.5, 2.5, 3.5],
                       [400.0, 500.0, 600.0]])
    frame = pd.DataFrame({"EVENTID": [1, 2, 3, 4], "YEAR": [1, 2, 2, 3], "AREA": ["Bern", "Geneva", "Bern", "Zurich"],
                          "LAT": [46.9, 46.2, 46.9, 47.4], "LON": [7.4, 6.1, 7.4, 8.5],
                          "TNT": [250.0, 300.0, 900.0, 60.0]})
    frame[["Clymene_A", "Clymene_B", "Clymene_C"]] = losses
    frame["TOTAL_LOSS"] = losses.sum(axis=1)
    return frame


def read_r_dump(path):
    """A table written by dump_r_catfiles.R: hexadecimal doubles as floats."""
    frame = pd.read_csv(path, dtype=str, keep_default_na=False)
    for column in frame.columns:
        if frame[column].str.startswith(("0x", "-0x")).any():
            frame[column] = r_numbers(frame[column])
    return frame


def linear_cases():
    """The cases of the R campaign R runs, in linear interpolation (the tool refuses the others: NOT_AS_R)."""
    return [case for case in YELT_CASES if case not in NOT_AS_R
            and r_params(case).get("interpolation", "linear") == "linear"]


def compare_catfile(mine, theirs, shifted, same=same_or_15th_digit):
    """Fields beyond one unit of the 15th digit (or not the same for same), or with another decimal mark, between two catfiles (f1: ; and
    decimal comma); with shifted, the EVENTID of the tool is R's + 1 (R numbers the events from the first event
    ID - 1, R tool KNOWN_ISSUES YELT-36). Returns (fields, list of the first gaps)."""
    a = mine.read_text(encoding="utf-8").splitlines()
    b = theirs.read_text(encoding="utf-8").splitlines()
    if len(a) != len(b):
        return 0, [("lines", len(a), len(b))]
    separator = ";" if mine.name.startswith("f1_") else ","
    header = b[0].split(separator)
    if a[0] != b[0]:
        return 0, [("header", a[0], b[0])]
    event = header.index("EVENTID") if "EVENTID" in header else None
    fields, far = 0, []
    for x, y in zip(a[1:], b[1:]):
        for index, (u, v) in enumerate(zip(x.split(separator), y.split(separator))):
            fields += 1
            if shifted and index == event:
                if int(u) != int(v) + 1:
                    far.append(("EVENTID", u, v))
            elif ("," in u, "." in u) != ("," in v, "." in v):        # the decimal mark of the format
                far.append((header[index], u, v))
            elif not same(u.replace(",", "."), v.replace(",", ".")):
                far.append((header[index], u, v))
    return fields, far[:3]


def _compared(mine, theirs, shifted, same, beyond):
    """compare_catfile with same; the fields beyond the 15th digit go to beyond (when given)."""
    if beyond is not None and same is not same_or_15th_digit:
        beyond.extend((theirs.name, *gap) for gap in compare_catfile(mine, theirs, shifted)[1])
    return compare_catfile(mine, theirs, shifted, same)


def check_downsizing(test, label, r_dir, run_dir, same=same_or_15th_digit, beyond=None):
    """Check the downsizing files of a tool run (run_dir) against R's (r_dir: YELT_full_size and
    YELT_downsized_final of dump_r_yelt.R), as DWN-001 expects, every field compared with same (default: within
    one unit of the 15th digit); returns (files, fields) compared. beyond: list receiving (file, column, mine, R's)
    for the first fields of each file beyond the 15th digit (information, when same is looser)."""
    files = fields = 0
    gaps = "fields beyond the 15th digit" if same is same_or_15th_digit else f"fields beyond {same.__doc__}"
    for name in sorted((r_dir / R_FULL_SIZE).glob("*.csv")):
        compared, far = _compared(run_dir / YELT_FULL_SIZE_DIR / name.name, name, False, same, beyond)
        test.check_equal(f"{label} {name.name}: {gaps}", far, [])
        files, fields = files + 1, fields + compared
    for run_folder in sorted((r_dir / R_DOWNSIZED).iterdir()):
        mine_dir = run_dir / CATFILES_DIR / run_folder.name
        r_catfiles = sorted(path.name for path in run_folder.glob("f*.csv"))
        test.check_equal(f"{label} {run_folder.name}: catfiles", sorted(path.name for path in
                                                                       mine_dir.glob("*.csv")), r_catfiles)
        for name in r_catfiles:
            shifted = not name.endswith("_no_segment.csv")
            compared, far = _compared(mine_dir / name, run_folder / name, shifted, same, beyond)
            test.check_equal(f"{label} {run_folder.name} {name}: {gaps}"
                             + (" (EVENTID: R's + 1)" if shifted else ""), far, [])
            files, fields = files + 1, fields + compared
        convergence = next(run_folder.glob("*_convergence.csv"))
        mine = (run_dir / DOWNSIZING_DIR / convergence.name).read_text(encoding="utf-8").splitlines()
        theirs = convergence.read_text(encoding="utf-8").splitlines()
        far = [(x, y) for line_a, line_b in zip(mine, theirs)
               for x, y in zip(line_a.split(","), line_b.split(",")) if not same(x, y)]
        test.check_equal(f"{label} {convergence.name}: R's rows, {gaps}",
                         (len(mine) - 1, far[:3]), (len(theirs), []))
        values = {line.split(",")[0]: line.split(",")[1:] for line in theirs[1:]}
        expected = [float(a) - float(b) for a, b in zip(values["200"], values["PP_mean"])]
        stec = [float(value) for value in mine[len(theirs)].split(",")[1:]]
        test.check_close(f"{label} {convergence.name}: STEC simulated", stec[0], expected[0], rel_tol=1e-12)
        test.check_close(f"{label} {convergence.name}: STEC downsized", stec[1], expected[1], rel_tol=1e-12)
        files += 1
    return files, fields


def check_figures(test, case, run_dir):
    """Check the AEP_OEP and YELT_convergence files of a tool run (run_dir) of a case of the R campaign against
    the result workbook of each RunID of the campaign, as DWN-003 expects; returns (workbooks, values, STEC LoBs
    not compared: YELT-37)."""
    close = lambda a, b: abs(float(a) - float(b)) <= max(1e-9 * abs(float(b)), 0.01)   # noqa: E731
    workbooks = values = stec_lobs_apart = 0
    mapping = read_catfile_mapping(r_params(case)["mapping_clymene_file"], IssueLog())
    groups = stec_lob_groups(mapping)
    columns = ["EVENTID", "YEAR", "AREA", "LAT", "LON", "TNT", "TOTAL_LOSS"] + mapping.catfile_lobs()
    info = json.loads((run_dir / RUN_INFO_FILE).read_text(encoding="utf-8"))["outputs"]["yelt"]["downsizing"]
    campaign = r_run_folder(case) / "YELT" / "YELT_Central" / R_DOWNSIZED
    for run_folder in sorted(campaign.iterdir()):
        run_id = run_folder.name.removeprefix("RunID_")
        book = r_workbook(next(run_folder.glob("*_Results_template_*.xlsx")))
        mine = read_figures(run_dir / DOWNSIZING_DIR / FIGURES_FILE.format(run=run_id))
        far, compared = [], 0

        def compare(where, a, b):
            nonlocal compared
            compared += 1
            if not close(a, b):
                far.append((where, a, b))

        summary = book["Summary"]
        for row in summary[1:11]:
            rp = int(row[0])
            for index, part in ((1, "property"), (2, "supplement"), (3, "complete")):
                compare(f"AEP {part} {rp}", mine[("total", part)][f"AEP_{rp}"], row[index])
                compare(f"OEP {part} {rp}", mine[("total", part)][f"OEP_{rp}"], row[index + 4])
        for row, statistic in zip(summary[1:6], ("mean", "sd", "non_zero_frequency", "aep_200", "stec")):
            for index, part in ((10, "property"), (11, "supplement"), (12, "complete")):
                compare(f"{statistic} {part}", mine[("total", part)][statistic], row[index])
        blocks = r_blocks(book["Detail_per_lobs"])
        for level, aep_title, oep_title in (("catfile_lob", "AEP at [lob x segment level]",
                                             "OEP at [lob x segment level]"),
                                            ("stec_lob", "AEP at lob level", "OEP at lob level")):
            names = [name for (lob_level, name) in mine if lob_level == level]
            aep_header, aep_rows = blocks[aep_title]
            oep_header, oep_rows = blocks[oep_title]
            r_names = [name.removeprefix("AEP.") for name in aep_header[1:]]
            if level == "catfile_lob":
                test.check_equal(f"{case} {run_id}: catfile LoBs of Detail_per_lobs",
                                 r_names, [r_column_name(name) for name in names])
                pairs = list(zip(names, range(1, len(names) + 1)))
            else:
                pairs = []
                for position, name in enumerate(r_names, start=1):
                    if name in groups and r_grep_is_exact(name, groups, columns):
                        pairs.append((name, position))
                    else:
                        stec_lobs_apart += 1
            for name, position in pairs:
                figures = mine[(level, name)]
                for row, statistic in zip(aep_rows[:3], ("mean", "sd", "non_zero_frequency")):
                    compare(f"{name} {statistic}", figures[statistic], row[position])
                for row in aep_rows[3:]:
                    compare(f"{name} AEP {row[0]}", figures[f"AEP_{int(row[0])}"], row[position])
                for row in oep_rows:
                    compare(f"{name} OEP {row[0]}", figures[f"OEP_{int(row[0])}"], row[position])
        convergence = pd.read_csv(run_dir / DOWNSIZING_DIR / CONVERGENCE_TRIALS_FILE.format(run=run_id))
        r_rows = book["YELT_Convergence"][1:]
        test.check_equal(f"{case} {run_id}: N of the convergence", list(convergence["N_simu"]),
                         [int(row[0]) for row in r_rows])
        for row, (_, line) in zip(r_rows, convergence.iterrows()):
            for index, column in ((1, "mean"), (2, "AEP 200"), (3, "STEC")):
                compare(f"convergence {row[0]} {column}", line[column], row[index])
        complete = mine[("total", "complete")]
        for key, statistic in (("stec_downsized", "stec"), ("mean_downsized", "mean"),
                               ("aep_200_downsized", "aep_200")):
            compare(f"run_info {key}", info[run_id][key], complete[statistic])
        test.check_equal(f"{case} {run_id}: values beyond 0.01 or 1e-9 relative of R's workbook",
                         far[:3], [])
        workbooks, values = workbooks + 1, values + compared
    return workbooks, values, stec_lobs_apart


_CAMPAIGN = {}


def campaign_runs():
    """The R dump and the tool runs of the linear cases, made once for DWN-001 and DWN-003: {"cases", "process"
    (the R dump), "r_dir" and "run_dir" (case: folder), "exit" (case: (exit code, error codes))}."""
    if not _CAMPAIGN:
        root = tempfile.TemporaryDirectory(prefix="tc_downsizing_tests_")
        atexit.register(root.cleanup)
        root = Path(root.name)
        cases = linear_cases()
        out = root / "r"
        process = run_r_dump([dump_case(case) for case in cases], out)
        runs = {"cases": cases, "process": process, "r_dir": {}, "run_dir": {}, "exit": {}}
        for case in cases:
            r_dir = runs["r_dir"][case] = out / case
            if process.returncode or (r_dir / "error.txt").exists():
                continue
            run_dir = runs["run_dir"][case] = root / f"run_{case}"
            runs["exit"][case] = run_yelt_case(yelt_inputs(root, case), run_dir, r_draws(r_dir))
        _CAMPAIGN.update(runs)
    return _CAMPAIGN


def r_workbook(path):
    """{sheet: [rows]} of the sheets of R's result workbook the tool computes (Summary, Detail_per_lobs,
    YELT_Convergence), rows without empty cells at their end."""
    import openpyxl
    book = openpyxl.load_workbook(path, read_only=True, data_only=True)
    sheets = {}
    for name in book.sheetnames:
        if name.startswith(("Summary_RunID", "Detail_per_lobs", "YELT_Convergence")):
            sheet = book[name]
            sheet.reset_dimensions()
            rows = [list(row) for row in sheet.iter_rows(values_only=True)]
            sheets[name.split("_RunID")[0]] = [row[:max(i for i, v in enumerate(row) if v is not None) + 1]
                                              for row in rows if any(v is not None for v in row)]
    book.close()
    return sheets


def r_blocks(rows):
    """{title: (header, rows)} of the blocks of the Detail_per_lobs sheet (a title row, a header, the rows)."""
    blocks, title = {}, None
    for row in rows:
        if len(row) == 1 and isinstance(row[0], str):
            title = row[0]
            blocks[title] = (None, [])
        elif blocks[title][0] is None:
            blocks[title] = (row, [])
        else:
            blocks[title][1].append(row)
    return blocks


def r_column_name(name):
    """A name as R's data.frame writes it (check.names: other characters than letters, digits, "." and "_" as
    ".")."""
    return re.sub(r"[^A-Za-z0-9._]", ".", name)


def r_grep_is_exact(stec_lob, groups, columns):
    """True when R's text search of the STEC LoB (grep in the names of the downsized table) takes exactly its
    catfile LoBs (otherwise R's "AEP at lob level" is wrong for it: YELT-37)."""
    return sorted(column for column in columns if re.search(stec_lob, column)) == sorted(groups[stec_lob])


def read_figures(path):
    """{(level, name): {column: float}} of RunID_<run>_AEP_OEP.csv."""
    frame = pd.read_csv(path, dtype={"level": str, "name": str}, keep_default_na=False)
    return {(row["level"], row["name"]): {key: float(value) for key, value in row.items()
                                          if key not in ("level", "name")} for row in frame.to_dict("records")}


class DownsizingTest(TraceableTestCase):

    def setUp(self):
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()
        super().tearDown()

    def test_catfiles_like_r(self):
        """[DWN-001] From R's YELT, the downsized years, the catfiles and the full-size KPI of the R campaign

        Purpose: the catfiles are the deliverable of the tool, read by ReMetrica: from the YELT R simulated, the
            tool must keep the same 50,000 years, write the same catfiles (segments, no_segment, pool_property) in
            both formats and the same KPI of the YELT in catfile LoBs, every RunID of every case R runs.
        Source: the 24 cases of the R campaign R runs in linear interpolation (tag headless-v1.0-evidence; 50,000
            and 500,000 years, two RunIDs, first event ID 1000, weights, adjustments, gas leak, industrial):
            validation/parity/dump_r_yelt.R runs get_YELT recording R's draws, then the lines 1-964 of
            yelt/3 - report_downsizing.R (its files are the campaign's: checked); the tool: python main.py
            <inputs> <outputs> yelt with R's draws (tc.yelt.run, tc/downsizing).
        Expected: exit code 0, no error; the files of R's YELT_full_size (Complete KPI and scenario) and of each
            RunID of YELT_downsized_final, every field within one unit of its 15th significant digit, except the
            decisions of 2026-12-31: the EVENTID of the segment and pool_property catfiles is R's + 1 (R starts
            them at the first event ID - 1: YELT-36); the convergence file has R's rows and one more, the STEC
            (AEP 200 - mean) simulated and downsized, equal to R's AEP 200 - PP_mean. R's dump equals the campaign
            file by file.
        """
        if rscript() is None:
            self.skipTest("Rscript of R 3.5.2 not found (set TC_RSCRIPT)")
        runs = campaign_runs()
        cases = runs["cases"]
        self.assertEqual(runs["process"].returncode, 0, runs["process"].stderr[-3000:])
        files = fields = 0
        for case in cases:
            r_dir = runs["r_dir"][case]
            for name in ("error.txt", "downsizing_error.txt"):
                self.assertFalse((r_dir / name).exists(), f"{case}: R stopped ({name})")
            campaign = r_run_folder(case) / "YELT" / "YELT_Central"
            dumped = sorted(path.relative_to(campaign) for folder in (R_DOWNSIZED, R_FULL_SIZE)
                            for path in (campaign / folder).glob("**/*.csv") if "Macro_Zones" not in path.parts)
            self.check_true(f"{case}: R's dump equals the campaign", all(
                filecmp.cmp(r_dir / name, campaign / name, shallow=False) for name in dumped), f"{len(dumped)} files")
            run_dir = runs["run_dir"][case]
            self.check_equal(f"{case}: exit code and errors", runs["exit"][case], (orchestration.EXIT_DONE, set()))
            compared = check_downsizing(self, case, r_dir, run_dir)
            files, fields = files + compared[0], fields + compared[1]
        self.check_equal("cases compared", len(cases), 24)
        self.check_true("files and fields compared with R (information)", True, f"{files} files, {fields:,} fields")

    def test_figures_like_r(self):
        """[DWN-003] From R's YELT, the AEP, OEP and STEC of R's result workbook

        Purpose: the mean, AEP 200 and STEC of the catfiles are the figures the entity reports; the tool writes
            them (details/downsizing, run_info.json) before the workbook (phase 8): they must be R's, at every
            level R reports them, and R's grid of convergence of the full-size YELT.
        Source: the runs of DWN-001 (R's YELT, the 24 linear cases of the campaign) and the campaign's
            RenYY_<entity>_<peril>_<currency>_Results_template_RunID_<run>.xlsx of each RunID (sheets
            Summary_RunID, Detail_per_lobs, YELT_Convergence: yelt/3 - report_downsizing.R lines 1085-1372);
            the tool: RunID_<run>_AEP_OEP.csv and RunID_<run>_YELT_convergence.csv (tc/downsizing/metrics.py).
        Expected: every value within 0.01 or 1e-9 relative: Summary (AEP and OEP of each RP, property,
            supplement, complete; mean, sd, frequency of years with a loss, AEP 200, STEC), each catfile LoB (same
            names, same order), each STEC LoB R's text search takes exactly (the others differ by decision,
            YELT-37: counted), the convergence rows (same N); run_info.json holds the STEC, mean and AEP 200 of
            the Summary.
        """
        if rscript() is None:
            self.skipTest("Rscript of R 3.5.2 not found (set TC_RSCRIPT)")
        runs = campaign_runs()
        self.assertEqual(runs["process"].returncode, 0, runs["process"].stderr[-3000:])
        workbooks = values = stec_lobs_apart = 0
        for case in runs["cases"]:
            counted = check_figures(self, case, runs["run_dir"][case])
            workbooks, values, stec_lobs_apart = (workbooks + counted[0], values + counted[1],
                                                  stec_lobs_apart + counted[2])
        self.check_equal("cases compared", len(runs["cases"]), 24)
        self.check_true("workbooks and values compared with R (information)", True,
                        f"{workbooks} workbooks, {values:,} values, {stec_lobs_apart} STEC LoBs R's text search "
                        "takes wrongly (YELT-37, not compared)")

    def test_decisions_against_r(self):
        """[DWN-002] The three catfile faults of R are corrected, the fourth kept with a warning

        Purpose: R's catfile functions have faults that change the catfiles without message; the decisions of
            2026-12-31 correct three of them and keep one with a warning: this test runs R's own functions on a
            small YELT made to show each fault, and checks what the tool writes instead.
        Source: yelt/3 - report_downsizing_functions.R (from_clymene_to_lob_catfile, catfile_segment,
            from_ManMade_to_pool_catfile) called as yelt/3 - report_downsizing.R calls them
            (validation/parity/dump_r_catfiles.R, R 3.5.2, data.table 1.12.8); the tool: tc/downsizing/lobs.py,
            tc/downsizing/catfiles.py, tc/downsizing/metrics.py; a YELT of 3 years and 4 events, Clymene LoBs A, B,
            C mapped to Property_GS, Property_S and Non_Life_US, first event ID 1000, every loss positive, then B 0
            in year 2.
        Expected: the YELT in catfile LoBs equal to R's; no_segment: R takes for S every column whose name holds
            an "S" (GS, S, US and TOTAL_LOSS) and names the third one Life (second part of Non_Life_US), the tool
            writes GS, S, US, each its own losses, and so are the figures at lob level of the result workbook
            (YELT-37); pool_property: R writes no row when every loss is positive, the tool one row per event and
            LoB (YELT-38); with a loss of 0, R's rows, EVENTID R's + 1 (R: from the first
            event ID - 1, YELT-36); segments: Non_Life cut to Non as R, with the warning CHK-CATFILE-SEGMENT.
        """
        if rscript() is None:
            self.skipTest("Rscript of R 3.5.2 not found (set TC_RSCRIPT)")
        mapping_file = self.root / "mapping.csv"
        mapping_file.write_text(MAPPING, encoding="utf-8")
        log = IssueLog()
        mapping = read_catfile_mapping(mapping_file, log)
        for zero_loss in (False, True):
            label = "B 0 in year 2" if zero_loss else "every loss positive"
            folder = self.root / ("zero" if zero_loss else "positive")
            folder.mkdir()
            yelt = small_yelt(zero_loss)
            yelt.to_csv(folder / "yelt.csv", index=False)
            (folder / "mapping.csv").write_text(MAPPING, encoding="utf-8")
            (folder / "settings.csv").write_text(f"start_event_id\n{FIRST_EVENT_ID}\n", encoding="utf-8")
            process = subprocess.run([str(rscript()), str(PARITY_DIR / "dump_r_catfiles.R"), str(R_TOOL_DIR),
                                      str(folder), str(folder / "r")], capture_output=True, text=True,
                                     env=r_environment())
            self.assertEqual(process.returncode, 0, process.stderr[-3000:])
            r_stec, r_no_segment, r_pool = (read_r_dump(folder / "r" / name)
                                            for name in ("stec.csv", "no_segment.csv", "pool.csv"))
            stec = catfile_lob_yelt(yelt, mapping)
            self.check_equal(f"{label}: YELT in catfile LoBs, columns", list(stec.columns), list(r_stec.columns))
            self.check_true(f"{label}: YELT in catfile LoBs, values equal to R's", np.allclose(
                stec[catfile_lobs_of(stec) + ["TOTAL_LOSS"]].to_numpy(dtype=float),
                r_stec[catfile_lobs_of(stec) + ["TOTAL_LOSS"]].to_numpy(dtype=float), rtol=1e-15, atol=0))
            kept = np.arange(1, 4)
            rows = downsized_rows(stec, kept, FIRST_EVENT_ID)
            no_segment = no_segment_catfile(rows, mapping)
            self.check_equal(f"{label}: no_segment of R, LoB columns", list(r_no_segment.columns[4:]),
                             ["GS", "S", "Life"])
            self.check_true(f"{label}: no_segment of R, S = GS + S + US + TOTAL_LOSS (text search)", np.allclose(
                r_no_segment["S"].to_numpy(dtype=float), 2 * yelt["TOTAL_LOSS"].to_numpy()))
            self.check_equal(f"{label}: no_segment of the tool, LoB columns", list(no_segment.columns[4:]),
                             ["GS", "S", "US"])
            for name, lob in (("GS", "Clymene_A"), ("S", "Clymene_B"), ("US", "Clymene_C")):
                self.check_equal(f"{label}: no_segment of the tool, {name} = its own losses",
                                 no_segment[name].tolist(), yelt[lob].tolist())
            figures = {name: values for level, name, values in run_figures(stec, kept, mapping, 3)
                       if level == "stec_lob"}
            for name, lob in (("GS", "Clymene_A"), ("S", "Clymene_B"), ("US", "Clymene_C")):
                yearly = yelt.groupby("YEAR")[lob].sum().to_numpy()
                self.check_close(f"{label}: AEP and OEP at lob level, {name}: mean of its own yearly losses",
                                 figures[name]["mean"], yearly.mean(), rel_tol=1e-12)
            self.check_equal(f"{label}: no_segment, EVENTID from the first event ID (as R)",
                             no_segment["EVENTID"].tolist(), r_no_segment["EVENTID"].astype(int).tolist())
            pool = pool_catfile(downsized_rows(yelt, kept, FIRST_EVENT_ID), mapping)
            positive = int((yelt[["Clymene_A", "Clymene_B", "Clymene_C"]].to_numpy() != 0).sum())
            self.check_equal(f"{label}: pool_property of the tool, rows (one per event and LoB with a loss)",
                             len(pool), positive)
            if not zero_loss:
                self.check_equal(f"{label}: pool_property of R, rows (x[-which(Loss == 0)] with no 0)",
                                 len(r_pool), 0)
            else:
                self.check_equal(f"{label}: pool_property, EVENTID of the tool = R's + 1",
                                 pool["EVENTID"].tolist(), (r_pool["EVENTID"].astype(int) + 1).tolist())
                self.check_equal(f"{label}: pool_property, other columns as R",
                                 pool.drop(columns="EVENTID").astype(str).values.tolist(),
                                 r_pool.drop(columns="EVENTID").assign(Loss=r_pool["Loss"].map(float)).astype(
                                     str).values.tolist())
        self.check_equal("segments as R cuts them", segments_of(catfile_lobs_of(catfile_lob_yelt(small_yelt(False),
                                                                                                mapping))),
                         {"Property": ["Property_GS", "Property_S"], "Non": ["Non_Life_US"]})
        check_segments(mapping, log)
        self.check_equal("segment with a \"_\": warning", log.codes(WARNING), {"CHK-CATFILE-SEGMENT"})


class DownsizingBenchmarkTest(TraceableTestCase):

    def test_real_entity_catfiles_and_speed(self):
        """[BEN-009] On the ELTs of a real entity at the production size, R's catfiles with R's draws, faster

        Purpose: the downsizing reads the whole YELT of an entity (hundreds of thousands of years, many LoBs) and
            writes the catfiles it sends: on a real exposure and at the production size, with R's draws, they must
            be R's, and the downsizing must run faster than R's with no more memory, so that an entity runs it on
            its PC. Nothing in the tool or in this test is specific to one entity.
        Source: the runs of BEN-008 (tests.test_yelt_run.benchmark_runs: the ELTs of the real Clymene o-files of
            paths.BENCHMARK_OFILES, default CHE, made by the tool on the areas of YLT-01; 500,000 years; a mapping
            of every LoB to Property_GS); R 3.5.2: validation/parity/dump_r_yelt.R with the lines 1-964 of
            yelt/3 - report_downsizing.R, recording its draws, and plain (downsizing timed alone, peak memory of
            the process); the tool: python main.py <inputs> <outputs> yelt with R's draws, and alone (own process,
            peak memory; seconds of the downsizing in run_info.json outputs.yelt.seconds).
        Expected: with R's draws, the files of DWN-001 (Complete KPI and scenario, catfiles in both formats,
            convergence file) as DWN-001 expects them; the downsizing of the tool faster than R's; the peak
            memory of the whole YELT run of the tool, downsizing included, not above R's. Information: the STEC
            (AEP 200 - mean) of the downsized and full-size years of R (R's draws) and of the tool (own draws).
        """
        if not BENCHMARK_OFILES.is_dir():
            self.skipTest(f"real o-files not found: {BENCHMARK_OFILES} (set TC_BENCHMARK_OFILES)")
        if rscript() is None:
            self.skipTest("Rscript of R 3.5.2 not found (set TC_RSCRIPT)")
        runs = benchmark_runs()
        self.check_equal("YELT run with R's draws: exit code and errors", runs["r_draws_exit"],
                         (orchestration.EXIT_DONE, set()))
        files, fields = check_downsizing(self, "with R's draws", runs["recorded"] / "BEN-008",
                                         runs["root"] / "py" / "yelt_r_draws")
        self.check_true("files and fields compared with R (information)", files > 0,
                        f"{files} files, {fields:,} fields")
        info = json.loads((runs["run_dir"] / RUN_INFO_FILE).read_text(encoding="utf-8"))["outputs"]["yelt"]
        python_seconds, r_seconds = info["seconds"]["downsizing"], runs["r_downsizing_seconds"]
        self.check_true("downsizing seconds of the tool below R's", python_seconds < r_seconds,
                        f"Python {python_seconds:,.1f} s, R {r_seconds:,.1f} s")
        python_peak, r_peak = runs["python_peak"], runs["r_peak"]
        if python_peak is not None:
            self.check_true("peak memory of the YELT run, downsizing included, not above R's",
                            r_peak is not None and python_peak <= r_peak,
                            f"Python {python_peak / 1e9:.2f} GB, R {(r_peak or 0) / 1e9:.2f} GB")
        for who, folder in (("R (R's draws)", runs["plain"] / "BEN-008" / R_DOWNSIZED),
                            ("tool (own draws)", runs["run_dir"] / DOWNSIZING_DIR)):
            for convergence in sorted(folder.glob("**/*_downsizing_convergence.csv")):
                values = {line.split(",")[0]: [float(x) for x in line.split(",")[1:]]
                          for line in convergence.read_text(encoding="utf-8").splitlines()[1:]}
                full, small = (values["200"][i] - values["PP_mean"][i] for i in (0, 1))
                self.check_true(f"{who} {convergence.name}: STEC (information)", True,
                                f"downsized {small:,.0f}, full size {full:,.0f}")
