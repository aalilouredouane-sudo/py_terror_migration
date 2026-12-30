"""Grid points of the areas, the area widened by the impact radius, and the sites exposed to each area, as R.

R equivalent: elt/2 - vulnerability_property.R lines 956-1097 (no AoC), with gridSpatial of
start/0 - functions_vulnerability.R lines 149-166 (package raster 3.0.12):

    point map   (4 columns: V1, lon, lat, PROFILE, WEIGHT) the points of the file are the grid points, in the order of
                the file; the area is the box of their minimum and maximum latitude and longitude
    box         (LAT, LON, rows min and max) R counts the grid points from the sides of the box, measured with
                earth.dist called with the latitude and the longitude swapped (R tool KNOWN_ISSUES ELT-06, reproduced
                with the warning CHK-ELT-GRID):
                    dist_y = earth.dist(LAT1, LON1, LAT2, LON1), dist_x = earth.dist(LAT2, LON1, LAT2, LON2)
                    points = ceiling(dist_x / grid resolution) * ceiling(dist_y / grid resolution)
                then grids the box with raster: cell side sp = sqrt(width * height in degrees / points), columns =
                round(width / sp), rows = round(height / sp), the box stretched east and south to whole cells, the
                points at the centres of the cells, row by row from the north-west
    site        industrial site failure (every box), or a box reduced to one point (any peril): the box is reduced to
                its centre, then widened to a square of the industrial site surface (south-west corner at half the
                surface south and west of the centre), whose points are counted with dist.approx and the industrial
                grid resolution, then gridded as a box

    widened     the area widened by the impact radius (7,000 m Terrorism, 5,000 m gas leak, 15,000 m industrial):
                latAtDistance south of the minimum latitude and north of the maximum one; longAtDistance west of the
                minimum longitude and east of the maximum one, both at the MINIMUM latitude of the area (R)
    exposed     the sites strictly inside the widened area (R sitesExposition, line 1067); a site without
                coordinates is in no area

Check at every run, on all sites (migration plan, section 3.2): a site outside the widened area that a charge could
still reach (its distance to the nearest grid point below the search radius of the largest charge) would be left out
by R; such sites are counted with their NIV (warning CHK-ELT-REACH). The widening (5 to 15 km) is far larger than the
damage curves (a few hundred metres for Terrorism), so none is expected.
"""

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd
import polars as pl
from scipy.spatial import cKDTree

from tc.common.logs import get_logger
from tc.vulnerability.geodesy import dist_approx, earth_dist, lat_at_distance, long_at_distance

logger = get_logger("elt")

MAP, BOX, SITE = "map", "box", "site"


@dataclass
class AreaGrid:
    """The grid of one area.

    points: LAT, LON (floats) of the grid points in R's order; a point map also has PROFILE and WEIGHT (texts as
        written in the file);
    corners: (LAT1, LAT2, LON1, LON2) of the area as R keeps it (AREA_extend): the box, the square of a site, or the
        minimum and maximum of a map;
    widened: (lat_min, lat_max, lon_min, lon_max) of the area widened by the impact radius;
    asked: number of grid points asked (R sto_location_trials of the area);
    swapped_sides: (dist_x, dist_y) in metres as R measures them (box areas), with true_sides as they are.
    """
    name: str
    layout: str
    points: pd.DataFrame
    corners: tuple
    widened: tuple
    asked: int
    swapped_sides: tuple = None
    true_sides: tuple = None


