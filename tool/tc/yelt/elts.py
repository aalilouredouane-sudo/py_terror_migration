"""The ELTs of a YELT run, read and weighted as R before the simulation.

R equivalent:
    yelt/3 - retreatement_yelt_first.R lines 17-45: each ELT read (fread), the rows without LAT removed, the rows
        written twice kept once, the columns of the metrics removed (NIV_AXA, NIV_200, NIV_1000, and the older TIV,
        NIV, NIV_100, RISKS, RADIUS), WEIGHT 1 and PROFILE Neutral added when the ELT has none;
    yelt/3 - yelt_generation.R lines 131-219 (weighting 2 is not migrated, DEC-01):

    Equiprobable (weighting 0)  WEIGHT 1, PROFILE Neutral and TNT_SECONDARY_FLOOR 0 on every row: every grid point
                                is an epicentre with the same probability, for every charge
    Predefined (weighting 1)    TNT_SECONDARY_FLOOR of the PROFILE of each row (AREA_PROFILES; 0 for a profile not
                                listed); in Terrorism, for each area whose area file is a map of more than 2 points:
                                the weight of each point for each weight class of the TNT charge,
                                    sum over the targets (codes sorted) of importance at the point x weight of the
                                    target for the class in the region of the city (WEIGHTS)
                                joined to the rows of the ELT on the coordinates rounded to 5 decimals, LAT, LON,
                                WEIGHT and PROFILE then taken from the map. When a target of the map is known
                                ("osm_weights") the columns of the classes replace WEIGHT; otherwise ("entity
                                weights") the WEIGHT of the map is kept (one weight for every charge). Each weighted
                                Terrorism ELT is written as R writes it (Inputs/Weighted_ELTs: here
                                details/weighted_elts/<area>.csv)

Differences with R (validation/docs/r_differences.md): only the ELTs of the areas allocated are read (R reads every
ELT of the folder and stops on one without area file); the targets are matched as whole codes (R looks for the code
anywhere in the WEIGHT text: an unknown code holding a known one, GOVT, would count as GOV); a row of the ELT whose
point is not in the map stops the run with CHK-YELT-MAP-POINT (R writes it with no coordinates); a map whose target
tags hold no known target stops with CHK-AREA-NO-WEIGHT (R stops comparing texts with numbers); so does a map of 2
points or fewer with target tags, with CHK-YELT-WEIGHT (R takes the tags as weights and stops in the simulation).
"""

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from tc.common.csv_format import fwrite_number, fwrite_text

EQUIPROBABLE, PREDEFINED = 0, 1
METRIC_COLUMNS = ("NIV_AXA", "NIV_200", "NIV_1000", "TIV", "NIV", "NIV_100", "RISKS", "RADIUS")
TEXT_COLUMNS = ("PROFILE",)
FLOOR_COLUMN = "TNT_SECONDARY_FLOOR"
ENTITY_WEIGHTS, OSM_WEIGHTS = "entity_weights", "osm_weights"
POINT_DECIMALS = 5
_MISSING = {"", "NA"}


@dataclass
class YeltElt:
    """ELT of an area ready for the simulation.

    table: LAT, LON, TNT, [WEIGHT], PROFILE, loss columns, TNT_SECONDARY_FLOOR, [weight classes], in R's order;
    numbers as floats (missing NaN), PROFILE as text. method: ENTITY_WEIGHTS (column WEIGHT for every charge) or
    OSM_WEIGHTS (one column per weight class)."""
    area: str
    table: pd.DataFrame
    method: str = ENTITY_WEIGHTS
    loss_columns: list = field(default_factory=list)


def _numbers(texts):
    return pd.to_numeric(texts.where(~texts.isin(_MISSING)), errors="raise").astype(float)


