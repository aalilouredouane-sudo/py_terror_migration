"""Import step, end (tc/exposure/mapping.py, tc/exposure/run.py): the mapping of the sites (default, or custom in two
passes), their structure and geocoding, the exposure written for the ELT, as R; the whole import on real o-files."""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import polars as pl

from paths import BENCHMARK_OFILES, PARITY_DIR, R_TOOL_DIR, TOOL_DIR, r_environment, rscript
from tc.common.issues import IssueLog
from tc.common.layout import CHECKS_FILE, CUSTOM_MAPPING_DIR, EXPOSURE_DIR, PARAMETERS_FILE, RUN_INFO_FILE
from tc.exposure.mapping import (MAPPING_COLUMNS, apply_mapping, default_mapping, mapping_file_name,
                                 read_mapping_files, write_mapping_files)
from tc.exposure.run import EXPOSURE_TABLES
from tc.inputs.parameters import build_parameters_workbook
from tc.inputs.referentials import REFERENTIALS_FILE, read_referentials
from tc.run import orchestration
from tests.evidence import TraceableTestCase
from tests import test_import
from tests.test_import import (INDUSTRIAL_OFILES, NOTUS_CUBE, OFILES, add_rows, as_r_values,
                               check_like_r, measured, read_r_frame, tool_niv)

# Sites added to the NIV rows of IMP-005 for the mapping (IMP-008): a geocoding level absent from the sheet
# GEOCODE_RESOLUTION (13: R loses the site), a structure absent from the sheet STRUCTURE (missing STRUCTURE_NAME).
MAPPING_ROWS = {
    "output.FILE_SITE.txt": [{"Id": "990000206", "OriginalId": "GEOCODE_13_FAKE", "ContractId": "990000009",
                              "CountryId": "756", "GeocodeLevelTypeId": "13", "StructureTypeId": "10",
                              "BcValue": "400"},
                             {"Id": "990000207", "OriginalId": "STRUCTURE_999_FAKE", "ContractId": "990000009",
                              "CountryId": "756", "GeocodeLevelTypeId": "7", "StructureTypeId": "999",
                              "BcValue": "300"}],
}
# (label, o-file folder: "test", "industrial" or "mapping" (edge, site, NIV and mapping rows), peril code, cube)
IMPORT_CASES = (
    ("o-files of the R tests, Terrorism", "test", "TE", None),
    ("industrial o-files of the R tests, Conflagration", "industrial", "CF", None),
    ("FAKE, edge, site, NIV and mapping rows, Terrorism", "mapping", "TE", None),
    ("FAKE, edge, site, NIV and mapping rows, Conflagration", "mapping", "CF", None),
    ("o-files of the R tests, Terrorism, Notus cube", "test", "TE", NOTUS_CUBE),
)
SPLIT = 500        # sites per mapping file in the tests: 3 files for the 1,103 sites of the R tests


def referentials():
    return read_referentials(TOOL_DIR / REFERENTIALS_FILE)


def tool_import(folder, code, cube=None, mapping_folder=None):
    """Portfolio of the tool after the mapping (default, or the files of mapping_folder), and the issues."""
    portfolio, log = tool_niv(folder, code, cube)
    mapping = default_mapping(portfolio["SITE"]) if mapping_folder is None else read_mapping_files(mapping_folder, log)
    if mapping is not None:
        apply_mapping(portfolio, mapping, referentials(), code == "TE", log)
    return portfolio, log


def edit_like_a_user(source, target):
    """The mapping files of source edited as a user would in a French Excel, written in target: ";" separator,
    decimal comma, Windows-1252, CRLF; SEGMENT with "_" and a space, STEC_LOB with spaces, MULTISITE VRAI on one
    site and TRUE on two, the first site deleted, one site written twice, one row with an id not in the exposure."""
    target.mkdir(parents=True, exist_ok=True)
    files = sorted(source.glob("*.csv"))
    for number, path in enumerate(files):
        table = pl.read_csv(path, infer_schema=False, missing_utf8_is_empty_string=True)
        row = pl.int_range(pl.len())
        if number == 0:
            table = table.with_columns(
                SEGMENT=pl.when(row < 3).then(pl.lit("Big_Risk s")).otherwise(pl.col("SEGMENT")),
                STEC_LOB=pl.when(row.is_between(3, 5)).then(pl.lit("MY LOB 1")).otherwise(pl.col("STEC_LOB")),
                MULTISITE=pl.when(row == 6).then(pl.lit("VRAI")).when(row.is_in([7, 8])).then(pl.lit("TRUE"))
                .otherwise(pl.col("MULTISITE")))
            unknown = table.slice(9, 1).with_columns(Id=pl.lit("999999998"))
            table = pl.concat([table.slice(1), table.slice(10, 1), unknown])
        table = table.with_columns(NIV=pl.col("NIV").str.replace(".", ",", literal=True))
        text = table.write_csv(separator=";").replace("\n", "\r\n")
        (target / path.name).write_bytes(text.encode("cp1252", errors="replace"))
    return target