def raster_points(lat1, lat2, lon1, lon2, asked):
    """R gridSpatial: (LAT, LON) arrays of the centres of the raster cells of the box, row by row from the
    north-west (raster(extent(lon1, lon2, lat1, lat2), res = sp); coordinates(r))."""
    xmin, xmax, ymin, ymax = float(lon1), float(lon2), float(lat1), float(lat2)
    sp = math.sqrt((xmax - xmin) * (ymax - ymin)) / math.sqrt(asked)
    # res<- of raster (BasicRaster): whole numbers of cells, the box stretched east and south
    ncols = max(1, _r_round((xmax - xmin) / sp))
    nrows = max(1, _r_round((ymax - ymin) / sp))
    xmax = xmin + ncols * sp
    ymin = ymax - nrows * sp
    # .doXYFromCell (raster C++): (col + 0.5) / (ncols / width) + xmin, ymax - (row + 0.5) / (nrows / height)
    xres_inv = ncols / (xmax - xmin)
    yres_inv = nrows / (ymax - ymin)
    cell = np.arange(ncols * nrows)
    row, col = cell // ncols, cell % ncols
    lon = (col + 0.5) / xres_inv + xmin
    lat = ymax - (row + 0.5) / yres_inv
    return lat, lon


def _r_round(x):
    """R round(x) of a positive number: half to even."""
    return int(round(x))


def widened_box(lat1, lat2, lon1, lon2, radius):
    """R laminC, lamaxC, lominC, lomaxC (lines 989-992 for a map, 1037-1040 for a box)."""
    return (float(lat_at_distance(lat1, lon1, lon1, radius, 1)), float(lat_at_distance(lat2, lon1, lon1, radius, -1)),
            float(long_at_distance(lat1, lon1, lat1, radius, 1)), float(long_at_distance(lat1, lon2, lat1, radius, -1)))


def area_grid(area, impact_radius, grid_resolution, site_surface, site_resolution, industrial):
    """The AreaGrid of an area of tc.inputs.areas (Area), as R (module docstring)."""
    if area.layout == "map":
        points = area.points
        lat1, lat2 = float(points["LAT"].min()), float(points["LAT"].max())
        lon1, lon2 = float(points["LON"].min()), float(points["LON"].max())
        grid = points[["LAT", "LON", "PROFILE", "WEIGHT"]].reset_index(drop=True)
        return AreaGrid(area.name, MAP, grid, (lat1, lat2, lon1, lon2),
                        widened_box(lat1, lat2, lon1, lon2, impact_radius), len(points))

    lat1, lat2 = (float(value) for value in area.points["LAT"])
    lon1, lon2 = (float(value) for value in area.points["LON"])
    # R lines 1000-1001: earth.dist(long1, lat1, long2, lat2) called with the latitudes first (ELT-06)
    dist_y = float(earth_dist(lat1, lon1, lat2, lon1))
    dist_x = float(earth_dist(lat2, lon1, lat2, lon2))
    if industrial or (dist_y == 0 and dist_x == 0):
        if dist_y != 0 or dist_x != 0:
            lat1 = lat2 = (lat1 + lat2) / 2
            lon1 = lon2 = (lon1 + lon2) / 2
        south = float(lat_at_distance(lat1, lon1, lon1, site_surface / 2, 1))
        north = float(lat_at_distance(south, lon1, lon1, site_surface, -1))
        west = float(long_at_distance(south, lon1, south, site_surface / 2, 1))
        east = float(long_at_distance(south, west, south, site_surface, -1))
        dist_y = float(dist_approx(west, south, east, south))
        dist_x = float(dist_approx(west, south, west, north))
        asked = math.ceil(dist_x / site_resolution) * math.ceil(dist_y / site_resolution)
        lat1, lat2, lon1, lon2 = south, north, west, east
        layout, swapped, true_sides = SITE, None, None
    else:
        asked = math.ceil(dist_x / grid_resolution) * math.ceil(dist_y / grid_resolution)
        layout, swapped = BOX, (dist_x, dist_y)
        true_sides = (float(earth_dist(lon1, lat2, lon2, lat2)), float(earth_dist(lon1, lat1, lon1, lat2)))
    lat, lon = raster_points(lat1, lat2, lon1, lon2, asked)
    grid = pd.DataFrame({"LAT": lat, "LON": lon})
    return AreaGrid(area.name, layout, grid, (lat1, lat2, lon1, lon2),
                    widened_box(lat1, lat2, lon1, lon2, impact_radius), asked, swapped, true_sides)


