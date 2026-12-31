"""Simulation of the YELT, as R: events of each year, their area, TNT charge, epicentre and losses.

R equivalent: yelt/3 - yelt_functions.R get_YELT (lines 95-462, Mode "YELT", linear interpolation) and get_sim_QT
(lines 28-43), called by yelt/3 - yelt_generation.R line 296 with seed 0. For each RunID and each macro zone:

    1. number of events of each year: correlated uniforms of the countries (tc.yelt.laws.FrequencyCorrelation),
       the column of the macro zone, q_freq of its frequency;
    2. area of each event: a uniform cut by the cumulated weights of the areas of the macro zone (allocation);
    3. for each area (order of the allocation): TNT charge of each of its events, q_sev of a uniform drawn above
       p_sev(severity floor); weight class of the charge (WEIGHT for an area with one weight for every charge);
       for each class (order of first appearance among the charges): epicentre of each event, a uniform cut by
       the cumulated weights of the points of the area (points with a weight > 0, in the order of their
       "LAT LON" text then TNT, as data.table sorts); TNT charge raised to the TNT_SECONDARY_FLOOR of the point
       when it is above the severity floor; losses interpolated linearly between the two TNT of the ELT around
       the charge, at that point;
    4. events back in their drawn order, years without event added (AREA No_Attacks, zeros), EVENTID from the
       first event ID; losses times (1 + PGF) (1 + PEA) (1 + DQR); TOTAL_LOSS; every loss of an event whose
       total is below the materiality threshold set to 0;
    5. KPI of the macro zone (get_sim_QT): mean of the yearly losses, the year at the 99.5 % of the yearly
       losses (its loss and its events), mean of the yearly losses from it up.

The macro zones of a RunID are then put together, their years without event removed and added once, the events
ordered by year (macro zones in the order of the allocation) and numbered again.

Draws (tc.yelt.draws): R's seeds give the structure of the draws, kept here: the numbers of events come from the
same normals for every macro zone and every RunID (R: set.seed(0) before each, which makes the macro zones
correlated as the matrix); the areas and charges of a macro zone come from one stream that starts again for the
area draw and for each area (R: set.seed of the country before each; R tool KNOWN_ISSUES YELT-28), the same in
every RunID. R's generator itself is not reproduced (decision of 2026-12-25): the YELT equals R's in law; with the
draws R made (GivenDraws, test YLT-005) it equals R's event by event.

Differences with R (validation/docs/r_differences.md): the uniforms of the charges stay below 1 (numpy's can round
to 1 above a floor, where q_sev gives NaN; R's stay below 1 - 2^-32); an event drawn above the last cumulated
weight of the areas of a macro zone (weights summing to 1 within 1e-6, CHK-ALLOC-SUM) goes to the last area (R
gives it no area: cut gives NA); an area with no event is skipped (R stops with entity weights: YELT-29).
"""

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from tc.yelt.elts import ENTITY_WEIGHTS, FLOOR_COLUMN
from tc.yelt.laws import frequency_correlation, p_sev, q_freq, q_sev, simulated_correlation

NO_ATTACKS = "No_Attacks"
KPI_PERCENTILE = 0.995
FREQUENCY_STREAM = ("frequency",)
ID_COLUMNS = ["EVENTID", "YEAR", "AREA", "LAT", "LON", "TNT"]
TOTAL_COLUMN = "TOTAL_LOSS"
SCENARIO_COLUMNS = ["EVENTID", "YEAR", "AREA", "LAT", "LON", "TNT", TOTAL_COLUMN]


def adjustment_factor(pgf, pea, dqr):
    """Factor applied to every simulated loss (R run_yelt.R line 173: DQR_factor)."""
    return (1 + pgf) * (1 + pea) * (1 + dqr)


@dataclass(frozen=True)
class SimulationSettings:
    years: int                     # simulated years (R YELT_trial_full_size)
    severity_floor: float          # kg TNT (R TNT_floor)
    factor: float = 1.0            # adjustment_factor(PGF, PEA, DQR)
    materiality: float = 50_000.0  # R loss_materiality_treshold
    first_event_id: int = 1        # R start_event_id


@dataclass
class MacroZoneYelt:
    """YELT of a macro zone of a RunID (R yearly_sim of get_YELT) and its KPI (R get_sim_QT)."""
    zone: str
    table: pd.DataFrame
    mean: float
    scenario_year: int
    scenario_loss: float
    tail_mean: float
    yearly_sd: float = 0.0                      # standard deviation of the yearly losses (not in R)
    frequency_correlation: np.ndarray = None    # simulated correlation of the countries (R MM_Frequency_...)

    @property
    def scenario_detail(self):
        return self.table.loc[self.table["YEAR"] == self.scenario_year, SCENARIO_COLUMNS].reset_index(drop=True)


