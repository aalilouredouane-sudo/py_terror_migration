"""Losses of the events of an area: for each grid point and TNT charge, the net loss of every segment x STEC LoB and the
NIV around the point, as R.

R equivalent: elt/2 - vulnerability_property.R lines 1160-1187 (the exposure of the area) and stochLossCalculation of
start/0 - functions_vulnerability.R lines 252-420 with computeExpo, computeLoss, get_net_loss_by_LOB,
get_net_loss_by_SITE, get_NL1, get_NL2. One event = one grid point and one charge above 0 (R: one simulation SIM of a
batch, one element of Stoch_loss_tables); the charge 0 and an area without exposed site have zero losses and NIV.

    area exposure  the sites exposed to the area (tc/elt/grid.py), the tables restricted to them; each site row becomes
                   three coverage rows B (1), C (2), I (3) with its value (missing: 0) and the NIV of the site row,
                   sorted by ContractId, SiteId, Coverage (R line 1182)
    search box     the sites strictly inside the box of the search radius of the charge around the point
                   (tc.vulnerability.geodesy.search_box), at the distance index DISTANCE = dist.approx (floor + 1)
    NIV            NIV_AXA, NIV_200, NIV_1000: the sum, over the sites at DISTANCE <= AXA NIV distance, 200, 1000 m,
                   of the NIV of the first row of each site (R computeExpo, NIV[1] by SiteId); Terrorism: over the
                   sites of the search box; Conflagration: over the sites damaged by the charge only (R calls
                   computeExpo after the damage ratio for Conflagration, before it for Terrorism)
    damage         the damage ratio of each site from the curve of its structure type (tc.vulnerability.curves.
                   damage_ratios); the sites without ratio are left out of the event
    losses         ground-up loss = value x damage ratio for each coverage; the financial conditions of R get_NL2
                   (tc.exposure.niv.contract_net_loss, the same engine as the NIV, with the event as key) give the
                   net loss of each contract; it is shared among the coverage rows of the contract in the event in
                   proportion to their ground-up loss (get_net_loss_by_SITE: ContractFrac by ContractId among the
                   damaged rows of the event only), then summed by SEGMENT and STEC_LOB (get_net_loss_by_LOB)

The events are independent: they are computed by chunks of points and charge, in parallel processes (Windows and
macOS start them the same way, "spawn"). Each process computes with one polars thread, so that the sums are done in
the order of the rows whatever the number of processes and the chunks: the ELT is the same with 1 or 16 cores.
"""

import math
import os
import pickle
import tempfile
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from multiprocessing import get_context
from pathlib import Path

import numpy as np
import polars as pl
from scipy.spatial import cKDTree

from tc.common.logs import get_logger
from tc.exposure.niv import contract_net_loss
from tc.vulnerability.curves import damage_ratios
from tc.vulnerability.geodesy import dist_approx, search_box

logger = get_logger("elt")

VALUES = (("BValue", 1), ("CValue", 2), ("IValue", 3))
NIV_COLUMNS = ("NIV_AXA", "NIV_200", "NIV_1000")
CONDITION_TABLES = ("LAYER", "LAYER_CONSTRAINT", "LAYER_FAC", "SITE_CONSTRAINT", "SITE_FAC")
PAIRS_PER_CHUNK = 1_500_000         # (point, site row) pairs computed at once by a process (memory)
POINTS_PER_CHUNK = 64               # at most, so that the work is shared among the processes


@dataclass
class AreaExposure:
    """R PTF2 of an area: one entry per site row in R's order (ContractId, Id), and the conditions restricted to them.

    rows: polars DataFrame with Latitude, Longitude, STRUCTURE_NAME, NIV, SiteId, ContractId, BValue, CValue, IValue,
        loss (index of its SEGMENT_STEC_LOB in the loss columns), site (index of its SiteId among the unique ids);
    conditions: {table: polars DataFrame} of CONDITION_TABLES.
    """
    name: str
    rows: pl.DataFrame
    conditions: dict


