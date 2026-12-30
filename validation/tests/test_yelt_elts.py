"""ELTs of a YELT run (tc/yelt/elts.py) and weights of the targets (tc/inputs/weights.py): read and weighted as R,
checked against the weighted ELTs of the R reference runs and against R 3.5.2 on the lines of the R tool
(dump_r_weights.R)."""

import csv
import shutil
import subprocess
import tempfile
from types import SimpleNamespace
from pathlib import Path

import numpy as np
import pandas as pd
from openpyxl import Workbook

from paths import PARITY_DIR, R_REFERENCE_DIR, R_TEST_INPUTS, R_TOOL_DIR, TOOL_DIR, r_environment, rscript
from tc.common.issues import ERROR, IssueLog
from tc.inputs.areas import read_areas
from tc.inputs.referentials import default_referentials_path, read_referentials
from tc.inputs.weights import read_weights_file, referential_weights
from tc.yelt.elts import ENTITY_WEIGHTS, OSM_WEIGHTS, point_class_weights, read_yelt_elt, yelt_elts
from tests.evidence import TraceableTestCase

# Weighted ELTs of the R reference runs (Terrorism, predefined weights): one case per distinct set of inputs
# (the other cases of the R campaign with weighted ELTs give the same files as one of these).
REFERENCE_CASES = (
    ("full_yelt/YLT-01", "ELTs of the frozen import, areas of the R tests (osm weights)"),
    ("cases/YLT-21", "ELT with High profiles (secondary floor 100 kg)"),
    ("cases/YLT-23", "ELT with two segments"),
    ("cases/YLT-24", "a LoB missing from the ELT of one area"),
    ("cases/YLT-22", "weights file of the parameters (WEIGHTS_DISTRIBUTION_FAKE.xlsx)"),
)


def read_params(folder):
    with open(folder / "params_headless.csv", newline="", encoding="utf-8") as handle:
        return {row["PARAMETER"]: row["VALUE"] for row in csv.DictReader(handle)}


def elt_files(folder):
    """{area: ELT file} of an ELT folder, the area cut out of the file name as R (6th part split on "_")."""
    return {path.stem.split("_")[5]: path for path in sorted(Path(folder).glob("*_ELT_*.csv"))}


def same_or_15th_digit(mine, theirs):
    """Two fields equal, or two numbers within one unit of their 15th significant digit (fwrite computes that
    digit in long double: tc.common.csv_format, test ELT-004)."""
    if mine == theirs:
        return True
    try:
        a, b = float(mine), float(theirs)
    except ValueError:
        return False
    return abs(a - b) <= 1e-14 * max(abs(a), abs(b))


