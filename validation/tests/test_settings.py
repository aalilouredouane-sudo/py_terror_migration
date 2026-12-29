"""Settings of a run (tc/inputs/settings.py): parameters.xlsx read, checked and typed by the tool."""

import shutil
import tempfile
import unittest
from pathlib import Path

from openpyxl import load_workbook

from paths import soffice
from tc.common.issues import IssueLog
from tc.common.layout import PARAMETERS_FILE
from tc.inputs.parameters import RUN_TYPE_SHEETS, SHEET_SPECS, build_parameters_workbook
from tc.inputs.settings import load_settings
from tc.run import orchestration
from tests.evidence import TraceableTestCase
from tests.test_parameters_workbook import SCENARIOS, TERRORISM_FILLED, _merge, _row_of, recalculate

PATH_KINDS = ("folder", "file")


def _make_paths(inputs, values):
    """Create every folder and file named in the values, so that only the other checks remain."""
    for sheet, sheet_values in values.items():
        specs = {spec.key: spec for spec in SHEET_SPECS[sheet]}
        for key, value in sheet_values.items():
            spec = specs.get(key)
            if spec is None or spec.kind not in PATH_KINDS or value is None:
                continue
            path = inputs / value
            if spec.kind == "folder":
                path.mkdir(parents=True, exist_ok=True)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("x", encoding="utf-8")


