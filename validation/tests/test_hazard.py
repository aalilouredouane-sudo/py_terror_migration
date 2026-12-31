"""Hazard files (tc/inputs/hazard.py): read as R reads them, checked, matched with the allocation."""

import csv
import subprocess
import tempfile
from pathlib import Path
from unittest import mock

from paths import PARITY_DIR, R_TEST_INPUTS, R_TOOL_DIR, r_environment, rscript
from tc.common.issues import ERROR, WARNING, IssueLog
from tc.common.layout import CHECKS_FILE, PARAMETERS_FILE
from tc.inputs.areas import ALLOCATION_FILE, read_allocation
from tc.inputs.hazard import check_hazard_links, read_frequency, read_hazard, read_severity
from tc.inputs.parameters import build_parameters_workbook
from tc.run import orchestration
from tests.evidence import TraceableTestCase
from tests.runs import completed_step, write_elt_run
from tests.test_areas import MAPPING_OK

# Hazard folders of the R test inputs read by R and by the tool (HAZ-001).
PARITY_FOLDERS = (
    "terrorism/hazard_FAKE", "conflagration_gas_leak/hazard_FAKE", "conflagration_industrial/hazard_FAKE",
    "cases/hazard_cf_gas_two_zones/hazard", "cases/hazard_te_cap_above_elt/hazard", "cases/hazard_te_gpd_only/hazard",
    "cases/hazard_te_high_frequency/hazard", "cases/hazard_te_poisson/hazard", "cases/hazard_te_two_sevtypes/hazard",
    "cases/hazard_te_two_zones/hazard", "cases/hazard_te_uniform_only/hazard", "cases/hazard_te_zero_frequency/hazard",
)

# Hazard and area folders of the R test cases, severity floor of the R test, R result, checks of the tool (HAZ-004).
R_CASES = (
    ("terrorism/hazard_FAKE", "terrorism/areas", 0, "YLT-01: runs", set()),
    ("cases/hazard_te_poisson/hazard", "terrorism/areas", 0, "YLT-05 Poisson: runs", set()),
    ("cases/hazard_te_gpd_only/hazard", "terrorism/areas", 0, "YLT-09 GPD only: runs", set()),
    ("cases/hazard_te_uniform_only/hazard", "terrorism/areas", 0, "YLT-08 uniform only: runs", set()),
    ("cases/hazard_te_two_sevtypes/hazard", "cases/areas_te_two_sevtypes/areas", 0, "YLT-15 two severity types: runs",
     set()),
    ("conflagration_industrial/hazard_FAKE", "conflagration_industrial/areas", 0, "YLT-45 industrial: runs", set()),
    ("cases/hazard_te_zero_frequency/hazard", "terrorism/areas", 0, "YLT-07 zero frequency: stops \"object 'Freq' "
     "not found\"", {"CHK-FREQ-VALUE"}),
    ("terrorism/hazard_FAKE", "terrorism/areas", 50000, "YLT-12 floor 50,000 kg above the cap 20,001 kg: stops "
     "\"column(s) not found: NA\"", {"CHK-SEV-FLOOR"}),
    ("terrorism/hazard_FAKE", "cases/areas_te_unknown_zone/areas", 0, "YLT-18 macro zone XXX without frequency file: "
     "stops \"argument is of length zero\"", {"CHK-HAZARD-ZONE"}),
    ("cases/hazard_te_no_severity/hazard", "terrorism/areas", 0, "no severity file: sev[[\"Terror\"]] is NULL, R stops",
     {"CHK-HAZARD-FOLDER", "CHK-HAZARD-SEVTYPE"}),
    ("cases/hazard_te_uniform_only/hazard", "terrorism/areas", 250, "not run in R: uniform 0-250 kg with the "
     "Terrorism floor of 250 kg (default of the tool), every event would get 250 kg", {"CHK-SEV-FLOOR"}),
)

FREQUENCY = '"","mean","var"\n"1",0.09,0.1027\n'
SEVERITY = ('"","sev_param1","sev_param2","sev_param3","size","b1"\n"1",0,250,NA,0.7,NA\n'
            '"2",0.8,250,150,0.3,20001\n')
ALLOCATION = "MACRO_zone,CHE\nArea,Geneva\nSev_type,Terror\nRunID1,1\n"


