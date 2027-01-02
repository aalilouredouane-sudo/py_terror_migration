"""Supplementation files of a YELT run: the non-property LoBs added to the catfiles, read and checked.

The supplementation folder holds the files of the multiline tool (same names, same columns):

    Multiline_miss_factors.csv                  LoBName, MissFactor: share of the events that miss the LoB
    Multiline_severity_correlation_matrix.csv   correlation of the LoB severities (LoB names in the first
                                                column and the first line)
    Multiline_loss_scenarios.csv                fitted LoBs: LoBName, Threshold, RP1, Loss_RP1, RP2, Loss_RP2, Limit
    Distributions_LoB.csv                       fitted LoBs: LoBName, Dist (severity law of each fitted LoB)
    Multiline_loss_custom.csv                   custom LoBs: Percentile, then one loss column per LoB

At least one of Multiline_loss_scenarios.csv and Multiline_loss_custom.csv is needed. The events and their
frequency come from the YELT: each LoB is hit by an event unless missed (miss factor), its severity is
correlated with the property loss of the event (property correlation of the parameters).

R (supplementation/3 - datatreatment.R) reads the files with read.table in the format chosen in the
parameters (English, French, German) and keeps the LoBs in the order of the correlation matrix; the law of
each fitted LoB was a separate file (run_yelt.R hl_read_dist_choices, columns LoBName, Dist). Here the
format is detected, the law file is Distributions_LoB.csv of the folder (columns LoBName and Dist, or
Distribution, or Law), the LoBs keep the order of the correlation matrix as in R.

Checks (every problem is added to the IssueLog):

    CHK-SUPP-FILE         a file is missing: miss factors, correlation, no severity file, no law file
                          for fitted LoBs (R: SUP-23)
    CHK-SUPP-READ         a file cannot be read (encoding, separator, mixed decimal marks)
    CHK-SUPP-COLUMNS      a column is missing
    CHK-SUPP-NUMBER       a cell is not a number
    CHK-SUPP-LOB          a LoB name empty or given twice in a file (R: SUP-19 for the law file)
    CHK-SUPP-LOB-SETS     the files do not list the same LoBs; a fitted LoB without law (R: SUP-21); a law
                          for a LoB that is not fitted (warning, ignored as in R: SUP-18)
    CHK-SUPP-LOB-BOTH     a LoB both fitted and custom
    CHK-SUPP-MISS-FACTOR  miss factor outside [0, 1)
    CHK-SUPP-CORR         correlation matrix: rows and columns not the same LoBs, not symmetric, diagonal
                          not 1, values outside [-1, 1], not positive semi-definite
    CHK-SUPP-CORR-PROPERTY  the matrix with the property LoB (correlation of the parameters with every LoB)
                          not positive semi-definite: R stops "not positive semi definite" (SUP-09)
    CHK-SUPP-SCENARIO     scenario values: threshold >= 0, 1 < RP1 < RP2, threshold < loss 1 < loss 2 <= Limit
                          (warning when Limit equals the loss at RP2)
    CHK-SUPP-LAW          severity law unknown (R: SUP-20); Pareto Right Truncated (warning)
    CHK-SUPP-CUSTOM       custom table: percentiles from 0 to 1 strictly increasing, losses >= 0 not decreasing

Decision helper run (current_laws_only=True): Distributions_LoB.csv is optional, it only gives the current law of
each fitted LoB; an unknown law or a fitted LoB without law is the warning DH-CURRENT-LAW (no current law shown for
the LoB) instead of CHK-SUPP-LAW and CHK-SUPP-LOB-SETS.

The return periods of the scenarios must be above 1 / frequency of the LoB (R: YELT-09, degenerate fit
otherwise): the frequency is the one of the YELT, checked with the simulation.
"""

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from tc.common.csv_format import CsvFormatError, parse_number, read_csv_table

