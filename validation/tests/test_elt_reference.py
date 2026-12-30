"""ELT step against the R reference: every ELT case of the R test campaigns, run again by the tool with the same
parameters and inputs, gives the ELT files R wrote or the documented difference; and the ELT of a real entity
against R, with the time and the memory of both."""

import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from paths import BENCHMARK_OFILES, PARITY_DIR, R_TOOL_DIR, r_environment, rscript
from tc.common.layout import CHECKS_FILE, PARAMETERS_FILE
from tc.inputs.parameters import build_parameters_workbook
from tc.run import orchestration
from tests import elt_cases
from tests.evidence import TraceableTestCase
from tests.test_import import measured

# Where R runs a setting the tool does not offer (r_differences.md): the tool stops on the setting
NOT_OFFERED = {
    "ELT-04": "tonnage resolution \"as FY20\" (removed: Terrorism has damage curves for 12 charges only)",
    "ELT-05": "tonnage resolution 8 in Terrorism (R: zero losses for the charges without damage curve)",
    "ELT-06": "tonnage resolution 25 in Terrorism (R: zero losses for the charges without damage curve)",
    "ELT-07": "tonnage resolution 50 in Terrorism (R: zero losses for the charges without damage curve)",
    "ELT-08": "tonnage resolution 100 in Terrorism (R: zero losses for the charges without damage curve)",
    "ELT-09": "tonnage resolution \"Unknown\" (R stops, KNOWN_ISSUES ELT-04)",
    "PAR-14": "tonnage resolution 13 (R stops on the parameter)",
}
# R stops on "0,7"; the tool reads a decimal comma as every number of parameters.xlsx: the ELT of ELT-01 (0.7)
DECIMAL_COMMA = {"PAR-18": "ELT-01"}
NOT_AN_IMPORT_RUN = {"PAR-12"}                                    # an exposure folder without RData: no import run
SAME_AS = ("ELT-14", "ELT-01", "Geneva")                         # one thread, small jobs: the ELT of Geneva of ELT-01


