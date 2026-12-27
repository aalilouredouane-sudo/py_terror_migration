"""Integrity of the R reference (../o_py_terror_migration/r_reference, built by
validation/parity/build_r_reference.py): the R outputs every parity test of the migration compares with."""

import csv
import unittest

import paths
from build_r_reference import (CASES_DIR, EXPOSURE_DIR, FULL_YELT_CASES, FULL_YELT_DIR, MANIFEST, catalogue,
                               check_manifest)
from tests.evidence import TraceableTestCase

# tables of the object PTF saved by the R import (LAYER_SITE_EXCLUSION is removed before the save)
PTF_TABLES = {"LAYER_COVERED_PERIL", "LAYER", "LAYER_FAC", "LAYER_CONSTRAINT", "LAYER_SITE_CONSTRAINT", "CONTRACT",
              "SITE", "SITE_CONSTRAINT", "SITE_FAC", "CONTRACT_SITE_CONSTRAINT"}


def read_csv(path):
    with open(path, newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


@unittest.skipUnless(MANIFEST.is_file(), f"R reference not built: {paths.R_REFERENCE_DIR}")
class ReferenceDataTest(TraceableTestCase):
    def test_every_case_frozen(self):
        """[REF-001] The R outputs of the 145 test cases are frozen, each from the campaign that proved it

        Purpose: the parity of every phase compares Python with R outputs that were proven identical
            to the Shiny tool; each case must come from a campaign where it passed.
        Source: R test catalogue (tests/catalogue.csv of the tag headless-v1.0-evidence) and results of
            the test campaigns final, elt20, elt09 and night of 2026-12-26.
        Expected: one folder per case of the catalogue, verdict PASS for every case, R exit code 1 for
            the 23 cases where R must stop (mode hl_error), every case folder holding files.
        """
        index = {row["id"]: row for row in read_csv(CASES_DIR / "index.csv")}
        ids = [case["id"] for case in catalogue()]
        self.check_equal("cases frozen", sorted(index), sorted(ids))
        self.check_equal("cases not PASS", sorted(i for i, row in index.items() if row["verdict"] != "PASS"), [])
        stop_cases = [i for i, row in index.items() if row["mode"] == "hl_error"]
        self.check_equal("R stops where expected", sorted(i for i in stop_cases if index[i]["r_exit"] != "1"), [])
        self.check_equal("number of stop cases", len(stop_cases), 23)
        self.check_equal("empty case folders", sorted(i for i, row in index.items() if int(row["n_files"]) == 0), [])

    def test_manifest(self):
        """[REF-002] Every file of the R reference is unchanged since it was frozen

        Purpose: a parity result is only worth something if the R outputs it uses are the frozen ones.
        Source: manifest.csv of the R reference (size and SHA-256 of every file).
        Expected: no file missing, changed or added.
        """
        missing, changed, extra = check_manifest()
        self.check_equal("missing files", missing, [])
        self.check_equal("changed files", changed, [])
        self.check_equal("added files", extra, [])

    def test_exposure_export(self):
        """[REF-003] The exposure of every R import is exported completely and exactly

        Purpose: the Python import (phase 2) is compared table by table, cell by cell, with the exposure
            R saves in its RData; the export must hold every table, every row, and exact doubles.
        Source: validation/parity/dump_r_exposure.R (R 3.5.2, doubles written with sprintf("%a")).
        Expected: for every exported RData, the 10 tables of PTF; each CSV has the number of rows R
            reported; every double cell of SITE reads back with float.fromhex; the frozen terrorism
            exposure has 1103 sites.
        """
        exports = read_csv(EXPOSURE_DIR / "index.csv")
        self.check_true("exports", len(exports) > 0, f"{len(exports)} RData files")
        bad_tables, bad_rows, bad_hex = [], [], []
        for export in exports:
            folder = EXPOSURE_DIR / export["source"]
            described = read_csv(folder / "tables.csv")
            tables = {row["table"] for row in described}
            if tables != PTF_TABLES:
                bad_tables.append(export["source"])
            rows = {row["table"]: int(row["n_rows"]) for row in described}
            for table in tables:
                with open(folder / f"{table}.csv", newline="", encoding="utf-8") as handle:
                    if sum(1 for _ in handle) - 1 != rows[table]:
                        bad_rows.append(f"{export['source']}/{table}")
            numeric = [row["column"] for row in described if row["table"] == "SITE" and row["r_class"] == "numeric"]
            for site in read_csv(folder / "SITE.csv"):
                for column in numeric:
                    if site[column] != "NA":
                        try:
                            float.fromhex(site[column])
                        except ValueError:
                            bad_hex.append(f"{export['source']}/SITE/{column}")
        self.check_equal("exports without the 10 tables", bad_tables, [])
        self.check_equal("tables with a wrong number of rows", bad_rows, [])
        self.check_equal("doubles not in hexadecimal", sorted(set(bad_hex)), [])
        sites = {row["table"]: int(row["n_rows"]) for row in read_csv(EXPOSURE_DIR / "frozen_exposure_te" / "tables.csv")}
        self.check_equal("sites of the frozen terrorism exposure", sites["SITE"], 1103)

    def test_full_yelt_matches_cases(self):
        """[REF-004] The full-size YELT runs are the simulations behind the frozen case outputs

        Purpose: phases 5 and 6 need the full-size YELT before downsizing; saving it must not change the
            run, so that the downsizing of Python applied to it can be compared with the frozen catfiles.
        Source: base YELT cases run again with save_full_yelt = TRUE (build_r_reference.py full-yelt).
        Expected: for each of the 7 runs, the full-size YELT file is there, and every text file of
            YELT_downsized_final (catfiles, curves, KPI) is byte for byte the one of the frozen case.
        """
        for case_id in FULL_YELT_CASES:
            full = next((FULL_YELT_DIR / case_id / "headless").glob("*/YELT/YELT_Central"))
            case = next((CASES_DIR / case_id / "headless").glob("*/YELT/YELT_Central"))
            self.check_true(f"{case_id}: full-size YELT saved",
                            any(full.glob("YELT_full_size/*trials_YELT_full_size.csv")))
            texts = sorted(path.relative_to(case).as_posix() for path in (case / "YELT_downsized_final").rglob("*")
                           if path.is_file() and path.suffix in (".csv", ".txt"))
            different = [name for name in texts if (case / name).read_bytes() != (full / name).read_bytes()]
            self.check_true(f"{case_id}: text outputs compared", len(texts) > 0, f"{len(texts)} files")
            self.check_equal(f"{case_id}: text outputs different from the frozen case", different, [])


if __name__ == "__main__":
    unittest.main()