MISS_FACTORS_FILE = "Multiline_miss_factors.csv"
CORRELATION_FILE = "Multiline_severity_correlation_matrix.csv"
SCENARIOS_FILE = "Multiline_loss_scenarios.csv"
DISTRIBUTIONS_FILE = "Distributions_LoB.csv"
CUSTOM_FILE = "Multiline_loss_custom.csv"

LOGNORMAL, WEIBULL, GPD, PARETO_RT = "Lognormal", "Weibull", "Generalized Pareto", "Pareto Right Truncated"
# Accepted spellings of the laws (compared in lower case, spaces collapsed): the names of the multiline tool,
# the names and the Shiny labels of the R tool (run_yelt.R hl_dist_short, hl_dist_labels).
LAW_NAMES = {
    "lognormal": LOGNORMAL, "lognormale": LOGNORMAL, "1/ nb - lognormale": LOGNORMAL,
    "weibull": WEIBULL, "2/ nb - weibull": WEIBULL,
    "generalized pareto": GPD, "generalised pareto": GPD, "gpd": GPD, "3/ nb - generalized pareto": GPD,
    "pareto right truncated": PARETO_RT, "4/ nb - pareto right truncated": PARETO_RT,
}

# canonical column -> accepted headers (lower case, letters and digits only)
MISS_FACTOR_COLUMNS = {"lob": ("lobname", "lob"), "miss_factor": ("missfactor",)}
SCENARIO_COLUMNS = {"lob": ("lobname", "lob"), "threshold": ("threshold",), "return_period_1": ("rp1",),
                    "loss_1": ("lossrp1",), "return_period_2": ("rp2",), "loss_2": ("lossrp2",),
                    "limit": ("limit", "pml")}
DISTRIBUTION_COLUMNS = {"lob": ("lobname", "lob"), "law": ("dist", "distribution", "law")}

SYMMETRY_TOLERANCE = 1e-9
PSD_TOLERANCE = 1e-8                   # R matrixcalc::is.positive.semi.definite: eigenvalues below -1e-8


@dataclass
class Supplementation:
    """Supplementation inputs, the LoBs in the order of the correlation matrix (order of R)."""
    folder: Path
    lobs: list = field(default_factory=list)
    miss_factors: dict = field(default_factory=dict)     # LoB -> float
    correlation: np.ndarray = None                       # in the order of lobs
    scenarios: dict = field(default_factory=dict)        # fitted LoB -> {threshold, return_period_1, ...}
    laws: dict = field(default_factory=dict)             # fitted LoB -> law name (LAW_NAMES values)
    laws_file: bool = False                              # Distributions_LoB.csv was read
    custom_percentiles: np.ndarray = None
    custom_losses: dict = field(default_factory=dict)    # custom LoB -> np.ndarray of losses
    formats: dict = field(default_factory=dict)          # file -> CsvFormat

    def fitted_lobs(self):
        return [lob for lob in self.lobs if lob in self.scenarios]

    def custom_lobs(self):
        return [lob for lob in self.lobs if lob in self.custom_losses]

    def limit(self, lob):
        """PML of a LoB: Limit of its scenario, or the loss of the last percentile of the custom table."""
        return self.scenarios[lob]["limit"] if lob in self.scenarios else float(self.custom_losses[lob][-1])


def _header(text):
    return "".join(character for character in str(text).lower() if character.isalnum())


def _names(items):
    return ", ".join(sorted(items))


