"""parameters.xlsx (tc/inputs/parameters.py): live checks in Excel, reading, link with the R parameters.

The check formulas are recalculated by LibreOffice (headless): Excel cannot be driven from a
test. The expected messages below are written by hand from the specification of each setting,
so that the formulas are tested against an independent statement of the rules.
"""

import csv
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from openpyxl import load_workbook

from paths import R_TOOL_DIR, soffice
from tc.inputs.parameters import (FIRST_ROW, R_SETTINGS_NOT_KEPT, RUN_TYPE_SHEETS, SHEET_SPECS,
                                  build_parameters_workbook, read_parameters_workbook)
from tests.evidence import TraceableTestCase

OK = "✔ All checks OK"
TERRORISM_FILLED = {
    "General": {"entity": "AXA_GIE", "peril": "Terrorism"},
    "Import": {"ofiles_folder": "ofiles"},
    "ELT": {"import_run": "import_run", "area_folder": "areas"},
    "YELT": {"elt_run": "elt_run", "hazard_folder": "hazard", "clymene_mapping_file": "mapping.csv"},
    "Supplementation": {"supplementation_folder": "supplementation"},
}


def _merge(base, changes):
    merged = {sheet: dict(values) for sheet, values in base.items()}
    for sheet, values in changes.items():
        merged.setdefault(sheet, {}).update(values)
    return merged


