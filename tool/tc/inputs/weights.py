"""Weights of the targets for the predefined weighting of Terrorism (YELT): the tables WEIGHTS, WEIGHT_TARGETS and
WEIGHT_CLASSES of referentials.xlsx, or a weights file given in the parameters (sheet YELT, Weights file).

A weights file has the layout of www/WEIGHTS_DISTRIBUTION.xlsx of the R tool, read by R in
yelt/3 - yelt_generation.R lines 8-18:

    one sheet per region   Targets, then one column per weight class: share of the attacks of the class that hit
                           this kind of target in the region
    Target_mapping         Targets, Shortname: code of each kind of target in the WEIGHT tags of the maps; -99: left
                           out of the weights
    CLASSES_mapping        class, min, max: the weight classes of the TNT charge (kg), in order

Checks (every problem is added to the IssueLog):

    CHK-WEIGHTS-FILE      the weights file cannot be read; Target_mapping or CLASSES_mapping missing or without
                          their columns; no region sheet; a region sheet without the Targets column or a class
                          column; a weight empty, not a number or negative; a target of Target_mapping missing
                          from a region sheet (R gives the points of this target NaN weights)
    CHK-WEIGHTS-RANGE     the TNT charges of a severity type allocated to a weighted map go beyond the weight
                          classes (R: no class, stops "column(s) not found: NA")
    CHK-AREA-CLASS-WEIGHT a weight class the charges of an area reach has no point of weight > 0 in its map (no
                          target of the map has a weight in this class; R stops "invalid number of intervals")
"""

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

IGNORED_TARGET = "-99"
NOT_REGIONS = ("Target_mapping", "CLASSES_mapping")


@dataclass
class TargetWeights:
    """Weights of the targets: classes (names as given), targets (Targets, Shortname as text), regions {region:
    DataFrame Targets + one column per class}."""
    classes: list
    bounds: list                       # (min, max) of each class, in the order of classes
    targets: pd.DataFrame
    regions: dict
    source: str

    @property
    def class_columns(self):
        """Columns of the classes in the YELT tables: spaces replaced by dots (R yelt_generation.R line 17)."""
        return [name.replace(" ", ".") for name in self.classes]

    def target_matrix(self, region):
        """(codes, matrix) of a region: the weights of each code summed over its kinds of target (two kinds of
        Government share GOV), codes sorted, -99 left out (R lines 161-164: Target_mapping joined to the region,
        aggregate by Shortname)."""
        table = self.regions[region]
        joined = self.targets.merge(table, on="Targets", how="left")
        joined = joined[joined["Shortname"] != IGNORED_TARGET]
        summed = joined.groupby("Shortname", sort=True)[self.classes].sum(min_count=1)
        return list(summed.index), summed.to_numpy(dtype=float)


def referential_weights(referentials):
    """TargetWeights of referentials.xlsx."""
    classes = referentials["WEIGHT_CLASSES"]
    names = [str(name) for name in classes["class"]]
    targets = referentials["WEIGHT_TARGETS"][["Targets", "Shortname"]].copy()
    targets["Shortname"] = targets["Shortname"].map(_code)
    weights = referentials["WEIGHTS"]
    regions = {str(region): table.drop(columns="Region").reset_index(drop=True)
               for region, table in weights.groupby("Region", sort=False)}
    return TargetWeights(names, list(zip(classes["min"], classes["max"])), targets, regions,
                         "WEIGHTS of referentials.xlsx")


def _code(value):
    """Shortname as text: -99 read as a number becomes "-99"."""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).strip()


def _rows(workbook, sheet):
    rows = [list(row) for row in workbook[sheet].iter_rows(values_only=True)]
    while rows and all(value is None for value in rows[-1]):
        rows.pop()
    return rows