class SiteMappingTest(TraceableTestCase):
    def setUp(self):
        super().setUp()
        # the fixtures of IMP-001 to IMP-007 (o-files with the edge, site and NIV rows); the class is not imported
        # here, or unittest would run its tests twice
        self.fixtures = test_import.PortfolioTest("test_niv_parity_with_r")
        self.fixtures.setUp()
        self.root = self.fixtures.root

    def tearDown(self):
        self.fixtures.tearDown()
        super().tearDown()

    def mapping_folder(self):
        folder = self.fixtures.niv_folder()
        add_rows(folder, MAPPING_ROWS)
        return folder

    def r_import(self, folder, code, out, split=SPLIT, edited=None, cube=None, decimal=False):
        self.fixtures.require_r()
        environment = r_environment()
        if decimal:
            environment["TC_DECIMAL17"] = "1"
        process = subprocess.run([str(rscript()), str(PARITY_DIR / "dump_r_import.R"), str(R_TOOL_DIR), str(out),
                                  str(folder), "CF" if code == "CF" else "TE", code, str(split),
                                  str(edited) if edited else "", str(cube) if cube else ""],
                                 capture_output=True, text=True, env=environment)
        self.assertEqual(process.returncode, 0, process.stderr[-2000:])
        return out

    def check_exposure_like_r(self, label, portfolio, out):
        """Every table written to exposure/ against the same table of R (check_like_r)."""
        for table in EXPOSURE_TABLES:
            data = portfolio[table]
            check_like_r(self, f"{label}: {table}", as_r_values(data) if table == "SITE" else data,
                         read_r_frame(out / f"{table}.csv"))

    def check_files_like_r(self, label, folder, out):
        """The mapping files of the tool against those of R: same names, columns, rows; same text; same numbers
        (R writes 15 significant digits)."""
        names = sorted(path.name for path in Path(folder).glob("*.csv"))
        self.check_equal(f"{label}: mapping files", names, sorted(path.name for path in (out / "mapping").glob("*.csv")))
        for name in names:
            tool = pl.read_csv(Path(folder) / name, infer_schema=False, missing_utf8_is_empty_string=True)
            r = pl.read_csv(out / "mapping" / name, infer_schema=False, missing_utf8_is_empty_string=True)
            self.check_equal(f"{label}: {name} columns", tool.columns, r.columns)
            self.check_equal(f"{label}: {name} rows", tool.height, r.height)
            if tool.columns != r.columns or tool.height != r.height:
                continue
            numbers = ("ContractId", "Id", "NIV")
            as_float = lambda frame: frame.select(pl.col(numbers).replace("", None).cast(pl.Float64))
            gap = (as_float(tool) - as_float(r)).select(pl.all().abs().max()).row(0)
            scale = as_float(r).select(pl.all().abs().max()).row(0)
            self.check_true(f"{label}: {name} ids and NIV equal to R (15 significant digits)",
                            all((g or 0) <= 1e-12 * (s or 1) for g, s in zip(gap, scale)), str(gap))
            texts = [column for column in MAPPING_COLUMNS if column not in numbers]
            different = [column for column in texts if not tool[column].equals(r[column])]
            self.check_equal(f"{label}: {name} text columns different from R", different, [])

    def test_default_mapping_parity_with_r(self):
        """[IMP-008] With the default mapping, the exposure saved by the import is R's, table by table

        Purpose: the exposure saved by the import is what the ELT models: every site with its mapping (SEGMENT,
            STEC_LOB, MULTISITE), its LoB, structure and geocoding, and the financial tables. A site lost, doubled
            or keyed differently from R would change the losses and their split by LoB.
        Source: R 3.5.2 running icd/1 - load_exposure_data_1.R (as IMP-005, then lines 301-317: the mapping files)
            and icd/1 - load_mapped_data.R lines 2-82 itself (validation/parity/dump_r_import.R, files of 500
            sites), against tc.exposure.mapping (write_mapping_files, default_mapping, apply_mapping), on: the
            o-files of the R tests (Terrorism, and with the FAKE Notus cube), the industrial o-files
            (Conflagration), and the o-files with the FAKE, edge, site and NIV rows of IMP-005 plus MAPPING_ROWS (a
            site at geocoding level 13, absent from GEOCODE_RESOLUTION; a site whose structure 999 is not in
            STRUCTURE), for TE and CF.
        Expected: for each case the 9 tables of exposure/ with the columns of R in its order (SITE: GeocodeLevelTypeId,
            Id first, then SEGMENT, STEC_LOB, MULTISITE, LobTypeId, RESOLUTION, GEOCODING; no OccupancyTypeId nor
            CountryId), the rows in R's order (SITE by geocoding level, then Id), every value equal to R within 0.01
            EUR or relative 1e-9; the mapping files of R (same names, columns, rows, text; ids and NIV equal to the 15
            digits R writes). On the mapping rows, as R: GEOCODE_13_FAKE left out, and the 9 FAKE sites of the edge
            rows without geocoding level, with one CHK-GEOCODE-LEVEL warning (10 sites, levels 13 and missing);
            STRUCTURE_999_FAKE kept with a missing STRUCTURE_NAME.
        """
        self.fixtures.require_r()
        folders = {"test": OFILES, "industrial": INDUSTRIAL_OFILES, "mapping": self.mapping_folder()}
        for number, (label, folder, code, cube) in enumerate(IMPORT_CASES):
            out = self.r_import(folders[folder], code, self.root / f"r_import_{number}", cube=cube)
            portfolio, log = tool_niv(folders[folder], code, cube)
            files = self.root / f"py_mapping_{number}"
            write_mapping_files(portfolio["SITE"], files, SPLIT)
            self.check_files_like_r(label, files, out)
            apply_mapping(portfolio, default_mapping(portfolio["SITE"]), referentials(), code == "TE", log)
            self.check_exposure_like_r(label, portfolio, out)

        portfolio, log = tool_import(folders["mapping"], "TE")
        names = portfolio["SITE"]["OriginalId"].to_list()
        self.check_equal("mapping rows: GEOCODE_13_FAKE left out", "GEOCODE_13_FAKE" in names, False)
        structure = portfolio["SITE"].filter(pl.col("OriginalId") == "STRUCTURE_999_FAKE")["STRUCTURE_NAME"].to_list()
        self.check_equal("mapping rows: STRUCTURE_999_FAKE kept, without structure", structure, [None])
        geocode = [issue.message for issue in log.issues if issue.code == "CHK-GEOCODE-LEVEL"]
        self.check_equal("mapping rows: CHK-GEOCODE-LEVEL warnings", len(geocode), 1)
        self.check_true("warning names 10 sites, levels 13 and missing",
                        geocode[0].startswith("10 sites") and "(13, missing)" in geocode[0], geocode[0])

    def test_custom_mapping_parity_with_r(self):
        """[IMP-009] With mapping files edited by a user, the second pass gives R's exposure and reports what R hides

        Purpose: with the custom mapping the entity edits the mapping files, often in Excel; R takes what it reads
            without a word: SEGMENT and STEC_LOB cleaned (KNOWN_ISSUES IMP-05), a deleted site lost (IMP-03), a site
            written twice counted twice (IMP-04), VRAI / FAUX of a French Excel never multisite (IMP-19). The
            second pass must give R's exposure and report each of these.
        Source: the mapping files of the o-files of the R tests (Terrorism, 3 files of 500 sites) edited by the test
            as a French Excel saves them (";" separator, decimal comma, Windows-1252, CRLF; edit_like_a_user): SEGMENT
            "Big_Risk s" on 3 sites, STEC_LOB "MY LOB 1" on 3, MULTISITE VRAI on 1 and TRUE on 2, the first site
            deleted, one site written twice, a row with the id 999999998 that is not in the exposure; R 3.5.2 running
            load_mapped_data.R on the same edited files (dump_r_import.R), against tc.exposure.mapping.
            read_mapping_files and apply_mapping.
        Expected: SITE equal to R (columns, rows in R's order, values within 0.01 EUR or relative 1e-9; R keeps
            MULTISITE as text TRUE / FALSE / VRAI, compared as MULTISITE == TRUE, the test of its ELT): 1,103
            sites (one lost, one doubled), SEGMENT BigRisks, STEC_LOB MY.LOB.1, 2 multisites; the warnings
            CHK-SITEMAP-CLEANED (SEGMENT, STEC_LOB), CHK-SITEMAP-MULTISITE ('VRAI'), CHK-SITEMAP-MISSING (1 site),
            CHK-SITEMAP-TWICE (1 id), CHK-SITEMAP-UNKNOWN (1 row), and no error.
        """
        self.fixtures.require_r()
        portfolio, _ = tool_niv(OFILES, "TE")
        written = self.root / "written"
        write_mapping_files(portfolio["SITE"], written, SPLIT)
        edited = edit_like_a_user(written, self.root / "edited")
        out = self.r_import(OFILES, "TE", self.root / "r_custom", edited=edited)
        portfolio, log = tool_import(OFILES, "TE", mapping_folder=edited)
        # R keeps MULTISITE as text when a value is not TRUE / FALSE (VRAI), and its ELT tests MULTISITE == TRUE;
        # the tool keeps the result of that test (a logical)
        r_site = read_r_frame(out / "SITE.csv")
        self.check_equal("R: MULTISITE values (text column)", sorted(set(r_site["MULTISITE"])), ["FALSE", "TRUE", "VRAI"])
        r_site = r_site.with_columns(MULTISITE=pl.when(pl.col("MULTISITE") == "TRUE").then(pl.lit("TRUE"))
                                     .otherwise(pl.lit("FALSE")))
        check_like_r(self, "edited files: SITE", as_r_values(portfolio["SITE"]), r_site)
        sites = portfolio["SITE"]
        self.check_equal("sites", sites.height, 1103)
        self.check_equal("segments", sorted(set(sites["SEGMENT"])), ["BigRisks", "Property"])
        self.check_equal("STEC_LOB typed with spaces", sites.filter(pl.col("STEC_LOB").str.starts_with("MY"))
                         ["STEC_LOB"].unique().to_list(), ["MY.LOB.1"])
        self.check_equal("multisites", sites["MULTISITE"].sum(), 2)
        self.check_equal("errors", [issue.describe() for issue in log.errors], [])
        found = {}
        for issue in log.issues:
            found.setdefault(issue.code, []).append(issue)
        self.check_equal("mapping warnings", sorted(code for code in found if code.startswith("CHK-SITEMAP")),
                         ["CHK-SITEMAP-CLEANED", "CHK-SITEMAP-MISSING", "CHK-SITEMAP-MULTISITE", "CHK-SITEMAP-TWICE",
                          "CHK-SITEMAP-UNKNOWN"])
        self.check_equal("cleaned columns", sorted(issue.location for issue in found["CHK-SITEMAP-CLEANED"]),
                         ["SEGMENT", "STEC_LOB"])
        for code, part in (("CHK-SITEMAP-MULTISITE", "'VRAI'"), ("CHK-SITEMAP-MISSING", "1 sites"),
                           ("CHK-SITEMAP-TWICE", "1 ids"), ("CHK-SITEMAP-UNKNOWN", "1 rows")):
            message = found[code][0].message
            self.check_true(f"{code} names {part}", part in message, message)

    def test_mapping_errors(self):
        """[IMP-010] Mapping files that R cannot use stop the second pass with the file and the rows to correct

        Purpose: R stops with "Mapping uncomplete" when a SEGMENT, STEC_LOB or MULTISITE is empty, without saying
            where (KNOWN_ISSUES IMP-02); with a number of sites that is a multiple of the sites per file, R writes
            a last file with an empty row and stops even in the default mapping (IMP-01). The tool must say which
            file and row, and never write a broken file.
        Source: the mapping files of the o-files of the R tests (Terrorism), with one change each: SEGMENT emptied
            on 2 rows, STEC_LOB written NA on 1 row (fread reads it as missing), MULTISITE emptied on 1 row, an Id
            written "abc", the column STEC_LOB deleted, no file; R 3.5.2 on the empty SEGMENT and on 1,103 sites
            cut into files of 1,103 (dump_r_import.R); tc.exposure.mapping.
        Expected: CHK-SITEMAP-EMPTY naming the file and rows (2 rows of SEGMENT, 1 of STEC_LOB, 1 of MULTISITE),
            CHK-SITEMAP-ID, CHK-SITEMAP-COLUMNS (STEC_LOB), CHK-SITEMAP-FILES, each an error, nothing mapped; R stops
            with "Mapping uncomplete" on the empty SEGMENT, and on the default files cut by 1,103 (2 files, the
            second with 2 rows); the tool writes one file of 1,103 sites.
        """
        portfolio, _ = tool_niv(OFILES, "TE")
        written = self.root / "written"
        write_mapping_files(portfolio["SITE"], written, SPLIT)
        first = mapping_file_name(1)

        def changed(name, change):
            folder = self.root / name
            shutil.copytree(written, folder)
            table = pl.read_csv(folder / first, infer_schema=False, missing_utf8_is_empty_string=True)
            change(table).write_csv(folder / first)
            log = IssueLog()
            return read_mapping_files(folder, log), log, folder

        row = pl.int_range(pl.len())
        cases = (
            ("empty SEGMENT", lambda t: t.with_columns(SEGMENT=pl.when(row < 2).then(pl.lit("")).otherwise("SEGMENT")),
             "CHK-SITEMAP-EMPTY", "SEGMENT is empty on 2 rows: " + f"{first} row 2, {first} row 3"),
            ("STEC_LOB NA", lambda t: t.with_columns(STEC_LOB=pl.when(row == 4).then(pl.lit("NA"))
                                                     .otherwise("STEC_LOB")), "CHK-SITEMAP-EMPTY", "row 6"),
            ("empty MULTISITE", lambda t: t.with_columns(MULTISITE=pl.when(row == 0).then(pl.lit(""))
                                                         .otherwise("MULTISITE")), "CHK-SITEMAP-EMPTY",
             "MULTISITE is empty on 1 rows"),
            ("Id abc", lambda t: t.with_columns(Id=pl.when(row == 0).then(pl.lit("abc")).otherwise("Id")),
             "CHK-SITEMAP-ID", "1 rows"),
            ("no STEC_LOB", lambda t: t.drop("STEC_LOB"), "CHK-SITEMAP-COLUMNS", "STEC_LOB"),
        )
        for label, change, code, part in cases:
            mapping, log, folder = changed(label.replace(" ", "_"), change)
            self.check_equal(f"{label}: nothing mapped", mapping, None)
            self.check_equal(f"{label}: errors", [issue.code for issue in log.errors], [code])
            self.check_true(f"{label}: message names {part}", part in log.errors[0].message, log.errors[0].message)
            if label == "empty SEGMENT" and rscript() is not None:
                out = self.r_import(OFILES, "TE", self.root / "r_empty", edited=folder)
                stop = (out / "stop.txt").read_text().strip() if (out / "stop.txt").exists() else ""
                self.check_equal("R on the empty SEGMENT: stop", stop, "Mapping uncomplete")
        empty = self.root / "empty"
        empty.mkdir()
        log = IssueLog()
        self.check_equal("no file: nothing mapped", read_mapping_files(empty, log), None)
        self.check_equal("no file: errors", [issue.code for issue in log.errors], ["CHK-SITEMAP-FILES"])

        all_in_one = self.root / "all_in_one"
        self.check_equal("1,103 sites, 1,103 per file: files of the tool",
                         [path.name for path in write_mapping_files(portfolio["SITE"], all_in_one, 1103)],
                         [mapping_file_name(1)])
        if rscript() is not None:
            out = self.r_import(OFILES, "TE", self.root / "r_multiple", split=1103)
            stop = (out / "stop.txt").read_text().strip() if (out / "stop.txt").exists() else ""
            self.check_equal("R, 1,103 sites per file: stop (IMP-01)", stop, "Mapping uncomplete")
            rows = [pl.read_csv(path, infer_schema=False).height for path in sorted((out / "mapping").glob("*.csv"))]
            self.check_equal("R, 1,103 sites per file: rows of its files", rows, [1103, 2])

    def test_import_runs(self):
        """[IMP-011] The import run writes the exposure for the ELT, in one pass or in the two passes of the custom
        mapping

        Purpose: the entity runs "import" (default mapping), or "import", edits the files, then "import
            mapping=yes"; the second pass must find the first one by itself, and the ELT must only accept a
            complete exposure.
        Source: tc.exposure.run.run_import through tc.run.orchestration.run (python main.py <inputs> <outputs>
            import [mapping=yes]) on the o-files of the R tests (Terrorism), parameters.xlsx written by the test;
            R tool run_import.R (mapping_mode default / custom, pass 1 / pass 2).
        Expected: default: exit 0, exposure/ with the 9 tables of EXPOSURE_TABLES (no LAYER_COVERED_PERIL), SITE
            equal to the default mapping of IMP-008, run_info outputs.exposure (1,103 sites, the NIV); custom: the
            first pass exits 0 with custom_mapping/ (3 files of 500 sites) and outputs.waiting_for_mapping; import
            mapping=yes with the files untouched takes that first pass (not the one of another entity, made after
            it) and gives the SITE of the default run; import mapping=yes without a first pass in the output folder:
            exit 1, CHK-MAPPING-FIRST-PASS.
        """
        inputs = self.root / "inputs"
        inputs.mkdir()
        shutil.copytree(OFILES, inputs / "ofiles")

        def parameters(mode, entity="AXA_GIE"):
            build_parameters_workbook(inputs / PARAMETERS_FILE, values={
                "General": {"entity": entity, "peril": "Terrorism"},
                "Import": {"ofiles_folder": "ofiles", "mapping_mode": mode, "sites_per_mapping_file": SPLIT}})

        def run(outputs, name, mapping_done=False):
            code = orchestration.run(inputs, outputs, "import", mapping_done=mapping_done, run_dir=outputs / name)
            info = json.loads((outputs / name / RUN_INFO_FILE).read_text(encoding="utf-8"))
            return code, info

        outputs = self.root / "outputs"
        parameters("Default")
        code, info = run(outputs, "import_1_default")
        self.check_equal("default: exit code", code, orchestration.EXIT_DONE)
        written = sorted(path.stem for path in (outputs / "import_1_default" / EXPOSURE_DIR).glob("*.parquet"))
        self.check_equal("default: tables of exposure/", written, sorted(EXPOSURE_TABLES))
        default_site = pl.read_parquet(outputs / "import_1_default" / EXPOSURE_DIR / "SITE.parquet")
        self.check_true("default: SITE equal to the default mapping (IMP-008)",
                        default_site.equals(tool_import(OFILES, "TE")[0]["SITE"]), str(default_site.shape))
        self.check_equal("default: sites in run_info", info["outputs"]["exposure"]["sites"], 1103)

        parameters("Custom")
        code, info = run(outputs, "import_2_first")
        self.check_equal("first pass: exit code", code, orchestration.EXIT_DONE)
        self.check_equal("first pass: waiting for the mapping", info["outputs"].get("waiting_for_mapping"), True)
        files = sorted(path.name for path in (outputs / "import_2_first" / CUSTOM_MAPPING_DIR).glob("*.csv"))
        self.check_equal("first pass: mapping files", files, [mapping_file_name(n) for n in (1, 2, 3)])
        parameters("Custom", entity="OTHER_ENTITY")
        self.check_equal("first pass of another entity: exit code", run(outputs, "import_3_other")[0],
                         orchestration.EXIT_DONE)
        parameters("Custom")
        code, info = run(outputs, "import_4_second", mapping_done=True)
        self.check_equal("second pass: exit code", code, orchestration.EXIT_DONE)
        self.check_equal("second pass: first pass taken", info["outputs"].get("first_pass_run"), "import_2_first")
        second_site = pl.read_parquet(outputs / "import_4_second" / EXPOSURE_DIR / "SITE.parquet")
        self.check_true("second pass, files untouched: SITE of the default run", second_site.equals(default_site),
                        str(second_site.shape))

        alone = self.root / "alone"
        code, _ = run(alone, "import_1", mapping_done=True)
        checks = (alone / "import_1" / CHECKS_FILE).read_text(encoding="utf-8")
        self.check_equal("no first pass: exit code", code, orchestration.EXIT_INPUT_ERRORS)
        self.check_true("no first pass: CHK-MAPPING-FIRST-PASS", "CHK-MAPPING-FIRST-PASS" in checks, checks)


