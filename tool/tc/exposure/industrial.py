"""Industrial site failure (Conflagration): the industrial sites of the exposure, the areas written for the ELT and
the default selection, as R.

R equivalent: assess_exposure of start/0 - functions_vulnerability.R lines 684-829, called by
icd/1 - load_exposure_data_1.R line 296 on the exposure before the mapping, when Conflagration_peril = 2:

    industrial type   GRM_TE_CF_INDUSTRIAL of the sheet OCCUPANCY of the referentials, matched on the occupancy
                      name of the site (LOB_OCC; first row of the name); 1 and 2 are industrial types, 2 the sites
                      that can fail (Seveso); sites without latitude or longitude are left out
    sites per type    one row per site Id: TIV and NIV summed over the rows of the Id, the other columns of its first
                      row; sorted by NIV, largest first (ties by Id)
    extraction        the sites of type 2 whose NIV reaches the extraction threshold, numbered 1, 2... in that order
    area files        <Country>-IndustrialSite<k>.csv: the point of the site as a box (rows min and max equal)
    allocation        YELT_areas_allocation.csv: macro zone = the country, severity type SevXX (renamed by the
                      entity before the YELT), RunID1 = 1 / number of sites of the country; areas sorted by country
    default selection the 20 largest NIV, then among the others, in each NIV band (q50, q75], (q25, q50] and
                      [min, q25] (quantiles of the others, type 7), the largest ones, 20 % of the others per band;
                      the sites above q75 that are not in the top 20 are not selected (as R)

The entity copies the areas it keeps to its own area folder and edits the allocation (KNOWN_ISSUES of the R tool,
industrial site failure).

R behaviours not reproduced (R tool KNOWN_ISSUES IMP-11): with no site above the threshold R stops (no default
selection, then the Excel report fails); with fewer than 20 sites, or an empty band, its selection holds missing
rows. The tool writes what there is and warns (CHK-INDUSTRIAL-NONE).
"""

from pathlib import Path

import numpy as np
import polars as pl

from tc.common.logs import get_logger
from tc.exposure.sites import r_match

logger = get_logger("exposure")

SEVERITY_TYPE = "SevXX"
FAILING_TYPE = 2               # industrial type of the sites that can fail (extracted as areas)
TOP = 20                       # largest NIV always selected
BAND_SHARE = 0.20              # share of the other sites selected in each NIV band
SITE_COLUMNS = ("Country", "STEC_LOB", "SEGMENT", "Occupancy", "RiskCount", "Latitude", "Longitude")


def area_name(country, number):
    """R paste(Country, "-IndustrialSite", k, sep = ""): a missing country is written NA."""
    return f"{'NA' if country is None else country}-IndustrialSite{number}"


def typed_sites(sites, referentials):
    """The sites with their industrial type (column Industrial_type, R lines 688-690)."""
    sheet = referentials["OCCUPANCY"]
    occupancy = pl.DataFrame({"LOB_OCC": pl.Series([None if v != v else str(v) for v in sheet["LOB_OCC"]],
                                                   dtype=pl.String),
                              "GRM_TE_CF_INDUSTRIAL": pl.Series(sheet["GRM_TE_CF_INDUSTRIAL"].tolist(),
                                                                dtype=pl.Float64, strict=False)})
    return r_match(sites, "Occupancy", occupancy, "LOB_OCC", [("GRM_TE_CF_INDUSTRIAL", "Industrial_type")])


def _located():
    """R line 693: the sites with a latitude and a longitude (an expression)."""
    return pl.col("Latitude").is_not_null() & pl.col("Longitude").is_not_null()


def sites_of_type(located, industrial_type):
    """R Industrial_1 / Industrial_2 (lines 713-725): one row per Id of the sites of the type, TIV and NIV summed,
    the other columns of the first row of the Id, sorted by NIV (largest first, ties by Id)."""
    typed = located.filter(pl.col("Industrial_type") == industrial_type)
    sums = typed.group_by("Id").agg(TIV=pl.col("TIV").sum(), NIV=pl.col("NIV").sum())
    first = typed.unique(subset="Id", keep="first", maintain_order=True).select("Id", *SITE_COLUMNS)
    return (sums.join(first, on="Id", how="inner", nulls_equal=True)
            .sort("Id", nulls_last=True)
            .sort("NIV", descending=True, maintain_order=True))


def type_summary(located, industrial_type):
    """R Industrial_1_summary / Industrial_2_summary (lines 698-711): TIV and NIV of the sites of the type by
    occupancy and country, with the number of risks of every located site of the occupancy and country (each Id
    counted once); sorted by NIV, largest first."""
    typed = located.filter(pl.col("Industrial_type") == industrial_type)
    sums = typed.group_by("Occupancy", "Country").agg(TIV=pl.col("TIV").sum(), NIV=pl.col("NIV").sum())
    risks = (located.unique(subset="Id", keep="first", maintain_order=True)
             .group_by("Occupancy", "Country").agg(NumberofRisks=pl.col("RiskCount").sum()))
    return (sums.join(risks, on=["Occupancy", "Country"], how="inner", nulls_equal=True)
            .sort(["Occupancy", "Country"], nulls_last=True)
            .sort("NIV", descending=True, maintain_order=True))


