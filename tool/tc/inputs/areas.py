"""Areas of a run: one CSV per area, and YELT_areas_allocation.csv.

Area file (read by the ELT; read again by the YELT for the predefined weights of Terrorism). The name of
the file, without .csv, is the name of the area. As in R (read.csv(row.names=1), names in upper case), the
first column is the point number and is ignored, and the column names may be in any case. Two layouts
(elt/2 - vulnerability_property.R):

    point map   LON, LAT, PROFILE, WEIGHT, one row per grid point (the epicentres of the area)
    box         LAT, LON, two rows (min, then max): a rectangle that the tool grids. A box reduced to one
                point (min = max) is widened to a square of the size of an industrial site; for industrial
                site failure every box is reduced to its centre, then widened the same way.

    WEIGHT of a point map, one of:
        empty               no target near the point
        a number            weight of the point given by the entity
        target tags         _EDU_0.00625_TRA_0.006: code of a target (WEIGHT_TARGETS of referentials.xlsx)
                            followed by its importance at the point, as many pairs as targets near the point

Allocation file (read by the YELT), without header line, first column = labels:

    MACRO_zone   macro zone of each area (a country: its frequency file, its frequency correlation)
    Area         name of the area (name of its area file and of its ELT)
    Sev_type     severity type of the area (its severity file)
    RunID1 ...   one row per RunID: weight of each area in its macro zone. The events of a macro zone are
                 shared among its areas in proportion to these weights (yelt/3 - yelt_generation.R).

Checks (every problem is added to the IssueLog; the run stops before the calculation if one is an error):

    CHK-AREA-FOLDER       no area file in the area folder
    CHK-AREA-READ         an area file or the allocation cannot be read (encoding, separator)
    CHK-AREA-COLUMNS      the columns are neither those of a point map nor those of a box
    CHK-AREA-COORD        a coordinate is empty, not a number or out of range; a box is not two rows min <= max
    CHK-AREA-POINT        a box is a single point (widened to an industrial site square), or an industrial
                          box is reduced to its centre (warning)
    CHK-AREA-DUPLICATE    the same point twice in a map (warning; Terrorism: error when the two rows differ)
    CHK-AREA-PROFILE      a profile is empty or not in AREA_PROFILES (warning: TNT floor 0, as Neutral)
    CHK-AREA-WEIGHT       Terrorism: a WEIGHT is neither empty, a number >= 0 nor well-formed target tags;
                          numbers and tags mixed in one map
    CHK-AREA-TARGET       Terrorism: a target code unknown to WEIGHT_TARGETS (warning: ignored, as R)
    CHK-ALLOC-FILE        YELT_areas_allocation.csv is missing from the area folder
    CHK-ALLOC-LAYOUT      the allocation is not MACRO_zone, Area, Sev_type, then RunID rows; a cell of these
                          rows is empty; a RunID or an area is given twice
    CHK-ALLOC-WEIGHT      a weight is empty, not a number, or negative
    CHK-ALLOC-SUM         the weights of a macro zone do not sum to 1 for a RunID
    CHK-ALLOC-ZONE        Terrorism: a macro zone is not a country of the frequency correlation (FREQ_CORRELATION)
    CHK-ALLOC-SEVXX       the severity type SevXX written by the import was not renamed
    CHK-ALLOC-MAP         Terrorism, predefined weights: an allocated area has no area file
    CHK-AREA-CITY         Terrorism, predefined weights: an area is not a city of CITIES, or its region has no
                          weights in WEIGHTS
    CHK-AREA-NO-WEIGHT    Terrorism, predefined weights: a map has neither target tags nor weights > 0
"""

import math
import re
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from tc.common.csv_format import CsvFormatError, parse_number, read_csv_rows

ALLOCATION_FILE = "YELT_areas_allocation.csv"
MAP_COLUMNS = ("LON", "LAT", "PROFILE", "WEIGHT")
BOX_COLUMNS = ("LAT", "LON")
SEVXX = "SevXX"                        # severity type written by the import for the industrial sites

# The weights of a macro zone must sum to 1 within this tolerance (1 / 58 written with 8 decimals
# sums to 1.00000004; a weight typed with 4 decimals, e.g. 0.3333 three times, is refused).
SUM_TOLERANCE = 1e-6
# Two points of a map are the same point when they agree to 5 decimals: the ELT joins the points of
# the map to its losses on coordinates rounded to 5 decimals (elt/2 - vulnerability_property.R).
POINT_DECIMALS = 5
# Lines quoted in one message, the others counted.
QUOTED_LINES = 5

