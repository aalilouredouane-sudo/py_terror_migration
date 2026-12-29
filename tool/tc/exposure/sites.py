"""Attributes of the sites of an import run, and their values split into Building, Contents and BI, as R.

R equivalent: icd/1 - load_exposure_data_1.R lines 191-259, on the SITE table of the portfolio:

    Country, Occupancy        COUNTRY NAME of CountryId, OCCUPANCY LOB_OCC of OccupancyTypeId (referentials)
    Client_name               ClientName of the contract of the site (CONTRACT)
    Entity, Network,          ENTITY, NETWORK, BUSINESS_UNIT and LOB NAME of the ids of the contract
    BusinessUnit, LoBName
    STRUCTURE_NAME            1
    BValue, CValue, IValue    the values split with the coefficients of the LoB of the contract (below)
    Value, BcValue            emptied (the split is in BValue, CValue, IValue)
    STEC_LOB                  Entity#LoBName#BusinessUnit#Network, a missing name written NA (as R paste)
    SEGMENT, MULTISITE        "Property", FALSE
    LayerOriginalId           OriginalId of the first layer of the contract, in the order of LAYER

A lookup is R's match(): the first row with the key, a missing key matching a missing key; no match gives a
missing value.

Split of the values (Clymene methodology, step 1; the coefficients are those written in the R code, per LobTypeId
of the contract, equal to the alpha and beta of the LOB sheet of the referentials):
    1. a site with Value: BcValue = Alpha x Value, IValue = (1 - Alpha) x Value (replacing BcValue and IValue);
    2. a site with BcValue (given, or from 1.): BValue = Beta x BcValue, CValue = (1 - Beta) x BcValue;
    3. a missing BValue, CValue or IValue is 0.
R gives Alpha = -1 and Beta = -1 to a LoB without coefficient (an id outside 8 to 14, or no LoB): the values of
such a site become negative in one coverage and doubled in another (the total stays). Reproduced as R during the
migration, with a warning (CHK-SITE-SPLIT); see KNOWN_ISSUES IMP-24 of the R tool.
"""

import polars as pl

from tc.common.logs import get_logger

logger = get_logger("exposure")

# LobTypeId -> coefficient, as written in the R code (lines 212-224)
ALPHA = {10: 0.8, 13: 0.8, 14: 0.8, 9: 1.0, 11: 1.0, 12: 1.0, 8: 0.9}
BETA = {10: 0.66, 14: 0.66, 13: 0.5, 9: 1.0, 11: 1.0, 8: 0.75, 12: 0.2}
NO_COEFFICIENT = -1.0

# Columns added to SITE, in the order of R
ADDED_COLUMNS = ("Country", "Occupancy", "Client_name", "Entity", "Network", "BusinessUnit", "LoBName",
                 "STRUCTURE_NAME", "STEC_LOB", "SEGMENT", "MULTISITE", "LayerOriginalId")
SEGMENT = "Property"


def r_match(frame, key, table, table_key, columns):
    """frame with, for each (value, name) of columns, the column name = value of the first row of table whose
    table_key equals key (R table[match(key, table_key)]$value): a missing key matches a missing key, no match gives
    missing values."""
    lookup = (table.select(pl.col(table_key).alias("__key"), *[pl.col(value).alias(name) for value, name in columns])
              .unique(subset="__key", keep="first", maintain_order=True))
    return frame.join(lookup, left_on=key, right_on="__key", how="left", nulls_equal=True, maintain_order="left")


def referential_table(referentials, sheet, value):
    """ID (as the doubles of the o-files) and value of a referential sheet, as a polars DataFrame."""
    table = referentials[sheet]
    return pl.DataFrame({"ID": pl.Series(table["ID"].tolist(), dtype=pl.Float64, strict=True),
                         value: pl.Series(table[value].tolist(), dtype=pl.String, strict=False)})


def _coefficient(column, values):
    expression = pl.lit(NO_COEFFICIENT)
    for lob, coefficient in values.items():
        expression = pl.when(pl.col(column) == lob).then(pl.lit(coefficient)).otherwise(expression)
    return expression


def r_paste(*columns):
    """R paste(..., sep = "#"): a missing value is written NA."""
    return pl.concat_str([pl.col(column).fill_null("NA") for column in columns], separator="#")