class YeltEltsTest(TraceableTestCase):

    def setUp(self):
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.referentials = read_referentials(default_referentials_path(TOOL_DIR))
        self.profiles = set(self.referentials["AREA_PROFILES"]["PROFILE"])

    def tearDown(self):
        self._tmp.cleanup()
        super().tearDown()

    def run_tool(self, elt_folder, area_folder, weighting, terrorism, weights_file, out):
        log = IssueLog()
        areas = read_areas(area_folder, log, terrorism=terrorism, known_profiles=self.profiles) \
            if terrorism and weighting == 1 else None
        weights = None
        if terrorism and weighting == 1:
            weights = read_weights_file(weights_file, log) if weights_file else referential_weights(self.referentials)
        elts = yelt_elts(elt_files(elt_folder), weighting=weighting, terrorism=terrorism,
                         referentials=self.referentials, log=log, areas=areas, weights=weights, weighted_dir=out)
        return elts, log

    def test_weighted_elts_of_r_reference(self):
        """[YLT-003] The weighted Terrorism ELTs are those of the R reference runs

        Purpose: with the predefined weights, the epicentre of each event is drawn with the weights of the weighted
            ELT of its area, one column per weight class of the TNT charge; a weight apart from R's moves the
            epicentres, a coordinate apart from R's every loss.
        Source: Inputs/Weighted_ELTs/Run_Central of 5 R reference runs (R 3.5.2, tag headless-v1.0-evidence),
            one per distinct set of inputs among the 56 runs that wrote them: YLT-01 (frozen ELTs, areas of the R
            tests), YLT-21 (High profiles), YLT-23 (two segments), YLT-24 (a LoB missing in one area), YLT-22
            (weights file of the parameters); the tool: tc.yelt.elts.yelt_elts on the same ELT and area folders.
        Expected: the same files (names, columns, rows); every field the same text or, for a number, within one
            unit of its 15th significant digit (fwrite rounds that digit in long double, test ELT-004); the method
            osm_weights for every area of these runs (their maps have target tags).
        """
        compared = exact = 0
        for case, label in REFERENCE_CASES:
            folder = R_REFERENCE_DIR / case
            params = read_params(folder)
            run_folder = next((folder / "headless").iterdir())
            r_dir = run_folder / "Inputs" / "Weighted_ELTs" / "Run_Central"
            out = self.root / case.replace("/", "_")
            elts, log = self.run_tool(params["elt_folder"], params["area_folder"], int(params["weighting"]), True,
                                      params.get("weight_referential_file") or None, out)
            self.check_equal(f"{case} ({label}): errors", log.codes(ERROR), set())
            self.check_equal(f"{case}: files", sorted(p.name for p in out.glob("*.csv")),
                             sorted(p.name for p in r_dir.glob("*.csv")))
            self.check_equal(f"{case}: methods", {name: elt.method for name, elt in elts.items()},
                             {name: OSM_WEIGHTS for name in elts})
            for r_file in sorted(r_dir.glob("*.csv")):
                mine = (out / r_file.name).read_text(encoding="utf-8").splitlines()
                theirs = r_file.read_text(encoding="utf-8").splitlines()
                self.check_equal(f"{case} {r_file.stem}: header", mine[0], theirs[0])
                self.check_equal(f"{case} {r_file.stem}: rows", len(mine), len(theirs))
                far, fields = [], 0
                for line, (a, b) in enumerate(zip(mine[1:], theirs[1:]), start=2):
                    for x, y in zip(a.split(","), b.split(",")):
                        fields += 1
                        if x == y:
                            exact += 1
                        elif not same_or_15th_digit(x, y):
                            far.append((line, x, y))
                compared += fields
                self.check_equal(f"{case} {r_file.stem}: fields beyond one unit of the 15th digit ({fields:,})",
                                 far[:3], [])
        self.check_true("fields compared, the same text (information)", compared > 1_000_000,
                        f"{exact:,} of {compared:,} the same text")

    # ------------------------------------------------------------------------------------------------ YLT-004
    def synthetic_inputs(self):
        """Area and ELT folders of the synthetic cases (Terrorism and Conflagration), see test_weighting_like_r."""
        rng = np.random.default_rng(20261230)
        root = self.root / "synthetic"
        areas = root / "areas"
        areas.mkdir(parents=True)
        # Geneva: map with target tags: two targets, GOV (two kinds of target summed), AIR (changed by the weights
        # file of YLT-22), NGO (-99, left out), an unknown code, an empty WEIGHT, profiles High and unknown
        geneva = [(6.10, 46.20, "Neutral", "_EDU_0.00625_TRA_0.006"), (6.11, 46.20, "High", "_GOV_0.01_AIR_0.002"),
                  (6.12, 46.21, "Odd", ""), (6.13, 46.21, "Neutral", "_XYZ_0.3_MIL_0.001"),
                  (6.14, 46.22, "NoCloseSite", "_TRA_4.2e-05")]
        zurich = [(8.50, 47.37, "Neutral", "2"), (8.51, 47.37, "High", ""), (8.52, 47.38, "Neutral", "0.5")]
        for name, points in (("Geneva", geneva), ("Zurich", zurich)):
            lines = ["V1,lon,lat,PROFILE,WEIGHT"] + [f'{i},{lon!r},{lat!r},{profile},"{weight}"'
                                                    for i, (lon, lat, profile, weight) in enumerate(points, start=1)]
            (areas / f"{name}.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
        (areas / "Bern.csv").write_text('"",LAT,lon\nmin,46.94,7.44\nmax,46.95,7.45\n', encoding="utf-8")
        bern = [(7.44, 46.94, "Neutral", "1"), (7.45, 46.94, "Neutral", "1"), (7.44, 46.95, "Neutral", "1"),
                (7.45, 46.95, "Neutral", "1")]
        tnts = (1000.0, 100.0, 0.0)

        def elt_rows(points, terrorism):
            rows = []
            for lon, lat, profile, weight in points:
                for tnt in tnts:
                    losses = [f"{value:.2f}" for value in rng.uniform(0, 1e6, 2) * (tnt > 0)]
                    metrics = [f"{rng.uniform(0, 1e7):.6f}", "0", "22000"]
                    if terrorism:
                        # numbers: the ELT holds 3 times the weight of the map, R takes the map's
                        elt_weight = weight if not weight or weight.startswith("_") else f"{3 * float(weight):g}"
                        rows.append([repr(lat), repr(lon), f"{tnt:g}", f'"{elt_weight}"', profile, *metrics,
                                     *losses])
                    else:
                        cf_weight, cf_profile = ("0", "NoCloseSite") if profile == "NoCloseSite" else ("1", "Neutral")
                        rows.append([repr(lat), repr(lon), f"{tnt:g}", *metrics, *losses, cf_weight, cf_profile])
            return rows

        lobs = ["Property_A#B#C", "Property_A#B#D"]
        folders = {}
        for peril, terrorism in (("TE", True), ("CF", False)):
            folder = root / f"elt_{peril}"
            folder.mkdir()
            header = (["LAT", "LON", "TNT", "WEIGHT", "PROFILE", "NIV_AXA", "NIV_200", "NIV_1000", *lobs] if terrorism
                      else ["LAT", "LON", "TNT", "NIV_AXA", "NIV_200", "NIV_1000", *lobs, "WEIGHT", "PROFILE"])
            for name, points in (("Geneva", geneva), ("Zurich", zurich), ("Bern", bern)):
                rows = elt_rows(points, terrorism)
                rows.insert(2, list(rows[1]))                                   # a row written twice
                rows.append(["", *rows[0][1:]])                                 # a row without LAT
                text = "\n".join(",".join(row) for row in [header, *rows]) + "\n"
                (folder / f"MM_X_{peril}_ELT_EUR_{name}.csv").write_text(text, encoding="utf-8")
            folders[peril] = folder
        # an ELT of the older layout: no WEIGHT, no PROFILE, TIV and RADIUS columns
        old = root / "elt_old"
        old.mkdir()
        rows = [["LAT", "LON", "TNT", "TIV", "RADIUS", *lobs]] + [[repr(lat), repr(lon), f"{tnt:g}", "5", "7000", "1.5",
                                                                  "2.25"] for lon, lat, _, _ in zurich for tnt in tnts]
        (old / "MM_X_TE_ELT_EUR_Zurich.csv").write_text("\n".join(",".join(r) for r in rows) + "\n", encoding="utf-8")
        folders["old"] = old
        # a weights file of the parameters: R's test file (AIR 0.5 in WesternEurope)
        folders["weights"] = R_TEST_INPUTS / "cases" / "weights_te_custom" / "WEIGHTS_DISTRIBUTION_FAKE.xlsx"
        # a map without a known target, a map missing a point of its ELT
        unknown = root / "areas_unknown"
        shutil.copytree(areas, unknown)
        (unknown / "Geneva.csv").write_text("V1,lon,lat,PROFILE,WEIGHT\n" + "".join(
            f'{i},{lon!r},{lat!r},{profile},"_XYZ_0.1"\n' for i, (lon, lat, profile, _) in enumerate(geneva, start=1)),
            encoding="utf-8")
        missing = root / "areas_missing_point"
        shutil.copytree(areas, missing)
        (missing / "Geneva.csv").write_text("\n".join((areas / "Geneva.csv").read_text().splitlines()[:-1]) + "\n",
                                            encoding="utf-8")
        return areas, unknown, missing, folders

    def test_weighting_like_r(self):
        """[YLT-004] The ELTs are read and weighted as R, with either weighting, for both perils

        Purpose: before the simulation R cleans each ELT and gives each row its weight and its secondary TNT floor;
            a row kept or lost, a weight or a floor apart from R's changes where and how hard the events strike.
        Source: yelt/3 - retreatement_yelt_first.R lines 17-45 and 145-157, yelt/3 - yelt_generation.R lines 6,
            8-18 and 131-219, evaluated by dump_r_weights.R (R 3.5.2) on synthetic ELT and area folders: maps of
            Terrorism with target tags (two targets at a point, GOV of two kinds of target, AIR, NGO left out (-99),
            an unknown code, an empty WEIGHT, profiles High, NoCloseSite and unknown), with numbers (an empty one),
            a box; Conflagration ELTs (WEIGHT and PROFILE after the losses, NoCloseSite); an ELT of the older
            layout (no WEIGHT, no PROFILE, TIV and RADIUS); in every ELT a row written twice and a row without LAT;
            weighting 0 and 1, the weights of the referentials and the weights file of the R test YLT-22; the
            Terrorism ELTs hold 3 times the numeric weights of their map.
        Expected: every table as R's (columns in R's order, rows, every double to the bit, texts the same), the
            same method per area (osm_weights, entity_weights); the weighted ELTs written as R's (one unit of the
            15th digit at most); the weights file changes the weights of the points with AIR; where R goes on with
            a wrong table, the tool stops: a map whose tags name no known target (CHK-AREA-NO-WEIGHT; R takes the
            texts as weights and stops in the simulation) and an ELT row at a point missing from the map
            (CHK-YELT-MAP-POINT; R writes the row without coordinates, seen in R's table). Independent of R: the
            numeric WEIGHT comes from the map, not from the ELT; a target code inside a longer one (GOV in GOVT)
            gives no weight (R's grep would count it).
        """
        if rscript() is None:
            self.skipTest("Rscript of R 3.5.2 not found (set TC_RSCRIPT)")
        areas, unknown, missing, folders = self.synthetic_inputs()
        cases = [  # case, peril (TE / CF), weighting, ELT folder, area folder, weights file
            ("te_predefined", "TE", 1, folders["TE"], areas, ""),
            ("te_equiprobable", "TE", 0, folders["TE"], areas, ""),
            ("te_weights_file", "TE", 1, folders["TE"], areas, str(folders["weights"])),
            ("cf_predefined", "CF", 1, folders["CF"], areas, ""),
            ("cf_equiprobable", "CF", 0, folders["CF"], areas, ""),
            ("old_equiprobable", "TE", 0, folders["old"], areas, ""),
            ("old_predefined_cf", "CF", 1, folders["old"], areas, ""),
            ("te_unknown_targets", "TE", 1, folders["TE"], unknown, ""),
            ("te_missing_point", "TE", 1, folders["TE"], missing, ""),
        ]
        cases_file = self.root / "cases.csv"
        pd.DataFrame(cases, columns=["case", "peril_type", "weighting", "elt_folder", "area_folder",
                                     "weights_file"]).to_csv(cases_file, index=False)
        out = self.root / "r"
        process = subprocess.run([str(part) for part in (rscript(), PARITY_DIR / "dump_r_weights.R", R_TOOL_DIR,
                                                         cases_file, out)],
                                 capture_output=True, text=True, env=r_environment())
        self.assertEqual(process.returncode, 0, process.stderr[-3000:])

        values = 0
        tool_tables = {}
        for case, peril, weighting, elt_folder, area_folder, weights_file in cases:
            r_case = out / case
            self.check_equal(f"{case}: R stops", (r_case / "error.txt").read_text() if (r_case / "error.txt").exists()
                             else None, None)
            mine = self.root / "tool" / case
            elts, log = self.run_tool(elt_folder, area_folder, weighting, peril == "TE", weights_file or None, mine)
            tool_tables[case] = elts
            if case in ("te_unknown_targets", "te_missing_point"):
                continue
            self.check_equal(f"{case}: errors", log.codes(ERROR), set())
            r_methods = pd.read_csv(r_case / "methods.csv", dtype=str)
            self.check_equal(f"{case}: method of each area", {n: e.method for n, e in elts.items()},
                             dict(zip(r_methods["area"], r_methods["method"])))
            for name, elt in elts.items():
                r_table = pd.read_csv(r_case / "tables_hex" / f"{name}.csv", dtype=str, keep_default_na=False)
                self.check_equal(f"{case} {name}: columns", list(elt.table.columns), list(r_table.columns))
                self.check_equal(f"{case} {name}: rows", len(elt.table), len(r_table))
                if list(elt.table.columns) != list(r_table.columns) or len(elt.table) != len(r_table):
                    continue
                wrong = []
                for column in r_table.columns:
                    tool = elt.table[column]
                    if pd.api.types.is_numeric_dtype(tool):
                        wanted = np.array([np.nan if v == "<NA>" else float.fromhex(v) for v in r_table[column]])
                        actual = tool.to_numpy(dtype=float)
                        bad = ~((actual == wanted) | (np.isnan(actual) & np.isnan(wanted)))
                    else:
                        texts = ["<NA>" if v is None or v != v else str(v) for v in tool]
                        bad = np.array(texts) != r_table[column].to_numpy()
                    wrong += [(column, int(row) + 2) for row in np.flatnonzero(bad)[:2]]
                    values += len(tool)
                self.check_equal(f"{case} {name}: values not R's (column, line)", wrong[:4], [])
            weighted = sorted((r_case / "Inputs" / "Weighted_ELTs" / "Run_Central").glob("*.csv")) \
                if (r_case / "Inputs" / "Weighted_ELTs").exists() else []
            self.check_equal(f"{case}: weighted ELTs written", sorted(p.name for p in mine.glob("*.csv")),
                             [p.name for p in weighted])
            for r_file in weighted:
                a = (mine / r_file.name).read_text(encoding="utf-8").splitlines()
                b = r_file.read_text(encoding="utf-8").splitlines()
                far = [(i, x, y) for i, (la, lb) in enumerate(zip(a, b)) for x, y in zip(la.split(","), lb.split(","))
                       if not same_or_15th_digit(x, y)]
                self.check_equal(f"{case} {r_file.stem}: weighted ELT as R's (lines, fields beyond the 15th digit)",
                                 (len(a), far[:3]), (len(b), []))
        self.check_true("values compared", values > 1500, f"{values:,}")

        # the weights file of YLT-22 changes the weights of the point with AIR, and only those
        default, custom = tool_tables["te_predefined"]["Geneva"].table, tool_tables["te_weights_file"]["Geneva"].table
        classes = [c for c in default.columns if c.endswith("kg")]
        changed = sorted(set(default.loc[(default[classes] != custom[classes]).any(axis=1), "LON"]))
        self.check_equal("weights file of YLT-22: points whose weights change (LON)", changed, [6.11])

        # where R goes on with a wrong table, the tool stops
        _, log = self.run_tool(folders["TE"], unknown, 1, True, None, self.root / "unknown")
        self.check_equal("tags without a known target: errors", log.codes(ERROR), {"CHK-AREA-NO-WEIGHT"})
        r_methods = pd.read_csv(out / "te_unknown_targets" / "methods.csv", dtype=str)
        self.check_equal("tags without a known target: R takes WEIGHT (the texts) as weights",
                         dict(zip(r_methods["area"], r_methods["method"]))["Geneva"], ENTITY_WEIGHTS)
        _, log = self.run_tool(folders["TE"], missing, 1, True, None, self.root / "missing")
        self.check_equal("ELT row at a point missing from the map: errors", log.codes(ERROR), {"CHK-YELT-MAP-POINT"})
        r_table = pd.read_csv(out / "te_missing_point" / "tables_hex" / "Geneva.csv", dtype=str,
                              keep_default_na=False)
        self.check_equal("ELT row at a point missing from the map: R rows without LAT",
                         int((r_table["LAT"] == "<NA>").sum()), 3)

        # entity weights: WEIGHT taken from the map, not from the ELT (which holds 3 times the map's)
        zurich = tool_tables["te_predefined"]["Zurich"].table
        self.check_equal("map with numbers: WEIGHT of the map, not of the ELT",
                         sorted(set(zurich["WEIGHT"].dropna())), [0.5, 2.0])
        # targets matched as whole codes (independent of R, which also counts GOV inside GOVT)
        weights = referential_weights(self.referentials)
        region = dict(zip(self.referentials["CITIES"]["Name"], self.referentials["CITIES"]["Continent"]))["Geneva"]
        fake_area = SimpleNamespace(points=[0, 1], tags=[{"GOVT": 0.5}, {"GOV": 0.5}])
        class_weights, known = point_class_weights(fake_area, weights, region)
        self.check_equal("whole codes: GOVT gets no weight of GOV, GOV gets its weights",
                         (bool((class_weights[0] == 0).all()), bool((class_weights[1] > 0).any()), known),
                         (True, True, True))