@dataclass
class RunYelt:
    """YELT of a RunID: its macro zones and the table of all of them (R Macro_Zones_simu_results[[runID]])."""
    run_id: str
    macro_zones: dict = field(default_factory=dict)
    table: pd.DataFrame = None


def r_character(value):
    """as.character of a double as paste writes it (15 significant digits)."""
    text = f"{value:.15g}"
    if "e" in text:
        mantissa, exponent = text.split("e")
        text = f"{mantissa}e{exponent[0]}{int(exponent[1:]):02d}"
    return text


class AreaTable:
    """ELT of an area ready for the draws (R tmp_Stoch_loss_tables after its order): rows sorted by "LAT LON"
    text (byte order, as data.table's order) then TNT, first row of each point, TNT grid, losses."""

    def __init__(self, elt, weight_columns):
        table = elt.table
        keys = [f"{r_character(lat)} {r_character(lon)}" for lat, lon in zip(table["LAT"], table["LON"])]
        charges = table["TNT"].to_numpy(dtype=float)
        order = sorted(range(len(table)), key=lambda index: (keys[index], charges[index]))
        table = table.iloc[order].reset_index(drop=True)
        self.area = elt.area
        self.method = elt.method
        self.lat = table["LAT"].to_numpy(dtype=float)
        self.lon = table["LON"].to_numpy(dtype=float)
        self.tnt = table["TNT"].to_numpy(dtype=float)
        self.floor = table[FLOOR_COLUMN].to_numpy(dtype=float)
        self.loss_columns = list(elt.loss_columns)
        self.losses = table[self.loss_columns].to_numpy(dtype=float)
        self.grid = np.unique(self.tnt)
        points = table[["LAT", "LON"]]
        self.first_rows = np.flatnonzero(~points.duplicated().to_numpy())
        self.weights = {column: table[column].to_numpy(dtype=float) for column in weight_columns
                        if column in table.columns}

    def class_of(self, charges, classes, bounds):
        """Weight class of each charge (R cut on the bounds of CLASSES_mapping, include.lowest): the class name,
        or WEIGHT for an area with entity weights; None above the last bound (R: NA)."""
        if self.method == ENTITY_WEIGHTS:
            return np.array(["WEIGHT"] * len(charges), dtype=object)
        breaks = np.array(sorted({value for bound in bounds for value in bound}), dtype=float)
        index = np.searchsorted(breaks, charges, side="left")
        index = np.where(charges == breaks[0], 1, index)
        names = np.array(list(classes) + [None], dtype=object)
        return names[np.where((index >= 1) & (index < len(breaks)), index - 1, len(classes))]

    def epicentres(self, column, uniforms):
        """Row of the epicentre of each event (first row of its point) for a weight class (R: cut of the
        uniforms on the cumulated weights of the points with a weight > 0)."""
        weights = self.weights[column][self.first_rows]
        with np.errstate(invalid="ignore"):
            candidates = self.first_rows[weights > 0]
        values = self.weights[column][candidates]
        breaks = np.concatenate(([0.0], np.cumsum(values) / np.sum(values)))
        index = np.clip(np.searchsorted(breaks, uniforms, side="left"), 1, len(candidates))
        return candidates[index - 1]

    def interpolate(self, rows, charges):
        """Losses of the events at their epicentre row for their charge (R linear interpolation)."""
        interval = np.searchsorted(self.grid, charges, side="left") - 1
        if (interval < 0).any() or (interval >= len(self.grid) - 1).any():
            raise ValueError(f"area {self.area}: a TNT charge outside the TNT of its ELT "
                             f"({self.grid[0]:g} to {self.grid[-1]:g} kg)")
        low = rows + interval
        high = low + 1
        t_low, t_high = self.tnt[low][:, None], self.tnt[high][:, None]
        loss_low, loss_high = self.losses[low], self.losses[high]
        return loss_low + (loss_high - loss_low) / (t_high - t_low) * (charges[:, None] - t_low)