class _Reader:
    """Reads the files of one folder into a Supplementation, every problem in the log."""

    def __init__(self, folder, log):
        self.folder, self.log = Path(folder), log
        self.result = Supplementation(Path(folder))
        self.ok = True

    def error(self, code, message, file="", location="", hint=""):
        self.ok = False
        self.log.error(code, message, file, location, hint)

    def table(self, file, required=True):
        path = self.folder / file
        if not path.is_file():
            if required:
                self.error("CHK-SUPP-FILE", "file not found in the supplementation folder", file)
            return None
        try:
            table, csv_format = read_csv_table(path)
        except (CsvFormatError, OSError, UnicodeError) as error:
            self.error("CHK-SUPP-READ", f"the file cannot be read: {error}", file,
                       hint="CSV with one separator (, ; or tab) and one decimal mark in the whole file")
            return None
        self.result.formats[file] = csv_format
        return table, csv_format

    def columns(self, table, expected, file):
        found = {_header(column): column for column in table.columns}
        renames, missing = {}, []
        for canonical, spellings in expected.items():
            match = next((found[spelling] for spelling in spellings if spelling in found), None)
            if match is None:
                missing.append(spellings[0])
            else:
                renames[match] = canonical
        if missing:
            self.error("CHK-SUPP-COLUMNS", f"column(s) missing: {', '.join(missing)} (columns found: "
                       f"{', '.join(map(str, table.columns))})", file, "line 1",
                       hint=f"columns: {', '.join(spellings[0] for spellings in expected.values())}")
            return None
        return table.rename(columns=renames)

    def number(self, text, csv_format, file, location):
        try:
            return parse_number(text, csv_format.decimal)
        except ValueError as error:
            self.error("CHK-SUPP-NUMBER", f"'{text}' is not a number ({error})", file, location)
            return None

    def rows_by_lob(self, table, file):
        seen = set()
        for index, row in table.iterrows():
            line, lob = index + 2, str(row["lob"]).strip()
            if not lob:
                self.error("CHK-SUPP-LOB", "empty LoB name", file, f"line {line}")
            elif lob in seen:
                self.error("CHK-SUPP-LOB", f"LoB {lob} given more than once", file, f"line {line}",
                           hint="one row per LoB")
            else:
                seen.add(lob)
                yield line, lob, row

    # -------------------------------------------------------------------------------- files
    def miss_factors(self):
        loaded = self.table(MISS_FACTORS_FILE)
        if loaded is None:
            return None
        table, csv_format = loaded
        table = self.columns(table, MISS_FACTOR_COLUMNS, MISS_FACTORS_FILE)
        if table is None:
            return None
        return {lob: self.number(row["miss_factor"], csv_format, MISS_FACTORS_FILE, f"line {line} ({lob})")
                for line, lob, row in self.rows_by_lob(table, MISS_FACTORS_FILE)}

    def correlation(self):
        loaded = self.table(CORRELATION_FILE)
        if loaded is None:
            return None
        table, csv_format = loaded
        rows = [str(label).strip() for label in table.iloc[:, 0]]
        columns = [str(label).strip() for label in table.columns[1:]]
        for labels, axis in ((rows, "first column"), (columns, "first line")):
            twice = {label for label in labels if labels.count(label) > 1}
            if twice:
                self.error("CHK-SUPP-LOB", f"LoB(s) {_names(twice)} given more than once in the {axis}",
                           CORRELATION_FILE)
                return None
        if set(rows) != set(columns):
            self.error("CHK-SUPP-CORR", f"the first column and the first line do not list the same LoBs "
                       f"(first column: {', '.join(rows)}; first line: {', '.join(columns)})", CORRELATION_FILE,
                       hint="square matrix with the same LoB names in the first column and the first line")
            return None
        values = np.full((len(rows), len(columns)), np.nan)
        for i, row in enumerate(rows):
            for j, column in enumerate(columns):
                number = self.number(table.iat[i, j + 1], csv_format, CORRELATION_FILE, f"row {row}, column {column}")
                if number is not None:
                    values[i, j] = number
        order = [rows.index(column) for column in columns]       # rows in the order of the columns
        return columns, values[order, :]

    def scenarios(self):
        loaded = self.table(SCENARIOS_FILE, required=False)
        if loaded is None:
            return None
        table, csv_format = loaded
        table = self.columns(table, SCENARIO_COLUMNS, SCENARIOS_FILE)
        if table is None:
            return None
        return {lob: {column: self.number(row[column], csv_format, SCENARIOS_FILE, f"line {line} ({lob}), {column}")
                      for column in SCENARIO_COLUMNS if column != "lob"}
                for line, lob, row in self.rows_by_lob(table, SCENARIOS_FILE)}

    def laws(self, required):
        loaded = self.table(DISTRIBUTIONS_FILE, required=False)
        if loaded is None:
            if required:
                self.error("CHK-SUPP-FILE", "file not found: it gives the severity law of each fitted LoB of "
                           f"{SCENARIOS_FILE}", DISTRIBUTIONS_FILE,
                           hint="columns LoBName, Dist (Lognormal, Weibull, Generalized Pareto, Pareto Right "
                                "Truncated)")
            return None
        table = self.columns(loaded[0], DISTRIBUTION_COLUMNS, DISTRIBUTIONS_FILE)
        if table is None:
            return None
        return {lob: str(row["law"]).strip() for _, lob, row in self.rows_by_lob(table, DISTRIBUTIONS_FILE)}

    def custom(self):
        loaded = self.table(CUSTOM_FILE, required=False)
        if loaded is None:
            return None
        table, csv_format = loaded
        headers = [_header(column) for column in table.columns]
        if "percentile" not in headers:
            self.error("CHK-SUPP-COLUMNS", "column Percentile missing", CUSTOM_FILE, "line 1",
                       hint="first column Percentile, then one column of losses per LoB")
            return None
        percentile = table.columns[headers.index("percentile")]
        lobs = [str(column).strip() for column in table.columns if column != percentile]
        twice = {lob for lob in lobs if lobs.count(lob) > 1 or not lob}
        if not lobs or twice:
            self.error("CHK-SUPP-LOB", f"LoB columns empty or given twice: {_names(twice)}" if lobs
                       else "no LoB column", CUSTOM_FILE, "line 1")
            return None

        def values(column):
            numbers = [self.number(text, csv_format, CUSTOM_FILE, f"line {index + 2}, column {column}")
                       for index, text in enumerate(table[column])]
            return None if any(number is None for number in numbers) else np.array(numbers, dtype=float)

        losses = {lob: values(column) for lob, column in zip(lobs, [c for c in table.columns if c != percentile])}
        return values(percentile), losses


