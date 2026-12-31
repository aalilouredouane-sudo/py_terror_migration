"""Hazard of a YELT run: one frequency file per macro zone, one severity file per severity type.

Read as in R (yelt/3 -load_hazard_generators.R): every CSV of the hazard folder whose name holds
"Frequency" is a frequency file, "Severity" a severity file; the name of the macro zone, or of the severity
type, is the last part of the file name split on "_" (MM_FAKE_Frequency_CHE.csv: CHE;
MM_FAKE_Severity_Terror.csv: Terror). As in R, the first column is a row number and is ignored.

    Frequency file   one row, columns mean and var: number of events per year of the macro zone
                     (start/0 - inialization_variable.R q_freq / r_freq):
                       var = 0        the same number of events every year (mean)
                       mean >= var    Poisson of parameter mean (the variance given is not used)
                       mean < var     negative binomial with this mean and variance
    Severity file    two rows, columns sev_param1, sev_param2, sev_param3, size, b1: TNT charge of an event
                     (kg), a mixture (p_sev / q_sev):
                       row 1  uniform between sev_param1 and sev_param2, weight size
                       row 2  generalized Pareto (GPD) xi = sev_param1, mu = sev_param2, beta = sev_param3,
                              weight size, capped at b1

R reads the frequency by position (first two columns) and the severity by column name and row position;
the tool reads both by column name. Every problem is added to the IssueLog:

    CHK-HAZARD-FOLDER     no frequency file, or no severity file, in the hazard folder
    CHK-HAZARD-READ       a hazard file cannot be read (encoding, separator)
    CHK-HAZARD-NAME       two files give the same macro zone or severity type
    CHK-FREQ-LAYOUT       a frequency file is not one row with the columns mean and var
    CHK-FREQ-VALUE        mean or var empty, not a number, negative; mean 0 (R stops: YELT-16); var 0 with a
                          mean that is not a whole number
    CHK-FREQ-LAW          var 0 (fixed number of events) or 0 < var < mean (Poisson, var not used) (warnings)
    CHK-SEV-LAYOUT        a severity file is not two rows with the columns sev_param1..3, size, b1
    CHK-SEV-VALUE         a value of the law used is empty or not a number; weights negative or not summing to
                          1; uniform min above max; GPD beta <= 0; GPD xi = 0 (R's formulas divide by xi: every
                          charge of the GPD part NaN, without message); cap not above mu
    CHK-SEV-JOIN          uniform and GPD both used, the uniform does not end at mu (warning: R takes the
                          uniform part up to mu for the floor)
    CHK-HAZARD-ZONE       a macro zone of the allocation has no frequency file (R stops: YELT-18)
    CHK-HAZARD-SEVTYPE    a severity type of the allocation has no severity file (R stops)
    CHK-HAZARD-UNUSED     a frequency or severity file not used by the allocation (warning)
    CHK-SEV-FLOOR         the severity floor is at or above the largest TNT charge of a severity type (cap, the
                          bound mu + beta / |xi| of the GPD if xi < 0 and lower, or uniform max without GPD):
                          above the cap, R stops (YELT-17, test YLT-12); above the bound of a GPD with xi < 0, R
                          draws NaN charges without message; equal, every event gets the largest charge
"""

import math
from dataclasses import dataclass
from pathlib import Path

from tc.common.csv_format import CsvFormatError, parse_number, read_csv_rows

FREQUENCY_TAG = "frequency"
SEVERITY_TAG = "severity"
FREQUENCY_COLUMNS = ("mean", "var")
SEVERITY_COLUMNS = ("sev_param1", "sev_param2", "sev_param3", "size", "b1")
WEIGHT_TOLERANCE = 1e-6                # uniform weight + GPD weight = 1 within this tolerance
_MISSING = {"", "NA"}


@dataclass(frozen=True)
class Frequency:
    """Number of events per year of a macro zone."""
    zone: str
    file: Path
    mean: float
    var: float

    @property
    def law(self):
        """Law used by R: "fixed", "Poisson" or "negative binomial"."""
        if self.var == 0:
            return "fixed"
        return "Poisson" if self.mean >= self.var else "negative binomial"