_ALLOCATION_LABELS = ("macrozone", "area", "sevtype")
_ALLOCATION_LABELS_SHOWN = ("MACRO_zone", "Area", "Sev_type")
_TARGET_CODE = re.compile(r"^[A-Za-z]+$")
_MISSING = {"", "NA"}                  # R reads the text NA as a missing value (read.csv na.strings)


@dataclass
class Area:
    """One area file, read.

    points: point map: LON, LAT (floats), PROFILE, WEIGHT (texts as written), one row per point;
            box: LAT, LON (floats), rows min and max.
    weight_kind (point map): "tags", "numbers" or "empty" (every WEIGHT empty).
    tags (point map with tags): {code: importance} of each point, in the order of the points.
    weights (point map with numbers): weight of each point (0 for an empty WEIGHT).
    """
    name: str
    file: Path
    layout: str                        # "map" or "box"
    points: pd.DataFrame
    weight_kind: str = ""
    tags: list = field(default_factory=list)
    weights: list = field(default_factory=list)

    @property
    def is_single_point(self):
        return (self.layout == "box" and self.points["LAT"].iloc[0] == self.points["LAT"].iloc[1]
                and self.points["LON"].iloc[0] == self.points["LON"].iloc[1])


@dataclass
class Allocation:
    """YELT_areas_allocation.csv, read: one entry per area (column), weights[run id] in the same order."""
    file: Path
    macro_zones: list
    areas: list
    severity_types: list
    weights: dict                      # run id -> list of weights (floats), one per area

    @property
    def run_ids(self):
        return list(self.weights)

    def program(self, run_id):
        """{macro zone: [(area, severity type, weight), ...]} of a RunID, in the order of the file."""
        program = {}
        for zone, area, severity, weight in zip(self.macro_zones, self.areas, self.severity_types,
                                                self.weights[run_id]):
            program.setdefault(zone, []).append((area, severity, weight))
        return program

    def zones(self, run_id):
        """{macro zone: [(area, severity type, cumulated weight), ...]} of a RunID: the areas with a weight > 0,
        in the order of the file, with the upper bound of their share of the events of the macro zone (R:
        area_program of yelt/3 - yelt_generation.R, its "zones" without the leading 0). The areas with a
        weight of 0 get no event and are left out, as in R.

        R cumsum adds in extended precision (long double) and rounds each partial sum to a double: a running
        sum of doubles drifts in the last bits (1/58 written with 8 decimals: 0.3103448399999999 instead of
        0.31034484). The partial sums are computed exactly and rounded once (math.fsum), as R."""
        zones = {}
        for zone, entries in self.program(run_id).items():
            weights, kept = [], []
            for area, severity, weight in entries:
                weights.append(weight)
                if weight > 0:
                    kept.append((area, severity, math.fsum(weights)))
            zones[zone] = kept
        return zones

    def allocated_areas(self):
        """Areas with a weight > 0 in at least one RunID (the areas the YELT draws events in)."""
        return [area for index, area in enumerate(self.areas)
                if any(weights[index] > 0 for weights in self.weights.values())]


# ------------------------------------------------------------------------------------------ helpers
def _lines(numbers):
    """'line 3' / 'lines 3, 7, 12 and 40 more'."""
    numbers = list(numbers)
    shown = ", ".join(str(number) for number in numbers[:QUOTED_LINES])
    more = f" and {len(numbers) - QUOTED_LINES} more" if len(numbers) > QUOTED_LINES else ""
    return f"line{'s' if len(numbers) > 1 else ''} {shown}{more}"


def _number(text, decimal):
    """Float of a cell, or None when it is not a number."""
    try:
        value = parse_number(text, decimal)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def parse_weight_tags(text):
    """{code: importance} of target tags such as _EDU_0.00625_TRA_0.006. Raises ValueError when the text
    is not a sequence of _CODE_number pairs, or names a code twice."""
    tokens = text.split("_")
    if len(tokens) < 3 or tokens[0] != "" or len(tokens) % 2 == 0:
        raise ValueError("expected _CODE_number pairs, e.g. _EDU_0.00625_TRA_0.006")
    tags = {}
    for code, value in zip(tokens[1::2], tokens[2::2]):
        if not _TARGET_CODE.match(code):
            raise ValueError(f"target code {code!r} is not made of letters")
        if code in tags:
            raise ValueError(f"target {code} given twice")
        try:
            number = float(value.replace(",", "."))
        except ValueError:
            raise ValueError(f"importance {value!r} of {code} is not a number") from None
        if not math.isfinite(number) or number < 0:
            raise ValueError(f"importance {value!r} of {code} is not a number >= 0")
        tags[code] = number
    return tags