def add_site_attributes(portfolio, referentials, log):
    """SITE of the portfolio with the attributes and the split values of R (the portfolio is changed and
    returned). Warnings in log for the sites whose values R splits with no coefficient.

    The lookups and the split run on the keys and the values of the sites only, as one lazy query; the columns
    computed are then put in SITE (the other columns of SITE are not copied by each join)."""
    sites = portfolio["SITE"]
    values = ("Value", "BcValue", "BValue", "CValue", "IValue")

    def reference(sheet, value, name):
        return referential_table(referentials, sheet, value).lazy(), [(value, name)]

    query = sites.lazy().select("ContractId", "CountryId", "OccupancyTypeId", *values)
    query = r_match(query, "CountryId", *_args(reference("COUNTRY", "NAME", "Country")))
    query = r_match(query, "OccupancyTypeId", *_args(reference("OCCUPANCY", "LOB_OCC", "Occupancy")))
    query = r_match(query, "ContractId", portfolio["CONTRACT"].lazy(), "Id",
                    [("ClientName", "Client_name"), ("EntityTypeId", "__entity"), ("NetworkTypeId", "__network"),
                     ("BusinessUnitTypeId", "__unit"), ("LobTypeId", "__lob")])
    for key, sheet, name in (("__entity", "ENTITY", "Entity"), ("__network", "NETWORK", "Network"),
                             ("__unit", "BUSINESS_UNIT", "BusinessUnit"), ("__lob", "LOB", "LoBName")):
        query = r_match(query, key, *_args(reference(sheet, "NAME", name)))

    # sites split with -1 by R (CHK-SITE-SPLIT), flagged before the split
    no_coefficient = pl.col("__lob").is_null() | ~pl.col("__lob").is_in([float(lob) for lob in ALPHA])
    given = pl.col("Value").is_not_null() | pl.col("BcValue").is_not_null()
    query = query.with_columns(
        __split=given & no_coefficient,
        __total=pl.coalesce("Value", pl.col("BcValue") + pl.col("IValue").fill_null(0)))

    alpha, beta = _coefficient("__lob", ALPHA), _coefficient("__lob", BETA)
    has_value = pl.col("Value").is_not_null()
    query = query.with_columns(
        BcValue=pl.when(has_value).then(alpha * pl.col("Value")).otherwise(pl.col("BcValue")),
        IValue=pl.when(has_value).then((1 - alpha) * pl.col("Value")).otherwise(pl.col("IValue")))
    has_bc = pl.col("BcValue").is_not_null()
    query = query.with_columns(
        BValue=pl.when(has_bc).then(beta * pl.col("BcValue")).otherwise(pl.col("BValue")),
        CValue=pl.when(has_bc).then((1 - beta) * pl.col("BcValue")).otherwise(pl.col("CValue")))
    query = query.with_columns(pl.col(column).fill_null(0.0) for column in ("BValue", "CValue", "IValue"))
    query = query.with_columns(Value=pl.lit(None, dtype=pl.Float64), BcValue=pl.lit(None, dtype=pl.Float64),
                               STRUCTURE_NAME=pl.lit(1, dtype=pl.Int32),
                               STEC_LOB=r_paste("Entity", "LoBName", "BusinessUnit", "Network"),
                               SEGMENT=pl.lit(SEGMENT), MULTISITE=pl.lit(False))
    query = r_match(query, "ContractId", portfolio["LAYER"].lazy(), "ContractId",
                    [("OriginalId", "LayerOriginalId")])
    computed = query.select(*values, *ADDED_COLUMNS, "__split", "__total", "__lob").collect()

    _warn_split(computed.filter(pl.col("__split")), log)
    portfolio.tables["SITE"] = sites.with_columns(computed.select(values)).hstack(computed.select(ADDED_COLUMNS))
    return portfolio


def _args(lookup):
    table, columns = lookup
    return table, "ID", columns


def _warn_split(wrong, log):
    """CHK-SITE-SPLIT: the sites with Value or BcValue whose LoB has no coefficient in R (split with -1)."""
    if wrong.height:
        lobs = sorted({"none" if lob is None else f"{lob:g}" for lob in wrong["__lob"].to_list()})
        log.warning("CHK-SITE-SPLIT",
                    f"{wrong.height:,} sites given as Value or BcValue (total {wrong['__total'].sum():,.0f}) belong to "
                    f"contracts whose LoB ({', '.join(lobs)}) has no split coefficient: as R, they are split with -1, "
                    f"so one coverage is negative and another one too high (the total stays).",
                    file="SITE", location="Value, BcValue",
                    hint="Check the LobTypeId of these contracts in Clymene. The split will be fixed after the "
                         "migration (R tool KNOWN_ISSUES IMP-24).")
