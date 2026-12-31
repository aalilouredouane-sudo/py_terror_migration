"""Areas and allocation (tc/inputs/areas.py, tc/inputs/run_inputs.py): read as R reads them, checked."""

import csv
import subprocess
import tempfile
from pathlib import Path
from unittest import mock

from paths import PARITY_DIR, R_TEST_INPUTS, R_TOOL_DIR, TOOL_DIR, r_environment, rscript
from tc.common.issues import ERROR, WARNING, IssueLog
from tc.common.layout import CHECKS_FILE, PARAMETERS_FILE
from tc.inputs.areas import (ALLOCATION_FILE, check_weighted_maps, parse_weight_tags, read_allocation, read_area,
                             read_areas)
from tc.inputs.parameters import build_parameters_workbook
from tc.inputs.referentials import REFERENTIALS_FILE, read_referentials
from tc.inputs.run_inputs import _referential_lists
from tc.run import orchestration
from tests.evidence import TraceableTestCase
from tests.runs import completed_step, write_elt_run, write_import_run

# Area folders of the R test inputs read by R and by the tool (ARE-001): every layout met in the tests.
PARITY_FOLDERS = (
    "terrorism/areas",                                   # point maps with target tags, allocation of CHE
    "terrorism/areas_profiles_reordered_highrisk_FAKE",  # columns WEIGHT before PROFILE, profile High
    "conflagration_gas_leak/areas",                      # gas leak allocation
    "conflagration_industrial/areas",                    # boxes of one point ("", LAT, lon), 58 sites
    "frozen/industrial_sites_areas",                     # as written by the import (SevXX)
    "cases/areas_te_two_runids/areas",                   # two RunIDs
    "cases/areas_te_zero_weight/areas",                  # an area with a weight of 0
    "cases/areas_te_two_sevtypes/areas",                 # two severity types
    "cases/areas_te_single_point/areas",                 # a map of one point
)

# Area folders of the R test cases and the checks the tool raises on them (ARE-004). R: the test of the
# R campaign (o_r_terrorism_shiny_deletion/outputs/test_campaigns/final_20261226/results.csv) and what R did.
R_CASES = (
    ("terrorism/areas", "YLT-01 (and every Terrorism YELT): runs", set()),
    ("cases/areas_te_zero_weight/areas", "YLT-16 area with a zero weight: runs, Bern gets no event", set()),
    ("cases/areas_te_two_runids/areas", "YLT-13 two RunIDs: runs", set()),
    ("cases/areas_te_weights_below_one/areas", "YLT-17 weights summing to 0.6: runs, 40% of the events lost "
     "without message", {"CHK-ALLOC-SUM"}),
    ("cases/areas_te_two_zones/areas", "YLT-14 two macro zones, weights of each zone not summing to 1: runs, "
     "events lost without message", {"CHK-ALLOC-SUM"}),
    ("cases/areas_cf_gas_two_zones/areas", "YLT-44 gas leak, two macro zones, same weights: runs, events lost",
     {"CHK-ALLOC-SUM"}),
    ("cases/areas_te_unknown_zone/areas", "YLT-18 macro zone XXX without frequency: stops 'argument is of length "
     "zero'", {"CHK-ALLOC-SUM", "CHK-ALLOC-ZONE"}),
    ("cases/areas_te_unknown_area/areas", "YLT-19 area Lausanne without ELT (nor area file): stops 'argument is "
     "of length zero'", {"CHK-ALLOC-MAP"}),
    ("cases/areas_te_not_osm/areas", "YLT-20 area AreaOne not in the OSM city referential, predefined weights: "
     "stops 'attempt to select less than one element'", {"CHK-AREA-CITY"}),
    ("frozen/industrial_sites_areas", "YLT-46 industrial, SevXX not renamed: stops 'Non-numeric argument to "
     "mathematical function'", {"CHK-ALLOC-SEVXX"}),
    ("conflagration_industrial/areas", "YLT-45 industrial YELT, SevXX renamed Industrial: runs", set()),
)