# (scenario, values {sheet: {key: value}}, expected {(sheet, key or "status"[, "value"]): text or value})
# A key given None is an emptied cell; a key not given keeps the value written in the template.
SCENARIOS = (
    ("template as delivered", {}, {
        ("General", "entity"): "✖ Required",
        ("General", "peril"): "✖ Required",
        ("General", "conflagration_type"): "– Not used",
        ("General", "currency"): "✔",
        ("General", "currency", "value"): "EUR",
        ("General", "status"): "✖ 2 check(s) to fix",
        ("Import", "ofiles_folder"): "✖ Required",
        ("Import", "notus_folder"): "✔ (empty: no Notus cube)",
        ("Import", "clymene_peril_code"): "✔ (empty: TE for Terrorism, CF for Conflagration)",
        ("Import", "industrial_threshold"): "– Not used",
        ("Import", "mapping_mode"): "✔",
        ("Import", "sites_per_mapping_file"): "– Not used",
        ("ELT", "area_folder"): "✖ Required",
        ("ELT", "tonnage_resolution"): "✔",
        ("ELT", "tonnage_resolution", "value"): 12,
        ("YELT", "simulated_years", "value"): 500000,
        ("YELT", "severity_floor", "value"): 0,
        ("YELT", "weights_file"): "– Not used",
        ("Supplementation", "property_correlation", "value"): 0.75,
        ("Supplementation", "miss_factor_correlation"): "✔",
    }),
    ("terrorism, valid", _merge(TERRORISM_FILLED, {
        "General": {"currency": "CHF"},
        "ELT": {"threads": 4},
        "YELT": {"weighting": "Predefined weights", "pgf": 0.05, "full_size_yelt": "Yes"},
        "Supplementation": {"miss_factor_correlation": 1},
    }), {
        ("General", "status"): OK, ("Import", "status"): OK, ("ELT", "status"): OK,
        ("YELT", "status"): OK, ("Supplementation", "status"): OK,
        ("ELT", "tonnage_resolution"): "✔",
        ("ELT", "industrial_site_surface"): "– Not used",
        ("YELT", "severity_floor", "value"): 250,
        ("YELT", "severity_floor"): "✔",
        ("YELT", "weights_file"): "✔ (empty: the weights of the referential of the tool)",
    }),
    ("terrorism, settings of another peril or choice filled", _merge(TERRORISM_FILLED, {
        "General": {"conflagration_type": "Gas leak", "currency": "NOK"},
        "Import": {"industrial_threshold": 5, "sites_per_mapping_file": 10},
        "ELT": {"tonnage_resolution": 25},
        "YELT": {"weights_file": "weights.xlsx"},
    }), {
        ("General", "conflagration_type"): "– Not used",
        ("General", "currency"): "✔",
        ("Import", "industrial_threshold"): "– Not used",
        ("Import", "sites_per_mapping_file"): "– Not used",
        ("ELT", "tonnage_resolution"): "✖ Terrorism: 12 only (damage curves)",
        ("YELT", "weights_file"): "– Not used",
        ("General", "status"): OK, ("Import", "status"): OK, ("ELT", "status"): "✖ 1 check(s) to fix",
    }),
    ("industrial site failure", _merge(TERRORISM_FILLED, {
        "General": {"peril": "Conflagration", "conflagration_type": "Industrial site failure"},
        "ELT": {"area_folder": None, "industrial_site_surface": 0, "tonnage_resolution": 25},
    }), {
        ("General", "conflagration_type"): "✔",
        ("Import", "industrial_threshold"): "✔",
        ("Import", "industrial_threshold", "value"): 10000000,
        ("ELT", "area_folder"): "✖ Required",
        ("ELT", "industrial_site_surface"): "✖ Must be > 0",
        ("ELT", "industrial_grid_resolution"): "✔",
        ("ELT", "tonnage_resolution"): "✔",
        ("ELT", "status"): "✖ 2 check(s) to fix",
        ("YELT", "severity_floor", "value"): 0,
    }),
    ("cells emptied", _merge(TERRORISM_FILLED, {
        "General": {"currency": None},
        "Import": {"mapping_mode": None},
        "ELT": {"tonnage_resolution": None, "damage_ratio_threshold": None},
        "YELT": {"severity_floor": None, "simulated_years": None, "loss_materiality_threshold": None},
        "Supplementation": {"property_correlation": None},
    }), {
        ("General", "currency"): "✔ (default: EUR)",
        ("Import", "mapping_mode"): "✔ (default: Default)",
        ("ELT", "tonnage_resolution"): "✔ (default: 12)",
        ("ELT", "damage_ratio_threshold"): "✔ (default: 0.7)",
        ("YELT", "severity_floor"): "✔ (default: 250 for Terrorism, 0 otherwise)",
        ("YELT", "simulated_years"): "✔ (default: 500,000)",
        ("YELT", "loss_materiality_threshold"): "✔ (default: 50,000)",
        ("Supplementation", "property_correlation"): "✔ (default: 0.75)",
        ("General", "status"): OK, ("ELT", "status"): OK, ("YELT", "status"): OK,
    }),
    ("simulated years not a multiple of 50,000", _merge(TERRORISM_FILLED, {"YELT": {"simulated_years": 120000}}), {
        ("YELT", "simulated_years"): "✖ Must be a multiple of 50,000",
        ("YELT", "status"): "✖ 1 check(s) to fix",
    }),
    ("gas leak, wrong values", _merge(TERRORISM_FILLED, {
        "General": {"peril": "Conflagration", "conflagration_type": "Gaz leak"},
        "Import": {"mapping_mode": "Custom", "sites_per_mapping_file": 1048576},
        "ELT": {"area_folder": None, "tonnage_resolution": 7, "damage_ratio_threshold": 1.5, "threads": -1},
        "YELT": {"simulated_years": 49999, "pgf": -1, "full_size_yelt": "Maybe", "first_event_id": 2.5,
                 "severity_floor": "abc"},
        "Supplementation": {"property_correlation": -0.1, "miss_factor_correlation": 1.2},
    }), {
        ("General", "conflagration_type"): "✖ Not in the list",
        ("Import", "sites_per_mapping_file"): "✖ Must be <= 1,048,575",
        ("Import", "industrial_threshold"): "– Not used",
        ("ELT", "area_folder"): "✖ Required",
        ("ELT", "tonnage_resolution"): "✖ Not in the list",
        ("ELT", "damage_ratio_threshold"): "✖ Must be <= 1",
        ("ELT", "threads"): "✖ Must be >= 0",
        ("YELT", "simulated_years"): "✖ Must be >= 50,000",
        ("YELT", "pgf"): "✖ Must be > -1",
        ("YELT", "full_size_yelt"): "✖ Not in the list",
        ("YELT", "first_event_id"): "✖ Must be a whole number",
        ("YELT", "severity_floor"): "✖ Must be a number",
        ("Supplementation", "property_correlation"): "✖ Must be >= 0",
        ("Supplementation", "miss_factor_correlation"): "✖ Must be <= 1",
        ("General", "status"): "✖ 1 check(s) to fix",
        ("YELT", "status"): "✖ 5 check(s) to fix",
        ("Supplementation", "status"): "✖ 2 check(s) to fix",
    }),
)


