"""Exposure of an ELT run: the exposure/ of the import run, prepared as R prepares the RData before the ELT.

R equivalent: elt/2 - retreatement_elt_first.R lines 1-68 and elt/2 - vulnerability_property.R lines 12-47, in this
order:

    geocoding       RESOLUTION and GEOCODING of the sites merged again from GEOCODE_RESOLUTION of the referentials on
                    GeocodeLevelTypeId (an inner merge, sorted by the level, as the import did it: a level missing
                    from the sheet drops the site, warning CHK-GEOCODE-LEVEL)
    structure       STRUCTURE_NAME of the sites again from STRUCTURE (GRM_TE_CF_STRUCTURE in Terrorism,
                    GRM_TE_CF_STRUCTURE_old in Conflagration), missing for an unknown StructureTypeId
    LoB             only the sites whose LoB (LobTypeId of the contract) is modelled: GRM_TE_CF_LOB TRUE in the LOB
                    sheet (R line 13: the 5th column); a LoB missing from the sheet drops the site
    multisite       a site of a multisite contract not split (MULTISITE TRUE) loses its coordinates: it is in no area
    geocoding       only the sites whose geocoding level is fit for the model (GEOCODING TRUE)
    tables          the other tables restricted to the contracts, layers and sites left (R restrict_exposure with
                    with_Id = TRUE): CONTRACT, LAYER, LAYER_CONSTRAINT, LAYER_FAC, SITE_CONSTRAINT (only the
                    PerilTypeId of the run: the peril, its parents and children), SITE_FAC; the constraints on
                    groups of sites are not used by R (KNOWN_ISSUES IMP-22, IMP-23) and not read
    loss columns    one loss column per SEGMENT x STEC_LOB of the sites left, named SEGMENT_STEC_LOB, every pair even
                    without site (R expand.grid of the unique values, in their order of appearance, SEGMENT first)

The import already did the merges on the same referentials: they change nothing unless referentials.xlsx was edited
between the import and the ELT, as in R (it reads CLYMENE_REFERENCE_TABLES again at the ELT).

Only the columns the ELT uses are read from the Parquet files.
"""

from dataclasses import dataclass, field
from pathlib import Path

import polars as pl

from tc.common.layout import EXPOSURE_DIR
from tc.common.logs import get_logger
from tc.exposure.mapping import _sheet
from tc.exposure.sites import r_match
from tc.inputs.perils import run_peril_ids

logger = get_logger("elt")

SITE_COLUMNS = ("GeocodeLevelTypeId", "Id", "ContractId", "StructureTypeId", "RiskCount", "BValue", "CValue", "IValue",
                "Latitude", "Longitude", "SEGMENT", "STEC_LOB", "MULTISITE", "LobTypeId", "NIV", "TIV")
TABLE_COLUMNS = {
    "CONTRACT": ("Id", "LobTypeId"),
    "LAYER": ("Id", "ContractId", "Share", "XsPoint", "LayerAmount"),
    "LAYER_CONSTRAINT": ("LayerId", "Deduct", "BcDeduct", "BDeduct", "CDeduct", "IDeduct",
                         "Limit", "BcLimit", "BLimit", "CLimit", "ILimit"),
    "LAYER_FAC": ("LayerId", "Share", "LayerAmount", "XsPoint"),
    "SITE_CONSTRAINT": ("SiteId", "PerilTypeId", "Deduct", "BcDeduct", "BDeduct", "CDeduct", "IDeduct",
                        "Limit", "BcLimit", "BLimit", "CLimit", "ILimit"),
    "SITE_FAC": ("SiteId", "Share", "LayerAmount", "XsPoint"),
}
PERIL_CODES = {"Terrorism": "TE", "Conflagration": "CF"}


@dataclass
class EltExposure:
    """The exposure of an ELT run.

    sites: SITE prepared (columns SITE_COLUMNS but MULTISITE, plus STRUCTURE_NAME), in R's order;
    tables: the other tables restricted to these sites (TABLE_COLUMNS);
    loss_columns: the loss columns of the ELTs, SEGMENT_STEC_LOB, in R's order;
    dropped: {step: (sites, NIV)} of the sites left out by each step (for the log).
    """
    sites: pl.DataFrame
    tables: dict
    loss_columns: list
    dropped: dict = field(default_factory=dict)

    def __getitem__(self, table):
        return self.sites if table == "SITE" else self.tables[table]


def read_exposure(import_run, columns=None):
    """The tables of exposure/ of an import run, with only the columns the ELT uses (or columns[table])."""
    folder = Path(import_run) / EXPOSURE_DIR
    wanted = {"SITE": SITE_COLUMNS, **TABLE_COLUMNS, **(columns or {})}
    return {table: pl.read_parquet(folder / f"{table}.parquet", columns=list(names)) for table, names in wanted.items()}


def _niv(frame):
    return float(frame["NIV"].fill_null(0.0).fill_nan(0.0).sum()) if frame.height else 0.0