GENEVA_MAP = ("V1,lon,lat,PROFILE,WEIGHT\n"
              "1,6.11,46.20,Neutral,_EDU_0.00625_TRA_0.006\n"
              "2,6.12,46.20,High,\n"
              "3,6.13,46.21,Neutral,_BUS_0.01\n"
              "4,6.14,46.21,Neutral,_GOV_0.002\n")      # GOV: weighted Over 600kg (WesternEurope)
ALLOCATION_OK = "MACRO_zone,CHE,CHE\nArea,Geneva,Zurich\nSev_type,Terror,Terror\nRunID1,0.25,0.75\n"

MAPPING_OK = ("LobSTEC,Segment,Entity,Network,BusinessUnit,LoBName,Clymene_LoB\n"
              "GS,Property,AXA_GIE,AGENT,GE_83000,PROPERTY_PER,Property_AXA_GIE#PROPERTY_PER#GE_83000#AGENT\n")


def _same_text(tool, r_value):
    """A text column of the tool against the R dump: missing written the same way; a column R read as numbers
    (e.g. WEIGHT of 1) is dumped in hexadecimal and compared as a number."""
    if r_value.lstrip("-").startswith("0x"):
        try:
            return float(tool) == float.fromhex(r_value)
        except ValueError:
            return False
    missing = ("NA", "")
    return (tool in missing and r_value in missing) or tool == r_value