def extracted_sites(failing, threshold):
    """The sites of type 2 whose NIV reaches the threshold, with their area name (R line 727, names line 805)."""
    extracted = failing.filter(pl.col("NIV") >= threshold)
    names = [area_name(country, number) for number, country in enumerate(extracted["Country"].to_list(), start=1)]
    return extracted.with_columns(name=pl.Series(names, dtype=pl.String))


def default_selection(extracted):
    """Positions (from 1) of the sites of the default selection, in the order of R (lines 772-790): the top 20,
    then the largest of each NIV band of the others."""
    niv = extracted["NIV"].to_numpy()
    count = len(niv)
    top = list(range(1, min(TOP, count) + 1))
    others = np.arange(TOP + 1, count + 1)
    selected = list(top)
    if len(others):
        values = niv[others - 1]
        q75, q50, q25 = (np.quantile(values, q) for q in (0.75, 0.50, 0.25))
        per_band = max(1, round(len(others) * BAND_SHARE))
        for band in ((values <= q75) & (values > q50), (values <= q50) & (values > q25), values <= q25):
            members = others[band]
            ordered = members[np.argsort(-niv[members - 1], kind="stable")]
            selected += [int(k) for k in ordered[:per_band]]
    return list(dict.fromkeys(selected))


def _number(value):
    """A number written as R's fwrite does: a whole number without ".0" (13, not 13.0), others in full precision."""
    return str(int(value)) if value.is_integer() and abs(value) < 1e15 else repr(value)


def write_industrial_areas(extracted, folder):
    """One area file per extracted site and YELT_areas_allocation.csv in folder (R lines 763-803)."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    for name, latitude, longitude in zip(extracted["name"], extracted["Latitude"], extracted["Longitude"]):
        point = f"{_number(latitude)},{_number(longitude)}"
        lines = ['"",LAT,lon', f"min,{point}", f"max,{point}"]
        (folder / f"{name}.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    zones = extracted.select(Macro_Zone=pl.col("Country").fill_null("NA"), Area="name")
    zones = zones.with_columns(Sev_type=pl.lit(SEVERITY_TYPE),
                               RunID1=1 / pl.len().over("Macro_Zone")).sort("Macro_Zone", maintain_order=True)
    rows = [["Macro_Zone", *zones["Macro_Zone"]], ["Area", *zones["Area"]], ["Sev_type", *zones["Sev_type"]],
            ["RunID1", *(_number(weight) for weight in zones["RunID1"])]]
    (folder / "YELT_areas_allocation.csv").write_text("\n".join(",".join(row) for row in rows) + "\n",
                                                      encoding="utf-8")


def industrial_sites(sites, referentials, threshold, log):
    """Industrial sites of the exposure before the mapping: {"types": {1: Industrial_1, 2: Industrial_2},
    "summaries": {1: ..., 2: ...}, "extracted": sites reaching the threshold with their area name,
    "selection": positions of the default selection}. Warnings for the sites R leaves out silently."""
    typed = typed_sites(sites, referentials)
    located = typed.filter(_located())
    unplaced = typed.filter((pl.col("Industrial_type") == FAILING_TYPE) & ~_located())
    if unplaced.height:
        log.warning("CHK-INDUSTRIAL-COORD", f"{unplaced.height:,} rows of industrial sites that can fail (NIV "
                    f"{unplaced['NIV'].fill_null(0).sum():,.0f}) have no latitude or longitude: as R, they are left "
                    "out of the industrial sites and cannot become areas.", "SITE", "Latitude, Longitude",
                    hint="geocode these sites in Clymene")
    types = {kind: sites_of_type(located, kind) for kind in (1, 2)}
    summaries = {kind: type_summary(located, kind) for kind in (1, 2)}
    extracted = extracted_sites(types[FAILING_TYPE], threshold)
    if extracted.height == 0:
        largest = types[FAILING_TYPE]["NIV"].max() if types[FAILING_TYPE].height else None
        log.warning("CHK-INDUSTRIAL-NONE", f"no industrial site that can fail reaches the extraction threshold "
                    f"{threshold:,.0f} ({types[FAILING_TYPE].height:,} such sites, largest NIV "
                    f"{'none' if largest is None else f'{largest:,.0f}'}): no area is written. R stops here.",
                    "parameters.xlsx", "sheet Import, Industrial site threshold",
                    hint="lower the threshold to get areas for the ELT of industrial site failure")
    selection = default_selection(extracted) if extracted.height else []
    logger.info(f"Industrial sites: {types[1].height:,} of type 1, {types[2].height:,} of type 2, "
                f"{extracted.height:,} reaching the threshold {threshold:,.0f}, {len(selection)} in the default "
                "selection")
    return {"types": types, "summaries": summaries, "extracted": extracted, "selection": selection}
