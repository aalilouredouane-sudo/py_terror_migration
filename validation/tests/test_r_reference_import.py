"""Import step against the R reference: every import case of the R test campaigns, run again by the tool with the
same parameters and inputs, gives what R wrote (exposure, mapping files, reports, industrial areas) or the documented
difference."""

import csv
import json
import shutil
import tempfile
from pathlib import Path

import pandas as pd
import polars as pl

from build_r_reference import CASES_DIR, EXPOSURE_DIR as R_EXPOSURE_DIR
from paths import R_REFERENCE_DIR
from tc.common.layout import (CHECKS_FILE, CUSTOM_MAPPING_DIR, EXPOSURE_DIR, EXPOSURE_SUMMARY_FILE,
                              IMPORT_REPORTS_DIR, INDUSTRIAL_AREAS_DIR, INDUSTRIAL_REPORT_FILE, INDUSTRIAL_SELECTION_FILE,
                              NON_EMPTY_FIELDS_FILE, PARAMETERS_FILE, RUN_INFO_FILE)
from tc.exposure.run import EXPOSURE_TABLES
from tc.inputs.parameters import SHEET_SPECS, build_parameters_workbook
from tc.run import orchestration
from tests.evidence import TraceableTestCase
from tests.test_import import R_NA, check_like_r
from tests import test_industrial

MAPPING_DIR_R = "Segment_and_STEC_LoBs_mapping_r"
INDUSTRIAL_AREAS_DIR_R = "Industrial_sites_areas"
# What the tool does where R stops, or where a setting of R has no equivalent (r_differences.md)
DIFFERENT = {
    "IMP-09": "R stops (an empty last mapping file, R tool KNOWN_ISSUES IMP-01); the tool writes no mapping file with "
              "the default mapping: exit 0, the exposure of IMP-01",
    "IMP-10": "R stops (no site above the threshold, IMP-11); the tool warns CHK-INDUSTRIAL-NONE: exit 0, the "
              "exposure of IMP-03",
    "IMP-17": "R stops with \"Mapping uncomplete\"; the tool stops with CHK-SITEMAP-EMPTY naming the file and rows",
    "PAR-11": "R stops (conflagration_peril missing); the tool stops on the setting Conflagration type",
}
SAME_EXPOSURE_AS = {"IMP-09": "IMP-01", "IMP-10": "IMP-03"}
NOT_APPLICABLE = {
    "PAR-09": "mapping_folder with the default mapping: the tool has no mapping_folder (the edited files stay in "
              "the first pass, import mapping=yes)",
    "PAR-10": "import_output_folder not a first pass: the tool has no import_output_folder (import mapping=yes "
              "finds the first pass itself; none found: CHK-MAPPING-FIRST-PASS, IMP-011)",
}