def _read_dump(path):
    with open(path, newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


class AreasTest(TraceableTestCase):
    def setUp(self):
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        referentials = read_referentials(TOOL_DIR / REFERENTIALS_FILE)
        self.lists = _referential_lists(referentials)

    def tearDown(self):
        self._tmp.cleanup()
        super().tearDown()

    def folder_with(self, files, name="areas"):
        folder = self.root / name
        folder.mkdir()
        for file_name, text in files.items():
            (folder / file_name).write_text(text, encoding="utf-8")
        return folder

    def read_one(self, text, *, terrorism=True, industrial=False, name="Geneva.csv"):
        path = self.root / name
        path.write_text(text, encoding="utf-8")
        log = IssueLog()
        area = read_area(path, log, terrorism=terrorism, industrial=industrial,
                         known_profiles=self.lists["profiles"], known_targets=self.lists["targets"])
        return area, log

    def allocation_of(self, text, terrorism=True):
        folder = self.root / f"allocation_{len(list(self.root.iterdir()))}"
        folder.mkdir()
        (folder / ALLOCATION_FILE).write_text(text, encoding="utf-8")
        log = IssueLog()
        allocation = read_allocation(folder, log, frequency_countries=self.lists["countries"] if terrorism else None)
        return allocation, log

    def test_parity_with_r(self):
        """[ARE-001] The tool reads the area files and the allocation exactly as R does

        Purpose: the points of each area (coordinates, profile, weight) and the sharing of the events of
            each macro zone among its areas are the inputs of the ELT and of the YELT: a reading
            difference would move every epicentre or every event.
        Source: R 3.5.2 running the lines of the R tool itself (validation/parity/dump_r_areas.R):
            elt/2 - retreatement_elt_first.R lines 261-276 (AREA), yelt/3 - yelt_generation.R lines 4-5
            and 20-58 (area_program, with MatchPersoFunction); the 9 area folders of PARITY_FOLDERS
            (o_r_terrorism_shiny_deletion/inputs: maps, maps with columns in another order, boxes of
            the industrial sites, two RunIDs, a zero weight, two severity types, a map of one point).
        Expected: same areas; for every point LON and LAT equal to the bit, PROFILE and WEIGHT equal
            (missing written the same way); box rows min / max equal; per RunID and macro zone the same
            areas in the same order, same severity types, same cumulated weights to the bit (areas of
            weight 0 left out as in R); no error from the tool on these folders.
        """
        if rscript() is None:
            self.skipTest("Rscript of R 3.5.2 not found (set TC_RSCRIPT)")
        folders = [R_TEST_INPUTS / folder for folder in PARITY_FOLDERS]
        out = self.root / "r_dump"
        process = subprocess.run([str(rscript()), str(PARITY_DIR / "dump_r_areas.R"), str(R_TOOL_DIR), str(out)]
                                 + [str(folder) for folder in folders], capture_output=True, text=True,
                                 env=r_environment())
        self.assertEqual(process.returncode, 0, process.stderr)

        points_compared = breaks_compared = 0
        for index, (label, folder) in enumerate(zip(PARITY_FOLDERS, folders), start=1):
            terrorism = "industrial" not in label and "gas" not in label
            log = IssueLog()
            areas = read_areas(folder, log, terrorism=terrorism, industrial="industrial" in label,
                               known_profiles=self.lists["profiles"], known_targets=self.lists["targets"])
            r_names = sorted(path.name[len(f"area_{index}_"):-4] for path in out.glob(f"area_{index}_*.csv"))
            self.check_equal(f"{label}: areas", sorted(areas), r_names)
            for name in r_names:
                rows = _read_dump(out / f"area_{index}_{name}.csv")
                points = areas[name].points
                columns = ("LON", "LAT", "PROFILE", "WEIGHT") if areas[name].layout == "map" else ("LAT", "LON")
                self.check_equal(f"{label} {name}: columns", sorted(rows[0]), sorted(columns))
                mismatches = 0
                for position, row in enumerate(rows):
                    for column in columns:
                        tool = points[column].iloc[position]
                        if column in ("LON", "LAT"):
                            same = tool == float.fromhex(row[column])
                        else:
                            same = _same_text(tool, row[column])
                        mismatches += not same
                self.check_equal(f"{label} {name}: points", len(points), len(rows))
                self.check_equal(f"{label} {name}: values different from R", mismatches, 0)
                points_compared += len(rows)

            program_file = out / f"program_{index}.csv"
            if program_file.exists():
                allocation = read_allocation(folder, log)
                tool_rows = [(f"RunID_{run_id}", zone, area, severity, total)
                             for run_id in allocation.run_ids
                             for zone, entries in allocation.zones(run_id).items()
                             for area, severity, total in entries]
                r_rows = [(row["run"], row["macro_zone"], row["area"], row["sev_type"], float.fromhex(row["zone_break"]))
                          for row in _read_dump(program_file)]
                self.check_equal(f"{label}: RunID, macro zone, area, severity type, cumulated weight", tool_rows, r_rows)
                breaks_compared += len(r_rows)
            errors = [issue.describe() for issue in log.errors if issue.code != "CHK-ALLOC-SEVXX"]
            self.check_equal(f"{label}: errors of the tool", errors, [])
        self.check_true("points compared", points_compared > 8000, str(points_compared))
        self.check_true("cumulated weights compared", breaks_compared >= 70, str(breaks_compared))

    def test_area_checks(self):
        """[ARE-002] Every problem of an area file gets its check, a valid file none

        Purpose: R reads the area files without any check: a missing column sends a point map down the box
            branch, coordinates out of order give an empty area, a malformed weight gives NA weights, all
            without message. The entity must get the file, the line and the fix.
        Source: elt/2 - vulnerability_property.R (map if 4 columns after row.names, else a box of rows
            min / max; industrial and single-point boxes widened to a square), ELT join on coordinates
            rounded to 5 decimals, yelt/3 - yelt_generation.R lines 160-180 (target tags parsed with
            strsplit "_"), AREA_PROFILES and WEIGHT_TARGETS of referentials.xlsx.
        Expected: the valid map, the map with upper-case columns, the box and the industrial point give no
            issue; each wrong file gives exactly its check with its severity (table in the test); the same point
            twice (equal to 5 decimals) is an error for every peril, with the same values or not (a map has one
            row per point, decided 2026-12-29).
        """
        valid = (
            ("map with target tags", GENEVA_MAP, {}),
            ("map with upper-case columns and weights as numbers", "V1,LON,LAT,PROFILE,WEIGHT\n1,6.1,46.2,Neutral,2\n"
             "2,6.2,46.2,Neutral,0\n", {}),
            ("map in French format", "V1;lon;lat;PROFILE;WEIGHT\n1;6,1;46,2;Neutral;_EDU_0.5\n", {}),
            ("box", '"",LAT,lon\nmin,46.1,6.0\nmax,46.3,6.3\n', {}),
            ("industrial point", '"",LAT,lon\nmin,47.5,9.3\nmax,47.5,9.3\n', {"industrial": True, "terrorism": False}),
            ("gas leak map, weights not read", "V1,lon,lat,PROFILE,WEIGHT\n1,6.1,46.2,,junk\n", {"terrorism": False}),
        )
        for label, text, options in valid:
            area, log = self.read_one(text, **options)
            self.check_equal(f"{label}: issues", [issue.describe() for issue in log.issues], [])
            self.check_true(f"{label}: read", area is not None)

        wrong = (
            ("no point number column", "lon,lat,PROFILE,WEIGHT\n6.1,46.2,Neutral,\n", {}, "CHK-AREA-COLUMNS", ERROR),
            ("a fifth column", "V1,lon,lat,PROFILE,WEIGHT,X\n1,6.1,46.2,Neutral,,1\n", {}, "CHK-AREA-COLUMNS", ERROR),
            ("WEIGHT missing", "V1,lon,lat,PROFILE,NAME\n1,6.1,46.2,Neutral,a\n", {}, "CHK-AREA-COLUMNS", ERROR),
            ("latitude out of range", "V1,lon,lat,PROFILE,WEIGHT\n1,6.1,96.2,Neutral,\n", {}, "CHK-AREA-COORD", ERROR),
            ("longitude empty", "V1,lon,lat,PROFILE,WEIGHT\n1,,46.2,Neutral,\n", {}, "CHK-AREA-COORD", ERROR),
            ("box max before min", '"",LAT,lon\nmin,46.3,6.0\nmax,46.1,6.3\n', {}, "CHK-AREA-COORD", ERROR),
            ("box of three rows", '"",LAT,lon\nmin,46.1,6.0\nmid,46.2,6.1\nmax,46.3,6.3\n', {}, "CHK-AREA-COORD", ERROR),
            ("single point for Terrorism", '"",LAT,lon\nmin,46.2,6.1\nmax,46.2,6.1\n', {}, "CHK-AREA-POINT", WARNING),
            ("industrial box", '"",LAT,lon\nmin,46.1,6.0\nmax,46.3,6.3\n', {"industrial": True, "terrorism": False},
             "CHK-AREA-POINT", WARNING),
            ("same point twice, same row", "V1,lon,lat,PROFILE,WEIGHT\n1,6.1,46.2,Neutral,\n2,6.1,46.2,Neutral,\n", {},
             "CHK-AREA-DUPLICATE", ERROR),
            ("gas leak map, same point twice", "V1,lon,lat,PROFILE,WEIGHT\n1,6.1,46.2,,\n2,6.1,46.2,,\n",
             {"terrorism": False}, "CHK-AREA-DUPLICATE", ERROR),
            ("same point twice (5 decimals), other weight", "V1,lon,lat,PROFILE,WEIGHT\n1,6.1,46.2,Neutral,\n"
             "2,6.100001,46.2,Neutral,_EDU_1\n", {}, "CHK-AREA-DUPLICATE", ERROR),
            ("unknown profile", "V1,lon,lat,PROFILE,WEIGHT\n1,6.1,46.2,Highrisk,\n", {}, "CHK-AREA-PROFILE", WARNING),
            ("malformed tags", "V1,lon,lat,PROFILE,WEIGHT\n1,6.1,46.2,Neutral,_EDU_x\n", {}, "CHK-AREA-WEIGHT", ERROR),
            ("target twice", "V1,lon,lat,PROFILE,WEIGHT\n1,6.1,46.2,Neutral,_EDU_1_EDU_2\n", {}, "CHK-AREA-WEIGHT", ERROR),
            ("negative weight", "V1,lon,lat,PROFILE,WEIGHT\n1,6.1,46.2,Neutral,-1\n", {}, "CHK-AREA-WEIGHT", ERROR),
            ("numbers and tags mixed", "V1,lon,lat,PROFILE,WEIGHT\n1,6.1,46.2,Neutral,1\n2,6.2,46.2,Neutral,_EDU_1\n",
             {}, "CHK-AREA-WEIGHT", ERROR),
            ("unknown target", "V1,lon,lat,PROFILE,WEIGHT\n1,6.1,46.2,Neutral,_XYZ_1\n", {}, "CHK-AREA-TARGET", WARNING),
            ("not a CSV", "just one column\nof text\n", {}, "CHK-AREA-READ", ERROR),
        )
        for label, text, options, code, severity in wrong:
            _, log = self.read_one(text, **options)
            self.check_equal(f"{label}: checks", sorted((issue.code, issue.severity) for issue in log.issues),
                             [(code, severity)])

        self.check_equal("tags parsed", parse_weight_tags("_EDU_0.00625_TRA_0.006"), {"EDU": 0.00625, "TRA": 0.006})
        log = IssueLog()
        self.check_equal("empty folder: areas", read_areas(self.folder_with({ALLOCATION_FILE: ALLOCATION_OK}), log), {})
        self.check_equal("empty folder: checks", log.codes(), {"CHK-AREA-FOLDER"})

    def test_allocation_checks(self):
        """[ARE-003] The allocation is checked: layout, weights, sum to 1 per RunID and macro zone

        Purpose: R reads the allocation by position without any check. Weights of a macro zone summing to
            less than 1 lose events without message (cut gives NA), above 1 starve the last areas;
            a macro zone missing from the Terrorism correlation or SevXX not renamed stop R late, after
            the simulation set-up. Request of 2026-12-27: check that the weights sum to 1.
        Source: yelt/3 - yelt_generation.R lines 4-58 (rows 1-3 by position, cumsum, cut in
            yelt/3 - yelt_functions.R get_YELT), YELT-16 / 17 / 18 / 22 of KNOWN_ISSUES.md, test YLT-17.
        Expected: the valid allocation, 1/58 with 8 decimals (sum 1.00000004), a zero weight, French
            format, labels in another case and an empty column on the right give no issue; each wrong
            allocation gives exactly its check (table in the test); cumulated weights of a RunID as R.
        """
        sites = ",".join(f"S{number}" for number in range(58))
        valid = (
            ("valid", ALLOCATION_OK, True),
            ("58 sites of 0.01724138", f"Macro_Zone{',CHE' * 58}\nArea,{sites}\nSev_type{',Industrial' * 58}\n"
             f"RunID1{',0.01724138' * 58}\n", False),
            ("zero weight", "MACRO_zone,CHE,CHE\nArea,Geneva,Zurich\nSev_type,Terror,Terror\nRunID1,0,1\n", True),
            ("French format", "MACRO_zone;CHE;CHE\nArea;Geneva;Zurich\nSev_type;Terror;Terror\nRunID1;0,25;0,75\n",
             True),
            ("labels in another case, empty column", "macro zone,CHE,CHE,\nAREA,Geneva,Zurich,\nsev type,Terror,"
             "Terror,\nRunID1,0.25,0.75,\n", True),
            ("conflagration: any macro zone", "MACRO_zone,XXX\nArea,Geneva\nSev_type,GasLeak\nRunID1,1\n", False),
        )
        for label, text, terrorism in valid:
            allocation, log = self.allocation_of(text, terrorism)
            self.check_equal(f"{label}: issues", [issue.describe() for issue in log.issues], [])
            self.check_true(f"{label}: read", allocation is not None)
        allocation, _ = self.allocation_of("MACRO_zone,CHE,FRA,CHE\nArea,A,B,C\nSev_type,T,T,T\nRunID1,0.4,1,0.6\n"
                                           "RunID2,0,1,1\n")
        self.check_equal("zones of RunID1", allocation.zones("RunID1"),
                         {"CHE": [("A", "T", 0.4), ("C", "T", 1.0)], "FRA": [("B", "T", 1.0)]})
        self.check_equal("zones of RunID2 (weight 0 left out)", allocation.zones("RunID2"),
                         {"CHE": [("C", "T", 1.0)], "FRA": [("B", "T", 1.0)]})

        wrong = (
            ("rows in another order", "Area,Geneva\nMACRO_zone,CHE\nSev_type,Terror\nRunID1,1\n", "CHK-ALLOC-LAYOUT"),
            ("no RunID row", "MACRO_zone,CHE\nArea,Geneva\nSev_type,Terror\n", "CHK-ALLOC-LAYOUT"),
            ("empty area name", "MACRO_zone,CHE,CHE\nArea,Geneva,\nSev_type,Terror,Terror\nRunID1,0.5,0.5\n",
             "CHK-ALLOC-LAYOUT"),
            ("area twice", "MACRO_zone,CHE,CHE\nArea,Geneva,Geneva\nSev_type,Terror,Terror\nRunID1,0.5,0.5\n",
             "CHK-ALLOC-LAYOUT"),
            ("RunID twice", ALLOCATION_OK + "RunID1,0.5,0.5\n", "CHK-ALLOC-LAYOUT"),
            ("weight not a number", "MACRO_zone,CHE,CHE\nArea,Geneva,Zurich\nSev_type,Terror,Terror\nRunID1,x,1\n",
             "CHK-ALLOC-WEIGHT"),
            ("negative weight", "MACRO_zone,CHE,CHE\nArea,Geneva,Zurich\nSev_type,Terror,Terror\nRunID1,-0.5,1.5\n",
             "CHK-ALLOC-WEIGHT"),
            ("sum 0.6 (test YLT-17)", "MACRO_zone,CHE,CHE,CHE\nArea,A,B,C\nSev_type,T,T,T\nRunID1,0.2,0.2,0.2\n",
             "CHK-ALLOC-SUM"),
            ("sum 0.9999 (weights with 4 decimals)", "MACRO_zone,CHE,CHE,CHE\nArea,A,B,C\nSev_type,T,T,T\n"
             "RunID1,0.3333,0.3333,0.3333\n", "CHK-ALLOC-SUM"),
            ("sum 1.2", "MACRO_zone,CHE,CHE\nArea,A,B\nSev_type,T,T\nRunID1,0.6,0.6\n", "CHK-ALLOC-SUM"),
            ("sum 0 for a macro zone", "MACRO_zone,CHE,FRA\nArea,A,B\nSev_type,T,T\nRunID1,1,0\n", "CHK-ALLOC-SUM"),
            ("Terrorism, macro zone not in the correlation", "MACRO_zone,XXX\nArea,A\nSev_type,T\nRunID1,1\n",
             "CHK-ALLOC-ZONE"),
            ("SevXX not renamed", "MACRO_zone,CHE\nArea,A\nSev_type,SevXX\nRunID1,1\n", "CHK-ALLOC-SEVXX"),
        )
        for label, text, code in wrong:
            _, log = self.allocation_of(text)
            self.check_equal(f"{label}: checks", sorted((issue.code, issue.severity) for issue in log.issues),
                             [(code, ERROR)])
        log = IssueLog()
        self.check_equal("missing file", read_allocation(self.folder_with({"Geneva.csv": GENEVA_MAP}), log), None)
        self.check_equal("missing file: checks", log.codes(), {"CHK-ALLOC-FILE"})

    def test_r_cases(self):
        """[ARE-004] The R test cases that stopped R or lost events without message are now refused

        Purpose: every R crash found by the tests on the areas becomes a check with a clear message
            (migration plan, phase 1), and the cases where R lost events silently are refused; the
            cases R ran correctly stay valid.
        Source: area folders of the R test cases (o_r_terrorism_shiny_deletion/inputs) and their result in
            the R campaign final_20261226 (results.csv): YLT-01, 13, 14, 16, 17, 18, 19, 20, 44, 45, 46.
        Expected: the errors of each folder are exactly the checks of R_CASES (none for the folders R ran
            correctly); Terrorism folders read with the predefined weights.
        """
        for folder, r_behaviour, expected in R_CASES:
            path = R_TEST_INPUTS / folder
            terrorism = "_cf_" not in folder and "industrial" not in folder and "gas" not in folder
            log = IssueLog()
            allocation = read_allocation(path, log, frequency_countries=self.lists["countries"] if terrorism else None)
            areas = read_areas(path, log, terrorism=terrorism, industrial="industrial" in folder,
                               known_profiles=self.lists["profiles"], known_targets=self.lists["targets"])
            if terrorism and allocation is not None:
                check_weighted_maps(allocation, areas, self.lists["cities"], self.lists["regions"], log)
            self.check_equal(f"{folder} (R: {r_behaviour}): errors", log.codes(ERROR), expected)

    def test_run_stops_on_area_errors(self):
        """[ARE-005] A run reads the areas of its type before the step and stops on their errors

        Purpose: the areas are checked when the run starts, not hours later inside the ELT or the YELT.
        Source: tc/inputs/run_inputs.py (elt: area files; yelt: allocation, and the maps for the predefined
            weights of Terrorism); exit codes of tc/run/orchestration.py.
        Expected: elt with a map without point number column: exit 1, CHK-AREA-COLUMNS in input_checks.csv;
            yelt with weights summing to 0.6: exit 1, CHK-ALLOC-SUM; yelt Terrorism with the predefined
            weights and an area that is not a city: exit 1, CHK-AREA-CITY; elt and yelt with valid areas:
            no input error (the ELT step replaced by one that completes, exit 0: the import run is a stub without
            exposure; the YELT step too, the ELT run is a stub without ELTs).
        """
        cases = (
            ("elt", {"Geneva.csv": "lon,lat,PROFILE,WEIGHT\n6.1,46.2,Neutral,\n"}, "Equiprobable",
             orchestration.EXIT_INPUT_ERRORS, {"CHK-AREA-COLUMNS"}),
            ("yelt", {"Geneva.csv": GENEVA_MAP, ALLOCATION_FILE: ALLOCATION_OK.replace("0.75", "0.35")}, "Equiprobable",
             orchestration.EXIT_INPUT_ERRORS, {"CHK-ALLOC-SUM"}),
            ("yelt", {"AreaOne.csv": GENEVA_MAP, "Zurich.csv": GENEVA_MAP,
                      ALLOCATION_FILE: ALLOCATION_OK.replace("Geneva", "AreaOne")}, "Predefined weights",
             orchestration.EXIT_INPUT_ERRORS, {"CHK-AREA-CITY", "CHK-CHAIN-AREA"}),
            ("elt", {"Geneva.csv": GENEVA_MAP}, "Equiprobable", orchestration.EXIT_DONE, set()),
            ("yelt", {"Geneva.csv": GENEVA_MAP, "Zurich.csv": GENEVA_MAP, ALLOCATION_FILE: ALLOCATION_OK},
             "Predefined weights", orchestration.EXIT_DONE, set()),
        )
        for number, (run_type, files, weighting, exit_expected, codes) in enumerate(cases, start=1):
            inputs = self.root / f"inputs_{number}"
            inputs.mkdir()
            (inputs / "hazard").mkdir()
            write_import_run(inputs / "import_run")
            write_elt_run(inputs / "elt_run")
            areas = inputs / "areas"
            areas.mkdir()
            for file_name, text in files.items():
                (areas / file_name).write_text(text, encoding="utf-8")
            (inputs / "Clymene_LoB.csv").write_text(MAPPING_OK, encoding="utf-8")
            (inputs / "hazard" / "MM_X_Frequency_CHE.csv").write_text('"","mean","var"\n"1",0.09,0.1027\n',
                                                                     encoding="utf-8")
            (inputs / "hazard" / "MM_X_Severity_Terror.csv").write_text(
                '"","sev_param1","sev_param2","sev_param3","size","b1"\n"1",0,250,NA,0.7,NA\n'
                '"2",0.8,250,150,0.3,20001\n', encoding="utf-8")
            build_parameters_workbook(inputs / PARAMETERS_FILE, values={
                "General": {"entity": "AXA_GIE", "peril": "Terrorism"},
                "ELT": {"import_run": "import_run", "area_folder": "areas"},
                "YELT": {"elt_run": "elt_run", "area_folder": "areas", "hazard_folder": "hazard",
                         "clymene_mapping_file": "Clymene_LoB.csv", "weighting": weighting},
            })
            run_dir = self.root / f"run_{number}"
            with mock.patch.dict(orchestration.STEPS, {"elt": completed_step, "yelt": completed_step}):
                exit_code = orchestration.run(inputs, self.root, run_type, run_dir=run_dir)
            with open(run_dir / CHECKS_FILE, newline="", encoding="utf-8") as handle:
                errors = {row["code"] for row in csv.DictReader(handle)
                      if row["severity"] == ERROR and row["code"] != "RUN-NOT-AVAILABLE"}
            self.check_equal(f"case {number} {run_type} {weighting}: exit code", exit_code, exit_expected)
            self.check_equal(f"case {number} {run_type} {weighting}: input errors", errors, codes)