def read_weights_file(path, log):
    """TargetWeights of a weights file (layout of www/WEIGHTS_DISTRIBUTION.xlsx), or None after an error."""
    from openpyxl import load_workbook

    path = Path(path)
    name = path.name
    try:
        workbook = load_workbook(path, data_only=True, read_only=True)
    except Exception as error:                                       # any reason: not a workbook, locked...
        log.error("CHK-WEIGHTS-FILE", f"the weights file cannot be read as an Excel workbook: {error}", name,
                  hint="give an .xlsx file with the layout of the weights of the tool")
        return None
    try:
        sheets = list(workbook.sheetnames)
        missing = [sheet for sheet in NOT_REGIONS if sheet not in sheets]
        if missing:
            log.error("CHK-WEIGHTS-FILE", f"sheet(s) {', '.join(missing)} missing", name,
                      hint="sheets: one per region, Target_mapping (Targets, Shortname), CLASSES_mapping "
                           "(class, min, max)")
            return None
        mapping, classes_rows = _rows(workbook, "Target_mapping"), _rows(workbook, "CLASSES_mapping")
        if not mapping or [str(v).strip() for v in mapping[0][:2]] != ["Targets", "Shortname"]:
            log.error("CHK-WEIGHTS-FILE", "Target_mapping must have the columns Targets, Shortname", name,
                      "sheet Target_mapping", hint="first line: Targets, Shortname")
            return None
        if not classes_rows or [str(v).strip() for v in classes_rows[0][:3]] != ["class", "min", "max"]:
            log.error("CHK-WEIGHTS-FILE", "CLASSES_mapping must have the columns class, min, max", name,
                      "sheet CLASSES_mapping", hint="first line: class, min, max")
            return None
        targets = pd.DataFrame([(str(row[0]).strip(), _code(row[1])) for row in mapping[1:] if row[0] is not None],
                               columns=["Targets", "Shortname"])
        classes, bounds = [], []
        for line, row in enumerate(classes_rows[1:], start=2):
            if row[0] is None:
                continue
            if not all(isinstance(value, (int, float)) for value in row[1:3]):
                log.error("CHK-WEIGHTS-FILE", f"class {row[0]}: min and max must be numbers", name,
                          f"sheet CLASSES_mapping, line {line}", hint="min and max of the class in kg")
                return None
            classes.append(str(row[0]).strip())
            bounds.append((float(row[1]), float(row[2])))
        regions, ok = {}, True
        for sheet in sheets:
            if sheet in NOT_REGIONS:
                continue
            rows = _rows(workbook, sheet)
            header = [None if value is None else str(value).strip() for value in (rows[0] if rows else [])]
            absent = [column for column in ["Targets", *classes] if column not in header]
            if absent:
                log.error("CHK-WEIGHTS-FILE", f"region sheet {sheet}: column(s) {', '.join(absent)} missing", name,
                          f"sheet {sheet}", hint="first line: Targets, then one column per class of CLASSES_mapping")
                ok = False
                continue
            index = {column: header.index(column) for column in ["Targets", *classes]}
            data, wrong = [], []
            for line, row in enumerate(rows[1:], start=2):
                if row[index["Targets"]] is None:
                    continue
                values = [row[index[column]] for column in classes]
                if not all(isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0
                           for value in values):
                    wrong.append(line)
                data.append([str(row[index["Targets"]]).strip(), *[float(v) if isinstance(v, (int, float))
                                                                    else np.nan for v in values]])
            if wrong:
                log.error("CHK-WEIGHTS-FILE", f"region sheet {sheet}: weights empty, not numbers or negative", name,
                          f"sheet {sheet}, line(s) {', '.join(map(str, wrong[:5]))}", hint="weights >= 0")
                ok = False
            table = pd.DataFrame(data, columns=["Targets", *classes])
            absent_targets = sorted(set(targets.loc[targets["Shortname"] != IGNORED_TARGET, "Targets"])
                                    - set(table["Targets"]))
            if absent_targets:
                log.error("CHK-WEIGHTS-FILE", f"region sheet {sheet}: target(s) of Target_mapping missing: "
                          f"{', '.join(absent_targets)} (R gives their points NaN weights)", name, f"sheet {sheet}",
                          hint="one line per target of Target_mapping (0 when the target is never hit)")
                ok = False
            regions[sheet] = table
        if not regions:
            log.error("CHK-WEIGHTS-FILE", "no region sheet", name,
                      hint="one sheet per region, named as the Continent of CITIES in referentials.xlsx")
            return None
        return TargetWeights(classes, bounds, targets, regions, name) if ok else None
    finally:
        workbook.close()