def macro_zone_events(zone, entries, counts, tables, *, severities, settings, weights, stream):
    """Events of a macro zone in their drawn order: area, LAT, LON, TNT and losses (R get_YELT lines 153-307).

    entries: [(area, severity type, cumulated weight)] of the macro zone (Allocation.zones); counts: events per
    year; tables: {area: AreaTable}; weights: TargetWeights (classes and bounds; None without predefined
    weights); stream: callable giving the draws of the macro zone, started again at each call (R set.seed of the
    country)."""
    total = int(counts.sum())
    upper = np.array([cumulated for _, _, cumulated in entries], dtype=float)
    u = stream().uniform(total)
    area_index = np.minimum(np.searchsorted(upper, u, side="left"), len(entries) - 1)
    loss_columns = tables[entries[0][0]].loss_columns
    lat, lon, tnt = np.zeros(total), np.zeros(total), np.zeros(total)
    losses = np.zeros((total, len(loss_columns)))
    for index, (area, severity_type, _) in enumerate(entries):
        events = np.flatnonzero(area_index == index)
        draws = stream()
        if events.size == 0:
            continue
        table = tables[area]
        if table.loss_columns != loss_columns:
            raise ValueError(f"the ELT of {area} has other loss columns than the ELT of {entries[0][0]} "
                             f"(R stops: YELT-20)")
        severity = severities[severity_type]
        q_floor = p_sev(np.array([float(settings.severity_floor)]), severity)[0]
        charges = q_sev(draws.uniform(events.size, low=q_floor, high=1.0), severity)
        classes = table.class_of(charges, weights.class_columns if weights else [],
                                 weights.bounds if weights else [])
        if any(name is None for name in classes):
            raise ValueError(f"area {area}: a TNT charge above the last weight class")
        rows = np.zeros(events.size, dtype=int)
        for name in pd.unique(classes):
            chosen = np.flatnonzero(classes == name)
            rows[chosen] = table.epicentres(name, draws.uniform(chosen.size))
        floors = table.floor[rows]
        raised = (floors > settings.severity_floor) & (charges < floors)
        charges = np.where(raised, floors, charges)
        lat[events], lon[events], tnt[events] = table.lat[rows], table.lon[rows], charges
        losses[events] = table.interpolate(rows, charges)
    areas = np.array([entries[i][0] for i in area_index], dtype=object)
    return areas, lat, lon, tnt, losses, loss_columns


def _with_null_years(years_of_events, areas, lat, lon, tnt, losses, years):
    """Events plus one row of zeros (AREA No_Attacks) for each year without event, ordered by year (stable)."""
    null_years = np.setdiff1d(np.arange(1, years + 1), years_of_events)
    year = np.concatenate((years_of_events, null_years))
    order = np.argsort(year, kind="stable")
    pad = len(null_years)
    return (year[order], np.concatenate((areas, np.array([NO_ATTACKS] * pad, dtype=object)))[order],
            np.concatenate((lat, np.zeros(pad)))[order], np.concatenate((lon, np.zeros(pad)))[order],
            np.concatenate((tnt, np.zeros(pad)))[order],
            np.concatenate((losses, np.zeros((pad, losses.shape[1]))))[order])


def _table(year, areas, lat, lon, tnt, losses, loss_columns, first_event_id, total=None):
    frame = pd.DataFrame({"EVENTID": np.arange(first_event_id, first_event_id + len(year)), "YEAR": year,
                          "AREA": areas, "LAT": lat, "LON": lon, "TNT": tnt})
    frame = pd.concat([frame, pd.DataFrame(losses, columns=loss_columns)], axis=1)
    if total is not None:
        frame[TOTAL_COLUMN] = total
    return frame


def kpi(table, years):
    """(mean, scenario year, scenario loss, tail mean, standard deviation) of the yearly losses of a YELT (R
    get_sim_QT, percentile 0.995; the standard deviation is not in R)."""
    yearly = np.bincount(table["YEAR"].to_numpy(), weights=table[TOTAL_COLUMN].to_numpy(), minlength=years + 1)[1:]
    order = np.argsort(yearly, kind="stable")
    position = int(np.ceil(years * KPI_PERCENTILE)) - 1
    scenario_year = int(order[position]) + 1
    return float(np.mean(yearly)), scenario_year, float(yearly[scenario_year - 1]), \
        float(np.mean(yearly[order[position:]])), float(np.std(yearly, ddof=1)) if years > 1 else 0.0