def prepare_sites(sites, contracts, referentials, terrorism, dropped):
    """SITE as R before the ELT (the steps of the module docstring up to the geocoding filter)."""
    # geocoding: merged again (inner, sorted by the level, stable)
    geocoding = _sheet(referentials, "GEOCODE_RESOLUTION",
                       {"ID": pl.Float64, "GEOCODE RESOLUTION": pl.String, "GRM_TE_CF_GEOCODING": pl.Boolean}).rename(
        {"ID": "GeocodeLevelTypeId", "GEOCODE RESOLUTION": "RESOLUTION", "GRM_TE_CF_GEOCODING": "GEOCODING"})
    before = sites
    sites = (sites.join(geocoding, on="GeocodeLevelTypeId", how="inner", maintain_order="left")
             .sort("GeocodeLevelTypeId", maintain_order=True))
    dropped["geocoding level not in GEOCODE_RESOLUTION"] = _lost(before, sites)

    # structure of the run's peril
    structure_column = "GRM_TE_CF_STRUCTURE" if terrorism else "GRM_TE_CF_STRUCTURE_old"
    structure = _sheet(referentials, "STRUCTURE", {"ID": pl.Float64, structure_column: pl.String})
    sites = r_match(sites, "StructureTypeId", structure, "ID", [(structure_column, "STRUCTURE_NAME")])

    # LoBs modelled (a LoB missing from the sheet: NA, the site is dropped, as data.table drops NA rows)
    lobs = _sheet(referentials, "LOB", {"ID": pl.Float64, "GRM_TE_CF_LOB": pl.Boolean})
    before = sites
    sites = r_match(sites, "LobTypeId", lobs, "ID", [("GRM_TE_CF_LOB", "__modelled")])
    sites = sites.filter(pl.col("__modelled").fill_null(False)).drop("__modelled")
    dropped["LoB not modelled (GRM_TE_CF_LOB of the LOB sheet)"] = _lost(before, sites)

    # multisite contracts not split: no coordinates
    multisite = pl.col("MULTISITE").fill_null(False)
    dropped["multisite (no coordinates, in no area)"] = (sites.filter(multisite).height,
                                                         _niv(sites.filter(multisite)))
    sites = sites.with_columns(Latitude=pl.when(multisite).then(None).otherwise(pl.col("Latitude")),
                               Longitude=pl.when(multisite).then(None).otherwise(pl.col("Longitude")))

    # geocoding fit for the model
    before = sites
    sites = sites.filter(pl.col("GEOCODING").fill_null(False))
    dropped["geocoding level not fit for the model (GRM_TE_CF_GEOCODING)"] = _lost(before, sites)
    return sites.drop("GEOCODING", "RESOLUTION", "MULTISITE")


def _lost(before, after):
    lost = before.height - after.height
    if not lost:
        return 0, 0.0
    return lost, _niv(before) - _niv(after)


def restrict_tables(tables, sites, peril_ids):
    """R restrict_exposure(PTF, PTF2, with_Id = TRUE) of the tables the ELT uses."""
    contract_ids = sites["ContractId"].unique()
    site_ids = sites["Id"].unique()
    contracts = tables["CONTRACT"].filter(pl.col("Id").is_in(contract_ids.implode(), nulls_equal=True))
    layers = tables["LAYER"].filter(pl.col("ContractId").is_in(contracts["Id"].unique().implode(), nulls_equal=True))
    layer_ids = layers["Id"].unique().implode()
    return {
        "CONTRACT": contracts,
        "LAYER": layers,
        "LAYER_CONSTRAINT": tables["LAYER_CONSTRAINT"].filter(pl.col("LayerId").is_in(layer_ids, nulls_equal=True)),
        "LAYER_FAC": tables["LAYER_FAC"].filter(pl.col("LayerId").is_in(layer_ids, nulls_equal=True)),
        "SITE_CONSTRAINT": tables["SITE_CONSTRAINT"].filter(
            pl.col("SiteId").is_in(site_ids.implode(), nulls_equal=True)
            & pl.col("PerilTypeId").is_in(list(map(float, peril_ids)))),
        "SITE_FAC": tables["SITE_FAC"].filter(pl.col("SiteId").is_in(site_ids.implode(), nulls_equal=True)),
    }


def loss_columns(sites):
    """R expand.grid(unique(SEGMENT), unique(STEC_LOB)) pasted with "_": SEGMENT varies first."""
    segments = sites["SEGMENT"].unique(maintain_order=True).to_list()
    lobs = sites["STEC_LOB"].unique(maintain_order=True).to_list()
    return [f"{_r_text(segment)}_{_r_text(lob)}" for lob in lobs for segment in segments]


def _r_text(value):
    return "NA" if value is None else str(value)


def elt_exposure(import_run, peril, referentials, log, tables=None):
    """The EltExposure of the import run folder for the peril ("Terrorism" or "Conflagration")."""
    tables = tables if tables is not None else read_exposure(import_run)
    terrorism = peril == "Terrorism"
    dropped = {}
    sites = prepare_sites(tables["SITE"], tables["CONTRACT"], referentials, terrorism, dropped)
    lost, lost_niv = dropped["geocoding level not in GEOCODE_RESOLUTION"]
    if lost:
        log.warning("CHK-GEOCODE-LEVEL", f"{lost:,} sites (NIV {lost_niv:,.0f}) of the import run have a geocoding "
                    "level that is not in the sheet GEOCODE_RESOLUTION of the referentials: as R, they are left out "
                    "of the ELT.", "exposure/SITE", "GeocodeLevelTypeId",
                    hint="referentials.xlsx was edited after the import: run the import again with it")
    restricted = restrict_tables(tables, sites, run_peril_ids(PERIL_CODES[peril]))
    exposure = EltExposure(sites, restricted, loss_columns(sites), dropped)
    for step, (count, niv) in dropped.items():
        if count:
            logger.info(f"Exposure: {count:,} sites left out ({step}), NIV {niv:,.0f}")
    logger.info(f"Exposure of the ELT: {sites.height:,} sites, NIV {_niv(sites):,.0f}, "
                f"{len(exposure.loss_columns)} loss columns")
    return exposure