def area_files(folder):
    """Area files of a folder: every CSV but the allocation, sorted by name."""
    return sorted((path for path in Path(folder).iterdir()
                   if path.is_file() and path.suffix.lower() == ".csv" and path.name.lower() != ALLOCATION_FILE.lower()),
                  key=lambda path: path.name.lower())


def allocation_file(folder):
    """Path of YELT_areas_allocation.csv in the folder (name in any case), or None."""
    for path in Path(folder).iterdir():
        if path.is_file() and path.name.lower() == ALLOCATION_FILE.lower():
            return path
    return None


# --------------------------------------------------------------------------------------- area files
def _check_coordinates(table, decimal, area_file, log):
    """LAT and LON as floats; an error per column with the lines of the wrong values. None if any is wrong."""
    values = {}
    ok = True
    for column, limit in (("LAT", 90.0), ("LON", 180.0)):
        numbers = [_number(text, decimal) for text in table[column]]
        wrong = [index + 2 for index, number in enumerate(numbers) if number is None or abs(number) > limit]
        if wrong:
            log.error("CHK-AREA-COORD", f"{column} must be a number between -{limit:g} and {limit:g}: "
                      f"{len(wrong)} wrong value(s)", area_file.name, _lines(wrong),
                      hint="fill in every coordinate in decimal degrees (WGS84)")
            ok = False
        values[column] = numbers
    return values if ok else None


def _read_box(name, path, table, decimal, industrial, log):
    coordinates = _check_coordinates(table, decimal, path, log)
    if coordinates is None:
        return None
    if len(table) != 2:
        log.error("CHK-AREA-COORD", f"a box has two rows (min, then max): {len(table)} found", path.name,
                  hint="keep the rows min and max, or give the grid points (columns lon, lat, PROFILE, WEIGHT)")
        return None
    for column in BOX_COLUMNS:
        if coordinates[column][0] > coordinates[column][1]:
            log.error("CHK-AREA-COORD", f"{column} of the first row (min) is above the second row (max): "
                      f"{coordinates[column][0]} > {coordinates[column][1]}", path.name, "lines 2 and 3",
                      hint="first row: minimum latitude and longitude, second row: maximum")
            return None
    points = pd.DataFrame({"LAT": coordinates["LAT"], "LON": coordinates["LON"]}, index=["min", "max"])
    area = Area(name, path, "box", points)
    if industrial and not area.is_single_point:
        log.warning("CHK-AREA-POINT", "industrial site failure: the box is reduced to its centre, then widened to "
                    "a square of the industrial site surface (as R)", path.name,
                    hint="give the site as one point (min = max) to make it explicit")
    elif not industrial and area.is_single_point:
        log.warning("CHK-AREA-POINT", "the box is a single point: it is widened to a square of the industrial "
                    "site surface (200 m by default) gridded at the industrial grid resolution (40 m), as R",
                    path.name, hint="give a box min / max or the grid points to model an area")
    return area


def _read_weights(path, table, decimal, known_targets, log):
    """Kind of the WEIGHT column and tags of each point (Terrorism point map)."""
    kinds, tags, numbers, wrong, unknown = [], [], [], [], {}
    for index, text in enumerate(table["WEIGHT"]):
        line = index + 2
        if text in _MISSING:
            kinds.append("empty")
            tags.append({})
            numbers.append(0.0)
        elif text.startswith("_"):
            try:
                point_tags = parse_weight_tags(text)
            except ValueError as error:
                wrong.append((line, f"{text!r}: {error}"))
                point_tags = {}
            kinds.append("tags")
            tags.append(point_tags)
            numbers.append(0.0)
            if known_targets is not None:
                for code in point_tags:
                    if code not in known_targets:
                        unknown.setdefault(code, []).append(line)
        else:
            number = _number(text, decimal)
            if number is None or number < 0:
                wrong.append((line, f"{text!r} is neither a number >= 0 nor target tags"))
            kinds.append("numbers")
            tags.append({})
            numbers.append(number if number is not None and number >= 0 else 0.0)
    if wrong:
        first_line, first_problem = wrong[0]
        log.error("CHK-AREA-WEIGHT", f"{len(wrong)} WEIGHT value(s) cannot be read, e.g. line {first_line}: "
                  f"{first_problem}", path.name, _lines(line for line, _ in wrong),
                  hint="leave WEIGHT empty, or give a number >= 0, or target tags such as _EDU_0.00625_TRA_0.006")
    for code, lines in unknown.items():
        log.warning("CHK-AREA-TARGET", f"target {code} is not in WEIGHT_TARGETS of referentials.xlsx: it is "
                    f"ignored (as R)", path.name, _lines(lines),
                    hint=f"known targets: {', '.join(sorted(known_targets))}")
    present = set(kinds) - {"empty"}
    if present == {"tags", "numbers"}:
        log.error("CHK-AREA-WEIGHT", "WEIGHT mixes numbers and target tags: R keeps the tags and gives the "
                  "points with a number a weight of 0", path.name,
                  hint="use either target tags or numbers in one area file")
    kind = "tags" if "tags" in present else "numbers" if present else "empty"
    return kind, (tags if kind == "tags" else []), (numbers if kind == "numbers" else [])