class EltReferenceTest(TraceableTestCase):
    def run_tool(self, case, root, **overrides):
        """(exit code, run folder, input checks text, seconds) of the case run by the tool."""
        settings = elt_cases.r_settings(case)
        if case in NOT_AN_IMPORT_RUN:
            import_run = Path(settings["mapped_exposure_folder"])
        else:
            import_run = elt_cases.python_import(elt_cases.import_case_of(case))
        raw = {key: settings.pop(key) for key in ("dr_threshold",) if case in DECIMAL_COMMA and key in settings}
        values = elt_cases.elt_values(settings, import_run, elt_cases.r_area_folder(case), **overrides)
        if raw:
            values.setdefault("ELT", {})["damage_ratio_threshold"] = raw["dr_threshold"]
        inputs = root / case / "inputs"
        inputs.mkdir(parents=True)
        build_parameters_workbook(inputs / PARAMETERS_FILE, values=values)
        run_dir = root / case / "elt_run"
        started = time.perf_counter()
        code = orchestration.run(inputs, root / case, "elt", run_dir=run_dir)
        seconds = time.perf_counter() - started
        checks = (run_dir / CHECKS_FILE).read_text(encoding="utf-8") if (run_dir / CHECKS_FILE).is_file() else ""
        return code, run_dir, checks, seconds

    def check_files(self, label, folder, r_files):
        """The ELT files of folder against R's: names, then each file within the tolerance. Returns the values."""
        ours = {path.name: path for path in sorted(Path(folder).glob("*.csv"))}
        self.check_equal(f"{label}: ELT files", sorted(ours), sorted(r_files))
        values = identical = 0
        for name in sorted(set(ours) & set(r_files)):
            result = elt_cases.compare_elt(ours[name], r_files[name])
            self.check_equal(f"{label} {name}: same columns, rows (tool, R)", (result["columns"], result["rows"][0]),
                             (True, result["rows"][1]))
            self.check_equal(f"{label} {name}: values beyond the tolerance ({result['count_beyond']})",
                             result["beyond"], [])
            values += result["values"]
            identical += result["lines_differ"] == 0
        self.check_true(f"{label}: files written exactly as R (information)", True,
                        f"{identical} of {len(ours)}; values compared {values:,}")
        return values

    def test_every_elt_case_of_r(self):
        """[ELT-006] Every ELT case of the R reference, run by the tool, gives the ELT files R wrote

        Purpose: the end-to-end parity of the ELT: the tool run as the entity runs it (python main.py ... elt) on
            its own import run, with the parameters and areas of each ELT case of the R test campaigns (the R tool
            without interface, proven identical to the Shiny tool), against the ELT files R wrote in those
            campaigns; and the time of each run against R's.
        Source: the 24 ELT cases of the R reference (validation/parity/build_r_reference.py: cases/<ID>,
            params_headless.csv translated into parameters.xlsx by the R name of each setting; the copy of the area
            folder of each run); the import run of the tool for the import case whose exposure R used
            (tests/elt_cases.py: IMP-01, IMP-02, IMP-03, IMP-14 with its two passes; IMP-016); tc.run.orchestration.
        Expected: ELT-01 to 03, 10 to 20 and TPL-02: exit 0, the ELT files of R (names, columns, rows, every value
            within 0.01 EUR or relative 1e-9), ELT-16 with CHK-ELT-NO-SITE; ELT-14 (one thread) the same file as
            the Geneva ELT of ELT-01; each run faster than R. Settings the tool does not offer (ELT-04 to 09,
            PAR-14: TNT charges per point other than 12 in Terrorism): exit 1 on the setting; PAR-18 (damage ratio
            threshold written 0,7: R stops, the tool reads the decimal comma as in every number of parameters.xlsx):
            exit 0 and the ELT files R wrote for ELT-01 (0.7, the same areas); PAR-12 (an exposure folder that is not an import run): exit 1, CHK-CHAIN-RUN.
        """
        cases = elt_cases.elt_cases()
        if not cases:
            self.skipTest("R reference not built")
        self.check_equal("ELT cases of the R reference", len(cases), 24)
        values = 0
        faster = []
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            runs = {}
            for case, row in cases.items():
                code, run_dir, checks, seconds = self.run_tool(case, root)
                if case in NOT_OFFERED:
                    self.check_equal(f"{case}: exit 1 on TNT charges per point ({NOT_OFFERED[case]})",
                                     (code, "TNT charges per point" in checks), (orchestration.EXIT_INPUT_ERRORS, True))
                    continue
                if case in DECIMAL_COMMA:
                    self.check_equal(f"{case}: exit code (0,7 read as 0.7)", code, orchestration.EXIT_DONE)
                    values += self.check_files(f"{case} (R files of {DECIMAL_COMMA[case]})", run_dir / "elt",
                                               elt_cases.r_elt_files(DECIMAL_COMMA[case]))
                    continue
                if case in NOT_AN_IMPORT_RUN:
                    self.check_equal(f"{case}: exit 1, CHK-CHAIN-RUN on the import run folder",
                                     (code, "CHK-CHAIN-RUN" in checks), (orchestration.EXIT_INPUT_ERRORS, True))
                    continue
                self.check_equal(f"{case}: exit code", code, orchestration.EXIT_DONE)
                runs[case] = run_dir
                values += self.check_files(case, run_dir / "elt", elt_cases.r_elt_files(case))
                if case == "ELT-16":
                    self.check_true(f"{case}: CHK-ELT-NO-SITE", "CHK-ELT-NO-SITE" in checks, checks[-300:])
                r_seconds = float(row["r_seconds"])
                faster.append((case, round(seconds, 1), r_seconds))
                self.check_true(f"{case}: Python seconds below R seconds", seconds < r_seconds,
                                f"Python {seconds:.1f} s, R {r_seconds:.1f} s")
            case, other, area = SAME_AS
            same = [path for path in (runs[case] / "elt").glob(f"*_{area}.csv")]
            theirs = [path for path in (runs[other] / "elt").glob(f"*_{area}.csv")]
            self.check_true(f"{case}: the {area} ELT of {other}, to the byte",
                            len(same) == len(theirs) == 1 and same[0].read_bytes() == theirs[0].read_bytes(),
                            f"{[path.name for path in same]}")
        self.check_true("values compared with R", values > 1_000_000, f"{values:,}")
        self.check_true("time of the tool and of R (information)", True,
                        f"Python {sum(s for _, s, _ in faster):,.0f} s, R {sum(r for _, _, r in faster):,.0f} s "
                        f"for {len(faster)} cases")


def r_parameters(path, values):
    with open(path, "w", newline="", encoding="utf-8") as handle:
        handle.write("PARAMETER,VALUE\n")
        handle.writelines(f"{key},{value}\n" for key, value in values.items())
    return path