# ------------------------------------------------------------------------------------ checks
def _check_lob_sets(reader, miss_factors, lobs, scenarios, laws, custom_lobs, current_laws_only=False):
    log, reference = reader.log, set(miss_factors)
    both = set(scenarios or ()) & set(custom_lobs or ())
    if both:
        reader.error("CHK-SUPP-LOB-BOTH", f"LoB(s) {_names(both)} both in {SCENARIOS_FILE} and {CUSTOM_FILE}",
                     hint="each LoB is either fitted (scenarios) or custom")
    sets = [(CORRELATION_FILE, set(lobs))]
    if scenarios is not None or custom_lobs is not None:
        sets.append((f"{SCENARIOS_FILE} + {CUSTOM_FILE}", set(scenarios or ()) | set(custom_lobs or ())))
    for file, found in sets:
        missing, extra = reference - found, found - reference
        if missing or extra:
            details = ([f"missing: {_names(missing)}"] if missing else []) + \
                      ([f"not in {MISS_FACTORS_FILE}: {_names(extra)}"] if extra else [])
            reader.error("CHK-SUPP-LOB-SETS", f"LoBs differ from {MISS_FACTORS_FILE} ({'; '.join(details)})", file,
                         hint="every LoB in every file, any order (R stops: \"the inputs are not coherent\")")
    if scenarios and laws is not None:
        missing, extra = set(scenarios) - set(laws), set(laws) - set(scenarios)
        if missing and current_laws_only:
            log.warning("DH-CURRENT-LAW", f"no current law for the fitted LoB(s) {_names(missing)}",
                        DISTRIBUTIONS_FILE, hint="the decision helper proposes one")
        elif missing:
            reader.error("CHK-SUPP-LOB-SETS", f"no law for the fitted LoB(s) {_names(missing)}", DISTRIBUTIONS_FILE,
                         hint="one row per LoB of " + SCENARIOS_FILE)
        if extra:
            log.warning("CHK-SUPP-LOB-SETS", f"law given for LoB(s) not fitted, ignored: {_names(extra)}",
                        DISTRIBUTIONS_FILE)