def simulate_macro_zone(zone, entries, uniforms, tables, *, frequency, severities, settings, weights, stream):
    """MacroZoneYelt of a macro zone (R get_YELT lines 147-345)."""
    counts = q_freq(uniforms, frequency).astype(np.int64)
    areas, lat, lon, tnt, losses, loss_columns = macro_zone_events(
        zone, entries, counts, tables, severities=severities, settings=settings, weights=weights, stream=stream)
    years_of_events = np.repeat(np.arange(1, settings.years + 1), counts)
    year, areas, lat, lon, tnt, losses = _with_null_years(years_of_events, areas, lat, lon, tnt, losses,
                                                          settings.years)
    losses = losses * settings.factor
    total = losses.sum(axis=1)
    small = total < settings.materiality
    losses[small] = 0.0
    total[small] = 0.0
    table = _table(year, areas, lat, lon, tnt, losses, loss_columns, settings.first_event_id, total)
    mean, scenario_year, scenario_loss, tail_mean, sd = kpi(table, settings.years)
    return MacroZoneYelt(zone, table, mean, scenario_year, scenario_loss, tail_mean, sd)


def country_order(correlation_names, macro_zones, terrorism):
    """Countries of the draws as R (get_YELT lines 114-126): the countries of the frequency correlation sorted,
    plus in Conflagration the other macro zones sorted; their position gives the stream of the areas and charges
    of each macro zone (R seed_country)."""
    names = sorted(correlation_names)
    if not terrorism:
        names += sorted(set(macro_zones) - set(names))
    return names


def frequency_correlation_of(referentials, macro_zones, terrorism):
    """(FrequencyCorrelation or None, errors) of a YELT run (R get_YELT lines 114-123): FREQ_CORRELATION of the
    referentials in Terrorism; in Conflagration the identity of its countries and of the other macro zones."""
    table = referentials.frequency_correlation
    if terrorism:
        return frequency_correlation(table.to_numpy(dtype=float), list(table.columns))
    names = country_order(list(table.columns), macro_zones, False)
    return frequency_correlation(np.eye(len(names)), names)


def simulate(allocation, elts, *, hazard, correlation, settings, weights, draws, terrorism):
    """{RunID: RunYelt} of a YELT run (R get_YELT, Mode YELT, seed 0).

    allocation: tc.inputs.areas.Allocation; elts: {area: YeltElt} (tc.yelt.elts.yelt_elts); hazard:
    tc.inputs.hazard.Hazard; correlation: FrequencyCorrelation of the countries (identity of the macro zones in
    Conflagration); weights: TargetWeights (weight classes); draws: tc.yelt.draws source."""
    zones_of_runs = {run_id: allocation.zones(run_id) for run_id in allocation.run_ids}
    macro_zones = list(next(iter(zones_of_runs.values())))
    countries = country_order(correlation.names, macro_zones, terrorism)
    weight_columns = (list(weights.class_columns) if weights else []) + ["WEIGHT"]
    tables = {area: AreaTable(elt, weight_columns) for area, elt in elts.items() if elt is not None}
    results = {}
    for run_id, program in zones_of_runs.items():
        run = RunYelt(run_id)
        for zone, entries in program.items():
            normals = draws.stream(FREQUENCY_STREAM).normal((settings.years, len(correlation.drawn)))
            countries_uniforms = correlation.uniforms(normals)
            uniforms = countries_uniforms[:, list(correlation.names).index(zone)]
            key = ("zones", countries.index(zone) + 1)
            run.macro_zones[zone] = simulate_macro_zone(
                zone, entries, uniforms, tables, frequency=hazard.frequencies[zone], severities=hazard.severities,
                settings=settings, weights=weights, stream=lambda key=key: draws.stream(key))
            run.macro_zones[zone].frequency_correlation = simulated_correlation(countries_uniforms)
        run.table = combine(run.macro_zones.values(), settings)
        results[run_id] = run
    return results


def combine(macro_zones, settings):
    """YELT of a RunID from the YELT of its macro zones (R get_YELT lines 425-450)."""
    tables = [yelt.table for yelt in macro_zones]
    table = pd.concat(tables, ignore_index=True)
    table = table[table["AREA"] != NO_ATTACKS]
    null_years = np.setdiff1d(np.arange(1, settings.years + 1), table["YEAR"].to_numpy())
    zeros = pd.DataFrame(0.0, index=range(len(null_years)), columns=table.columns)
    zeros["YEAR"] = null_years
    zeros["AREA"] = NO_ATTACKS
    zeros["EVENTID"] = 0
    table = pd.concat([table, zeros], ignore_index=True)
    table = table.iloc[np.argsort(table["YEAR"].to_numpy(), kind="stable")].reset_index(drop=True)
    table["EVENTID"] = np.arange(settings.first_event_id, settings.first_event_id + len(table))
    return table