def read_yelt_elt(path):
    """An ELT file as the YELT reads it (retreatement_yelt_first.R lines 24-45): DataFrame, numbers as floats.

    WEIGHT stays text when it holds target tags (Terrorism maps), else becomes numbers."""
    texts = pd.read_csv(path, dtype=str, keep_default_na=False, na_filter=False, encoding="utf-8")
    texts = texts[~texts["LAT"].isin(_MISSING)]
    texts = texts[~texts.duplicated(keep="first")].reset_index(drop=True)
    texts = texts[[column for column in texts.columns if column not in METRIC_COLUMNS]]
    table = pd.DataFrame(index=texts.index)
    for column in texts.columns:
        values = texts[column]
        if column in TEXT_COLUMNS:
            table[column] = values
        elif column == "WEIGHT":
            try:
                table[column] = _numbers(values)
            except ValueError:
                table[column] = values
        else:
            table[column] = _numbers(values)
    if "WEIGHT" not in table.columns:
        table["WEIGHT"] = 1.0
    if "PROFILE" not in table.columns:
        table["PROFILE"] = "Neutral"
    return table


def loss_columns(table):
    return [column for column in table.columns
            if column not in ("LAT", "LON", "TNT", "WEIGHT", "PROFILE", FLOOR_COLUMN)]


def _rounded(values):
    return np.round(np.asarray(values, dtype=float), POINT_DECIMALS)


def point_class_weights(area, weights, region):
    """(class weights of each point of a map: array points x classes, True when a known target is in the map).

    R lines 161-191: for each code of the region (sorted), the points whose tags hold it get importance x weights of
    the code added, in that order (the same additions as R)."""
    codes, matrix = weights.target_matrix(region)
    result = np.zeros((len(area.points), len(weights.classes)))
    known = False
    for code, row in zip(codes, matrix):
        indices = [index for index, tags in enumerate(area.tags) if code in tags]
        if not indices:
            continue
        known = True
        importance = np.array([area.tags[index][code] for index in indices])
        result[indices] = result[indices] + importance[:, None] * row[None, :]
    return result, known


def weight_elt(name, table, *, weighting, terrorism, profiles_floor, area=None, weights=None, region=None,
               log=None):
    """YeltElt of an area (R yelt_generation.R lines 131-219 for this area), or None after an error.

    profiles_floor: {PROFILE: TNT_SECONDARY_FLOOR} of AREA_PROFILES; area: tc.inputs.areas.Area of the YELT area
    folder (Terrorism, predefined weights); weights: TargetWeights; region: region of the city of the area."""
    table = table.copy()
    if weighting == EQUIPROBABLE:
        table["WEIGHT"] = 1.0
        table["PROFILE"] = "Neutral"
        table[FLOOR_COLUMN] = 0.0
        return YeltElt(name, table, ENTITY_WEIGHTS, loss_columns(table))
    table[FLOOR_COLUMN] = table["PROFILE"].map(lambda profile: float(profiles_floor.get(profile, 0.0)))
    if not terrorism or area is None or area.layout != "map" or len(area.points) <= 2:
        if not pd.api.types.is_numeric_dtype(table["WEIGHT"]):
            log.error("CHK-YELT-WEIGHT", f"area {name}: the WEIGHT of its ELT holds target tags "
                      f"({table['WEIGHT'].iloc[0]!r}) and its map has 2 points or fewer, so the predefined weights "
                      f"are not computed: R would take the tags as weights and stop in the simulation",
                      area.file.name if area is not None else name,
                      hint="give the points numbers as weights, add points to the map, or choose the equiprobable "
                           "weighting")
            return None
        return YeltElt(name, table, ENTITY_WEIGHTS, loss_columns(table))

    if region not in weights.regions:
        log.error("CHK-AREA-CITY", f"area {name}: its region {region} has no weights in {weights.source}",
                  area.file.name, hint="name the area after a city of CITIES whose region has weights")
        return None
    class_weights, known = point_class_weights(area, weights, region)
    points = area.points.reset_index(drop=True)
    keys = {key: index for index, key in enumerate(zip(_rounded(points["LAT"]), _rounded(points["LON"])))}
    rows = [keys.get(key) for key in zip(_rounded(table["LAT"]), _rounded(table["LON"]))]
    missing = [index for index, row in enumerate(rows) if row is None]
    if missing:
        log.error("CHK-YELT-MAP-POINT", f"{len(missing)} row(s) of the ELT of {name} are at a point that is not in "
                  f"its map {area.file.name} (e.g. LAT {table['LAT'].iloc[missing[0]]!r}, LON "
                  f"{table['LON'].iloc[missing[0]]!r}): R would write them without coordinates", area.file.name,
                  hint="give the YELT the area folder the ELT run used (empty area folder: the copy of the ELT run)")
        return None
    rows = np.array(rows, dtype=int)
    table["LAT"] = points["LAT"].to_numpy(dtype=float)[rows]
    table["LON"] = points["LON"].to_numpy(dtype=float)[rows]
    profiles = points["PROFILE"].to_numpy(dtype=object)
    profiles[profiles == "NA"] = None                     # read.csv reads the text NA as missing
    table["PROFILE"] = profiles[rows]
    if area.weight_kind == "tags":
        if not known:
            log.error("CHK-AREA-NO-WEIGHT", f"area {name}: none of the targets of its tags is in the weights "
                      f"({weights.source}): R stops", area.file.name,
                      hint="use the target codes of Target_mapping, or choose the equiprobable weighting")
            return None
        table = table.drop(columns="WEIGHT")
        for index, column in enumerate(weights.class_columns):
            table[column] = class_weights[rows, index]
        return YeltElt(name, table, OSM_WEIGHTS, loss_columns(table.drop(columns=weights.class_columns)))
    map_weights = pd.to_numeric(points["WEIGHT"].where(~points["WEIGHT"].isin(_MISSING)), errors="coerce")
    table["WEIGHT"] = map_weights.to_numpy(dtype=float)[rows]
    return YeltElt(name, table, ENTITY_WEIGHTS, loss_columns(table))