def _read_map(name, path, table, decimal, terrorism, known_profiles, known_targets, log):
    coordinates = _check_coordinates(table, decimal, path, log)
    if coordinates is None:
        return None
    points = pd.DataFrame({"LON": coordinates["LON"], "LAT": coordinates["LAT"],
                           "PROFILE": list(table["PROFILE"]), "WEIGHT": list(table["WEIGHT"])})
    area = Area(name, path, "map", points)

    rounded = points.assign(LAT=points["LAT"].round(POINT_DECIMALS), LON=points["LON"].round(POINT_DECIMALS))
    repeated = rounded.duplicated(["LAT", "LON"], keep=False)
    if repeated.any():
        lines = [index + 2 for index in points.index[repeated]]
        differing = rounded[repeated].drop_duplicates().duplicated(["LAT", "LON"]).any()
        if differing and terrorism:
            log.error("CHK-AREA-DUPLICATE", "the same point is given twice with a different PROFILE or WEIGHT: R "
                      "keeps both rows, so the point is drawn as two epicentres", path.name, _lines(lines),
                      hint="keep one row per point (points equal to 5 decimals are the same point)")
        else:
            log.warning("CHK-AREA-DUPLICATE", "the same point is given twice: it is modelled once",
                        path.name, _lines(lines), hint="keep one row per point")

    if not terrorism:                  # conflagration: the ELT sets WEIGHT and PROFILE itself
        area.weight_kind = "empty"
        return area

    if known_profiles is not None:
        unknown = {}
        for index, profile in enumerate(points["PROFILE"]):
            if profile not in known_profiles:
                unknown.setdefault(profile, []).append(index + 2)
        for profile, lines in unknown.items():
            shown = f"profile {profile!r} is not" if profile not in _MISSING else "the profile is empty, it is not"
            log.warning("CHK-AREA-PROFILE", f"{shown} in AREA_PROFILES of referentials.xlsx: TNT secondary floor 0, "
                        "as Neutral", path.name, _lines(lines),
                        hint=f"profiles known: {', '.join(sorted(known_profiles))}")
    area.weight_kind, area.tags, area.weights = _read_weights(path, table, decimal, known_targets, log)
    return area


def read_area(path, log, *, terrorism=True, industrial=False, known_profiles=None, known_targets=None):
    """One area file, checked; None when it cannot be used (the errors are in the log).

    known_profiles / known_targets: PROFILE of AREA_PROFILES and Shortname of WEIGHT_TARGETS (None: not checked).
    """
    path = Path(path)
    name = path.stem
    try:
        rows, csv_format = read_csv_rows(path)
    except (CsvFormatError, OSError) as error:
        log.error("CHK-AREA-READ", f"the area file cannot be read: {error}", path.name,
                  hint="save it as CSV (UTF-8 or Windows-1252), one point per line")
        return None
    header = [cell.upper() for cell in rows[0]]
    columns = header[1:]                # the first column is the point number (R: row.names=1)
    table = pd.DataFrame(rows[1:], columns=header, dtype=str)

    if sorted(columns) == sorted(MAP_COLUMNS) and len(set(columns)) == len(columns):
        return _read_map(name, path, table, csv_format.decimal, terrorism, known_profiles, known_targets, log)
    if sorted(columns) == sorted(BOX_COLUMNS):
        return _read_box(name, path, table, csv_format.decimal, industrial, log)

    hint = ("the first column is the point number (V1), then lon, lat, PROFILE, WEIGHT; or for a box: "
            "a first column (min / max), then LAT, LON")
    if header and header[0] in MAP_COLUMNS:
        hint = f"the first column is the point number (V1) and is not read: here it is {rows[0][0]}. " + hint
    log.error("CHK-AREA-COLUMNS", f"columns {', '.join(rows[0])}: neither a point map (point number, lon, lat, "
              "PROFILE, WEIGHT) nor a box (min / max, LAT, LON)", path.name, "line 1", hint=hint)
    return None


