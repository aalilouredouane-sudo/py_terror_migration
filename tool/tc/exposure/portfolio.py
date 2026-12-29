"""Portfolio of an import run: the 11 o-files read and filtered on the peril of the run, as R.

R equivalent: icd/1 - load_exposure_data_1.R lines 86-185. Each o-file is filtered on the tables read before it,
in this order:

    LAYER_COVERED_PERIL       peril of the run, its parents or its children (PERIL_ID: TE 12 and 1, CF 14 and 1)
    LAYER                     Id among the layers covering the peril
    LAYER_FAC                 PolicyId among the layers (renamed LayerId at the end, as R)
    LAYER_CONSTRAINT          LayerId among the layers, peril of the run
    LAYER_SITE_CONSTRAINT     LayerId among the layers, peril of the run
    CONTRACT                  Id among the contracts of the layers
    LAYER_SITE_EXCLUSION      ContractId among the contracts, peril of the run (only used for SITE)
    SITE                      ContractId among the contracts, Id not among the excluded sites (an excluded site is
                              left out for every layer of its contract, as R)
    SITE_CONSTRAINT           SiteId among the sites, peril of the run
    SITE_FAC                  SiteId among the sites
    CONTRACT_SITE_CONSTRAINT  peril of the run, SiteId among the sites, ContractId among the contracts

A filter is R's `x %in% values`: a missing x is kept only when the values hold a missing value, and `!(x %in% ...)`
keeps a missing x (polars is_in with nulls_equal). The rows keep the order of the o-file. Each o-file is read in
a stream (tc/inputs/ofiles.py read_ofile) with its filter applied while reading: only the kept rows are in
memory.
"""

from dataclasses import dataclass, field

import polars as pl

from tc.common.logs import get_logger
from tc.inputs.ofiles import read_ofile, scan_ofile

logger = get_logger("exposure")

# Tables kept in the portfolio after the import, in the order of R (LAYER_SITE_EXCLUSION is removed at line 185).
PORTFOLIO_TABLES = ("LAYER_COVERED_PERIL", "LAYER", "LAYER_FAC", "LAYER_CONSTRAINT", "LAYER_SITE_CONSTRAINT",
                    "CONTRACT", "SITE", "SITE_CONSTRAINT", "SITE_FAC", "CONTRACT_SITE_CONSTRAINT")
LABELS = {
    "LAYER_COVERED_PERIL": "covered perils", "LAYER": "layers", "LAYER_FAC": "layer facultatives",
    "LAYER_CONSTRAINT": "layer constraints", "LAYER_SITE_CONSTRAINT": "layer site constraints",
    "CONTRACT": "contracts", "LAYER_SITE_EXCLUSION": "layer site exclusions", "SITE": "sites",
    "SITE_CONSTRAINT": "site constraints", "SITE_FAC": "site facultatives",
    "CONTRACT_SITE_CONSTRAINT": "contract site constraints",
}


@dataclass
class Portfolio:
    """The o-file tables kept for the peril of the run ({table: polars DataFrame}), and the number of sites left
    out because LAYER_SITE_EXCLUSION excludes them."""
    tables: dict = field(default_factory=dict)
    excluded_sites: int = 0

    def __getitem__(self, table):
        return self.tables[table]


def r_in(column, values):
    """R `column %in% values` (values: a Series): never missing, a missing value matches a missing value."""
    return pl.col(column).is_in(values.unique().to_list(), nulls_equal=True)


def read_portfolio(layouts, peril_ids, log):
    """Portfolio of the peril: {o-file: OfileLayout} read and filtered as R; None if an o-file cannot be read or
    has a wrong value (the errors are in log)."""
    perils = pl.Series(peril_ids, dtype=pl.Float64)
    tables = {}

    def read(table, keep):
        data = read_ofile(layouts[table], table, log, keep=lambda frame: frame.filter(keep))
        if data is not None:
            tables[table] = data
            logger.info(f"  {data.height:,} {LABELS[table]}")
        return data

    logger.info(f"Reading the o-files for the Clymene peril ids {', '.join(map(str, peril_ids))}")
    if read("LAYER_COVERED_PERIL", r_in("PerilTypeId", perils)) is None:
        return None
    if read("LAYER", r_in("Id", tables["LAYER_COVERED_PERIL"]["LayerId"])) is None:
        return None
    layers = tables["LAYER"]["Id"]
    for table, keep in (("LAYER_FAC", r_in("PolicyId", layers)),
                        ("LAYER_CONSTRAINT", r_in("LayerId", layers) & r_in("PerilTypeId", perils)),
                        ("LAYER_SITE_CONSTRAINT", r_in("LayerId", layers) & r_in("PerilTypeId", perils)),
                        ("CONTRACT", r_in("Id", tables["LAYER"]["ContractId"]))):
        if read(table, keep) is None:
            return None
    contracts = tables["CONTRACT"]["Id"]
    excluded = read("LAYER_SITE_EXCLUSION", r_in("ContractId", contracts) & r_in("PerilTypeId", perils))
    if excluded is None:
        return None
    in_contracts = r_in("ContractId", contracts)
    sites = read_ofile(layouts["SITE"], "SITE", log,
                       keep=lambda frame: frame.filter(in_contracts & ~r_in("Id", excluded["SiteId"])))
    if sites is None:
        return None
    tables["SITE"] = sites
    left_out = 0
    if excluded.height:        # sites of the contracts left out by an exclusion: counted by a second scan
        left_out = scan_ofile(layouts["SITE"], "SITE").filter(in_contracts).select(pl.len()).collect(
            engine="streaming").item() - sites.height
    logger.info(f"  {sites.height:,} {LABELS['SITE']}"
                + (f" ({left_out:,} left out by LAYER_SITE_EXCLUSION)" if left_out else ""))
    site_ids = sites["Id"]
    for table, keep in (("SITE_CONSTRAINT", r_in("SiteId", site_ids) & r_in("PerilTypeId", perils)),
                        ("SITE_FAC", r_in("SiteId", site_ids)),
                        ("CONTRACT_SITE_CONSTRAINT", r_in("PerilTypeId", perils) & r_in("SiteId", site_ids)
                         & r_in("ContractId", contracts))):
        if read(table, keep) is None:
            return None
    tables["LAYER_FAC"] = tables["LAYER_FAC"].rename({"PolicyId": "LayerId"})
    del tables["LAYER_SITE_EXCLUSION"]
    return Portfolio({table: tables[table] for table in PORTFOLIO_TABLES}, excluded_sites=left_out)
