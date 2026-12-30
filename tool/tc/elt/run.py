"""Step of the ELT run: python main.py <inputs> <outputs> elt.

R equivalent: run_elt.R of the R tool without interface (elt/2 - retreatement_elt_first.R, elt/2 - advance_inputs.R,
elt/2 - vulnerability_property.R), whose ELT/ELT_Central/ becomes the folder elt/ of the run:

    exposure   the exposure/ of the import run, prepared as R (tc/elt/exposure.py)
    grids      the grid points of each area and the area widened by the impact radius (tc/elt/grid.py)
    events     for each area, the sites exposed to it, then the NIV and the net losses of every grid point and charge
               (tc/elt/losses.py), in parallel processes (Processor cores of parameters.xlsx)
    ELT        one CSV per area in elt/, as R writes it (tc/elt/table.py); run_info.json lists them in outputs.areas
               ({area: {file, lobs, largest_tnt}}), read by the YELT run

The vulnerability (charges and damage curves) and the areas were read and checked before the step
(tc/inputs/run_inputs.py).

Checks of the step (warnings, the run goes on):
    CHK-ELT-GRID      a box area is gridded as R from sides measured with the latitude and longitude swapped (ELT-06)
    CHK-ELT-NO-SITE   no site is exposed to an area: its ELT has zero losses (as R)
    CHK-ELT-REACH     sites outside the widened area that a charge could reach (left out, as R)
"""

import time

from tc.common.layout import ELT_DIR
from tc.common.logs import get_logger
from tc.elt.exposure import elt_exposure
from tc.elt.grid import area_grids, exposed_sites, unreached_sites
from tc.elt.losses import EventEngine, area_exposure, cores
from tc.elt.table import elt_file_name, elt_table, write_elt
from tc.inputs.parameters import ELT_SHEET, GENERAL_SHEET

logger = get_logger("elt")

EXIT_DONE = 0
# R run_elt.R lines 99-101: Terrorism always uses the Shiny defaults for an area reduced to one point
DEFAULT_SITE_SURFACE, DEFAULT_SITE_RESOLUTION = 200.0, 40.0


def run_elt(settings, run_dir, log, mapping_done=False):
    """The ELT step (see the module docstring); returns the exit code."""
    started = time.perf_counter()
    data = settings.files
    vulnerability = data["vulnerability"]
    constants = vulnerability.constants
    terrorism = settings.peril == "Terrorism"
    exposure = elt_exposure(settings.get(ELT_SHEET, "import_run"), settings.peril, settings.referentials, log)
    surface = settings.get(ELT_SHEET, "industrial_site_surface") or DEFAULT_SITE_SURFACE
    resolution = settings.get(ELT_SHEET, "industrial_grid_resolution") or DEFAULT_SITE_RESOLUTION
    grids = area_grids(data["areas"], constants, (settings.get(ELT_SHEET, "area_grid_resolution"), surface,
                                                  resolution), log)
    folder = run_dir / ELT_DIR
    folder.mkdir(parents=True, exist_ok=True)
    reach = max(vulnerability.radius.values())
    entity, currency = settings.get(GENERAL_SHEET, "entity"), settings.get(GENERAL_SHEET, "currency")
    outputs = settings.outputs.setdefault("areas", {})
    processes = cores(settings.get(ELT_SHEET, "threads"))
    logger.info(f"ELT of {len(grids)} area(s), {len(constants.charges)} charges per point, {processes} processes")
    with EventEngine(processes, folder=run_dir) as engine:
        for name, grid in grids.items():
            area_started = time.perf_counter()
            sites = exposed_sites(exposure.sites, grid.widened)
            _check_reach(name, exposure.sites, grid, reach, log)
            if not sites.height:
                log.warning("CHK-ELT-NO-SITE", f"no site of the exposure is within {constants.impact_radius:,.0f} m "
                            f"of the area {name}: its ELT has zero losses (as R)", f"{name}.csv",
                            hint="check the coordinates of the area (latitude, longitude in decimal degrees)")
            area = area_exposure(name, sites, exposure.tables, exposure.loss_columns)
            events = engine.area_events(area, grid.points["LAT"], grid.points["LON"], constants.charges,
                                        vulnerability, len(exposure.loss_columns), terrorism)
            table = elt_table(grid, events, constants.charges, exposure.loss_columns, constants.peril)
            file = elt_file_name(entity, settings.peril, currency, name)
            write_elt(table, folder / file)
            lobs = [column for column in table.columns if column in set(exposure.loss_columns)]
            outputs[name] = {"file": f"{ELT_DIR}/{file}", "lobs": lobs, "largest_tnt": float(constants.charges[0])}
            logger.info(f"ELT {name}: {sites.height:,} sites exposed, {len(grid.points):,} points, {len(table):,} rows "
                        f"({time.perf_counter() - area_started:,.1f} s)")
    logger.info(f"ELT complete in {time.perf_counter() - started:,.1f} s: {folder}")
    return EXIT_DONE


def _check_reach(name, sites, grid, reach, log):
    """CHK-ELT-REACH: sites left out of the area that the largest charge could reach (tc/elt/grid.py)."""
    unreached = unreached_sites(sites, grid, reach)
    if unreached.height:
        niv = float(unreached["NIV"].fill_null(0.0).sum())
        shown = ", ".join(f"{value:.0f}" for value in unreached["Id"].head(5).to_list())
        log.warning("CHK-ELT-REACH", f"{unreached.height:,} sites (NIV {niv:,.0f}, ids {shown}...) are outside the area "
                    f"{name} widened by the impact radius, but within {reach:,.0f} m of a grid point: as R, they are "
                    f"left out of its ELT", f"{name}.csv",
                    hint="reproduced during the migration (R widens the longitudes at the minimum latitude of the "
                         "area); report it to the model owner")