def area_exposure(name, sites, tables, loss_columns):
    """The AreaExposure of the sites exposed to an area (R lines 1160-1182: restrict_exposure with_Id = TRUE, then
    the melt sorted by ContractId, SiteId, Coverage)."""
    site_ids = sites["Id"].unique().implode()
    contract_ids = sites["ContractId"].unique().implode()
    layers = tables["LAYER"].filter(pl.col("ContractId").is_in(contract_ids, nulls_equal=True))
    layer_ids = layers["Id"].unique().implode()
    conditions = {
        "LAYER": layers,
        "LAYER_CONSTRAINT": tables["LAYER_CONSTRAINT"].filter(pl.col("LayerId").is_in(layer_ids, nulls_equal=True)),
        "LAYER_FAC": tables["LAYER_FAC"].filter(pl.col("LayerId").is_in(layer_ids, nulls_equal=True)),
        "SITE_CONSTRAINT": tables["SITE_CONSTRAINT"].filter(pl.col("SiteId").is_in(site_ids, nulls_equal=True)),
        "SITE_FAC": tables["SITE_FAC"].filter(pl.col("SiteId").is_in(site_ids, nulls_equal=True)),
    }
    index = {name: position for position, name in enumerate(loss_columns)}
    rows = (sites.sort(["ContractId", "Id"], nulls_last=False, maintain_order=True)
            .select("Latitude", "Longitude", "STRUCTURE_NAME", "NIV", pl.col("Id").alias("SiteId"), "ContractId",
                    "BValue", "CValue", "IValue",
                    loss=pl.concat_str([pl.col("SEGMENT").fill_null("NA"), pl.col("STEC_LOB").fill_null("NA")],
                                       separator="_").replace_strict(index, return_dtype=pl.Int64)))
    rows = rows.with_columns(site=pl.col("SiteId").rank("dense").cast(pl.Int64).fill_null(0))
    return AreaExposure(name, rows, conditions)


# ------------------------------------------------------------------------------------------------ one chunk

class _Area:
    """An AreaExposure ready for the events (numpy arrays and the spatial index), cached in each process."""

    def __init__(self, exposure):
        rows = exposure.rows
        self.lat = rows["Latitude"].to_numpy().astype(float)
        self.lon = rows["Longitude"].to_numpy().astype(float)
        self.structure = np.asarray(rows["STRUCTURE_NAME"].to_list(), dtype=object)
        self.niv = rows["NIV"].fill_null(np.nan).to_numpy().astype(float)
        self.site = rows["site"].to_numpy()
        self.site_id = rows["SiteId"]
        self.contract_id = rows["ContractId"]
        self.values = np.column_stack([rows[column].fill_null(0.0).to_numpy().astype(float) for column, _ in VALUES])
        self.loss = rows["loss"].to_numpy()
        self.conditions = exposure.conditions
        self.scale = math.cos(math.radians(float(np.mean(self.lat)))) if len(self.lat) else 1.0
        self.tree = cKDTree(np.column_stack([self.lat, self.lon * self.scale])) if len(self.lat) else None


def _pairs(area, lat, lon, radius):
    """(point, row, DISTANCE) of the site rows strictly inside the search box of each point (R lines 323-340)."""
    lat_min, lat_max, lon_min, lon_max = search_box(lat, lon, radius)
    reach = np.maximum(lat_max - lat, (lon_max - lon) * area.scale) * (1 + 1e-9) + 1e-12
    found = area.tree.query_ball_point(np.column_stack([lat, lon * area.scale]), reach, p=np.inf)
    counts = np.fromiter((len(rows) for rows in found), dtype=np.int64, count=len(found))
    point = np.repeat(np.arange(len(found)), counts)
    row = np.fromiter((r for rows in found for r in rows), dtype=np.int64, count=int(counts.sum()))
    inside = ((area.lat[row] > lat_min[point]) & (area.lat[row] < lat_max[point])
              & (area.lon[row] > lon_min[point]) & (area.lon[row] < lon_max[point]))
    point, row = point[inside], row[inside]
    order = np.lexsort((row, point))                      # R order: rows of PTF2 within each point
    point, row = point[order], row[order]
    distance = dist_approx(lon[point], lat[point], area.lon[row], area.lat[row])
    return point, row, distance


