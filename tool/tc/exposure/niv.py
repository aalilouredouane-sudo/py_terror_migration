"""TIV and NIV of the sites of an import run, as R: from the financial conditions, or from the Notus cube.

R equivalent: icd/1 - load_exposure_data_1.R lines 266-294, and the functions of start/0 - functions_vulnerability.R
get_NIV_loss, get_NL1, get_NL2, get_net_loss_by_SITE. The NIV is the net loss of a 100 % destruction of every
site (loss = TIV of each coverage), computed as R does, step by step:

    sites      one row per site and coverage B (1), C (2), I (3), loss = value of the coverage
    site       deductible and limit of the coverage, then of B+C (4) together and I, then of the site (0)
    site fac   cessions of the site facultatives, on the net loss of the site
    back       the net loss of the site allocated back to its coverages, in proportion of their loss
    layer      the losses of the contract go to the FIRST layer of the contract (in the order of LAYER); layer
               deductible and limit of each coverage, of B+C and I, of the layer; layer facultatives; share,
               XS point and layer amount
    contract   net loss of the contract allocated to its sites and coverages in proportion of their TIV

R behaviours reproduced during the migration, each reported by a warning (see CHECKS below and the R tool
KNOWN_ISSUES): deductibles between -1 and 0 (a percentage of the loss in Clymene) read as amounts (IMP-20);
minimum / maximum layer deductibles and the constraints on groups of sites not used (IMP-21, IMP-22); the layer
limits BLimit and BcLimit swapped (IMP-25); the site deductible Deduct used only when the site also has a site limit
(IMP-26); only the first layer of a contract used (IMP-27); a constraint, a layer or a site written twice counts the
loss several times (IMP-28).

Merges are R merges: a missing key matches a missing key; R's pmin / pmax keep a missing value.

With a Notus cube the values B, C, I, TIV and NIV of the sites come from the cube (tc/inputs/ofiles.py
read_notus_cube), merged on the site id: a site missing from the cube is left out, as R (IMP-15, warning
CHK-NOTUS-SITES), a site of the cube missing from the exposure is ignored (IMP-18, same warning).

Sums as R: data.table sums in GForce add doubles one after the other (_double_sum), the other sums of R accumulate
in long double (long_sums, reproduced by an exact sum); the rows are summed in the order of R (data.table merges
sort by their keys).
"""

import math

import polars as pl

from tc.common.logs import get_logger

logger = get_logger("exposure")

INF = float("inf")
VALUES = ("BValue", "CValue", "IValue")
# Coverage codes: 1 B, 2 C, 3 I, 4 B+C, 0 site / layer
DEDUCT_CODES = {"Deduct": 0, "BcDeduct": 4, "BDeduct": 1, "CDeduct": 2, "IDeduct": 3}
SITE_LIMIT_CODES = {"Limit": 0, "BcLimit": 4, "BLimit": 1, "CLimit": 2, "ILimit": 3}
# as R get_NL1 (IMP-25): BLimit coded 4 (B+C) and BcLimit coded 1 (B)
LAYER_LIMIT_CODES = {"Limit": 0, "BLimit": 4, "BcLimit": 1, "CLimit": 2, "ILimit": 3}
MIN_MAX_DEDUCTS = ("MinDeduct", "BcMinDeduct", "BMinDeduct", "CMinDeduct", "IMinDeduct",
                   "MaxDeduct", "BcMaxDeduct", "BMaxDeduct", "CMaxDeduct", "IMaxDeduct")


# ---------------------------------------------------------------------------- R helpers

def _join(left, right, on=None, left_on=None, right_on=None, how="left"):
    """R merge (data.table): a missing key matches a missing key."""
    return left.join(right, on=on, left_on=left_on, right_on=right_on, how=how, nulls_equal=True,
                     maintain_order="left" if how == "left" else "left_right")


def r_pmin(a, b):
    """R pmin of two expressions: missing when one is missing."""
    return pl.when(a.is_null() | b.is_null()).then(None).otherwise(pl.min_horizontal(a, b))