@dataclass(frozen=True)
class Severity:
    """TNT charge of an event of a severity type: uniform part and GPD part (weights summing to 1)."""
    name: str
    file: Path
    uniform_min: float
    uniform_max: float
    uniform_weight: float
    xi: float
    mu: float
    beta: float
    gpd_weight: float
    cap: float

    @property
    def largest_charge(self):
        """Largest TNT charge drawn: with a GPD part the cap, or the bound mu + beta / |xi| of the GPD when xi < 0
        and it is lower; else the end of the uniform part."""
        if self.gpd_weight > 0:
            return min(self.cap, self.mu - self.beta / self.xi) if self.xi < 0 else self.cap
        return self.uniform_max


@dataclass
class Hazard:
    frequencies: dict                  # macro zone -> Frequency
    severities: dict                   # severity type -> Severity


def hazard_name(path):
    """Macro zone or severity type of a hazard file: last part of its name split on "_" (as R)."""
    return Path(path).stem.split("_")[-1]


def _number(text, decimal):
    try:
        value = parse_number(text, decimal)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def _read(path, log):
    """{column (lower case): [cells]} of a hazard file (first column dropped), the decimal mark; None if unreadable."""
    try:
        rows, csv_format = read_csv_rows(path)
    except (CsvFormatError, OSError) as error:
        log.error("CHK-HAZARD-READ", f"the hazard file cannot be read: {error}", path.name,
                  hint="save it as CSV (UTF-8 or Windows-1252)")
        return None, None
    header = [cell.strip().strip('"').lower() for cell in rows[0]]
    columns = {name: [row[index] for row in rows[1:]] for index, name in enumerate(header) if index > 0}
    return columns, csv_format.decimal


def read_frequency(path, log):
    path = Path(path)
    columns, decimal = _read(path, log)
    if columns is None:
        return None
    rows = len(next(iter(columns.values()), []))
    if any(name not in columns for name in FREQUENCY_COLUMNS) or rows != 1:
        log.error("CHK-FREQ-LAYOUT", f"a frequency file is one row with the columns mean and var: columns "
                  f"{', '.join(columns) or 'none'}, {rows} row(s)", path.name,
                  hint='first line: "",mean,var - second line: 1, the mean, the variance of the number of events per year')
        return None
    values = {}
    for name in FREQUENCY_COLUMNS:
        value = _number(columns[name][0], decimal)
        if value is None or value < 0:
            log.error("CHK-FREQ-VALUE", f"{name} must be a number >= 0: {columns[name][0]!r}", path.name,
                      f"column {name}", hint="give the mean and the variance of the number of events per year")
            return None
        values[name] = value
    frequency = Frequency(hazard_name(path), path, values["mean"], values["var"])
    if frequency.mean == 0:
        log.error("CHK-FREQ-VALUE", "the mean number of events per year is 0: no event can be simulated (R stops: "
                  "YELT-16)", path.name, "column mean",
                  hint="remove the macro zone from the allocation, or give its frequency")
    elif frequency.law == "fixed":
        if not float(frequency.mean).is_integer():
            log.error("CHK-FREQ-VALUE", f"var 0 means exactly {frequency.mean:g} events every year: it must be a whole "
                      "number", path.name, "column mean", hint="give a variance > 0, or a whole number of events")
        else:
            log.warning("CHK-FREQ-LAW", f"var 0: exactly {frequency.mean:g} event(s) every year, no randomness",
                        path.name, "column var", hint="give the variance if the number of events is random")
    elif frequency.var < frequency.mean:
        log.warning("CHK-FREQ-LAW", f"var {frequency.var:g} below the mean {frequency.mean:g}: Poisson of mean "
                    f"{frequency.mean:g}, whose variance is the mean; the variance given is not used (as R)",
                    path.name, "column var", hint="a variance below the mean cannot be reached by the model")
    return frequency