class ImportRunBenchmarkTest(TraceableTestCase):
    def test_real_import_parity_and_speed(self):
        """[BEN-004] On the real o-files of an entity, the whole import gives R's exposure, faster

        Purpose: the import run of an entity goes from the o-files (gigabytes) to the exposure saved for the ELT;
            it must give R's exposure on real data, be faster than R, with no more memory, so that the import of
            the heaviest entities fits a PC. Nothing in the tool or in this test is specific to one entity.
        Source: the real Clymene o-files of paths.BENCHMARK_OFILES (as BEN-001; TC_BENCHMARK_OFILES gives another
            entity); R 3.5.2 running icd/1 - load_exposure_data_1.R and icd/1 - load_mapped_data.R (dump_r_import.R,
            default mapping, 1,000,000 sites per file as the default of R, doubles written with 17 digits); the
            tool's import run (python main.py <inputs> <outputs> import, default mapping), in its own process,
            timed and with its peak memory. Terrorism and Conflagration.
        Expected: the 9 tables of exposure/ equal to R (columns, rows, values within 0.01 EUR or relative 1e-9);
            Python run (whole process: parameters, checks, import, Parquet files) faster than R's import lines
            alone (lines 86-317 and load_mapped_data.R, without the reading of the referentials, without the RData
            export); Python peak memory not above R's.
        """
        if not BENCHMARK_OFILES.is_dir():
            self.skipTest(f"real o-files not found: {BENCHMARK_OFILES} (set TC_BENCHMARK_OFILES)")
        if rscript() is None:
            self.skipTest("Rscript of R 3.5.2 not found (set TC_RSCRIPT)")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            inputs = root / "inputs"
            inputs.mkdir()
            for code, peril in (("TE", "Terrorism"), ("CF", "Conflagration")):
                general = {"entity": "BENCHMARK", "peril": peril}
                if code == "CF":
                    general["conflagration_type"] = "Gas leak"
                build_parameters_workbook(inputs / PARAMETERS_FILE, values={
                    "General": general, "Import": {"ofiles_folder": str(BENCHMARK_OFILES)}})
                run_dir = root / f"py_{code}"
                python_seconds, python_peak, process = measured([sys.executable, PARITY_DIR / "run_tool_import.py",
                                                                 inputs, run_dir])
                self.assertEqual(process.returncode, 0, process.stdout[-2000:] + process.stderr[-2000:])

                r_out = root / f"r_{code}"
                environment = r_environment()
                environment["TC_DECIMAL17"] = "1"
                process = subprocess.run([str(rscript()), str(PARITY_DIR / "dump_r_import.R"), str(R_TOOL_DIR),
                                          str(r_out), str(BENCHMARK_OFILES), code, code, "1000000"],
                                         capture_output=True, text=True, env=environment)
                self.assertEqual(process.returncode, 0, process.stderr[-2000:])
                total = 0
                for table in EXPOSURE_TABLES:
                    tool = pl.read_parquet(run_dir / EXPOSURE_DIR / f"{table}.parquet")
                    total += check_like_r(self, f"{code}: {table}", as_r_values(tool) if table == "SITE" else tool,
                                          read_r_frame(r_out / f"{table}.csv"))
                self.check_true(f"{BENCHMARK_OFILES.parent.name} {code}: values compared", total > 0, f"{total:,}")

                timing_env = r_environment()
                timing_env["TC_TIMING_ONLY"] = "1"
                _, r_peak, process = measured([rscript(), PARITY_DIR / "dump_r_import.R", R_TOOL_DIR,
                                               root / f"r_timing_{code}", BENCHMARK_OFILES, code, code, "1000000"],
                                              env=timing_env)
                self.assertEqual(process.returncode, 0, process.stderr[-2000:])
                r_seconds = float(pl.read_csv(root / f"r_timing_{code}" / "timing.csv")["seconds"].sum())
                self.check_true(f"{code}: Python seconds (whole run) below R seconds (its import lines)",
                                python_seconds < r_seconds, f"Python {python_seconds:.1f} s, R {r_seconds:.1f} s")
                if python_peak is not None:
                    self.check_true(f"{code}: Python peak memory not above R", r_peak is not None and python_peak <= r_peak,
                                    f"Python {python_peak / 1e9:.2f} GB, R {r_peak / 1e9:.2f} GB")