def r_pmax(a, b):
    return pl.when(a.is_null() | b.is_null()).then(None).otherwise(pl.max_horizontal(a, b))


def _net(loss, deductible="Deductible", limit="Limit"):
    """R pmin(pmax(loss - deductible, 0), limit), a missing deductible 0, a missing limit +inf."""
    return r_pmin(r_pmax(pl.col(loss) - pl.col(deductible).fill_null(0.0), pl.lit(0.0)),
                  pl.col(limit).fill_null(INF))


def _melt(table, key, codes, value, keep_missing):
    """R melt of the constraint columns, one row per (key, coverage code); rows with a missing value kept only
    when keep_missing (get_NL1 keeps them for the site deductibles)."""
    melted = table.select(key, *codes).unpivot(on=list(codes), index=key, variable_name="__name", value_name=value)
    if not keep_missing:
        melted = melted.filter(pl.col(value).is_not_null())
    return melted.select(key, pl.col("__name").replace_strict(codes, return_dtype=pl.Int64).alias("Coverage"),
                         pl.col(value).cast(pl.Float64))


# ---------------------------------------------------------------------------- financial conditions

def site_coverages(sites):
    """R get_NIV_loss: one row per site and coverage (1 B, 2 C, 3 I), ordered by ContractId, SiteId, Coverage."""
    melted = sites.select("ContractId", pl.col("Id").alias("SiteId"), *VALUES).unpivot(
        on=list(VALUES), index=["ContractId", "SiteId"], variable_name="__name", value_name="TIV")
    melted = melted.with_columns(
        Coverage=pl.col("__name").replace_strict({"BValue": 1, "CValue": 2, "IValue": 3}, return_dtype=pl.Int64),
        TIV=pl.col("TIV").fill_null(0.0)).drop("__name")
    melted = melted.sort(["ContractId", "SiteId", "Coverage"], nulls_last=False, maintain_order=True)
    melted = _with_long_sum(melted.with_columns(LOSS_FGU=pl.col("TIV")), ["ContractId"], "LOSS_FGU", "__total")
    return melted.with_columns(ContractFrac=pl.col("LOSS_FGU") / pl.col("__total")).drop("__total")