def write_weighted_elt(elt, path):
    """The weighted ELT as R writes it (fwrite): numbers with 15 significant digits, texts quoted as needed."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    table = elt.table
    columns = []
    for column in table.columns:
        values = table[column].tolist()
        if pd.api.types.is_numeric_dtype(table[column]):
            columns.append([fwrite_number(float(value)) for value in values])
        else:
            columns.append([fwrite_text(None if value is None or value != value else str(value)) for value in values])
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write(",".join(fwrite_text(column) for column in table.columns) + "\n")
        for row in zip(*columns):
            handle.write(",".join(row) + "\n")


def yelt_elts(elt_files, *, weighting, terrorism, referentials, log, areas=None, weights=None, weighted_dir=None):
    """{area: YeltElt} of the areas of a YELT run (None for an area after an error, added to log).

    elt_files: {area: path of its ELT}; areas: {name: Area} of the YELT area folder (Terrorism, predefined weights);
    weights: TargetWeights (referentials.xlsx or the weights file of the parameters); weighted_dir: folder where the
    weighted Terrorism ELTs are written with the predefined weights (R: Inputs/Weighted_ELTs/Run_Central)."""
    profiles = referentials["AREA_PROFILES"]
    floors = {str(profile): float(floor) for profile, floor in zip(profiles["PROFILE"],
                                                                     profiles["TNT_SECONDARY_FLOOR"])}
    cities = dict(zip(referentials["CITIES"]["Name"], referentials["CITIES"]["Continent"]))
    result = {}
    for name, path in elt_files.items():
        elt = weight_elt(name, read_yelt_elt(path), weighting=weighting, terrorism=terrorism, profiles_floor=floors,
                         area=(areas or {}).get(name), weights=weights, region=cities.get(name), log=log)
        result[name] = elt
        if elt is not None and weighted_dir is not None and terrorism and weighting == PREDEFINED:
            write_weighted_elt(elt, Path(weighted_dir) / f"{name}.csv")
    return result