def _hex(text):
    return float.fromhex(text)


class HazardTest(TraceableTestCase):
    def setUp(self):
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()
        super().tearDown()

    def write(self, name, text):
        path = self.root / f"case_{len(list(self.root.iterdir()))}" / name
        path.parent.mkdir()
        path.write_text(text, encoding="utf-8")
        return path

    def test_parity_with_r(self):
        """[HAZ-001] The tool reads the frequency and severity files exactly as R does

        Purpose: the frequency (mean, variance) and the severity (uniform and GPD parameters, weights, cap) of
            each macro zone and severity type drive every simulated event; they must reach the YELT unchanged,
            under the same names.
        Source: R 3.5.2 running yelt/3 -load_hazard_generators.R lines 70-106 itself
            (validation/parity/dump_r_hazard.R) on the 12 hazard folders of PARITY_FOLDERS
            (o_r_terrorism_shiny_deletion/inputs: Terrorism, gas leak, industrial, two zones, two severity
            types, Poisson, high frequency, GPD only, uniform only, zero frequency, cap above the ELT).
        Expected: same macro zones and severity types; mean and var equal to the bit to freq[1] and freq[2] of
            R; every severity value the model uses equal to the bit (GPD parameters when the GPD part has a
            weight); the law of the frequency as R chooses it (fixed if var 0, Poisson if mean >= var).
        """
        if rscript() is None:
            self.skipTest("Rscript of R 3.5.2 not found (set TC_RSCRIPT)")
        folders = [R_TEST_INPUTS / folder for folder in PARITY_FOLDERS]
        out = self.root / "r_dump"
        process = subprocess.run([str(rscript()), str(PARITY_DIR / "dump_r_hazard.R"), str(R_TOOL_DIR), str(out)]
                                 + [str(folder) for folder in folders], capture_output=True, text=True,
                                 env=r_environment())
        self.assertEqual(process.returncode, 0, process.stderr)
        values = 0
        for index, (label, folder) in enumerate(zip(PARITY_FOLDERS, folders), start=1):
            hazard = read_hazard(folder, IssueLog())
            with open(out / f"frequency_{index}.csv", newline="", encoding="utf-8") as handle:
                r_frequencies = {row["zone"]: row for row in csv.DictReader(handle)}
            self.check_equal(f"{label}: macro zones", sorted(hazard.frequencies), sorted(r_frequencies))
            for zone, row in r_frequencies.items():
                frequency = hazard.frequencies[zone]
                self.check_equal(f"{label} {zone}: mean, var", (frequency.mean, frequency.var),
                                 (_hex(row["mean"]), _hex(row["var"])))
                r_mean, r_var = _hex(row["mean"]), _hex(row["var"])
                r_law = "fixed" if r_var == 0 else "Poisson" if r_mean >= r_var else "negative binomial"
                self.check_equal(f"{label} {zone}: law", frequency.law, r_law)
                values += 2
            with open(out / f"severity_{index}.csv", newline="", encoding="utf-8") as handle:
                r_rows = list(csv.DictReader(handle))
            r_severities = {}
            for row in r_rows:
                r_severities.setdefault(row["type"], {})[int(row["row"])] = row
            self.check_equal(f"{label}: severity types", sorted(hazard.severities), sorted(r_severities))
            for name, rows in r_severities.items():
                severity = hazard.severities[name]
                tool = [severity.uniform_min, severity.uniform_max, severity.uniform_weight, severity.mu,
                        severity.gpd_weight]
                r_values = [_hex(rows[1]["sev_param1"]), _hex(rows[1]["sev_param2"]), _hex(rows[1]["size"]),
                            _hex(rows[2]["sev_param2"]), _hex(rows[2]["size"])]
                if severity.gpd_weight > 0:
                    tool += [severity.xi, severity.beta, severity.cap]
                    r_values += [_hex(rows[2]["sev_param1"]), _hex(rows[2]["sev_param3"]), _hex(rows[2]["b1"])]
                self.check_equal(f"{label} {name}: severity values", tool, r_values)
                values += len(tool)
        self.check_true("values compared", values >= 100, str(values))

    def test_frequency_checks(self):
        """[HAZ-002] Every problem of a frequency file gets its check, a valid file none

        Purpose: R reads the first two columns by position without check: a zero frequency stops the YELT late
            (YELT-16), a variance below the mean is silently replaced by the mean (Poisson), a second row shifts
            the values read.
        Source: start/0 - inialization_variable.R q_freq / r_freq (laws by mean and var), yelt/3
            -load_hazard_generators.R (freq[1], freq[2]), test YLT-07.
        Expected: valid negative binomial, Poisson (mean = var), French format: no issue; each wrong file gives
            exactly its check and severity (table in the test).
        """
        for label, text in (("negative binomial", FREQUENCY), ("Poisson", '"","mean","var"\n"1",4,4\n'),
                            ("French format", '"";"mean";"var"\n"1";0,09;0,1027\n'),
                            ("columns in another case and order", 'id,VAR,Mean\n1,0.1027,0.09\n')):
            log = IssueLog()
            frequency = read_frequency(self.write("MM_X_Frequency_CHE.csv", text), log)
            self.check_equal(f"{label}: issues", [issue.describe() for issue in log.issues], [])
            self.check_equal(f"{label}: zone", frequency.zone, "CHE")
        wrong = (
            ("mean 0 (test YLT-07)", '"","mean","var"\n"1",0,0\n', ("CHK-FREQ-VALUE", ERROR)),
            ("var 0, mean not whole", '"","mean","var"\n"1",0.5,0\n', ("CHK-FREQ-VALUE", ERROR)),
            ("var 0, whole mean", '"","mean","var"\n"1",2,0\n', ("CHK-FREQ-LAW", WARNING)),
            ("var below the mean", '"","mean","var"\n"1",4,2\n', ("CHK-FREQ-LAW", WARNING)),
            ("negative variance", '"","mean","var"\n"1",4,-2\n', ("CHK-FREQ-VALUE", ERROR)),
            ("not a number", '"","mean","var"\n"1",x,2\n', ("CHK-FREQ-VALUE", ERROR)),
            ("column var missing", '"","mean","variance"\n"1",4,2\n', ("CHK-FREQ-LAYOUT", ERROR)),
            ("two rows", '"","mean","var"\n"1",4,4\n"2",5,5\n', ("CHK-FREQ-LAYOUT", ERROR)),
        )
        for label, text, expected in wrong:
            log = IssueLog()
            read_frequency(self.write("MM_X_Frequency_CHE.csv", text), log)
            self.check_equal(f"{label}: checks", [(issue.code, issue.severity) for issue in log.issues], [expected])

    def test_severity_checks(self):
        """[HAZ-003] Every problem of a severity file gets its check, a valid file none

        Purpose: R reads the severity without check: weights not summing to 1, a cap below mu or a negative
            beta give wrong or missing TNT charges without message.
        Source: start/0 - inialization_variable.R p_sev / q_sev (row 1 uniform, row 2 GPD capped at b1, weights
            in size), README of the R test inputs (hazard file format).
        Expected: the mixture, uniform only, GPD only (industrial, uniform bounds 0-2 unused) give no issue; each
            wrong file gives exactly its check and severity (table in the test), xi = 0 an error (R: NaN charges,
            decided 2026-12-30); the largest charge is the cap, the bound mu + beta / |xi| when xi < 0 and lower,
            the uniform max without GPD part.
        """
        header = '"","sev_param1","sev_param2","sev_param3","size","b1"\n'
        valid = (("mixture", SEVERITY), ("uniform only", header + '"1",0,250,NA,1,NA\n"2",NA,250,NA,0,NA\n'),
                 ("GPD only", header + '"1",0,2,NA,0,NA\n"2",0.53153472,1,2292.05495,1,150001\n'))
        for label, text in valid:
            log = IssueLog()
            severity = read_severity(self.write("MM_X_Severity_Terror.csv", text), log)
            self.check_equal(f"{label}: issues", [issue.describe() for issue in log.issues], [])
            self.check_equal(f"{label}: type", severity.name, "Terror")
        wrong = (
            ("weights 0.7 + 0.2", header + '"1",0,250,NA,0.7,NA\n"2",0.8,250,150,0.2,20001\n', ("CHK-SEV-VALUE", ERROR)),
            ("uniform min above max", header + '"1",300,250,NA,0.7,NA\n"2",0.8,250,150,0.3,20001\n',
             ("CHK-SEV-VALUE", ERROR)),
            ("beta 0", header + '"1",0,250,NA,0.7,NA\n"2",0.8,250,0,0.3,20001\n', ("CHK-SEV-VALUE", ERROR)),
            ("cap below mu", header + '"1",0,250,NA,0.7,NA\n"2",0.8,250,150,0.3,200\n', ("CHK-SEV-VALUE", ERROR)),
            ("GPD xi missing", header + '"1",0,250,NA,0.7,NA\n"2",NA,250,150,0.3,20001\n', ("CHK-SEV-VALUE", ERROR)),
            ("GPD xi 0 (R: NaN charges)", header + '"1",0,250,NA,0.7,NA\n"2",0,250,150,0.3,20001\n',
             ("CHK-SEV-VALUE", ERROR)),
            ("uniform ends before mu", header + '"1",0,200,NA,0.7,NA\n"2",0.8,250,150,0.3,20001\n',
             ("CHK-SEV-JOIN", WARNING)),
            ("one row", header + '"1",0,250,NA,1,NA\n', ("CHK-SEV-LAYOUT", ERROR)),
            ("column b1 missing", '"","sev_param1","sev_param2","sev_param3","size"\n"1",0,250,NA,0.7\n'
             '"2",0.8,250,150,0.3\n', ("CHK-SEV-LAYOUT", ERROR)),
        )
        for label, text, expected in wrong:
            log = IssueLog()
            read_severity(self.write("MM_X_Severity_Terror.csv", text), log)
            self.check_equal(f"{label}: checks", [(issue.code, issue.severity) for issue in log.issues], [expected])
        largest = (("mixture: the cap", SEVERITY, 20001.0),
                   ("xi < 0: the bound 250 + 100 / 0.2 below the cap", header + '"1",0,250,NA,0.7,NA\n'
                    '"2",-0.2,250,100,0.3,20001\n', 750.0),
                   ("xi < 0: the cap below the bound", header + '"1",0,250,NA,0.7,NA\n"2",-0.2,250,100,0.3,600\n',
                    600.0),
                   ("uniform only: its max", header + '"1",0,250,NA,1,NA\n"2",NA,250,NA,0,NA\n', 250.0))
        for label, text, expected in largest:
            severity = read_severity(self.write("MM_X_Severity_Terror.csv", text), IssueLog())
            self.check_equal(f"largest charge, {label}", severity.largest_charge, expected)

        folder = self.root / "two_files"
        folder.mkdir()
        for name in ("MM_A_Frequency_CHE.csv", "MM_B_Frequency_CHE.csv"):
            (folder / name).write_text(FREQUENCY, encoding="utf-8")
        log = IssueLog()
        hazard = read_hazard(folder, log)
        self.check_equal("two frequency files for CHE, no severity file: checks", log.codes(ERROR),
                         {"CHK-HAZARD-NAME", "CHK-HAZARD-FOLDER"})
        self.check_equal("two frequency files for CHE: none kept", hazard.frequencies, {})

    def test_r_cases(self):
        """[HAZ-004] Hazard and allocation matched: the R cases that stopped are refused, the others pass

        Purpose: R stops late (after the set-up, sometimes after the simulation) when a macro zone has no
            frequency, a severity type no severity file, the frequency is 0 or the floor is above the cap; the
            tool says it before anything runs. The match of the severity type with the file name (last part
            split on "_") is the one of R.
        Source: hazard and area folders of the R test cases (o_r_terrorism_shiny_deletion/inputs), R campaign
            final_20261226 (results.csv): YLT-01, 05, 07, 08, 09, 12, 15, 18, 45; KNOWN_ISSUES.md YELT-16 to 18.
        Expected: the errors of each case are exactly those of R_CASES; with a GPD of xi < 0 (charges up to
            mu + beta / |xi| = 750 kg), CHK-SEV-FLOOR from a floor of 750 kg (decided 2026-12-30), none at 700 kg.
        """
        for hazard_folder, area_folder, floor, r_behaviour, expected in R_CASES:
            log = IssueLog()
            hazard = read_hazard(R_TEST_INPUTS / hazard_folder, log)
            allocation = read_allocation(R_TEST_INPUTS / area_folder, IssueLog())
            check_hazard_links(hazard, allocation, floor, log)
            self.check_equal(f"{hazard_folder} with {area_folder}, floor {floor} (R: {r_behaviour}): errors",
                             log.codes(ERROR), expected)
        # GPD with xi < 0: charges up to mu + beta / |xi| = 750 kg; above, R's p_sev of the floor is NaN and R draws
        # NaN charges without message
        folder = self.root / "xi_negative"
        folder.mkdir()
        (folder / "MM_FAKE_Frequency_CHE.csv").write_text(FREQUENCY, encoding="utf-8")
        (folder / "MM_FAKE_Severity_Terror.csv").write_text(
            '"","sev_param1","sev_param2","sev_param3","size","b1"\n"1",0,250,NA,0.7,NA\n"2",-0.2,250,100,0.3,20001\n',
            encoding="utf-8")
        allocation = read_allocation(R_TEST_INPUTS / "terrorism/areas", IssueLog())
        for floor, expected in ((700, set()), (750, {"CHK-SEV-FLOOR"}), (800, {"CHK-SEV-FLOOR"})):
            log = IssueLog()
            check_hazard_links(read_hazard(folder, log), allocation, floor, log)
            self.check_equal(f"GPD xi -0.2 (bound 750 kg), floor {floor} kg: errors", log.codes(ERROR), expected)

    def test_run_stops_on_hazard_errors(self):
        """[HAZ-005] A YELT run reads the hazard before the step and stops on its errors

        Purpose: the hazard is checked when the YELT starts, with the allocation and the severity floor of
            parameters.xlsx.
        Source: tc/inputs/run_inputs.py; exit codes of tc/run/orchestration.py.
        Expected: severity type of the allocation without severity file: exit 1, CHK-HAZARD-SEVTYPE; Terrorism
            default floor 250 kg with a uniform law 0-250 kg only: exit 1, CHK-SEV-FLOOR; valid hazard: no input
            error, exit 0 (the YELT step replaced by one that completes: the ELT run is a stub without ELTs).
        """
        uniform_only = ('"","sev_param1","sev_param2","sev_param3","size","b1"\n"1",0,250,NA,1,NA\n'
                        '"2",NA,250,NA,0,NA\n')
        cases = (
            ({"MM_X_Frequency_CHE.csv": FREQUENCY, "MM_X_Severity_Terrorism.csv": SEVERITY},
             orchestration.EXIT_INPUT_ERRORS, {"CHK-HAZARD-SEVTYPE"}),
            ({"MM_X_Frequency_CHE.csv": FREQUENCY, "MM_X_Severity_Terror.csv": uniform_only},
             orchestration.EXIT_INPUT_ERRORS, {"CHK-SEV-FLOOR"}),
            ({"MM_X_Frequency_CHE.csv": FREQUENCY, "MM_X_Severity_Terror.csv": SEVERITY},
             orchestration.EXIT_DONE, set()),
        )
        for number, (files, exit_expected, codes) in enumerate(cases, start=1):
            inputs = self.root / f"inputs_{number}"
            for folder in ("hazard", "areas"):
                (inputs / folder).mkdir(parents=True)
            write_elt_run(inputs / "elt_run")
            for name, text in files.items():
                (inputs / "hazard" / name).write_text(text, encoding="utf-8")
            (inputs / "areas" / ALLOCATION_FILE).write_text(ALLOCATION, encoding="utf-8")
            (inputs / "Clymene_LoB.csv").write_text(MAPPING_OK, encoding="utf-8")
            build_parameters_workbook(inputs / PARAMETERS_FILE, values={
                "General": {"entity": "AXA_GIE", "peril": "Terrorism"},
                "YELT": {"elt_run": "elt_run", "area_folder": "areas", "hazard_folder": "hazard",
                         "clymene_mapping_file": "Clymene_LoB.csv"},
            })
            run_dir = self.root / f"run_{number}"
            with mock.patch.dict(orchestration.STEPS, {"yelt": completed_step}):
                exit_code = orchestration.run(inputs, self.root, "yelt", run_dir=run_dir)
            with open(run_dir / CHECKS_FILE, newline="", encoding="utf-8") as handle:
                errors = {row["code"] for row in csv.DictReader(handle)
                          if row["severity"] == ERROR and row["code"] != "RUN-NOT-AVAILABLE"}
            self.check_equal(f"case {number}: exit code", exit_code, exit_expected)
            self.check_equal(f"case {number}: input errors", errors, codes)