def contract_net_loss(portfolio, coverages):
    """R get_NL2 (with get_NL1): net loss of each contract for the losses of coverages, (ContractId, LayerId, NL)."""
    site_deduct = _melt(portfolio["SITE_CONSTRAINT"], "SiteId", DEDUCT_CODES, "Deductible", keep_missing=True)
    site_limit = _melt(portfolio["SITE_CONSTRAINT"], "SiteId", SITE_LIMIT_CODES, "Limit", keep_missing=False)
    layer_deduct = _melt(portfolio["LAYER_CONSTRAINT"], "LayerId", DEDUCT_CODES, "Deductible", keep_missing=False)
    layer_limit = _melt(portfolio["LAYER_CONSTRAINT"], "LayerId", LAYER_LIMIT_CODES, "Limit", keep_missing=False)
    keys = ["SiteId", "Coverage"]

    lossy = coverages.filter(pl.col("LOSS_FGU") > 0)
    by_site = _sorted(lossy, keys)          # R merge: sorted by its keys
    # site: each coverage, then B+C (4) and I, then the site (0)
    gl = _join(_join(by_site.select(*keys, "LOSS_FGU"), site_limit, on=keys), site_deduct, on=keys)
    gl = gl.select(*keys, GL=_net("LOSS_FGU")).filter(pl.col("GL") > 0)
    gl = gl.with_columns(Coverage=pl.when(pl.col("Coverage") != 3).then(4).otherwise(pl.col("Coverage")))
    gl = _sorted(gl.group_by(["Coverage", "SiteId"], maintain_order=True).agg(_double_sum("GL")), keys)
    gl = _join(_join(gl, site_limit.filter(pl.col("Coverage") == 4), on=keys),
               site_deduct.filter(pl.col("Coverage") == 4), on=keys)
    gl = gl.select("SiteId", GL=_net("GL")).filter(pl.col("GL") > 0)
    gl = _sorted(gl.group_by("SiteId", maintain_order=True).agg(_double_sum("GL")), ["SiteId"])
    # the site limit merged by SiteId gives the Coverage (0, or missing without limit): the site deductible is
    # then merged on (SiteId, Coverage), so a site without site limit has no site deductible (IMP-26)
    gl = _join(gl, site_limit.filter(pl.col("Coverage") == 0), on="SiteId")
    gl = _join(gl, site_deduct.filter(pl.col("Coverage") == 0), on=keys)
    site_gl = gl.select("SiteId", GL=_net("GL")).filter(pl.col("GL") > 0)

    # site facultatives
    cession = _join(site_gl, portfolio["SITE_FAC"].select("SiteId", "Share", "LayerAmount", "XsPoint"), on="SiteId")
    cession = long_sums(cession.select("SiteId", Cession=_cession("GL")), ["SiteId"], "Cession", "CessionSite")
    site_gl = _join(site_gl, cession, on="SiteId").select(
        "SiteId", GL=r_pmax(pl.lit(0.0), pl.col("GL") - pl.col("CessionSite"))).filter(pl.col("GL") > 0)

    # back to the coverages, in proportion of their loss
    fraction = _with_long_sum(lossy.select(*keys, "LOSS_FGU"), ["SiteId"], "LOSS_FGU", "__total").select(
        *keys, fraction=pl.col("LOSS_FGU") / pl.col("__total"))
    coverage_gl = _join(site_gl, fraction, on="SiteId").select(
        *keys, GL=pl.col("fraction") * pl.col("GL")).unique(maintain_order=True)

    # contract of the site (first row of the site in coverages), first layer of the contract (IMP-27)
    first_contract = coverages.select("SiteId", "ContractId").unique(subset="SiteId", keep="first",
                                                                     maintain_order=True)
    first_layer = portfolio["LAYER"].select(pl.col("ContractId"), pl.col("Id").alias("LayerId")).unique(
        subset="ContractId", keep="first", maintain_order=True)
    coverage_gl = _join(_join(coverage_gl, first_contract, on="SiteId"), first_layer, on="ContractId")

    # layer: each coverage, then B+C (4) and I (3, without deductible and limit), then the layer (0)
    layer_keys = ["LayerId", "Coverage"]
    gl = coverage_gl.group_by(["ContractId", "LayerId", "Coverage"], maintain_order=True).agg(_double_sum("GL"))
    gl = _join(gl, portfolio["LAYER"].select(pl.col("Id").alias("LayerId"), "ContractId"),
               on=["LayerId", "ContractId"])
    gl = _join(_join(gl, layer_deduct, on=layer_keys), layer_limit, on=layer_keys)
    gl = gl.select(*layer_keys, GL=_net("GL"))
    gl = gl.with_columns(Coverage=pl.when(pl.col("Coverage") == 3).then(3).otherwise(4))
    gl = long_sums(gl, layer_keys, "GL")
    gl = _join(_join(gl, layer_deduct, on=layer_keys), layer_limit, on=layer_keys)
    gl = gl.with_columns(Deductible=pl.when(pl.col("Coverage") == 3).then(0.0).otherwise(pl.col("Deductible")),
                         Limit=pl.when(pl.col("Coverage") == 3).then(INF).otherwise(pl.col("Limit")))
    gl = gl.select("LayerId", GL=_net("GL")).with_columns(Coverage=pl.lit(0, dtype=pl.Int64))
    gl = long_sums(gl, layer_keys, "GL")
    gl = _join(_join(gl, layer_deduct, on=layer_keys), layer_limit, on=layer_keys)
    layer_gl = gl.select("LayerId", GL=_net("GL"))

    # layer facultatives, share, XS point and layer amount
    cession = _join(layer_gl, portfolio["LAYER_FAC"].select("LayerId", "Share", "LayerAmount", "XsPoint"),
                    on="LayerId")
    cession = cession.select("LayerId", Cession=_cession("GL")).group_by("LayerId", maintain_order=True).agg(
        CessionLayer=_double_sum("Cession"))
    layer = portfolio["LAYER"].select(pl.col("Id").alias("LayerId"), "ContractId", "Share", "LayerAmount", "XsPoint")
    nl = _join(layer_gl, layer, on="LayerId", how="inner").select(
        "ContractId", "LayerId",
        NL=pl.col("Share") * r_pmin(pl.col("LayerAmount").fill_null(INF),
                                    r_pmax(pl.col("GL") - pl.col("XsPoint").fill_null(0.0), pl.lit(0.0))))
    nl = _join(nl, cession, on="LayerId", how="inner")
    return nl.select("ContractId", "LayerId", NL=pl.col("NL") - pl.col("CessionLayer"))


