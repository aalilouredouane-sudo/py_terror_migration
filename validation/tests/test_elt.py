"""ELT step (tc/elt): the exposure of the ELT, the grids of the areas, the losses of the events and the ELT files, as
R; checked against R 3.5.2 on the lines of the R tool (dump_r_elt.R, dump_r_events.R, dump_r_fwrite.R), against
runs of the R tool without interface (run_elt.R) and against properties that do not depend on R."""

import csv
import dataclasses
import filecmp
import subprocess
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd
import polars as pl

from paths import PARITY_DIR, R_TOOL_DIR, TOOL_DIR, r_environment, rscript
from tc.common.csv_format import fwrite_number
from tc.common.issues import IssueLog
from tc.common.layout import PARAMETERS_FILE
from tc.elt.exposure import elt_exposure, loss_columns as tool_loss_columns, read_exposure
from tc.elt.grid import AreaGrid, area_grids, exposed_sites, unreached_sites
from tc.elt.losses import EventEngine, area_exposure, event_losses
from tc.elt.table import IncompleteEltError, check_complete, r_column
from tc.inputs.parameters import ELT_SHEET, build_parameters_workbook
from tc.inputs.referentials import read_referentials
from tc.inputs.run_inputs import load_run_inputs
from tc.inputs.settings import load_settings
from tests import elt_cases
from tests import test_import
from tests.evidence import TraceableTestCase
from tests.test_import import as_r_values, check_like_r, read_r_frame, r_numbers

SEED = 20261229
REFERENTIALS_FILE = "referentials.xlsx"
SITE_COMPARED = ("GeocodeLevelTypeId", "Id", "ContractId", "StructureTypeId", "RiskCount", "BValue", "CValue", "IValue",
                 "Latitude", "Longitude", "STRUCTURE_NAME", "NIV", "TIV", "SEGMENT", "STEC_LOB", "LobTypeId")
TABLES = ("CONTRACT", "LAYER", "LAYER_CONSTRAINT", "LAYER_FAC", "SITE_CONSTRAINT", "SITE_FAC")
UNFIT_LEVEL = 999.0                   # a geocoding level added, unfit for the model, in the referentials of ELT-001
# Edits of ELT-001 (Id, column, value): multisite sites, a LoB not modelled (9 MOTOR_PER), a LoB missing from the LOB
# sheet (99), a geocoding level unfit for the model (R: GEOCODING FALSE directly)
SITE_EDITS = [("MULTISITE", "TRUE", 0), ("MULTISITE", "TRUE", 5), ("MULTISITE", "TRUE", 40),
              ("LobTypeId", "9", 1), ("LobTypeId", "99", 2), ("GEOCODING", "FALSE", 3), ("GEOCODING", "FALSE", 77)]

# Synthetic areas near Geneva (ELT-002, ELT-005): boxes (R grids them), a box reduced to one point, a map of 13
# points with WEIGHT given as numbers with empty and NA values
SYNTHETIC_AREAS = {
    "GenevaBox.csv": ",LAT,LON\nmin,46.18,6.10\nmax,46.24,6.18\n",
    "SmallBox.csv": ",LAT,LON\nmin,46.199,6.140\nmax,46.207,6.152\n",
    "PointBox.csv": ",LAT,LON\nmin,46.2044,6.1432\nmax,46.2044,6.1432\n",
    "WeightMap.csv": "V1,lon,lat,PROFILE,WEIGHT\n1,6.1432,46.2044,Neutral,0.5\n2,6.1450,46.2050,Neutral,\n"
                     "3,6.1470,46.2030,Neutral,NA\n4,6.1490,46.2010,Neutral,2e-04\n"
                     + "".join(f"{5 + k},{6.1300 + 0.0021 * k:.4f},{46.1950 + 0.0013 * k:.4f},Neutral,0.1\n"
                               for k in range(9)),
}
# The first point of WeightMap written again: a blocking CHK-AREA-DUPLICATE (ELT-005; R draws the point twice, or
# stops on a map of fewer than 12 points, R tool KNOWN_ISSUES ELT-12)
TWIN_ROW = "14,6.1432,46.2044,Neutral,0.5\n"


def write_synthetic_areas(folder, names=None):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    kept = [name for name in SYNTHETIC_AREAS if names is None or name[:-4] in names]
    for name in kept:
        (folder / name).write_text(SYNTHETIC_AREAS[name], encoding="utf-8")
    areas = [name[:-4] for name in kept]
    (folder / "YELT_areas_allocation.csv").write_text(
        f"MACRO_zone,{','.join('CHE' for _ in areas)}\nArea,{','.join(areas)}\n"
        f"Sev_type,{','.join('Terror' for _ in areas)}\nRunID1,{','.join(repr(1 / len(areas)) for _ in areas)}\n",
        encoding="utf-8")
    return folder


def r_float(text):
    """A double of an R dump (hexadecimal, decimal or <NA>)."""
    if text in ("<NA>", "NA", ""):
        return float("nan")
    return float.fromhex(text) if "0x" in text else float(text)


def referentials():
    return read_referentials(TOOL_DIR / REFERENTIALS_FILE)


def r_parameters_file(folder, settings, exposure_folder, area_folder):
    """A parameter file of run_elt.R: the R settings with the given exposure RData folder and area folder."""
    folder = Path(folder)
    output = folder / "r_output"
    output.mkdir(parents=True, exist_ok=True)
    values = dict(settings, output_folder=str(output), mapped_exposure_folder=str(exposure_folder),
                  area_folder=str(area_folder))
    path = folder / "params_elt.csv"
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["PARAMETER", "VALUE"])
        writer.writerows(values.items())
    return path