def _smallest_eigenvalue(matrix):
    return float(np.linalg.eigvalsh(matrix).min())


def _check_correlation(reader, lobs, values, property_correlation):
    if values is None or np.isnan(values).any():
        return
    n = len(lobs)
    asymmetric = [f"{lobs[i]}/{lobs[j]} ({values[i, j]:g} vs {values[j, i]:g})" for i in range(n)
                  for j in range(i + 1, n) if abs(values[i, j] - values[j, i]) > SYMMETRY_TOLERANCE]
    diagonal = [f"{lobs[i]} ({values[i, i]:g})" for i in range(n) if values[i, i] != 1.0]
    outside = [f"{lobs[i]}/{lobs[j]} ({values[i, j]:g})" for i, j in np.argwhere(np.abs(values) > 1.0)]
    for problems, text in ((asymmetric, "not symmetric"), (diagonal, "diagonal not 1"),
                           (outside, "values outside [-1, 1]")):
        if problems:
            reader.error("CHK-SUPP-CORR", f"{text}: {', '.join(problems)}", CORRELATION_FILE)
    if asymmetric or diagonal or outside:
        return
    smallest = _smallest_eigenvalue(values)
    if smallest < -PSD_TOLERANCE:
        reader.error("CHK-SUPP-CORR", f"not positive semi-definite (smallest eigenvalue {smallest:.3g}): these "
                     "correlations cannot hold together", CORRELATION_FILE,
                     hint="lower the inconsistent correlations (e.g. A~B and A~C high but B~C low)")
        return
    if property_correlation is None:
        return
    total = np.ones((n + 1, n + 1))
    total[:n, :n] = values
    total[:n, n] = total[n, :n] = property_correlation
    smallest = _smallest_eigenvalue(total)
    if smallest < -PSD_TOLERANCE:
        reader.error("CHK-SUPP-CORR-PROPERTY", f"with the property correlation {property_correlation:g}, the matrix "
                     f"of the LoBs and the property is not positive semi-definite (smallest eigenvalue "
                     f"{smallest:.3g}); R stops: \"the correlation matrix is not positive semi definite\"",
                     CORRELATION_FILE, hint="lower the property correlation of the Supplementation sheet (with 1, "
                                            "every LoB must be correlated at 1 with the others)")


def _check_scenarios(reader, scenarios):
    for lob, s in (scenarios or {}).items():
        if any(value is None for value in s.values()):
            continue
        problems = []
        if s["threshold"] < 0:
            problems.append("Threshold must be >= 0")
        if s["return_period_1"] <= 1:
            problems.append("RP1 must be above 1")
        if s["return_period_2"] <= s["return_period_1"]:
            problems.append("RP2 must be above RP1")
        if s["loss_1"] <= s["threshold"]:
            problems.append("Loss_RP1 must be above the Threshold")
        if s["loss_2"] <= s["loss_1"]:
            problems.append("Loss_RP2 must be above Loss_RP1")
        if s["limit"] < s["loss_2"]:
            problems.append("Limit must be at least Loss_RP2")
        for problem in problems:
            reader.error("CHK-SUPP-SCENARIO", problem, SCENARIOS_FILE, lob)
        if not problems and s["limit"] == s["loss_2"]:
            reader.log.warning("CHK-SUPP-SCENARIO", "Limit equals Loss_RP2: every loss beyond RP2 is capped",
                               SCENARIOS_FILE, lob)