def _double_sum(column):
    """R data.table sum in GForce (j = .(x = sum(y)), by = ...): doubles added one after the other, in the order
    of the rows."""
    return pl.col(column).cum_sum().last()


def long_sums(frame, keys, column, name=None):
    """R base sum of column by keys (dplyr summarise, := by, a sum wrapped in j): accumulated in long double
    (80 bits on the PCs), then rounded to a double. Reproduced by the exact sum rounded once (math.fsum), the same
    as the long double except in rare double-rounding cases; with at most 2 terms other than 0 the double sum is
    already the exact sum rounded once, so math.fsum runs only on the groups of 3 terms or more. A missing value
    gives a missing sum, as R. Groups in the order of their first row."""
    name = name or column
    grouped = frame.group_by(keys, maintain_order=True).agg(
        __values=pl.col(column), __terms=(pl.col(column) != 0).sum(), __missing=pl.col(column).null_count(),
        __sum=pl.col(column).sum())
    longer = (grouped["__terms"] > 2) & (grouped["__missing"] == 0)
    sums = grouped["__sum"]
    if longer.any():
        exact = pl.Series([math.fsum(values) for values in grouped.filter(longer)["__values"].to_list()],
                          dtype=pl.Float64)
        sums = sums.scatter(longer.arg_true(), exact)
    return grouped.select(*keys, pl.when(pl.col("__missing") > 0).then(None).otherwise(sums).alias(name))


def _with_long_sum(frame, keys, column, name):
    """frame with name = long_sums of column over keys (R `:=` by, dplyr mutate)."""
    return _join(frame, long_sums(frame, keys, column, name), on=keys)


def _sorted(frame, keys):
    """Rows sorted as a data.table merge returns them: by the keys, missing first, ties in their order."""
    return frame.sort(keys, nulls_last=False, maintain_order=True)


def _cession(gl):
    """Cession of a facultative row: pmin(LayerAmount, pmax(GL - XsPoint, 0)) x Share, missing terms as R."""
    return r_pmin(pl.col("LayerAmount").fill_null(INF),
                  r_pmax(pl.col(gl) - pl.col("XsPoint").fill_null(0.0), pl.lit(0.0))) * pl.col("Share").fill_null(0.0)


def niv_from_conditions(portfolio):
    """R get_NIV_loss: SITE sorted by Id, ContractId, with NIV and TIV (columns in the order of R)."""
    sites = portfolio["SITE"].sort(["Id", "ContractId"], nulls_last=False, maintain_order=True)
    coverages = site_coverages(sites)
    nl = contract_net_loss(portfolio, coverages)
    nl = _with_long_sum(nl.rename({"NL": "__layer"}), ["ContractId"], "__layer", "NL").drop("__layer")
    # R merge all.x, all.y by ContractId (allow.cartesian)
    allocated = coverages.join(nl, on="ContractId", how="full", coalesce=True, nulls_equal=True,
                               maintain_order="left_right")
    allocated = allocated.with_columns(NIV_SITE=(pl.col("NL") * pl.col("ContractFrac")).fill_nan(None).fill_null(0.0))
    niv = allocated.group_by(["SiteId", "ContractId"], maintain_order=True).agg(NIV=_double_sum("NIV_SITE"))
    others = [column for column in sites.columns if column not in ("Id", "ContractId")]
    result = _join(sites, niv, left_on=["Id", "ContractId"], right_on=["SiteId", "ContractId"])
    result = result.select("Id", "ContractId", *others, "NIV")
    return result.with_columns(TIV=sum(pl.col(column).fill_null(0.0) for column in VALUES))