def _row_of(sheet, key):
    keys = [spec.key for spec in SHEET_SPECS[sheet]]
    return FIRST_ROW + keys.index(key)


def recalculate(files, out_dir):
    """Recalculate the workbooks with LibreOffice; returns the recalculated copies (same names)."""
    profile = Path(out_dir) / "lo_profile"
    command = [str(soffice()), f"-env:UserInstallation={profile.as_uri()}", "--headless", "--calc",
               "--convert-to", "xlsx", "--outdir", str(Path(out_dir) / "recalculated"), *map(str, files)]
    subprocess.run(command, check=True, capture_output=True, timeout=300)
    return [Path(out_dir) / "recalculated" / Path(file).name for file in files]


class ParametersWorkbookTest(TraceableTestCase):
    def setUp(self):
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()
        super().tearDown()

    def test_check_formulas(self):
        """[PAR-001] The checks of parameters.xlsx, recalculated, give the expected message for each case

        Purpose: the entity fills the workbook in Excel and relies on its ✔ / ✖ checks before
            running; each check formula must say the right thing for valid values, defaults written
            in the cells, emptied cells (default, optional, required), values out of bounds, values not
            in the list, the 12 TNT charges of Terrorism, and settings not used with the choices made.
        Source: specification of each setting in tc/inputs/parameters.py; bounds of the R tool
            (templates/parameters_*.csv, run_*.R hl_check_choice / hl_check_numbers); 50,000 catfile
            years (start/0 - inialization_variable.R catfile_target_size).
        Expected: for 6 scenarios (template as delivered, valid Terrorism, settings of another peril
            or choice filled, industrial site failure, cells emptied, wrong values), every listed Check
            cell, sheet status and value written in the template (defaults, severity floor 250 kg for
            Terrorism and 0 otherwise), recalculated by LibreOffice, equals the one written by hand.
        """
        if soffice() is None:
            self.skipTest("LibreOffice not found (set TC_SOFFICE)")
        files = []
        for index, (_name, values, _expected) in enumerate(SCENARIOS):
            path = self.folder / f"scenario_{index}.xlsx"
            build_parameters_workbook(path, values=values)
            files.append(path)
        recalculated = recalculate(files, self.folder)
        for (name, _values, expected), path in zip(SCENARIOS, recalculated):
            workbook = load_workbook(path, data_only=True)
            for (sheet, key, *what), message in expected.items():
                if key == "status":
                    cell = "B3"
                else:
                    cell = f"{'D' if what else 'G'}{_row_of(sheet, key)}"
                label = f"{name} / {sheet} / {key}" + (" / value" if what else "")
                self.check_equal(label, workbook[sheet][cell].value, message)

    def test_reading(self):
        """[PAR-002] parameters.xlsx is read by the keys of its settings, whatever their place

        Purpose: the tool must read the value of each setting even if a row was moved, and say
            which sheet is missing rather than read a wrong cell.
        Source: tc/inputs/parameters.py read_parameters_workbook (hidden key column A, as the
            multiline tool).
        Expected: the values written are read back (text stripped, numbers kept, empty cells None);
            after two rows of the sheet YELT are swapped, each key still gives its value; a workbook
            without the sheet ELT raises an error naming it; every run type reads General.
        """
        path = self.folder / "parameters.xlsx"
        values = _merge(TERRORISM_FILLED, {"General": {"entity": "  AXA_GIE  "},
                                           "YELT": {"pgf": 0.05, "simulated_years": 500000, "severity_floor": None}})
        build_parameters_workbook(path, values=values)
        read = read_parameters_workbook(path)
        self.check_equal("entity (stripped)", read["General"]["entity"], "AXA_GIE")
        self.check_equal("pgf", read["YELT"]["pgf"], 0.05)
        self.check_equal("simulated years", read["YELT"]["simulated_years"], 500000)
        self.check_equal("empty cell", read["YELT"]["severity_floor"], None)
        self.check_equal("keys of the sheet ELT", sorted(read["ELT"]), sorted(spec.key for spec in SHEET_SPECS["ELT"]))

        workbook = load_workbook(path)
        sheet = workbook["YELT"]
        first, second = _row_of("YELT", "pgf"), _row_of("YELT", "simulated_years")
        for column in range(1, 9):
            a, b = sheet.cell(first, column), sheet.cell(second, column)
            a.value, b.value = b.value, a.value
        moved = self.folder / "moved.xlsx"
        workbook.save(moved)
        read_moved = read_parameters_workbook(moved, sheets=("YELT",))
        self.check_equal("pgf after the move", read_moved["YELT"]["pgf"], 0.05)
        self.check_equal("simulated years after the move", read_moved["YELT"]["simulated_years"], 500000)

        del workbook["ELT"]
        missing = self.folder / "missing.xlsx"
        workbook.save(missing)
        with self.assertRaises(ValueError) as error:
            read_parameters_workbook(missing)
        self.check_true("missing sheet named", "ELT" in str(error.exception), str(error.exception))
        self.check_true("every run type reads General",
                        all(sheets[0] == "General" for sheets in RUN_TYPE_SHEETS.values()))

    def test_r_settings(self):
        """[PAR-003] Every setting of the R parameter files is kept or dropped with its reason

        Purpose: no setting of the R tool may be lost silently in the migration; a setting kept
            must name a real R setting.
        Source: templates/parameters_import.csv, parameters_elt.csv, parameters_yelt.csv,
            parameters_visualisation.csv of the R tool (r_terror_shiny_cancellation).
        Expected: every R setting is the r_name of a Python setting or a key of R_SETTINGS_NOT_KEPT
            (with a reason), never both; every r_name and every key of R_SETTINGS_NOT_KEPT is an
            R setting.
        """
        r_settings = set()
        for name in ("import", "elt", "yelt", "visualisation"):
            with open(R_TOOL_DIR / "templates" / f"parameters_{name}.csv", encoding="utf-8") as file:
                for row in csv.reader(file):
                    if row and row[0] and not row[0].startswith("#") and row[0] != "PARAMETER":
                        r_settings.add(row[0])
        kept = {spec.r_name for specs in SHEET_SPECS.values() for spec in specs if spec.r_name}
        dropped = set(R_SETTINGS_NOT_KEPT)
        self.check_equal("R settings neither kept nor dropped", sorted(r_settings - kept - dropped), [])
        self.check_equal("R settings both kept and dropped", sorted(kept & dropped), [])
        self.check_equal("r_name that is not an R setting", sorted(kept - r_settings), [])
        self.check_equal("dropped name that is not an R setting", sorted(dropped - r_settings), [])
        self.check_true("every dropped setting has its reason", all(R_SETTINGS_NOT_KEPT.values()))
        self.check_true("R settings found", len(r_settings) > 30, f"{len(r_settings)} settings")


if __name__ == "__main__":
    unittest.main()