def read_severity(path, log):
    path = Path(path)
    columns, decimal = _read(path, log)
    if columns is None:
        return None
    rows = len(next(iter(columns.values()), []))
    if any(name not in columns for name in SEVERITY_COLUMNS) or rows != 2:
        log.error("CHK-SEV-LAYOUT", f"a severity file is two rows (uniform, then GPD) with the columns "
                  f"{', '.join(SEVERITY_COLUMNS)}: columns {', '.join(columns) or 'none'}, {rows} row(s)", path.name,
                  hint="row 1: uniform min, max, -, weight, -; row 2: GPD xi, mu, beta, weight, cap")
        return None

    def value(name, row, label):
        number = _number(columns[name][row], decimal)
        if number is None:
            log.error("CHK-SEV-VALUE", f"{label} ({name}, row {row + 1}) must be a number: {columns[name][row]!r}",
                      path.name, f"line {row + 2}, column {name}", hint="fill in the parameters of the law")
        return number

    uniform_weight = value("size", 0, "weight of the uniform part")
    gpd_weight = value("size", 1, "weight of the GPD part")
    if uniform_weight is None or gpd_weight is None:
        return None
    ok = True
    if uniform_weight < 0 or gpd_weight < 0 or abs(uniform_weight + gpd_weight - 1) > WEIGHT_TOLERANCE:
        log.error("CHK-SEV-VALUE", f"the weights of the uniform and GPD parts must be >= 0 and sum to 1: "
                  f"{uniform_weight:g} + {gpd_weight:g}", path.name, "column size",
                  hint="e.g. 0.7 and 0.3; 1 and 0 for a uniform law only, 0 and 1 for a GPD only")
        ok = False
    # Values used by R: the uniform bounds always (p_sev), the GPD parameters when the GPD part has a weight.
    uniform_min = value("sev_param1", 0, "uniform minimum")
    uniform_max = value("sev_param2", 0, "uniform maximum")
    mu = value("sev_param2", 1, "GPD mu")
    xi = beta = cap = math.nan
    if gpd_weight > 0:
        xi = value("sev_param1", 1, "GPD xi")
        beta = value("sev_param3", 1, "GPD beta")
        cap = value("b1", 1, "cap")
    else:
        cap = _number(columns["b1"][1], decimal) if columns["b1"][1] not in _MISSING else math.nan
        cap = math.nan if cap is None else cap
    if None in (uniform_min, uniform_max, mu, xi, beta, cap) or not ok:
        return None

    if uniform_weight > 0 and uniform_min > uniform_max:
        log.error("CHK-SEV-VALUE", f"uniform minimum {uniform_min:g} above its maximum {uniform_max:g}", path.name,
                  "line 2", hint="row 1: sev_param1 = minimum, sev_param2 = maximum (kg)")
        ok = False
    if gpd_weight > 0 and beta <= 0:
        log.error("CHK-SEV-VALUE", f"GPD beta must be > 0: {beta:g}", path.name, "line 3, column sev_param3",
                  hint="row 2: sev_param1 = xi, sev_param2 = mu, sev_param3 = beta")
        ok = False
    if gpd_weight > 0 and xi == 0:
        log.error("CHK-SEV-VALUE", "GPD xi must not be 0: R's GPD formulas divide by xi and every charge of the GPD "
                  "part would be NaN", path.name, "line 3, column sev_param1",
                  hint="row 2: sev_param1 = xi (e.g. 0.8); a small value such as 0.001 is close to the exponential law")
        ok = False
    if gpd_weight > 0 and cap <= mu:
        log.error("CHK-SEV-VALUE", f"the cap {cap:g} must be above mu {mu:g}", path.name, "line 3, column b1",
                  hint="b1 is the largest TNT charge drawn (kg)")
        ok = False
    if not ok:
        return None
    if uniform_weight > 0 and gpd_weight > 0 and uniform_max != mu:
        log.warning("CHK-SEV-JOIN", f"the uniform part ends at {uniform_max:g} kg but the GPD starts at mu {mu:g} kg: "
                    "R draws the uniform part up to its maximum but takes it up to mu for the severity floor",
                    path.name, "lines 2-3, column sev_param2", hint="end the uniform part at mu")
    return Severity(hazard_name(path), path, uniform_min, uniform_max, uniform_weight, xi, mu, beta, gpd_weight, cap)