def read_areas(folder, log, *, terrorism=True, industrial=False, known_profiles=None, known_targets=None):
    """Every area file of the folder, checked: {area name: Area}. Areas with errors are left out."""
    folder = Path(folder)
    files = area_files(folder)
    if not files:
        log.error("CHK-AREA-FOLDER", f"no area file (*.csv other than {ALLOCATION_FILE}) in {folder}", folder.name,
                  hint="put one CSV per area in the area folder")
        return {}
    areas = {}
    for path in files:
        area = read_area(path, log, terrorism=terrorism, industrial=industrial, known_profiles=known_profiles,
                         known_targets=known_targets)
        if area is not None:
            areas[area.name] = area
    return areas


# --------------------------------------------------------------------------------------- allocation
def _label(text):
    return re.sub(r"[\s_]", "", text).lower()


def read_allocation(folder, log, *, frequency_countries=None):
    """YELT_areas_allocation.csv of the folder, checked; None when it cannot be used.

    frequency_countries: Terrorism, countries of the frequency correlation (FREQ_CORRELATION); every macro
    zone must be one of them. None (Conflagration): any macro zone.
    """
    folder = Path(folder)
    path = allocation_file(folder)
    if path is None:
        log.error("CHK-ALLOC-FILE", f"{ALLOCATION_FILE} is missing from {folder}", ALLOCATION_FILE,
                  hint="put the allocation of the areas in the area folder of the YELT")
        return None
    try:
        rows, csv_format = read_csv_rows(path)
    except (CsvFormatError, OSError) as error:
        log.error("CHK-AREA-READ", f"the allocation cannot be read: {error}", path.name,
                  hint="save it as CSV (UTF-8 or Windows-1252)")
        return None

    # Columns left empty from top to bottom (a sheet saved with empty cells on the right) are not areas.
    width = len(rows[0])
    kept = [0] + [column for column in range(1, width) if any(row[column] for row in rows)]
    rows = [[row[column] for column in kept] for row in rows]

    labels = [_label(row[0]) for row in rows[:3]]
    if len(rows) < 4 or tuple(labels) != _ALLOCATION_LABELS or len(kept) < 2:
        log.error("CHK-ALLOC-LAYOUT", "the allocation must have the rows MACRO_zone, Area, Sev_type (labels in the "
                  "first column), then one row of weights per RunID, and one column per area", path.name, "lines 1-4",
                  hint=f"first column: {', '.join(_ALLOCATION_LABELS_SHOWN)}, RunID1, RunID2...")
        return None

    ok = True
    for line, (row, shown) in enumerate(zip(rows[:3], _ALLOCATION_LABELS_SHOWN), start=1):
        empty = [column + 1 for column, cell in enumerate(row) if column > 0 and cell in _MISSING]
        if empty:
            log.error("CHK-ALLOC-LAYOUT", f"{shown} is empty for {len(empty)} area(s)", path.name,
                      f"line {line}, column(s) {', '.join(map(str, empty))}", hint=f"fill in the {shown} of every area")
            ok = False
    macro_zones, areas, severity_types = rows[0][1:], rows[1][1:], rows[2][1:]

    seen = {}
    for area in areas:
        seen[area] = seen.get(area, 0) + 1
    twice = sorted(area for area, count in seen.items() if count > 1 and area not in _MISSING)
    if twice:
        log.error("CHK-ALLOC-LAYOUT", f"area(s) given twice: {', '.join(twice)}", path.name, "line 2",
                  hint="give each area once; an area belongs to one macro zone")
        ok = False

    weights = {}
    for line, row in enumerate(rows[3:], start=4):
        run_id = row[0]
        if run_id in _MISSING:
            log.error("CHK-ALLOC-LAYOUT", "the RunID label is empty", path.name, f"line {line}",
                      hint="name every row of weights (RunID1, RunID2...)")
            ok = False
            continue
        if run_id in weights:
            log.error("CHK-ALLOC-LAYOUT", f"RunID {run_id} is given twice", path.name, f"line {line}",
                      hint="give each RunID once")
            ok = False
            continue
        values = []
        for column, text in enumerate(row[1:], start=2):
            value = _number(text, csv_format.decimal)
            if value is None or value < 0:
                log.error("CHK-ALLOC-WEIGHT", f"the weight of {areas[column - 2] or 'an area'} for {run_id} must be a "
                          f"number >= 0: {text!r}", path.name, f"line {line}, column {column}",
                          hint="give a weight to every area (0 to leave it out of the RunID)")
                ok = False
                value = None
            values.append(value)
        weights[run_id] = values
    if not ok:
        return None

    allocation = Allocation(path, macro_zones, areas, severity_types, weights)
    for run_id in allocation.run_ids:
        for zone, entries in allocation.program(run_id).items():
            total = math.fsum(weight for _, _, weight in entries)
            if abs(total - 1) > SUM_TOLERANCE:
                names = ", ".join(f"{area} {weight:g}" for area, _, weight in entries)
                effect = (f"{1 - total:.1%} of the events of {zone} would fall in no area (R drops them without "
                          "message)" if total < 1 else
                          "the areas after a cumulated weight of 1 would get fewer events or none (R)")
                log.error("CHK-ALLOC-SUM", f"the weights of macro zone {zone} sum to {total:.10g} for {run_id}, not 1: "
                          f"{effect}", path.name, f"{run_id}, macro zone {zone} ({names})",
                          hint="the weights of the areas of one macro zone must sum to 1 in every RunID")

    if frequency_countries is not None:
        unknown = sorted(set(macro_zones) - set(frequency_countries))
        if unknown:
            log.error("CHK-ALLOC-ZONE", f"Terrorism: macro zone(s) {', '.join(unknown)} not in the frequency "
                      "correlation of referentials.xlsx (FREQ_CORRELATION): R stops", path.name, "line 1",
                      hint=f"macro zones of Terrorism: {', '.join(sorted(frequency_countries))}")

    renamed = [area for area, severity in zip(areas, severity_types) if severity.lower() == SEVXX.lower()]
    if renamed:
        shown = ", ".join(renamed[:QUOTED_LINES]) + (f" and {len(renamed) - QUOTED_LINES} more"
                                                     if len(renamed) > QUOTED_LINES else "")
        log.error("CHK-ALLOC-SEVXX", f"severity type {SEVXX} written by the import is not renamed for "
                  f"{len(renamed)} area(s): {shown}", path.name, "line 3",
                  hint="replace SevXX by the severity type of the site (name of its severity file, e.g. Industrial)")
    return allocation