def _niv_sums(area, point, row, distance, limit, n_points):
    """R computeExpo: per point, sum over the sites at DISTANCE <= limit of the NIV of their first row."""
    near = distance <= limit
    point, row = point[near], row[near]
    if not point.size:
        return np.zeros(n_points)
    site = area.site[row]
    order = np.lexsort((row, site, point))
    point, row, site = point[order], row[order], site[order]
    first = np.ones(point.size, dtype=bool)
    first[1:] = (point[1:] != point[:-1]) | (site[1:] != site[:-1])
    sums = np.zeros(n_points)
    np.add.at(sums, point[first], area.niv[row[first]])
    return sums


def chunk_losses(area, lat, lon, curves, radius, niv_distance, terrorism, n_losses):
    """NIV (n points x 3) and losses (n points x n_losses) of the events of one charge at the points (lat, lon)."""
    n_points = len(lat)
    niv = np.zeros((n_points, 3))
    losses = np.zeros((n_points, n_losses))
    if area.tree is None:
        return niv, losses
    point, row, distance = _pairs(area, lat, lon, radius)
    ratio, kept = damage_ratios(curves, area.structure[row], distance)
    if terrorism:
        expo = (point, row, distance)
    else:
        expo = (point[kept], row[kept], distance[kept])
    for column, limit in enumerate((niv_distance, 200, 1000)):
        niv[:, column] = _niv_sums(area, *expo, limit, n_points)
    point, row, ratio = point[kept], row[kept], ratio[kept]
    if not point.size:
        return niv, losses
    # coverage rows of the damaged sites, in R's order: point, row, coverage
    n = point.size
    coverages = pl.DataFrame({
        "EVENT": np.repeat(point, 3),
        "SiteId": area.site_id.gather(np.repeat(row, 3)),
        "ContractId": area.contract_id.gather(np.repeat(row, 3)),
        "Coverage": np.tile(np.array([code for _, code in VALUES], dtype=np.int64), n),
        "LOSS_FGU": (area.values[row] * ratio[:, None]).reshape(-1),
        "loss": np.repeat(area.loss[row], 3),
    })
    by_lob = event_losses(area.conditions, coverages)
    losses[by_lob["EVENT"].to_numpy(), by_lob["loss"].to_numpy()] = by_lob["NIV_SITE"].to_numpy()
    return niv, losses


def event_losses(conditions, coverages):
    """R get_net_loss_by_LOB of each event: the net losses (EVENT, loss, NIV_SITE) by loss column.

    coverages: the coverage rows of the damaged sites, EVENT, SiteId, ContractId, Coverage, LOSS_FGU, loss (index of
    the loss column), in R's order within each event; conditions: the tables of the area (CONDITION_TABLES)."""
    # R: NL := sum(NL) by ContractId on the rows of the layers, then a merge by ContractId (a layer written twice
    # gives two rows, each with the total: the loss is counted twice, KNOWN_ISSUES IMP-28)
    net = contract_net_loss(conditions, coverages, event="EVENT")
    net = net.select("EVENT", "ContractId", NL=pl.col("NL").sum().over(["EVENT", "ContractId"]))
    shared = coverages.with_columns(
        ContractFrac=pl.col("LOSS_FGU") / pl.col("LOSS_FGU").sum().over(["EVENT", "ContractId"]))
    shared = shared.join(net, on=["EVENT", "ContractId"], how="left", nulls_equal=True, maintain_order="left")
    shared = shared.select("EVENT", "loss",
                           NIV_SITE=(pl.col("NL") * pl.col("ContractFrac")).fill_nan(None).fill_null(0.0))
    return shared.group_by(["EVENT", "loss"], maintain_order=True).agg(pl.col("NIV_SITE").sum())