def read_csv(path):
    with open(path, newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def import_cases():
    """[(case id, {R setting: value})] of the import cases of the R reference."""
    return [(row["id"], {setting["PARAMETER"]: setting["VALUE"]
                         for setting in read_csv(CASES_DIR / row["id"] / "params_headless.csv")})
            for row in read_csv(CASES_DIR / "index.csv") if row["step"] == "import"]


def parameters_of(r_settings):
    """{sheet: {key: value}} of parameters.xlsx for the settings of an R parameter file (ParameterSpec.r_name)."""
    values = {}
    for sheet, specs in SHEET_SPECS.items():
        for spec in specs:
            text = r_settings.get(spec.r_name, "")
            if not spec.r_name or text == "":
                continue
            if spec.choices:
                text = "Gas leak" if text == "Gaz leak" else text
                text = next((label for label, value in spec.choices.items()
                             if text.lower() in (label.lower(), str(value).lower())), text)
            elif spec.r_name == "notus_cube":
                text = str(Path(text).parent)
            elif spec.kind in ("int", "float"):
                text = float(text)
            values.setdefault(sheet, {})[spec.key] = text
    return values


def r_run_folder(case):
    """The run folder of an R case (the second pass writes into the folder of its first pass)."""
    folders = sorted((CASES_DIR / case / "headless").iterdir())
    return folders[-1]


def r_exposure(case, table):
    """A table of the RData of an R case (dump_r_exposure.R: missing values as NA) as read_r_frame reads a dump."""
    frame = pl.read_csv(R_EXPOSURE_DIR / case / f"{table}.csv", infer_schema=False, missing_utf8_is_empty_string=True)
    return frame.with_columns(pl.all().replace("NA", R_NA))


def sheet_as_r_dump(frame):
    """A sheet of an R workbook (pandas) as read_r_frame reads a dump: text, numbers in full, missing as <NA>."""
    def text(value):
        if value is None or (isinstance(value, float) and value != value):
            return R_NA
        if isinstance(value, bool):
            return "TRUE" if value else "FALSE"
        return repr(float(value)) if isinstance(value, (int, float)) else str(value)
    return pl.DataFrame({str(column): [text(value) for value in frame[column]] for column in frame.columns},
                        schema={str(column): pl.String for column in frame.columns})


def tool_sheet(frame):
    """A sheet of a workbook of the tool, numbers as floats, logicals as TRUE / FALSE (as_r_values)."""
    data = {}
    for column in frame.columns:
        values = frame[column].tolist()
        if all(value is None or isinstance(value, bool) or value != value for value in values) and any(
                isinstance(value, bool) for value in values):
            data[str(column)] = pl.Series([None if value is None or value != value else ("TRUE" if value else "FALSE")
                                           for value in values], dtype=pl.String)
        elif all(value is None or isinstance(value, (int, float)) and not isinstance(value, bool) for value in values):
            data[str(column)] = pl.Series([None if value is None else float(value) for value in values],
                                          dtype=pl.Float64)
        else:
            data[str(column)] = pl.Series([None if value is None or value != value else str(value) for value in values],
                                          dtype=pl.String)
    return pl.DataFrame(data)


class RReferenceImportTest(TraceableTestCase):
    def setUp(self):
        super().setUp()
        if not (CASES_DIR / "index.csv").is_file():
            self.skipTest(f"R reference not built: {R_REFERENCE_DIR}")
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()
        super().tearDown()

    def run_case(self, case, r_settings):
        """The case run by the tool: (exit code, run_info, run folder, checks text); a second pass of the custom
        mapping runs the first pass, copies the files edited for R over its mapping files, then import mapping=yes."""
        inputs = self.root / case / "inputs"
        inputs.mkdir(parents=True)
        build_parameters_workbook(inputs / PARAMETERS_FILE, values=parameters_of(r_settings))
        outputs = self.root / case / "outputs"

        def run(name, mapping_done=False):
            code = orchestration.run(inputs, outputs, "import", mapping_done=mapping_done, run_dir=outputs / name)
            run_dir = outputs / name
            info = json.loads((run_dir / RUN_INFO_FILE).read_text(encoding="utf-8"))
            checks = (run_dir / CHECKS_FILE).read_text(encoding="utf-8") if (run_dir / CHECKS_FILE).is_file() else ""
            return code, info, run_dir, checks

        edited = r_settings.get("mapping_folder", "")
        if r_settings.get("mapping_mode") == "custom" and edited:
            code, info, first, checks = run("import_1_first")
            self.assertEqual(code, orchestration.EXIT_DONE, checks)
            ours = sorted(path.name for path in (first / CUSTOM_MAPPING_DIR).glob("*.csv"))
            theirs = sorted(path.name for path in Path(edited).glob("*.csv"))
            self.check_equal(f"{case}: mapping files of the first pass, those edited for R", ours, theirs)
            self.check_mapping_files(f"{case} first pass", first / CUSTOM_MAPPING_DIR,
                                     r_run_folder(case) / MAPPING_DIR_R)
            for name in theirs:
                shutil.copyfile(Path(edited) / name, first / CUSTOM_MAPPING_DIR / name)
            return run("import_2_second", mapping_done=True) + (first,)
        return run("import_1") + (None,)

    def check_exposure(self, label, run_dir, r_case):
        total = 0
        for table in EXPOSURE_TABLES:
            tool = pl.read_parquet(run_dir / EXPOSURE_DIR / f"{table}.parquet")
            tool = tool.with_columns([pl.col(c).replace_strict({True: "TRUE", False: "FALSE"}, return_dtype=pl.String)
                                      for c in tool.columns if tool[c].dtype == pl.Boolean]
                                     + [pl.col(c).cast(pl.Float64) for c in tool.columns if tool[c].dtype.is_integer()])
            r = r_exposure(r_case, table)
            if table == "SITE":
                # R keeps MULTISITE as text when the edited files hold other values than TRUE / FALSE (VRAI / FAUX
                # of a French Excel): the ELT of R takes a site as multisite only when MULTISITE == TRUE; the tool
                # stores that logical (CHK-SITEMAP-MULTISITE, r_differences.md)
                texts = r.filter(~pl.col("MULTISITE").is_in(["TRUE", "FALSE", R_NA])).height
                self.check_true(f"{label}: MULTISITE of R not TRUE / FALSE (text kept by R; information)", True,
                                f"{texts:,} sites")
                r = r.with_columns(MULTISITE=pl.when(pl.col("MULTISITE") == R_NA).then(pl.lit(R_NA))
                                   .when(pl.col("MULTISITE") == "TRUE").then(pl.lit("TRUE")).otherwise(pl.lit("FALSE")))
            total += check_like_r(self, f"{label}: exposure {table}", tool, r)
        return total

    def check_workbook(self, label, ours, theirs, drop_row_names=False, header=0):
        """Every sheet of a workbook of the tool against the same sheet of R's workbook."""
        tool = pd.read_excel(ours, sheet_name=None, header=0)
        r = pd.read_excel(theirs, sheet_name=None, header=header)
        self.check_equal(f"{label}: sheets", list(tool), list(r))
        total = 0
        for sheet, frame in r.items():
            if sheet not in tool:
                continue
            if drop_row_names:
                frame = frame.iloc[:, 1:]
            if header is None:
                frame.columns = list(tool[sheet].columns)
            total += check_like_r(self, f"{label}: {sheet}", tool_sheet(tool[sheet]), sheet_as_r_dump(frame))
        return total

    def check_reports(self, label, run_dir, r_dir, industrial):
        reports = run_dir / IMPORT_REPORTS_DIR
        found = {path.name for path in r_dir.glob("*.xlsx")}
        summary = next(name for name in found if name.endswith("_premapping_exposure_summary.xlsx"))
        fields = next(name for name in found if name.endswith("_Non_empty_fields_report.xlsx"))
        total = self.check_workbook(f"{label}: non-empty fields", reports / NON_EMPTY_FIELDS_FILE, r_dir / fields,
                                    header=None)
        total += self.check_workbook(f"{label}: exposure summary", reports / EXPOSURE_SUMMARY_FILE, r_dir / summary)
        if industrial:
            r_report = next(name for name in found if name.endswith("_Industrial_sites_exposures.xlsx"))
            total += self.check_workbook(f"{label}: industrial sites", reports / INDUSTRIAL_REPORT_FILE,
                                         r_dir / r_report, drop_row_names=True)
            test_industrial.IndustrialTest.check_areas_like_r(self, f"{label}: industrial areas", run_dir / INDUSTRIAL_AREAS_DIR,
                                              r_dir / INDUSTRIAL_AREAS_DIR_R)
        return total

    def check_mapping_files(self, label, folder, r_folder):
        """The files to edit of the first pass: same names, columns and rows as R's; ids, NIV and texts equal."""
        names = sorted(path.name for path in folder.glob("*.csv"))
        self.check_equal(f"{label}: mapping files", names, sorted(path.name for path in r_folder.glob("*.csv")))
        for name in names:
            tool = pl.read_csv(folder / name, infer_schema=False, missing_utf8_is_empty_string=True)
            r = pl.read_csv(r_folder / name, infer_schema=False, missing_utf8_is_empty_string=True)
            self.check_equal(f"{label}: {name} columns and rows", (tool.columns, tool.height), (r.columns, r.height))
            if tool.columns != r.columns or tool.height != r.height:
                continue
            numbers = [column for column in ("ContractId", "Id", "NIV") if column in tool.columns]
            gap = max(abs(float(a or 0) - float(b or 0)) / max(1.0, abs(float(b or 0)))
                      for column in numbers for a, b in zip(tool[column], r[column]))
            self.check_true(f"{label}: {name} ids and NIV equal to R (15 significant digits)", gap <= 1e-12, f"{gap:.1e}")
            texts = [column for column in tool.columns if column not in numbers and not tool[column].equals(r[column])]
            self.check_equal(f"{label}: {name} text columns different from R", texts, [])

    def test_every_import_case_of_r(self):
        """[IMP-016] Every import case of the R reference, run by the tool, gives what R wrote

        Purpose: the end-to-end parity of the import: the tool run as the entity runs it (python main.py ...
            import, then import mapping=yes), with the parameters and inputs of each import case of the R test
            campaigns (the R tool without interface, proven identical to the Shiny tool), against the outputs R
            wrote in those campaigns; not the lines of R run again, but the frozen R runs.
        Source: the 26 import cases of the R reference (validation/parity/build_r_reference.py: cases/<ID>,
            params_headless.csv translated into parameters.xlsx by the R name of each setting; exposure/<ID>: the
            RData of each run); tc.run.orchestration.run. A second pass of the custom mapping copies the files R
            was given (mapping_folder) over the files of the first pass, as the entity edits them in place.
        Expected: each case where R saves its RData (IMP-01 to 08, 11, 13 to 16, 18 to 22, TPL-01): exit 0 and
            the 9 tables of exposure/ equal to the RData (values within 0.01 EUR or relative 1e-9); the reports of
            R (non-empty fields, the twelve tables of the summary, the industrial sites report without R's row
            numbers) equal; the industrial areas of R (IMP-03, IMP-11); the custom first pass (IMP-12): the
            mapping files of R, waiting for the second pass. Where R stops (DIFFERENT): IMP-09 and IMP-10 exit 0
            with the exposure of IMP-01 and IMP-03 (IMP-10 warns CHK-INDUSTRIAL-NONE), IMP-17 and PAR-11 exit 1
            with CHK-SITEMAP-EMPTY and the setting error. PAR-09 and PAR-10: settings without equivalent
            (NOT_APPLICABLE).
        """
        cases = import_cases()
        self.check_equal("import cases of the R reference", len(cases), 26)
        values = 0
        for case, r_settings in cases:
            if case in NOT_APPLICABLE:
                self.check_true(f"{case}: not applicable", True, NOT_APPLICABLE[case])
                continue
            code, info, run_dir, checks, first = self.run_case(case, r_settings)
            industrial = r_settings.get("conflagration_peril") == "Industrial site failure"
            if case == "IMP-17":
                self.check_equal(f"{case}: exit 1, CHK-SITEMAP-EMPTY", (code, "CHK-SITEMAP-EMPTY" in checks),
                                 (orchestration.EXIT_INPUT_ERRORS, True))
                continue
            if case == "PAR-11":
                self.check_equal(f"{case}: exit 1 on the conflagration type",
                                 (code, "Conflagration type" in checks), (orchestration.EXIT_INPUT_ERRORS, True))
                continue
            self.check_equal(f"{case}: exit code", code, orchestration.EXIT_DONE)
            if code != orchestration.EXIT_DONE:
                continue
            r_dir = r_run_folder(case)
            if case == "IMP-12":
                self.check_equal(f"{case}: waiting for the second pass", info["outputs"].get("waiting_for_mapping"),
                                 True)
                self.check_mapping_files(case, run_dir / CUSTOM_MAPPING_DIR, r_dir / MAPPING_DIR_R)
                values += self.check_reports(case, run_dir, r_dir, industrial)
                continue
            if case == "IMP-10":
                self.check_equal(f"{case}: CHK-INDUSTRIAL-NONE", "CHK-INDUSTRIAL-NONE" in checks, True)
            values += self.check_exposure(case, run_dir, SAME_EXPOSURE_AS.get(case, case))
            if case in DIFFERENT:
                self.check_true(f"{case}: difference with R", True, DIFFERENT[case])
                continue
            reports_dir = first if first is not None else run_dir
            values += self.check_reports(case, reports_dir, r_dir, industrial)
            if industrial:
                self.check_true(f"{case}: selection written", (run_dir / INDUSTRIAL_SELECTION_FILE).is_file())
        self.check_true("values compared with R", values > 0, f"{values:,}")