def run_r_dump(params, out, edits=None):
    environment = r_environment()
    if edits is not None:
        environment["TC_SITE_EDITS"] = str(edits)
    return subprocess.run([str(part) for part in (rscript(), PARITY_DIR / "dump_r_elt.R", R_TOOL_DIR, params, out)],
                          capture_output=True, text=True, env=environment)


def elt_settings(values, folder):
    """The settings of an ELT run with these parameters and the input files read as the run reads them
    (settings.files: areas, vulnerability), and their log."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    build_parameters_workbook(folder / PARAMETERS_FILE, values=values)
    log = IssueLog()
    settings = load_settings(folder, "elt", log)
    settings.referentials = referentials()
    settings.files = load_run_inputs(settings, settings.referentials, log)
    return settings, log


class EltTestCase(TraceableTestCase):
    def setUp(self):
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()
        super().tearDown()

    def require_r(self):
        if rscript() is None:
            self.skipTest("Rscript of R 3.5.2 not found (set TC_RSCRIPT)")

    def require_reference(self):
        if not elt_cases.elt_cases():
            self.skipTest("R reference not built")


class EltExposureTest(EltTestCase):
    def test_exposure_like_r(self):
        """[ELT-001] The exposure of the ELT is the RData of R prepared as R prepares it

        Purpose: the ELT computes the losses of the sites of the exposure: a site kept or left out differently from
            R (LoB not modelled, multisite contract not split, geocoding unfit for the model), a table restricted
            differently, or another order of the loss columns would change every ELT of the entity.
        Source: R 3.5.2 running run_elt.R lines 31-146 (retreatement_elt_first.R, advance_inputs.R) and
            elt/2 - vulnerability_property.R lines 10-47 and 956-961 itself (validation/parity/dump_r_elt.R) on the
            exposure RData of the ELT cases ELT-01 (Terrorism), ELT-02 (gas leak) and ELT-20 (custom mapping with a new
            segment); the tool: tc.elt.exposure.elt_exposure on its own import run of the same import case (IMP-01,
            IMP-02, IMP-14: IMP-016 shows that it is the exposure of R). Then ELT-01 again with 7 sites edited on both
            sides (multisite, LoB 9 not modelled, LoB 99 missing from the LOB sheet, geocoding unfit: R GEOCODING
            FALSE, the tool a level made unfit in its referentials).
        Expected: SITE (16 columns used by the ELT, every row in R's order), CONTRACT, LAYER, LAYER_CONSTRAINT,
            LAYER_FAC, SITE_CONSTRAINT, SITE_FAC (the columns the ELT reads) equal to R within the tolerance (0.01 EUR
            or relative 1e-9); the loss columns SEGMENT_STEC_LOB in R's order; the edited case: 2 + 7 sites left
            out by the LoB filter (with the 7 MOTOR sites of the extract), 2 multisite sites without coordinates
            (the third is one of the LoB-filtered ones), 2 by the geocoding, the rest equal to R.
        """
        self.require_r()
        self.require_reference()
        total = 0
        for case in ("ELT-01", "ELT-02", "ELT-20"):
            settings = elt_cases.r_settings(case)
            out = self.root / case
            params = r_parameters_file(out, settings, elt_cases.r_exposure_folder(case), elt_cases.r_area_folder(case))
            process = run_r_dump(params, out / "r")
            self.assertEqual(process.returncode, 0, process.stderr[-3000:])
            log = IssueLog()
            exposure = elt_exposure(elt_cases.python_import(elt_cases.import_case_of(case)), settings["peril"],
                                    referentials(), log)
            total += self.check_exposure(case, exposure, out / "r")
            self.check_equal(f"{case}: warnings of the exposure", [issue.code for issue in log.issues], [])

        # the filters, with sites edited on both sides
        case = "ELT-01"
        import_run = elt_cases.python_import("IMP-01")
        base_log = IssueLog()
        baseline = elt_exposure(import_run, "Terrorism", referentials(), base_log)
        tables = read_exposure(import_run)
        ids = baseline.sites["Id"].unique(maintain_order=True).to_list()      # sites the ELT keeps without edit
        edits = [(ids[row], column, value) for column, value, row in SITE_EDITS]
        edits_file = self.root / "edits.csv"
        pl.DataFrame({"Id": [f"{i:.0f}" for i, _, _ in edits], "column": [c for _, c, _ in edits],
                      "value": [v for _, _, v in edits]}).write_csv(edits_file)
        site = tables["SITE"]
        for site_id, column, value in edits:
            if column == "MULTISITE":
                site = site.with_columns(MULTISITE=pl.when(pl.col("Id") == site_id).then(True)
                                         .otherwise(pl.col("MULTISITE")))
            elif column == "LobTypeId":
                site = site.with_columns(LobTypeId=pl.when(pl.col("Id") == site_id).then(float(value))
                                         .otherwise(pl.col("LobTypeId")))
            else:
                site = site.with_columns(GeocodeLevelTypeId=pl.when(pl.col("Id") == site_id).then(UNFIT_LEVEL)
                                         .otherwise(pl.col("GeocodeLevelTypeId")))
        tables["SITE"] = site
        base = referentials()
        sheet = base["GEOCODE_RESOLUTION"]
        added = sheet.iloc[[0]].copy()
        added["ID"] = UNFIT_LEVEL
        added["GRM_TE_CF_GEOCODING"] = False
        edited_referentials = dataclasses.replace(
            base, tables={**base.tables, "GEOCODE_RESOLUTION": pd.concat([sheet, added], ignore_index=True)})
        log = IssueLog()
        exposure = elt_exposure(import_run, "Terrorism", edited_referentials, log, tables=tables)
        out = self.root / "edited"
        params = r_parameters_file(out, elt_cases.r_settings(case), elt_cases.r_exposure_folder(case),
                                   elt_cases.r_area_folder(case))
        process = run_r_dump(params, out / "r", edits=edits_file)
        self.assertEqual(process.returncode, 0, process.stderr[-3000:])
        dropped = {step: count - baseline.dropped[step][0] for step, (count, _) in exposure.dropped.items()}
        self.check_equal("edited: sites added to each filter by the edits", dropped, {
            "geocoding level not in GEOCODE_RESOLUTION": 0, "LoB not modelled (GRM_TE_CF_LOB of the LOB sheet)": 2,
            "multisite (no coordinates, in no area)": 3,
            "geocoding level not fit for the model (GRM_TE_CF_GEOCODING)": 2})
        multisite = exposure.sites.filter(pl.col("Id").is_in([edits[0][0], edits[1][0], edits[2][0]]))
        self.check_true("edited: multisite sites kept without coordinates",
                        multisite.height >= 3 and multisite["Latitude"].is_null().all(), f"{multisite.height} rows")
        total += self.check_exposure("edited ELT-01", exposure, out / "r")
        self.check_true("values compared with R", total > 50_000, f"{total:,}")

    def check_exposure(self, label, exposure, out):
        r_site = read_r_frame(out / "SITE.csv")
        total = check_like_r(self, f"{label}: SITE", as_r_values(exposure.sites.select(SITE_COMPARED)),
                             r_site.select(SITE_COMPARED))
        for table in TABLES:
            tool = exposure.tables[table]
            r = read_r_frame(out / f"{table}.csv")
            total += check_like_r(self, f"{label}: {table}", as_r_values(tool), r.select(tool.columns))
        r_columns = [row["column"] for row in elt_cases.read_csv(out / "loss_columns.csv")]
        self.check_equal(f"{label}: loss columns, in R's order", exposure.loss_columns, r_columns)
        return total


class EltGridTest(EltTestCase):
    # (label, R settings of the case, area folder, extra R settings)
    def grid_cases(self):
        synthetic = write_synthetic_areas(self.root / "synthetic_areas")
        boxes = write_synthetic_areas(self.root / "synthetic_boxes", ("GenevaBox", "SmallBox", "PointBox"))
        cases = [(case, elt_cases.r_settings(case), elt_cases.r_area_folder(case), case, {})
                 for case in ("ELT-01", "ELT-02", "ELT-03", "ELT-15", "ELT-16", "ELT-19")]
        te, gas, industrial = (elt_cases.r_settings(case) for case in ("ELT-01", "ELT-02", "ELT-03"))
        cases += [("synthetic, Terrorism", te, synthetic, "ELT-01", {}),
                  ("synthetic, Terrorism, grid 100 m", te, synthetic, "ELT-01", {"area_grid_resolution": "100"}),
                  ("synthetic, gas leak, grid 300 m", gas, synthetic, "ELT-02", {"area_grid_resolution": "300"}),
                  ("synthetic, industrial, 500 m / 25 m", industrial, boxes, "ELT-03",
                   {"industrial_site_surface": "500", "industrial_grid_resolution": "25"})]
        return cases

    def test_grids_like_r(self):
        """[ELT-002] The grid points, the widened areas and the exposed sites of every area are those of R

        Purpose: the ELT computes a row per grid point: a point placed differently, missing or added, or a site of
            the exposure counted in an area or not differently from R, changes the losses, the weights and the
            YELT. The grids of box areas come from the raster package with R's swapped distances (ELT-06).
        Source: R 3.5.2 running elt/2 - vulnerability_property.R lines 956-1097 itself (dump_r_elt.R: AREA_extend,
            extendgrid, sto_location_trials, grid_sp, sites_exposed) on the area folders of the ELT cases ELT-01,
            ELT-02 (maps of Bern, Geneva, Zurich), ELT-03 (58 industrial sites), ELT-15 (a single point), ELT-16 (no
            exposure), ELT-19 (industrial, surface 100 m, grid 20 m), and on 4 synthetic areas near Geneva (2 boxes,
            a box reduced to one point, a map of 13 points) for Terrorism (grid 200 and 100 m), gas leak (300 m)
            and industrial site failure (500 m / 25 m); the tool: tc.elt.grid.area_grids and exposed_sites on the
            areas read by tc.inputs.areas.read_areas and the exposure of ELT-001.
        Expected: for every area: the layout, the number of points asked, the corners and the widened area within
            relative 1e-12, every grid point (latitude, longitude, in R's order) within relative 1e-12, the ids of
            the exposed sites in R's order; CHK-ELT-GRID on every box area that is not a single point (not in
            industrial); the sites R leaves out within the reach of a charge counted (information); a site 1.5 km
            from a grid point and outside its widened area reported by CHK-ELT-REACH with a reach of 2 km, not 1 km;
            the NIV and losses of every point and charge of the 3 areas of ELT-01 computed on the exposed sites
            identical to the bit to those computed on every located site of the exposure (plan section 3.2: the
            filter of R leaves out no site the blasts reach).
        """
        self.require_r()
        self.require_reference()
        points = areas_count = exact_points = unreached = 0
        for label, settings, area_folder, exposure_case, extra in self.grid_cases():
            settings = dict(settings, **extra)
            out = self.root / label.replace(" ", "_").replace(",", "").replace("/", "")
            params = r_parameters_file(out, settings, elt_cases.r_exposure_folder(exposure_case), area_folder)
            process = run_r_dump(params, out / "r")
            self.assertEqual(process.returncode, 0, process.stderr[-3000:])
            import_run = elt_cases.python_import(elt_cases.import_case_of(exposure_case))
            run_settings, log = elt_settings(elt_cases.elt_values(settings, import_run, area_folder), out / "inputs")
            self.check_equal(f"{label}: inputs without error", [issue.message for issue in log.errors], [])
            vulnerability = run_settings.files["vulnerability"]
            grid_log = IssueLog()
            grids = area_grids(run_settings.files["areas"], vulnerability.constants,
                               (run_settings.get(ELT_SHEET, "area_grid_resolution"),
                                run_settings.get(ELT_SHEET, "industrial_site_surface") or 200.0,
                                run_settings.get(ELT_SHEET, "industrial_grid_resolution") or 40.0), grid_log)
            exposure = elt_exposure(import_run, run_settings.peril, referentials(), IssueLog())
            reach = max(vulnerability.radius.values())
            r_areas = {row["name"]: row for row in elt_cases.read_csv(out / "r" / "areas.csv")}
            self.check_equal(f"{label}: areas", sorted(grids), sorted(r_areas))
            r_grid = elt_cases.read_csv(out / "r" / "grid.csv")
            r_exposed = elt_cases.read_csv(out / "r" / "exposed.csv")
            boxes = []
            for name, grid in grids.items():
                row = r_areas[name]
                self.check_equal(f"{label} {name}: layout", "map" if grid.layout == "map" else "box", row["layout"])
                self.check_equal(f"{label} {name}: points asked", float(grid.asked), r_float(row["asked"]))
                ours = np.array(list(grid.corners) + list(grid.widened))
                theirs = np.array([r_float(row[key]) for key in ("LAT1", "LAT2", "LON1", "LON2", "lat_min",
                                                                        "lat_max", "lon_min", "lon_max")])
                self.check_true(f"{label} {name}: corners and widened area within 1e-12",
                                np.allclose(ours, theirs, rtol=1e-12, atol=0), f"{np.max(np.abs(ours - theirs)):.1e}")
                lat = np.array([r_float(r["LAT"]) for r in r_grid if r["area"] == name])
                lon = np.array([r_float(r["LON"]) for r in r_grid if r["area"] == name])
                self.check_equal(f"{label} {name}: grid points", len(grid.points), len(lat))
                ok = (np.allclose(grid.points["LAT"].to_numpy(float), lat, rtol=1e-12, atol=0)
                      and np.allclose(grid.points["LON"].to_numpy(float), lon, rtol=1e-12, atol=0))
                self.check_true(f"{label} {name}: grid points within 1e-12, in R's order", ok, f"{len(lat)} points")
                exact_points += int(np.sum((grid.points["LAT"].to_numpy(float) == lat)
                                           & (grid.points["LON"].to_numpy(float) == lon)))
                points += len(lat)
                ids = exposed_sites(exposure.sites, grid.widened)["Id"].to_list()
                # an area without site: R keeps one row of NA (sitesExposition), no site
                r_ids = [r_float(r["Id"]) for r in r_exposed if r["area"] == name and r["Id"] != "<NA>"]
                self.check_equal(f"{label} {name}: exposed sites ({len(r_ids)}), in R's order", ids, r_ids)
                unreached += unreached_sites(exposure.sites, grid, reach).height
                if grid.layout == "box":
                    boxes.append(name)
                areas_count += 1
            self.check_equal(f"{label}: CHK-ELT-GRID on the box areas",
                             sorted(issue.file for issue in grid_log.issues if issue.code == "CHK-ELT-GRID"),
                             sorted(f"{name}.csv" for name in boxes))
        self.check_true("areas and grid points compared", areas_count >= 75 and points > 5000,
                        f"{areas_count} areas, {points:,} points, {exact_points:,} exactly R's")
        self.check_true("sites outside the widened areas within reach of a grid point (CHK-ELT-REACH, information)",
                        True, f"{unreached:,}")

        # the filter of R (plan 3.2): the events of the ELT-01 areas on the exposed sites and on every site
        settings = elt_cases.r_settings("ELT-01")
        import_run = elt_cases.python_import("IMP-01")
        run_settings, _ = elt_settings(elt_cases.elt_values(settings, import_run, elt_cases.r_area_folder("ELT-01")),
                                       self.root / "filter_inputs")
        vulnerability = run_settings.files["vulnerability"]
        constants = vulnerability.constants
        exposure = elt_exposure(import_run, "Terrorism", referentials(), IssueLog())
        located = exposure.sites.filter(pl.col("Latitude").is_not_null() & pl.col("Longitude").is_not_null())
        grids = area_grids(run_settings.files["areas"], constants, (200.0, 200.0, 40.0), IssueLog())
        same = []
        with EventEngine(2, folder=self.root) as engine:
            for name, grid in grids.items():
                results = []
                for sites in (exposed_sites(exposure.sites, grid.widened), located):
                    area = area_exposure(name, sites, exposure.tables, exposure.loss_columns)
                    results.append(engine.area_events(area, grid.points["LAT"], grid.points["LON"], constants.charges,
                                                      vulnerability, len(exposure.loss_columns), True))
                filtered, everything = results
                same.append(all(np.array_equal(filtered[c][k], everything[c][k]) for c in filtered for k in (0, 1)))
                self.check_true(f"ELT-01 {name}: events on the exposed sites = events on every located site "
                                f"({located.height:,})", same[-1])
        self.check_equal("ELT-01: areas compared on every site", len(same), 3)

        # the reach control: a grid point, its area widened by 0.001 degree, a site 1.5 km north of the point
        point = pd.DataFrame({"LAT": [46.2], "LON": [6.14]})
        grid = AreaGrid("Reach", "map", point, (46.2, 46.2, 6.14, 6.14), (46.199, 46.201, 6.139, 6.141), 1)
        site = pl.DataFrame({"Id": [1.0], "NIV": [10.0], "Latitude": [46.2 + 1500 / 111_195], "Longitude": [6.14]})
        self.check_equal("a site 1.5 km from a grid point, outside the area: reported with a reach of 2 km",
                         unreached_sites(site, grid, 2000.0).height, 1)
        self.check_equal("the same site: not reported with a reach of 1 km",
                         unreached_sites(site, grid, 1000.0).height, 0)


class EltEventTest(EltTestCase):
    def events_folder(self):
        folder = self.root / "niv_ofiles"
        import shutil
        shutil.copytree(test_import.OFILES, folder)
        test_import.write_fake_ofiles(folder)
        test_import.add_rows(folder, test_import.EDGE_ROWS)
        test_import.add_rows(folder, test_import.SITE_ROWS)
        test_import.add_rows(folder, test_import.NIV_ROWS)
        return folder

    @staticmethod
    def events(site_ids, rng):
        """[(event, site id, DR)]: every site with DR 1, every site with DR 0, each site of the edge, site and NIV rows
        of IMP-005 (ids from 990000000) alone with DR 0.6, then 40 random sets of sites (1 to 300) with random DR (a
        quarter at 1)."""
        rows = [(1, site, 1.0) for site in site_ids] + [(2, site, 0.0) for site in site_ids]
        event = 2
        for site in [s for s in site_ids if s >= 990_000_000]:
            event += 1
            rows.append((event, site, 0.6))
        for _ in range(40):
            event += 1
            chosen = rng.choice(site_ids, size=int(rng.integers(1, min(300, len(site_ids)) + 1)), replace=False)
            ratio = np.where(rng.random(len(chosen)) < 0.25, 1.0, rng.random(len(chosen)))
            rows += [(event, float(site), float(dr)) for site, dr in zip(chosen, ratio)]
        return rows

    def tool_losses(self, portfolio, events, loss_columns):
        """(events x loss columns) of tc.elt.losses.event_losses: the coverage rows of each event as R builds them."""
        sites = portfolio["SITE"]
        exposure = area_exposure("events", sites.with_columns(
            STRUCTURE_NAME=pl.col("STRUCTURE_NAME") if "STRUCTURE_NAME" in sites.columns else pl.lit(None)),
            {table: portfolio[table] for table in ("LAYER", "LAYER_CONSTRAINT", "LAYER_FAC", "SITE_CONSTRAINT",
                                                   "SITE_FAC")}, loss_columns)
        rows = exposure.rows.with_row_index("row")
        frame = pl.DataFrame({"EVENT": [e for e, _, _ in events], "SiteId": [s for _, s, _ in events],
                              "DR": [d for _, _, d in events]})
        joined = frame.join(rows, on="SiteId", how="inner").sort(["EVENT", "row"])
        coverages = joined.select(
            "EVENT", "SiteId", "ContractId", "loss",
            pl.concat_list(pl.col("BValue").fill_null(0.0) * pl.col("DR"), pl.col("CValue").fill_null(0.0) * pl.col("DR"),
                           pl.col("IValue").fill_null(0.0) * pl.col("DR")).alias("LOSS_FGU"),
            pl.lit([1, 2, 3]).alias("Coverage")).explode(["LOSS_FGU", "Coverage"])
        coverages = coverages.with_columns(pl.col("Coverage").cast(pl.Int64))
        by_lob = event_losses(exposure.conditions, coverages)
        n_events = max(e for e, _, _ in events)
        losses = np.zeros((n_events, len(loss_columns)))
        losses[by_lob["EVENT"].to_numpy() - 1, by_lob["loss"].to_numpy()] = by_lob["NIV_SITE"].to_numpy()
        return losses

    def test_event_losses_like_r(self):
        """[ELT-003] The net losses of each event are those of R, with every financial condition R handles

        Purpose: the losses of an ELT row are the net losses of the sites the blast damages, through the
            deductibles, limits, facultatives and layers of their contracts (R get_NL2, the engine of the NIV,
            applied to each event): a condition applied differently changes the losses of the entity. The NIV
            engine of the import (IMP-005) is used again with the event as key: an event must not take the losses
            of another one.
        Source: R 3.5.2 running the import (icd/1 - load_exposure_data_1.R as IMP-005), elt/2 -
            vulnerability_property.R lines 959-961 and 1176-1187 and computeLoss (functions_vulnerability.R lines
            1146-1168: restrict_exposure, get_net_loss_by_LOB, get_net_loss_by_SITE, get_NL2) itself
            (validation/parity/dump_r_events.R) on the o-files of the R tests with the FAKE, edge, site and NIV rows
            of IMP-005 (site deductibles with and without limit, percentage deductibles, a site and a layer written
            twice, BcLimit, minimum / maximum deductibles, groups, site and layer facultatives, a contract with two
            layers), Terrorism and Conflagration; the tool: tc.elt.losses.event_losses on its portfolio of the same
            o-files (tc.exposure.niv, as IMP-005).
        Expected: for about 50 events (all sites at DR 1, all at DR 0, each added site alone, 40 random sets of 1 to
            300 sites with random DR), the loss of every SEGMENT_STEC_LOB column equal to R within the tolerance;
            the event with every site at DR 1 within relative 1e-5 of the NIV of the portfolio (the same engine, R
            get_NIV_loss, on the exposure restricted to the damaged sites and after get_NL1: R's total differs from
            its NIV by a few hundred EUR too); the event at DR 0 has no loss.
        """
        self.require_r()
        folder = self.events_folder()
        rng = np.random.default_rng(SEED)
        compared = 0
        for code in ("TE", "CF"):
            portfolio, _ = test_import.tool_niv(folder, code)
            sites = portfolio["SITE"]
            site_ids = sorted(set(sites["Id"].drop_nulls().to_list()))
            events = self.events(site_ids, rng)
            events_file = self.root / f"events_{code}.csv"
            pl.DataFrame({"EVENT": [str(e) for e, _, _ in events], "Id": [f"{s:.0f}" for _, s, _ in events],
                          "DR": [float(d).hex() for _, _, d in events]}).write_csv(events_file)
            out = self.root / f"r_{code}"
            process = subprocess.run([str(part) for part in (rscript(), PARITY_DIR / "dump_r_events.R", R_TOOL_DIR,
                                                             out, folder, code, code, events_file)],
                                     capture_output=True, text=True, env=r_environment())
            self.assertEqual(process.returncode, 0, process.stderr[-3000:])
            r_losses = read_r_frame(out / "losses.csv")
            loss_columns = [column for column in r_losses.columns if column != "EVENT"]
            self.check_equal(f"{code}: loss columns of the tool, in R's order", tool_loss_columns(sites), loss_columns)
            ours = self.tool_losses(portfolio, events, loss_columns)
            theirs = np.column_stack([r_numbers(r_losses[column]) for column in loss_columns])
            gap = np.abs(ours - theirs)
            beyond = (gap > 0.01) & (gap > 1e-9 * np.maximum(np.abs(ours), np.abs(theirs)))
            self.check_equal(f"{code}: losses beyond the tolerance ({ours.size:,} values, {ours.shape[0]} events)",
                             [(int(e) + 1, loss_columns[c], ours[e, c], theirs[e, c])
                              for e, c in zip(*np.nonzero(beyond))][:5], [])
            self.check_true(f"{code}: losses not exactly R's (information)", True,
                            f"{int(((gap > 0) & ~beyond).sum())} of {ours.size}")
            niv = float(sites["NIV"].fill_null(0.0).sum())
            self.check_true(f"{code}: event with every site at DR 1 within 1e-5 of the NIV of the portfolio "
                            f"({niv:,.2f}; R gives the same total)", abs(ours[0].sum() - niv) <= 1e-5 * niv,
                            f"{ours[0].sum():,.2f}")
            self.check_equal(f"{code}: event with every site at DR 0", float(np.abs(ours[1]).sum()), 0.0)
            self.check_true(f"{code}: events with losses", (ours.sum(axis=1) > 0).sum() > 30,
                            f"{int((ours.sum(axis=1) > 0).sum())} of {ours.shape[0]}")
            compared += ours.size
        self.check_true("values compared", compared > 1000, f"{compared:,}")


def _hex_frame(values):
    return pl.DataFrame({"x": [float(value).hex() for value in values]})


class EltTableTest(EltTestCase):
    def test_format_like_r(self):
        """[ELT-004] The numbers and the area columns of an ELT are written as R's fwrite writes them

        Purpose: the ELT files keep R's format (decision of 2026-12-29): the numbers with 15 significant digits,
            fixed or scientific as fwrite chooses, and the WEIGHT and PROFILE of a Terrorism map as R reads them
            (read.csv) then writes them; the numbers also go through 15 digits as in R (fwrite then fread of its
            temporary files) before the duplicates and the order.
        Source: R 3.5.2 data.table 1.12.8 fwrite and read.csv (validation/parity/dump_r_fwrite.R, with the
            options(scipen = 20) of every run of the R tool, headless/common.R line 44) on 37,000 doubles
            (16,000 of at most 15 significant digits: integers, amounts in cents up to 1e12, coordinates of 6 digits,
            powers of ten, halves, 1e15, 1e16; 21,000 of 17 digits: every magnitude from 1e-300 to 1e300, ratios,
            coordinates, losses) and on a map whose WEIGHT holds numbers, empty and NA values; the tool:
            tc.common.csv_format.fwrite_number and tc.elt.table.r_column.
        Expected: a double of at most 15 significant digits written as R writes it (same text); any other within
            one unit of its 15th digit of R's text (relative 1e-14: fwrite computes that digit in long double and
            rounds about 3 % of them the other way, which the tool does not reproduce: tiny gaps from R's arithmetic are
            accepted, not reproduced), at least 90 % of them the same text; WEIGHT and PROFILE as R writes them; the texts of a
            WEIGHT of target tags kept, an empty one written "" (character column), as the R reference ELTs;
            200000 written 200000 (not 2e+05) as in the ELT of the R reference (frozen gas leak ELT of Zurich).
        """
        self.require_r()
        rng = np.random.default_rng(SEED)
        # at most 15 significant digits: written exactly as R writes them
        short = np.concatenate([
            rng.integers(0, 10 ** 15, 3000).astype(float), np.round(rng.uniform(0, 1e7, 3000), 2),
            np.round(rng.uniform(0, 1e12, 3000), 2), -np.round(rng.uniform(0, 1e6, 1000), 4),
            [float(f"{value:.6g}") for value in rng.uniform(45, 48, 2000)],
            10.0 ** rng.integers(-20, 20, 1000), [0.5, 1.5, 2e5, 1e6, 22000.0, 120000.0, 1e-4, 3e-4, 2e-04, 1e15, 1e16],
            rng.integers(1, 99, 2989) * 10.0 ** rng.integers(-8, 8, 2989)])
        # more digits: R's 15th digit may be rounded the other way (data.table computes it in long double)
        long = np.concatenate([10.0 ** rng.uniform(-300, 300, 5000) * rng.choice([-1, 1], 5000),
                               rng.uniform(0, 1, 5000), rng.uniform(45, 48, 3000), rng.uniform(5, 11, 3000),
                               np.exp(rng.uniform(0, 25, 5000)), [1 / 3, 2 / 3]])
        values = np.concatenate([short, long])
        numbers = self.root / "numbers.csv"
        _hex_frame(values).write_csv(numbers)
        area = self.root / "area.csv"
        area.write_text(SYNTHETIC_AREAS["WeightMap.csv"], encoding="utf-8")
        out = self.root / "r"
        process = subprocess.run([str(part) for part in (rscript(), PARITY_DIR / "dump_r_fwrite.R", numbers, area, out)],
                                 capture_output=True, text=True, env=r_environment())
        self.assertEqual(process.returncode, 0, process.stderr[-3000:])
        r_texts = (out / "numbers_fwrite.csv").read_text(encoding="utf-8").splitlines()[1:]
        ours = [fwrite_number(value) for value in values]
        different = [(value, mine, theirs) for value, mine, theirs in zip(short, ours, r_texts) if mine != theirs]
        self.check_equal(f"doubles of at most 15 significant digits written differently from fwrite (of "
                         f"{len(short):,})", different[:5], [])
        pairs = list(zip(long, ours[len(short):], r_texts[len(short):]))
        far = [(value, mine, theirs) for value, mine, theirs in pairs
               if abs(float(mine) - float(theirs)) > 1e-14 * abs(value)]
        self.check_equal(f"other doubles more than one unit of the 15th digit from fwrite (of {len(long):,})",
                         far[:5], [])
        same = sum(mine == theirs for _, mine, theirs in pairs)
        self.check_true("other doubles written exactly as fwrite (information)", same >= 0.9 * len(long),
                        f"{same:,} of {len(long):,}")
        r_area = (out / "area_fwrite.csv").read_text(encoding="utf-8").splitlines()[1:]
        table = pd.read_csv(area, dtype=str, keep_default_na=False)
        ours = [f"{weight},{profile}" for weight, profile in zip(r_column(table["WEIGHT"]), r_column(table["PROFILE"]))]
        self.check_equal("WEIGHT and PROFILE of a map with numbers, empty and NA values", ours, r_area)
        self.check_equal("200000 as in the gas leak ELT of Zurich of the R reference (scipen 20)",
                         fwrite_number(200000.0), "200000")
        self.check_equal("WEIGHT of target tags and empty: texts, empty written \"\"",
                         r_column(["_EDU_0.00625_TRA_0.006", "", "_TRA_0.0041"]), ["_EDU_0.00625_TRA_0.006", '""',
                                                                                   "_TRA_0.0041"])
        self.check_equal("WEIGHT all empty: a logical column, empty fields", r_column(["", "NA", ""]), ["", "", ""])

    def r_elt(self, settings, area_folder, exposure_case):
        """A run of the R tool without interface (run_elt.R) on the frozen exposure of an ELT case: its ELT files."""
        out = self.root / f"r_{len(list(self.root.iterdir()))}"
        params = r_parameters_file(out, settings, elt_cases.r_exposure_folder(exposure_case), area_folder)
        process = subprocess.run([str(rscript()), str(R_TOOL_DIR / "run_elt.R"), str(params)], capture_output=True,
                                 text=True, env=r_environment())
        self.assertEqual(process.returncode, 0, process.stderr[-3000:])
        folder = next((out / "r_output").glob("*/ELT/ELT_Central"))
        return {path.name: path for path in folder.glob("*.csv")}

    def test_runs_like_r(self):
        """[ELT-005] ELT runs of synthetic areas give R's ELT files; the run is the same with 1 or 4 processes

        Purpose: the step as an entity runs it (python main.py <inputs> <outputs> elt): the assembly of the rows
            (15 digits, duplicates, order, NIV of the largest charge, weights), the box areas gridded as R, a map
            with a point given twice refused before any calculation, the name and format of the files, run_info.json for the YELT run, and
            the same ELT whatever the number of processes (the sums are done in the same order).
        Source: runs of the R tool without interface (R 3.5.2, run_elt.R) on the exposure RData of ELT-01
            (Terrorism) and ELT-02 (gas leak, the RData of industrial site failure too) with the synthetic areas
            near Geneva (a box, a box reduced to one point, a map of 13 points: Terrorism and gas leak; the
            two boxes: industrial site failure); the tool: tc.run.orchestration.run on its import run of the same import case.
        Expected: the same ELT files as R (names, columns, rows, every value within the tolerance); the map with
            its first point written again: exit 1 with CHK-AREA-DUPLICATE in Terrorism and gas leak (R draws the
            point twice, or stops under 12 points); run_info.json outputs.areas names each file, its loss columns in the order of the file
            and the largest charge; the ELT files of 1 and 4 processes identical to the byte; CHK-ELT-GRID on the
            box areas but in industrial; a grid point missing one charge stops the assembly (IncompleteEltError).
        """
        self.require_r()
        self.require_reference()
        synthetic = write_synthetic_areas(self.root / "areas", ("SmallBox", "PointBox", "WeightMap"))
        boxes = write_synthetic_areas(self.root / "boxes", ("SmallBox", "PointBox"))
        cases = [("Terrorism", elt_cases.r_settings("ELT-01"), "ELT-01", synthetic),
                 ("gas leak", elt_cases.r_settings("ELT-02"), "ELT-02", synthetic),
                 ("industrial", elt_cases.r_settings("ELT-03"), "ELT-03", boxes)]
        compared = 0
        for label, settings, case, synthetic in cases:
            r_files = self.r_elt(settings, synthetic, case)
            import_run = elt_cases.python_import(elt_cases.import_case_of(case))
            values = elt_cases.elt_values(settings, import_run, synthetic, threads=1)
            code, run_dir, info, checks = elt_cases.run_elt(values, self.root / label.replace(" ", "_"), "one")
            self.check_equal(f"{label}: exit code", code, 0)
            ours = {path.name: path for path in (run_dir / "elt").glob("*.csv")}
            self.check_equal(f"{label}: ELT files", sorted(ours), sorted(r_files))
            for name in sorted(ours):
                result = elt_cases.compare_elt(ours[name], r_files[name])
                self.check_equal(f"{label} {name}: columns, rows", (result["columns"], result["rows"][0]),
                                 (True, result["rows"][1]))
                self.check_equal(f"{label} {name}: values beyond the tolerance", result["beyond"], [])
                compared += result["values"]
            areas = info["outputs"]["areas"]
            for name, entry in areas.items():
                header = elt_cases.read_elt(run_dir / entry["file"])[0]
                self.check_equal(f"{label} {name}: run_info lobs = loss columns of the file, in its order",
                                 entry["lobs"], [column for column in header if column not in
                                                 ("LAT", "LON", "TNT", "WEIGHT", "PROFILE", "NIV_AXA", "NIV_200",
                                                  "NIV_1000")])
                self.check_equal(f"{label} {name}: run_info largest charge", entry["largest_tnt"],
                                 max(float(row[2]) for row in elt_cases.read_elt(run_dir / entry["file"])[1]))
            if label != "industrial":
                twin = write_synthetic_areas(self.root / f"twin_{label.replace(' ', '_')}", ("WeightMap",))
                (twin / "WeightMap.csv").write_text(SYNTHETIC_AREAS["WeightMap.csv"] + TWIN_ROW, encoding="utf-8")
                code, _, _, twin_checks = elt_cases.run_elt(elt_cases.elt_values(settings, import_run, twin, threads=1),
                                                            self.root / "twin", label.replace(" ", "_"))
                self.check_equal(f"{label}: map with a point twice: exit code, checks",
                                 (code, sorted({(row["code"], row["severity"]) for row in twin_checks
                                                if row["code"].startswith("CHK-AREA")})),
                                 (1, [("CHK-AREA-DUPLICATE", "ERROR")]))
            grid_warnings = sorted(row["file"] for row in checks if row["code"] == "CHK-ELT-GRID")
            self.check_equal(f"{label}: CHK-ELT-GRID", grid_warnings, [] if label == "industrial" else ["SmallBox.csv"])
            if label == "Terrorism":
                values = elt_cases.elt_values(settings, import_run, synthetic, threads=4)
                code, run_dir_4, _, _ = elt_cases.run_elt(values, self.root / "four", "four")
                same = [filecmp.cmp(run_dir / "elt" / name, run_dir_4 / "elt" / name, shallow=False) for name in ours]
                self.check_true("1 and 4 processes: identical ELT files", code == 0 and all(same), str(same))
        self.check_true("values compared with R", compared > 10_000, f"{compared:,}")

        # a missing row stops the assembly
        key = pd.Series(["a", "a", "b"])
        with self.assertRaises(IncompleteEltError):
            check_complete("test", key, pd.Series([0.0, 50.0, 0.0]), (50.0, 0.0))
        check_complete("test", pd.Series(["a", "a", "b", "b"]), pd.Series([0.0, 50.0, 0.0, 50.0]), (50.0, 0.0))
        self.check_true("a point without one of its charges: IncompleteEltError", True)