def point_class_weights(area, weights, region):
    """(class weights of each point of a map: array points x classes, True when a known target is in the map).

    R yelt/3 - yelt_generation.R lines 161-191: for each code of the region (sorted), the points whose tags hold it
    get importance x weights of the code added, in that order (the same additions as R)."""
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


def charge_range(severity, severity_floor):
    """(lowest, largest) TNT charge drawn for a severity type above the severity floor."""
    law_min = severity.uniform_min if severity.uniform_weight > 0 else severity.mu
    return max(float(severity_floor or 0), float(law_min)), float(severity.largest_charge)


def check_class_weights(allocation, areas, cities, weights, hazard, severity_floor, log):
    """Terrorism with the predefined weights: the weight classes hold every charge of the severity types of the
    weighted maps, and each such map has a point of weight > 0 in every class its charges reach (R cuts the
    charges on the class bounds, include.lowest, then draws the epicentre among the points of weight > 0)."""
    breaks = sorted({value for bound in weights.bounds for value in bound})
    types = {}
    for run_id in allocation.run_ids:
        for entries in allocation.zones(run_id).values():
            for area, severity_type, _ in entries:
                types.setdefault(area, set()).add(severity_type)
    beyond = {}
    for name in allocation.allocated_areas():
        area, region = areas.get(name), cities.get(name)
        if area is None or area.layout != "map" or len(area.points) <= 2 or area.weight_kind != "tags" \
                or region not in weights.regions:
            continue                                   # boxes, entity weights or other checks
        class_weights, known = point_class_weights(area, weights, region)
        if not known:
            continue                                   # CHK-AREA-NO-WEIGHT
        for severity_type in sorted(types.get(name, ())):
            severity = hazard.severities.get(severity_type)
            if severity is None:
                continue                               # CHK-HAZARD-SEVTYPE
            low, high = charge_range(severity, severity_floor)
            if low < breaks[0] or high > breaks[-1]:
                beyond[severity_type] = (low, high, severity.file.name)
            for index, ((lower, upper), class_name) in enumerate(zip(weights.bounds, weights.classes)):
                reached = upper > low and lower < high
                if reached and not (class_weights[:, index] > 0).any():
                    codes, matrix = weights.target_matrix(region)
                    weighted = [code for code, value in zip(codes, matrix[:, index]) if value > 0]
                    log.error("CHK-AREA-CLASS-WEIGHT", f"area {name}: the charges of {severity_type} reach the weight "
                              f"class {class_name} ({lower:g} to {upper:g} kg), but no point of its map has a weight "
                              f"in this class in {region} ({weights.source}): R stops (\"invalid number of "
                              "intervals\")", area.file.name,
                              hint=f"tag in the map points of the targets with a weight in this class "
                                   f"({', '.join(weighted) or 'none in this region'}), or choose the equiprobable "
                                   "weighting")
    for severity_type, (low, high, file_name) in sorted(beyond.items()):
        log.error("CHK-WEIGHTS-RANGE", f"the charges of {severity_type} ({low:g} to {high:g} kg) go beyond the weight "
                  f"classes of {weights.source} ({breaks[0]:g} to {breaks[-1]:g} kg): R gives them no class and stops "
                  "(\"column(s) not found: NA\")", file_name,
                  hint="extend the classes of CLASSES_mapping to the cap of the severity, or lower the cap")