# ---------------------------------------------------------------------------- Notus cube

def niv_from_notus(sites, cube, log):
    """R merge of the sites with the Notus cube aggregated per site (inner, by Id): B, C, I, TIV, NIV of the cube."""
    missing = sites.join(cube.select("SiteId"), left_on="Id", right_on="SiteId", how="anti")
    extra = cube.join(sites.select("Id"), left_on="SiteId", right_on="Id", how="anti")
    if missing.height or extra.height:
        tiv = missing.select(sum(pl.col(column).fill_null(0.0) for column in VALUES).sum()).item()
        log.warning("CHK-NOTUS-SITES",
                    f"{missing.height:,} sites of the exposure are not in the Notus cube (TIV {tiv:,.0f}): as R, they "
                    f"are left out; {extra.height:,} sites of the cube are not in the exposure: ignored.",
                    file="Notus cube", location="SiteId",
                    hint="Check that the cube and the o-files come from the same extract (R tool KNOWN_ISSUES "
                         "IMP-15, IMP-18).")
    others = [column for column in sites.columns if column not in ("Id", *VALUES)]
    merged = sites.select("Id", *others).join(cube, left_on="Id", right_on="SiteId", how="inner",
                                              maintain_order="left")
    return merged.sort("Id", maintain_order=True)


# ---------------------------------------------------------------------------- run

def add_niv(portfolio, log, cube=None):
    """SITE of the portfolio with TIV, NIV and RESOLUTION as R (the portfolio is changed and returned). cube: the
    Notus cube aggregated per site (read_notus_cube) or None. The R behaviours kept are reported in log."""
    if cube is None:
        check_conditions(portfolio, log)
        sites = niv_from_conditions(portfolio)
        check_niv(sites, log)
    else:
        sites = niv_from_notus(portfolio["SITE"], cube, log)
    portfolio.tables["SITE"] = sites.with_columns(RESOLUTION=pl.lit(1.0))
    return portfolio


# ---------------------------------------------------------------------------- checks (warnings)