def area_grids(areas, constants, settings_values, log):
    """{area name: AreaGrid} of the areas (dict of tc.inputs.areas.Area), in the order of the names (R list.files).

    settings_values: (grid resolution, industrial site surface, industrial grid resolution)."""
    grid_resolution, site_surface, site_resolution = settings_values
    industrial = constants.peril == "Industrial site failure"
    grids = {}
    for name in sorted(areas, key=_r_file_order):
        grid = area_grid(areas[name], constants.impact_radius, grid_resolution, site_surface, site_resolution,
                         industrial)
        grids[name] = grid
        if grid.layout == BOX:
            dist_x, dist_y = grid.swapped_sides
            true_x, true_y = grid.true_sides
            right = math.ceil(true_x / grid_resolution) * math.ceil(true_y / grid_resolution)
            log.warning("CHK-ELT-GRID", f"box area {name}: as R, its sides are measured with the latitude and the "
                        f"longitude swapped (R tool KNOWN_ISSUES ELT-06): {grid.asked:,} grid points asked from "
                        f"sides of {dist_x:,.0f} x {dist_y:,.0f} m instead of {right:,} from its true sides of "
                        f"{true_x:,.0f} x {true_y:,.0f} m (grid {grid_resolution:g} m)", f"{name}.csv",
                        hint="give the area as a map of points (V1, lon, lat, PROFILE, WEIGHT) to choose its points; "
                             "reproduced during the migration, fixed after it")
        logger.info(f"Area {name}: {grid.layout}, {len(grid.points):,} grid points")
    return grids


def _r_file_order(name):
    """R list.files order of the area files (alphabetical, C locale on file names as macOS and Windows sort them
    without case)."""
    return name.lower(), name


def exposed_sites(sites, widened):
    """R sitesExposition: the rows of sites strictly inside the widened area (missing coordinates: none)."""
    lat_min, lat_max, lon_min, lon_max = widened
    return sites.filter((pl.col("Latitude") > lat_min) & (pl.col("Latitude") < lat_max)
                        & (pl.col("Longitude") > lon_min) & (pl.col("Longitude") < lon_max))


def unreached_sites(sites, grid, reach):
    """Sites outside the widened area whose distance (dist.approx index) to the nearest grid point is below reach
    (the search radius of the largest charge): R leaves them out although a charge could damage them. Returns
    them (polars)."""
    lat_min, lat_max, lon_min, lon_max = grid.widened
    outside = sites.filter(pl.col("Latitude").is_not_null() & pl.col("Longitude").is_not_null()
                           & ~((pl.col("Latitude") > lat_min) & (pl.col("Latitude") < lat_max)
                               & (pl.col("Longitude") > lon_min) & (pl.col("Longitude") < lon_max)))
    if not outside.height or not len(grid.points):
        return outside.head(0)
    lat = grid.points["LAT"].to_numpy(dtype=float)
    lon = grid.points["LON"].to_numpy(dtype=float)
    # first a box around the grid points (one degree of latitude is 111 km, of longitude 111 km x cos(latitude))
    margin_lat = reach / 100_000 * 1.2
    margin_lon = margin_lat / max(math.cos(math.radians(max(abs(lat.min()), abs(lat.max())))), 1e-6)
    near = outside.filter((pl.col("Latitude") > lat.min() - margin_lat) & (pl.col("Latitude") < lat.max() + margin_lat)
                          & (pl.col("Longitude") > lon.min() - margin_lon)
                          & (pl.col("Longitude") < lon.max() + margin_lon))
    if not near.height:
        return near
    scale = math.cos(math.radians(float(np.mean(lat))))
    tree = cKDTree(np.column_stack([lat, lon * scale]))
    site_lat = near["Latitude"].to_numpy()
    site_lon = near["Longitude"].to_numpy()
    _, nearest = tree.query(np.column_stack([site_lat, site_lon * scale]), k=min(8, len(lat)))
    nearest = np.atleast_2d(nearest.T).T if nearest.ndim == 1 else nearest
    distance = dist_approx(lon[nearest], lat[nearest], site_lon[:, None], site_lat[:, None]).min(axis=1)
    return near.filter(pl.Series(distance < reach))