class EltBenchmarkTest(TraceableTestCase):
    def test_real_entity_elt_parity_and_speed(self):
        """[BEN-007] On the real exposure of an entity, the ELTs of real cities are R's, faster

        Purpose: the ELT of an entity computes the losses of tens of thousands of sites at every grid point of its
            areas and every charge: it must stay exact on a real exposure (real conditions, sites close to each
            other, many contracts) and be much faster than R, with no more memory, so that an entity runs it on
            its PC. Nothing in the tool or in this test is specific to one entity.
        Source: the real Clymene o-files of paths.BENCHMARK_OFILES (default: CHE, 6.2 million sites;
            TC_BENCHMARK_OFILES gives another entity) and the area maps of the R test campaigns (Bern, Geneva,
            Zurich: tests/elt_cases.py r_area_folder of ELT-01; TC_BENCHMARK_AREAS gives another folder);
            Terrorism; R 3.5.2: run_import.R then run_elt.R of the R tool without interface (default settings);
            the tool: its import run then its ELT run (validation/parity/run_tool_import.py, run_tool_elt.py),
            each in its own process, timed and with its peak memory.
        Expected: the ELT files of R (names, columns, rows, every value within 0.01 EUR or relative 1e-9); the
            Python ELT run (whole process: parameters, checks, exposure, ELT, files) faster than R's ELT run; the
            Python peak memory not above R's (main processes: the parallel workers of both are not counted).
        """
        if not BENCHMARK_OFILES.is_dir():
            self.skipTest(f"real o-files not found: {BENCHMARK_OFILES} (set TC_BENCHMARK_OFILES)")
        if rscript() is None:
            self.skipTest("Rscript of R 3.5.2 not found (set TC_RSCRIPT)")
        import os
        areas = Path(os.environ.get("TC_BENCHMARK_AREAS", "")) if os.environ.get("TC_BENCHMARK_AREAS") \
            else elt_cases.r_area_folder("ELT-01")
        currency = elt_cases.r_settings("ELT-01")["currency"]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # R: import, then ELT
            r_import = root / "r_import"
            r_import.mkdir()
            process = subprocess.run([str(rscript()), str(R_TOOL_DIR / "run_import.R"), str(r_parameters(
                root / "params_import.csv", {"output_folder": r_import, "entity_name": "BENCHMARK",
                                             "currency": currency, "peril": "Terrorism",
                                             "exposure_folder": BENCHMARK_OFILES}))],
                                     capture_output=True, text=True, env=r_environment())
            self.assertEqual(process.returncode, 0, process.stdout[-2000:] + process.stderr[-2000:])
            rdata = next(r_import.glob("*/Inputs/Exposures/*Model_inputs_ready.RData"))
            r_elt = root / "r_elt"
            r_elt.mkdir()
            r_seconds, r_peak, process = measured([rscript(), R_TOOL_DIR / "run_elt.R", r_parameters(
                root / "params_elt.csv", {"output_folder": r_elt, "entity_name": "BENCHMARK", "currency": currency,
                                          "peril": "Terrorism", "mapped_exposure_folder": rdata.parent,
                                          "area_folder": areas})], env=r_environment())
            self.assertEqual(process.returncode, 0, process.stdout[-2000:] + process.stderr[-2000:])
            r_files = {path.name: path for path in next(r_elt.glob("*/ELT/ELT_Central")).glob("*.csv")}

            # the tool: import, then ELT, each in its own process
            inputs = root / "inputs"
            inputs.mkdir()
            general = {"entity": "BENCHMARK", "peril": "Terrorism", "currency": currency}
            build_parameters_workbook(inputs / PARAMETERS_FILE, values={
                "General": general, "Import": {"ofiles_folder": str(BENCHMARK_OFILES)}})
            import_run = root / "py" / "import_run"
            _, _, process = measured([sys.executable, PARITY_DIR / "run_tool_import.py", inputs, import_run])
            self.assertEqual(process.returncode, 0, process.stdout[-2000:] + process.stderr[-2000:])
            build_parameters_workbook(inputs / PARAMETERS_FILE, values={
                "General": general, "ELT": {"import_run": str(import_run), "area_folder": str(areas)}})
            elt_run = root / "py" / "elt_run"
            python_seconds, python_peak, process = measured([sys.executable, PARITY_DIR / "run_tool_elt.py", inputs,
                                                             elt_run])
            self.assertEqual(process.returncode, 0, process.stdout[-2000:] + process.stderr[-2000:])

            values = EltReferenceTest.check_files(self, BENCHMARK_OFILES.parent.name, elt_run / "elt", r_files)
            self.check_true("values compared with R", values > 100_000, f"{values:,}")
            self.check_true("Python ELT run seconds below R's", python_seconds < r_seconds,
                            f"Python {python_seconds:,.1f} s, R {r_seconds:,.1f} s")
            if python_peak is not None:
                self.check_true("Python peak memory not above R (main processes)",
                                r_peak is not None and python_peak <= r_peak,
                                f"Python {python_peak / 1e9:.2f} GB, R {(r_peak or 0) / 1e9:.2f} GB")
            shutil.rmtree(root / "r_import", ignore_errors=True)