def check_conditions(portfolio, log):
    """Warnings on the financial conditions that R reads in its own way (see the module docstring)."""
    hint_after = "Reproduced as R during the migration; fixed after it (R tool KNOWN_ISSUES {})."
    for table in ("SITE_CONSTRAINT", "LAYER_CONSTRAINT"):
        data = portfolio[table]
        counts = {column: (data.filter(pl.col(column).is_between(-1, 0, closed="left")).height,
                           data.filter(pl.col(column) < -1).height)
                  for column in DEDUCT_CODES if column in data.columns}
        percent = {column: count for column, (count, _) in counts.items() if count}
        below = {column: count for column, (_, count) in counts.items() if count}
        if percent:
            log.warning("CHK-NIV-PCT-DEDUCT",
                        f"deductibles between -1 and 0 (a percentage of the loss in Clymene): "
                        f"{_listed(percent)}. As R, they are read as amounts: the deductible is not applied and the "
                        f"NIV of these sites is overstated.", file=table, location=", ".join(percent),
                        hint=hint_after.format("IMP-20"))
        if below:
            log.warning("CHK-NIV-PCT-DEDUCT",
                        f"deductibles below -1 (not a Clymene value): {_listed(below)}. As R, they are read as "
                        f"amounts and add to the loss.", file=table, location=", ".join(below),
                        hint="Check these deductibles in Clymene. " + hint_after.format("IMP-20"))
    layer_constraint = portfolio["LAYER_CONSTRAINT"]
    min_max = {column: layer_constraint[column].is_not_null().sum() for column in MIN_MAX_DEDUCTS
               if column in layer_constraint.columns}
    min_max = {column: count for column, count in min_max.items() if count}
    if min_max:
        log.warning("CHK-NIV-MINMAX", f"minimum / maximum layer deductibles given: {_listed(min_max)}. As R, they "
                    f"are not used.", file="LAYER_CONSTRAINT", location=", ".join(min_max),
                    hint=hint_after.format("IMP-21"))
    groups = {table: portfolio[table].height for table in ("CONTRACT_SITE_CONSTRAINT", "LAYER_SITE_CONSTRAINT")
              if portfolio[table].height}
    if groups:
        log.warning("CHK-NIV-GROUPS", f"constraints on groups of sites: {_listed(groups)}. As R, their deductibles "
                    f"and limits are not used.", file=", ".join(groups), hint=hint_after.format("IMP-22"))
    swapped = {column: layer_constraint[column].is_not_null().sum() for column in ("BLimit", "BcLimit")}
    swapped = {column: count for column, count in swapped.items() if count}
    if swapped:
        log.warning("CHK-NIV-LAYER-LIMIT", f"layer limits {_listed(swapped)}. As R, BLimit is applied to Building "
                    f"and Contents together and BcLimit to Building alone.", file="LAYER_CONSTRAINT",
                    location=", ".join(swapped), hint=hint_after.format("IMP-25"))
    site_constraint = portfolio["SITE_CONSTRAINT"]
    unused = site_constraint.filter(pl.col("Deduct").is_not_null()).join(
        site_constraint.filter(pl.col("Limit").is_not_null()).select("SiteId"), on="SiteId", how="anti",
        nulls_equal=True).height
    if unused:
        log.warning("CHK-NIV-SITE-DEDUCT", f"{unused:,} site deductibles Deduct on sites without site limit. As R, "
                    f"they are not used.", file="SITE_CONSTRAINT", location="Deduct",
                    hint=hint_after.format("IMP-26"))
    layers = portfolio["LAYER"].group_by("ContractId").len().filter(pl.col("len") > 1)
    if layers.height:
        log.warning("CHK-NIV-LAYERS", f"{layers.height:,} contracts have several layers ({layers['len'].sum():,} "
                    f"layers). As R, only the first layer of each contract (order of the o-file) is used.",
                    file="LAYER", location="ContractId", hint=hint_after.format("IMP-27"))
    twice = {}
    for table, column in (("SITE", "Id"), ("SITE_CONSTRAINT", "SiteId"), ("LAYER", "Id"),
                          ("LAYER_CONSTRAINT", "LayerId")):
        repeated = portfolio[table][column].is_duplicated()
        if repeated.any():
            twice[f"{table} ({column})"] = (portfolio[table].filter(repeated)[column].n_unique(), int(repeated.sum()))
    if twice:
        listed = ", ".join(f"{name} {ids:,} ids on {rows:,} rows" for name, (ids, rows) in twice.items())
        log.warning("CHK-NIV-TWICE", f"ids written more than once: {listed}. As R, the loss of these sites or "
                    f"layers is counted once per row.", file=", ".join(name.split()[0] for name in twice),
                    hint=hint_after.format("IMP-28"))


def check_niv(sites, log):
    """Warning on the sites whose NIV is negative or above their TIV."""
    above = sites.filter(pl.col("NIV") > pl.col("TIV"))
    negative = sites.filter(pl.col("NIV") < 0)
    if above.height or negative.height:
        log.warning("CHK-NIV-RANGE",
                    f"{above.height:,} sites have a NIV above their TIV (by {(above['NIV'] - above['TIV']).sum():,.2f} "
                    f"in total) and {negative.height:,} a negative NIV ({negative['NIV'].sum():,.2f}), as computed by "
                    f"R.", file="SITE", location="NIV",
                    hint="Usually the deductibles read as amounts (CHK-NIV-PCT-DEDUCT) or facultatives larger than "
                         "the share of the layer.")


def _listed(counts):
    return ", ".join(f"{name} {count:,}" for name, count in counts.items())