class SettingsTest(TraceableTestCase):
    def setUp(self):
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()
        super().tearDown()

    def inputs_with(self, values, name="inputs"):
        inputs = self.root / name
        inputs.mkdir()
        _make_paths(inputs, values)
        build_parameters_workbook(inputs / PARAMETERS_FILE, values=values)
        return inputs

    def load(self, inputs, run_type):
        log = IssueLog()
        return load_settings(inputs, run_type, log), log

    def test_valid_settings(self):
        """[SET-001] A valid parameters.xlsx gives typed settings, with the defaults and the choices made

        Purpose: the steps must receive values ready to use: numbers, codes of the choices, absolute
            paths, defaults applied (also those depending on the peril), and nothing for the settings
            not used with the choices made.
        Source: specification of the settings (tc/inputs/parameters.py); R defaults of run_*.R
            (severity floor 0, materiality 50,000, 500,000 years) and decisions of 2026-12-27 (severity
            floor 250 kg for Terrorism, peril code TE / CF when empty).
        Expected: Terrorism: no issue; entity AXA_GIE, currency EUR, TNT charges 12 (number), weighting 0,
            severity floor 250, simulated years 500,000, materiality 50,000, o-files folder absolute,
            peril code TE, industrial settings None; the same cell emptied gives the same defaults;
            Conflagration gas leak: severity floor 0, peril code CF, conflagration type 1.
        """
        values = _merge(TERRORISM_FILLED, {"YELT": {"weighting": "equiprobable"}})
        inputs = self.inputs_with(values)
        settings, log = self.load(inputs, "import")
        self.check_equal("import: issues", [issue.describe() for issue in log.issues], [])
        self.check_equal("entity", settings.get("General", "entity"), "AXA_GIE")
        self.check_equal("currency", settings.get("General", "currency"), "EUR")
        self.check_equal("o-files folder", settings.get("Import", "ofiles_folder"), (inputs / "ofiles").resolve())
        self.check_equal("peril code", settings.get("Import", "clymene_peril_code"), "TE")
        self.check_equal("industrial threshold (not used)", settings.get("Import", "industrial_threshold"), None)
        self.check_equal("mapping mode", settings.get("Import", "mapping_mode"), "default")

        settings, log = self.load(inputs, "elt")
        self.check_equal("elt: issues", log.issues, [])
        self.check_equal("TNT charges", settings.get("ELT", "tonnage_resolution"), 12)
        self.check_equal("damage ratio threshold", settings.get("ELT", "damage_ratio_threshold"), 0.7)
        self.check_equal("industrial surface (not used)", settings.get("ELT", "industrial_site_surface"), None)

        settings, log = self.load(inputs, "yelt")
        self.check_equal("yelt: issues", log.issues, [])
        self.check_equal("weighting (case ignored)", settings.get("YELT", "weighting"), 0)
        self.check_equal("severity floor (formula not recalculated: default of the peril)",
                         settings.get("YELT", "severity_floor"), 250)
        self.check_equal("simulated years", settings.get("YELT", "simulated_years"), 500000)
        self.check_equal("materiality threshold", settings.get("YELT", "loss_materiality_threshold"), 50000)
        self.check_equal("supplementation sheet not read", "Supplementation" in settings.values, False)

        emptied = _merge(values, {"ELT": {"tonnage_resolution": None}, "YELT": {"simulated_years": None}})
        settings, log = self.load(self.inputs_with(emptied, "emptied"), "yelt")
        self.check_equal("emptied cell: simulated years", settings.get("YELT", "simulated_years"), 500000)
        settings, log = self.load(self.root / "emptied", "elt")
        self.check_equal("emptied cell: TNT charges", settings.get("ELT", "tonnage_resolution"), 12)

        gas = _merge(TERRORISM_FILLED, {"General": {"peril": "Conflagration", "conflagration_type": "Gas leak"}})
        inputs = self.inputs_with(gas, "gas")
        settings, log = self.load(inputs, "yelt")
        self.check_equal("gas leak: severity floor", settings.get("YELT", "severity_floor"), 0)
        self.check_equal("gas leak: conflagration type", settings.get("General", "conflagration_type"), 1)
        settings, log = self.load(inputs, "import")
        self.check_equal("gas leak: peril code", settings.get("Import", "clymene_peril_code"), "CF")

    def test_errors(self):
        """[SET-002] Every kind of wrong setting is reported with its check code, all in one run

        Purpose: the entity must get every problem of parameters.xlsx at once, with the sheet and the
            setting, including what Excel cannot check (folders, files, Notus cube, peril code); the
            run must stop before any calculation.
        Source: tc/inputs/settings.py; R behaviours: hl_check_dir / hl_check_file stop at the first
            problem; an unknown Clymene peril code gives the id 0 and no layer
            (nomenclature_peril); DROUGHT and WILDFIRE share the id 17 in R.
        Expected: CHK-PARAM-REQUIRED (entity), CHK-PARAM-CHOICE (Gaz leak), CHK-PARAM-NUMBER (abc),
            CHK-PARAM-RANGE (2,000,000 sites per file), CHK-PATH-MISSING (o-files folder) in one import
            run; CHK-PARAM-ONLY-VALUE for 25 TNT charges in Terrorism; CHK-PERIL-CODE error for FI with
            the list of the codes, warning for WF; CHK-NOTUS-FILE for 0 and 2 Notus files, none for 1;
            CHK-PARAMETERS-READ for a workbook that cannot be opened; CHK-PARAM-RANGE for 120,000 simulated
            years, not a multiple of 50,000 (R stops at the downsizing: YELT-21); CHK-MAPPING-MODE for
            "import mapping=yes" with the default mapping (exit code 1).
        """
        inputs = self.root / "wrong"
        inputs.mkdir()
        build_parameters_workbook(inputs / PARAMETERS_FILE, values={
            "General": {"entity": None, "peril": "Conflagration", "conflagration_type": "Gaz leak"},
            "Import": {"ofiles_folder": "no_such_folder", "mapping_mode": "Custom", "sites_per_mapping_file": 2000000},
            "ELT": {"damage_ratio_threshold": "abc"},
        })
        _settings, log = self.load(inputs, "import")
        self.check_equal("codes of one import run", sorted(log.codes()),
                         ["CHK-PARAM-CHOICE", "CHK-PARAM-RANGE", "CHK-PARAM-REQUIRED", "CHK-PATH-MISSING"])
        _settings, log = self.load(inputs, "elt")
        self.check_true("not a number", "CHK-PARAM-NUMBER" in log.codes())

        years = self.inputs_with(_merge(TERRORISM_FILLED, {"YELT": {"simulated_years": 120000}}), "years")
        _settings, log = self.load(years, "yelt")
        self.check_equal("120,000 simulated years (R stops at the downsizing: YELT-21)",
                         [(issue.code, issue.message) for issue in log.issues if issue.code.startswith("CHK-PARAM")],
                         [("CHK-PARAM-RANGE", "Simulated years: 120,000 must be a multiple of 50,000")])

        tnt = self.inputs_with(_merge(TERRORISM_FILLED, {"ELT": {"tonnage_resolution": 25}}), "tnt")
        _settings, log = self.load(tnt, "elt")
        self.check_equal("Terrorism with 25 charges", log.codes(), {"CHK-PARAM-ONLY-VALUE"})

        fire = self.inputs_with(_merge(TERRORISM_FILLED, {"Import": {"clymene_peril_code": "FI"}}), "fire")
        settings, log = self.load(fire, "import")
        self.check_equal("FI unknown", log.codes("ERROR"), {"CHK-PERIL-CODE"})
        self.check_true("accepted codes listed", "TE" in log.errors[0].hint and "CF" in log.errors[0].hint,
                        log.errors[0].hint)
        wildfire = self.inputs_with(_merge(TERRORISM_FILLED, {"Import": {"clymene_peril_code": "wf"}}), "wildfire")
        settings, log = self.load(wildfire, "import")
        self.check_equal("WF: warning only", (log.codes("ERROR"), log.codes("WARNING")), (set(), {"CHK-PERIL-CODE"}))
        self.check_equal("WF stored in upper case", settings.get("Import", "clymene_peril_code"), "WF")

        for count in (0, 1, 2):
            values = _merge(TERRORISM_FILLED, {"Import": {"notus_folder": "notus"}})
            notus_inputs = self.inputs_with(values, f"notus_{count}")
            for index in range(count):
                (notus_inputs / "notus" / f"AXA_XL_Notus_cube_{index}.csv").write_text("x", encoding="utf-8")
            (notus_inputs / "notus" / "other.csv").write_text("x", encoding="utf-8")
            settings, log = self.load(notus_inputs, "import")
            self.check_equal(f"{count} Notus file(s)", log.codes(), set() if count == 1 else {"CHK-NOTUS-FILE"})
            if count == 1:
                self.check_equal("Notus cube found", settings.get("Import", "notus_cube").name,
                                 "AXA_XL_Notus_cube_0.csv")

        broken = self.root / "broken"
        broken.mkdir()
        (broken / PARAMETERS_FILE).write_bytes(b"not a workbook")
        settings, log = self.load(broken, "yelt")
        self.check_equal("unreadable workbook", (settings, log.codes()), (None, {"CHK-PARAMETERS-READ"}))

        default_mapping = self.inputs_with(TERRORISM_FILLED, "default_mapping")
        run_dir = self.root / "run_pass2"
        exit_code = orchestration.run(default_mapping, self.root, "import", mapping_done=True, run_dir=run_dir)
        checks = (run_dir / "logs" / "input_checks.csv").read_text(encoding="utf-8")
        self.check_equal("mapping=yes with the default mapping: exit code", exit_code, orchestration.EXIT_INPUT_ERRORS)
        self.check_true("CHK-MAPPING-MODE reported", "CHK-MAPPING-MODE" in checks, checks)

    def test_same_verdict_as_excel(self):
        """[SET-003] The tool finds an error exactly where the workbook shows ✖

        Purpose: the entity sees the checks of Excel; the tool must never accept what Excel refuses,
            nor refuse what Excel accepts, else the user gets contradictory messages.
        Source: the scenarios of PAR-001 (tests/test_parameters_workbook.py), recalculated by
            LibreOffice; tc/inputs/settings.py.
        Expected: for every scenario, the settings with a check starting with ✖ are exactly the
            settings with an error of the tool (all run types together; the folders and files named
            are created, so that only the rules shared with Excel remain).
        """
        if soffice() is None:
            self.skipTest("LibreOffice not found (set TC_SOFFICE)")
        files, folders = [], []
        copies = self.root / "to_recalculate"
        copies.mkdir()
        for index, (_name, values, _expected) in enumerate(SCENARIOS):
            inputs = self.inputs_with(values, f"scenario_{index}")
            copy = copies / f"scenario_{index}.xlsx"       # unique names: LibreOffice writes them in one folder
            shutil.copyfile(inputs / PARAMETERS_FILE, copy)
            files.append(copy)
            folders.append(inputs)
        recalculated = recalculate(files, self.root / "lo")
        for (name, _values, _expected), path, inputs in zip(SCENARIOS, recalculated, folders):
            workbook = load_workbook(path, data_only=True)
            excel = set()
            for sheet, specs in SHEET_SPECS.items():
                for spec in specs:
                    check = workbook[sheet][f"G{_row_of(sheet, spec.key)}"].value or ""
                    if check.startswith("✖"):
                        excel.add(f"sheet {sheet}, {spec.label}")
            tool = set()
            for run_type in RUN_TYPE_SHEETS:
                _settings, log = self.load(inputs, run_type)
                tool |= {issue.location for issue in log.errors}
            self.check_equal(f"{name}: settings in error (Excel / tool)", sorted(excel), sorted(tool))


if __name__ == "__main__":
    unittest.main()