def read_hazard(folder, log):
    """Frequency and severity files of the hazard folder, checked. Files with errors are left out."""
    folder = Path(folder)
    files = sorted((path for path in folder.iterdir() if path.is_file() and path.suffix.lower() == ".csv"),
                   key=lambda path: path.name.lower())
    hazard = Hazard({}, {})
    for tag, reader, target, label in ((FREQUENCY_TAG, read_frequency, hazard.frequencies, "frequency"),
                                       (SEVERITY_TAG, read_severity, hazard.severities, "severity")):
        tagged = [path for path in files if tag in path.stem.lower()]
        if not tagged:
            log.error("CHK-HAZARD-FOLDER", f"no {label} file (name holding {tag.capitalize()}) in {folder}", folder.name,
                      hint=f"e.g. MM_<entity>_{tag.capitalize()}_<{'macro zone' if tag == FREQUENCY_TAG else 'type'}>.csv")
            continue
        names = {}
        for path in tagged:
            names.setdefault(hazard_name(path), []).append(path.name)
        for name, file_names in names.items():
            if len(file_names) > 1:
                log.error("CHK-HAZARD-NAME", f"{len(file_names)} {label} files for {name}: {', '.join(file_names)} "
                          "(R would take the first one)", folder.name,
                          hint=f"keep one {label} file per {'macro zone' if tag == FREQUENCY_TAG else 'severity type'}")
        for path in tagged:
            if len(names[hazard_name(path)]) > 1:
                continue
            item = reader(path, log)
            if item is not None:
                target[hazard_name(path)] = item
    return hazard


def check_hazard_links(hazard, allocation, severity_floor, log, folder_name=""):
    """Every macro zone of the allocation has a frequency, every severity type used a severity; the severity
    floor is below the largest charge of every severity type used."""
    zones = list(dict.fromkeys(allocation.macro_zones))
    used_types = list(dict.fromkeys(severity for run_id in allocation.run_ids
                                    for entries in allocation.zones(run_id).values()
                                    for _, severity, _ in entries))
    missing = [zone for zone in zones if zone not in hazard.frequencies]
    if missing:
        log.error("CHK-HAZARD-ZONE", f"no frequency file for the macro zone(s) {', '.join(missing)} of the allocation "
                  "(R stops: YELT-18)", folder_name,
                  hint=f"add *_Frequency_<zone>.csv to the hazard folder (zones found: "
                       f"{', '.join(sorted(hazard.frequencies)) or 'none'})")
    absent = [name for name in used_types if name not in hazard.severities and name.lower() != "sevxx"]
    if absent:
        log.error("CHK-HAZARD-SEVTYPE", f"no severity file for the severity type(s) {', '.join(absent)} of the "
                  "allocation (R stops)", folder_name,
                  hint=f"the type is the last part of the file name: *_Severity_<type>.csv (types found: "
                       f"{', '.join(sorted(hazard.severities)) or 'none'}); the names must match exactly")
    unused = sorted(set(hazard.frequencies) - set(zones)) + sorted(set(hazard.severities) - set(used_types))
    if unused:
        log.warning("CHK-HAZARD-UNUSED", f"hazard file(s) not used by the allocation: {', '.join(unused)}", folder_name,
                    hint="check the macro zones and severity types of the allocation")
    if severity_floor is None:
        return
    for name in used_types:
        severity = hazard.severities.get(name)
        if severity is not None and severity_floor >= severity.largest_charge:
            effect = ("every event would get this largest charge" if severity_floor == severity.largest_charge
                      else "R stops (YELT-17, test YLT-12)")
            log.error("CHK-SEV-FLOOR", f"the severity floor {severity_floor:g} kg is at or above the largest TNT charge "
                      f"{severity.largest_charge:g} kg of {name}: {effect}",
                      severity.file.name, hint="lower the severity floor (sheet YELT), or raise the cap b1 (or the "
                      "bound mu + beta / |xi| of the GPD when xi < 0)")