# ------------------------------------------------------------------------------------------------ processes

_CACHE = {}


def _load_area(path):
    """The _Area of a file written by the run (one per process, the last one kept)."""
    if path not in _CACHE:
        _CACHE.clear()
        with open(path, "rb") as handle:
            _CACHE[path] = _Area(pickle.load(handle))
    return _CACHE[path]


def _task(path, lat, lon, curves, radius, niv_distance, terrorism, n_losses):
    return chunk_losses(_load_area(path), lat, lon, curves, radius, niv_distance, terrorism, n_losses)


def cores(threads):
    """Processes of the ELT: threads of parameters.xlsx, 0 = all cores but 2 (as R), at least 1."""
    return max(1, int(threads)) if threads else max(1, (os.cpu_count() or 1) - 2)


class EventEngine:
    """The processes that compute the events of the areas of a run (with ... as engine: ...)."""

    def __init__(self, processes, folder=None):
        self.processes = processes
        self._tmp = tempfile.TemporaryDirectory(prefix="tc_elt_", dir=folder)
        self._env = os.environ.get("POLARS_MAX_THREADS")
        os.environ["POLARS_MAX_THREADS"] = "1"           # read by the processes at their start
        self._pool = ProcessPoolExecutor(max_workers=processes, mp_context=get_context("spawn"))

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        self._pool.shutdown(wait=True, cancel_futures=True)
        if self._env is None:
            os.environ.pop("POLARS_MAX_THREADS", None)
        else:
            os.environ["POLARS_MAX_THREADS"] = self._env
        self._tmp.cleanup()

    def area_events(self, exposure, lat, lon, charges, vulnerability, n_losses, terrorism):
        """{charge: (NIV n points x 3, losses n points x n_losses)} of the points (lat, lon) of an area."""
        lat, lon = np.asarray(lat, dtype=float), np.asarray(lon, dtype=float)
        results = {charge: (np.zeros((len(lat), 3)), np.zeros((len(lat), n_losses))) for charge in charges}
        if not exposure.rows.height or not len(lat):
            return results
        path = str(Path(self._tmp.name) / f"area_{abs(hash(exposure.name))}_{len(os.listdir(self._tmp.name))}.pkl")
        with open(path, "wb") as handle:
            pickle.dump(exposure, handle, protocol=pickle.HIGHEST_PROTOCOL)
        area = _Area(exposure)
        niv_distance = vulnerability.constants.niv_distance
        futures = []
        for charge in charges:
            if charge == 0:
                continue
            radius = vulnerability.radius[charge]
            for chunk in _chunks(area, lat, lon, radius):
                future = self._pool.submit(_task, path, lat[chunk], lon[chunk], vulnerability.curves[charge], radius,
                                           niv_distance, terrorism, n_losses)
                futures.append((charge, chunk, future))
        for charge, chunk, future in futures:
            niv, losses = future.result()
            results[charge][0][chunk] = niv
            results[charge][1][chunk] = losses
        os.remove(path)
        return results


def _chunks(area, lat, lon, radius):
    """Indices of the points of each chunk: at most POINTS_PER_CHUNK points and about PAIRS_PER_CHUNK pairs."""
    lat_min, lat_max, lon_min, lon_max = search_box(lat, lon, radius)
    reach = np.maximum(lat_max - lat, (lon_max - lon) * area.scale) * (1 + 1e-9) + 1e-12
    counts = area.tree.query_ball_point(np.column_stack([lat, lon * area.scale]), reach, p=np.inf,
                                        return_length=True)
    chunks, current, pairs = [], [], 0
    for index, count in enumerate(counts):
        if current and (len(current) >= POINTS_PER_CHUNK or pairs + count > PAIRS_PER_CHUNK):
            chunks.append(np.array(current))
            current, pairs = [], 0
        current.append(index)
        pairs += int(count)
    if current:
        chunks.append(np.array(current))
    return chunks