def _check_laws(reader, laws, scenarios, current_laws_only=False):
    resolved = {}
    for lob, name in (laws or {}).items():
        if lob not in (scenarios or {}):
            continue
        law = LAW_NAMES.get(" ".join(name.split()).lower())
        if law is None and current_laws_only:
            reader.log.warning("DH-CURRENT-LAW", f"unknown severity law '{name}': no current law shown",
                               DISTRIBUTIONS_FILE, lob, hint=f"allowed: {LOGNORMAL}, {WEIBULL}, {GPD}, {PARETO_RT}")
            continue
        if law is None:
            reader.error("CHK-SUPP-LAW", f"unknown severity law '{name}'", DISTRIBUTIONS_FILE, lob,
                         hint=f"allowed: {LOGNORMAL}, {WEIBULL}, {GPD}, {PARETO_RT}")
            continue
        if law == PARETO_RT and not current_laws_only:
            reader.log.warning("CHK-SUPP-LAW", f"{PARETO_RT} has one free parameter and generally cannot match both "
                               "scenarios", DISTRIBUTIONS_FILE, lob, hint=f"prefer {GPD}")
        resolved[lob] = law
    return resolved


def _check_custom(reader, percentiles, losses):
    if percentiles is None:
        return
    if len(percentiles) < 2:
        reader.error("CHK-SUPP-CUSTOM", "at least two percentiles are needed", CUSTOM_FILE, "Percentile")
        return
    if np.any(np.diff(percentiles) <= 0):
        reader.error("CHK-SUPP-CUSTOM", "percentiles must increase strictly", CUSTOM_FILE, "Percentile")
    if percentiles[0] != 0.0 or percentiles[-1] != 1.0:
        reader.error("CHK-SUPP-CUSTOM", f"percentiles must go from 0 to 1 (found {percentiles[0]:g} to "
                     f"{percentiles[-1]:g})", CUSTOM_FILE, "Percentile",
                     hint="percentile 0: the threshold of the LoB, percentile 1: its PML")
    for lob, values in losses.items():
        if values is None:
            continue
        if values[0] < 0:
            reader.error("CHK-SUPP-CUSTOM", "losses must be >= 0", CUSTOM_FILE, lob)
        if np.any(np.diff(values) < 0):
            reader.error("CHK-SUPP-CUSTOM", "losses must not decrease when the percentile increases", CUSTOM_FILE, lob)


def read_supplementation(folder, log, property_correlation=None, current_laws_only=False):
    """Read and check the supplementation folder; the Supplementation, or None when there are errors.
    current_laws_only: decision helper run, Distributions_LoB.csv optional (see the module docstring)."""
    reader = _Reader(folder, log)
    miss_factors = reader.miss_factors()
    correlation = reader.correlation()
    scenarios = reader.scenarios()
    custom = reader.custom()
    custom_percentiles, custom_losses = custom if custom is not None else (None, None)
    if not (reader.folder / SCENARIOS_FILE).is_file() and not (reader.folder / CUSTOM_FILE).is_file():
        reader.error("CHK-SUPP-FILE", f"no severity file: give {SCENARIOS_FILE} (fitted LoBs, with "
                     f"{DISTRIBUTIONS_FILE}) and/or {CUSTOM_FILE} (custom LoBs)", reader.folder.name)
    laws = reader.laws(required=bool(scenarios) and not current_laws_only)

    lobs, values = correlation if correlation is not None else ([], None)
    if miss_factors is not None and correlation is not None:
        _check_lob_sets(reader, miss_factors, lobs, scenarios, laws, custom_losses, current_laws_only)
    for lob, value in (miss_factors or {}).items():
        if value is not None and not 0.0 <= value < 1.0:
            reader.error("CHK-SUPP-MISS-FACTOR", f"miss factor {value:g} outside [0, 1)", MISS_FACTORS_FILE, lob,
                         hint="0: the LoB is hit by every event; 0.2: 20 % of the events miss it")
    _check_correlation(reader, lobs, values, property_correlation)
    _check_scenarios(reader, scenarios)
    resolved_laws = _check_laws(reader, laws, scenarios, current_laws_only)
    _check_custom(reader, custom_percentiles, custom_losses or {})
    if not reader.ok:
        return None
    result = reader.result
    result.lobs, result.correlation = lobs, values
    result.miss_factors = {lob: miss_factors[lob] for lob in lobs}
    result.scenarios = scenarios or {}
    result.laws = resolved_laws
    result.laws_file = laws is not None
    result.custom_percentiles, result.custom_losses = custom_percentiles, custom_losses or {}
    return result