# ------------------------------------------------------------------------------- predefined weights
def check_weighted_maps(allocation, areas, cities, regions, log):
    """Terrorism with the predefined weights: the maps the YELT weights.

    allocation: Allocation; areas: {name: Area} of the same folder; cities: {city name: region} (CITIES);
    regions: regions with weights (Region of WEIGHTS; None: not checked, e.g. a weights file given in the
    parameters).
    """
    for name in allocation.allocated_areas():
        area = areas.get(name)
        if area is None:
            log.error("CHK-ALLOC-MAP", f"area {name} is allocated but has no area file ({name}.csv) in the area "
                      "folder: the predefined weights need it", allocation.file.name, f"area {name}",
                      hint=f"put {name}.csv in the area folder of the YELT, or choose the equiprobable weighting")
            continue
        if area.layout != "map" or len(area.points) <= 2:
            continue                   # a box: weight 1 per point (R weights only maps of more than 2 points)
        region = cities.get(name)
        if region is None:
            log.error("CHK-AREA-CITY", f"area {name} is not a city of CITIES in referentials.xlsx: R stops with the "
                      "predefined weights", area.file.name,
                      hint="name the area file after its city as in CITIES (column Name), or choose the "
                           "equiprobable weighting")
        elif regions is not None and region not in regions:
            log.error("CHK-AREA-CITY", f"region {region} of {name} has no weights in WEIGHTS of referentials.xlsx",
                      area.file.name, hint="complete WEIGHTS for this region")
        if area.weight_kind == "empty" or (area.weight_kind == "numbers" and not any(area.weights)):
            log.error("CHK-AREA-NO-WEIGHT", f"area {name} has neither target tags nor a weight > 0: no epicentre can "
                      "be drawn with the predefined weights", area.file.name,
                      hint="give target tags or weights in WEIGHT, or choose the equiprobable weighting")
