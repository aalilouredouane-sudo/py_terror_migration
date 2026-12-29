"""Settings of a run: the sheets of parameters.xlsx that the run type reads, checked and typed.

The same rules as the Check column of the workbook (tc/inputs/parameters.py), applied again by
the tool: the workbook may have been filled without Excel recalculating it, or its checks
ignored. On top of them, what Excel cannot see: folders and files exist, the Notus cube is found
in its folder, the Clymene peril code is known.

Every problem is added to the IssueLog (the run reports them all, then stops before any
calculation). Checks:

    CHK-PARAMETERS-READ     parameters.xlsx cannot be opened, or misses a sheet of the run
    CHK-PARAM-REQUIRED      a required setting is empty
    CHK-PARAM-CHOICE        a value is not one of the values of the drop-down list
    CHK-PARAM-NUMBER        a value is not a number, or not a whole number
    CHK-PARAM-RANGE         a number is out of its bounds
    CHK-PARAM-ONLY-VALUE    a value not allowed with the choices made (Terrorism: 12 TNT charges only)
    CHK-PATH-MISSING        a folder or a file does not exist
    CHK-NOTUS-FILE          no file, or several files, named *Notus_cube*.csv in the Notus folder
    CHK-PERIL-CODE          Clymene peril code unknown (error), or one of the two perils with the same id (warning)
"""

from dataclasses import dataclass, field
from pathlib import Path

from tc.common.layout import PARAMETERS_FILE
from tc.inputs.parameters import (GENERAL_SHEET, NOTUS_PATTERN, RUN_TYPE_SHEETS, SHEET_SPECS, SUPPLEMENTATION_SHEET,
                                  YELT_SHEET, read_parameters_workbook)
from tc.inputs.perils import DEFAULT_CODE, PERILS, SAME_ID_AS_ANOTHER_PERIL, peril_code


@dataclass
class Settings:
    """Checked values of the sheets read by a run: values[sheet][key].

    A setting not used with the choices made (e.g. the industrial settings for Terrorism) is None.
    Folders and files are absolute Paths. Choices hold the value used by the tool (e.g. weighting 0).
    files: input files read and checked before the step (tc/inputs/run_inputs.py), e.g. files["allocation"].
    outputs: what the step wrote for the next runs, saved in run_info.json (tc/run/run_info.py).
    referentials: referentials.xlsx of the tool, read before the input files (tc/inputs/referentials.py).
    """
    inputs_dir: Path
    run_type: str
    values: dict = field(default_factory=dict)
    files: dict = field(default_factory=dict)
    outputs: dict = field(default_factory=dict)
    referentials: object = None

    def get(self, sheet, key):
        return self.values.get(sheet, {}).get(key)

    @property
    def peril(self):
        return self.get(GENERAL_SHEET, "peril")


def _conditions_hold(conditions, sheet, labels):
    """labels[(sheet, key)]: label typed in the workbook (choices compared by their label)."""
    for key, allowed in conditions:
        value = labels.get((sheet, key), labels.get((GENERAL_SHEET, key)))
        if value not in allowed:
            return False
    return True


def _as_number(value):
    """Number of a cell: a number, or a text written with a dot or a comma decimal mark."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).strip().replace("\u00a0", "").replace(" ", "").replace(",", "."))
    except ValueError:
        return None


def _shown(value):
    return f"{int(value):,}" if float(value).is_integer() else repr(float(value))


def _choice_label(spec, value):
    """Label of the drop-down list matching the cell (case and spaces ignored; 12 matches "12"), or None."""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = str(value).strip().lower()
    for label in spec.choices:
        if label.lower() == text:
            return label
    return None


def _check_number(spec, raw, sheet, log, where):
    number = _as_number(raw)
    if number is None:
        log.error("CHK-PARAM-NUMBER", f"{spec.label}: {raw!r} is not a number", PARAMETERS_FILE, where,
                  hint=f"type a number{' (' + spec.unit + ')' if spec.unit else ''}")
        return None
    if spec.kind == "int" and not number.is_integer():
        log.error("CHK-PARAM-NUMBER", f"{spec.label}: {raw!r} is not a whole number", PARAMETERS_FILE, where,
                  hint="type a whole number")
        return None
    bounds = []
    if spec.above is not None and number <= spec.above:
        bounds.append(f"> {_shown(spec.above)}")
    if spec.minimum is not None and number < spec.minimum:
        bounds.append(f">= {_shown(spec.minimum)}")
    if spec.maximum is not None and number > spec.maximum:
        bounds.append(f"<= {_shown(spec.maximum)}")
    if spec.multiple_of is not None and number % spec.multiple_of != 0:
        bounds.append(f"a multiple of {_shown(spec.multiple_of)}")
    if bounds:
        log.error("CHK-PARAM-RANGE", f"{spec.label}: {_shown(number)} must be {' and '.join(bounds)}",
                  PARAMETERS_FILE, where)
        return None
    return int(number) if spec.kind == "int" else number


def _check_path(spec, raw, inputs_dir, log, where):
    path = Path(str(raw).strip().strip('"'))
    if not path.is_absolute():
        path = inputs_dir / path            # relative to the folder of parameters.xlsx
    exists = path.is_dir() if spec.kind == "folder" else path.is_file()
    if not exists:
        what = "folder" if spec.kind == "folder" else "file"
        log.error("CHK-PATH-MISSING", f"{spec.label}: the {what} does not exist: {path}", PARAMETERS_FILE, where,
                  hint=f"give an existing {what}, absolute or relative to the folder of {PARAMETERS_FILE}")
        return None
    return path.resolve()


def _default(spec, sheet, labels):
    for conditions, value in spec.default_by:
        if _conditions_hold(conditions, sheet, labels):
            return value
    return spec.default


def _sheets_of_run(run_type, raw):
    """Sheets read by the run: yelt reads Supplementation only when the supplementation is asked."""
    sheets = list(RUN_TYPE_SHEETS[run_type])
    if run_type == "yelt":
        asked = raw.get(YELT_SHEET, {}).get("supplementation")
        if asked is None or str(asked).strip().lower() != "yes":
            sheets.remove(SUPPLEMENTATION_SHEET)
    return sheets


def load_settings(inputs_dir, run_type, log):
    """Read and check the sheets of parameters.xlsx read by run_type; None when the workbook cannot be read."""
    inputs_dir = Path(inputs_dir).resolve()
    try:
        raw = read_parameters_workbook(inputs_dir / PARAMETERS_FILE, sheets=RUN_TYPE_SHEETS[run_type])
    except Exception as error:     # noqa: BLE001 - any reading problem is reported as an input error
        log.error("CHK-PARAMETERS-READ", f"{PARAMETERS_FILE} cannot be read: {error}", PARAMETERS_FILE,
                  hint=f"use the template {PARAMETERS_FILE} of the tool (sheets {', '.join(RUN_TYPE_SHEETS[run_type])})")
        return None

    settings = Settings(inputs_dir, run_type)
    sheets = _sheets_of_run(run_type, raw)

    # labels of the choices first: the conditions of the other settings are read on them
    labels = {}
    for sheet in sheets:
        for spec in SHEET_SPECS[sheet]:
            value = raw[sheet].get(spec.key)
            if spec.kind == "choice":
                if value is None and spec.default is not None:
                    value = spec.default
                labels[(sheet, spec.key)] = _choice_label(spec, value) if value is not None else None

    for sheet in sheets:
        values = {}
        for spec in SHEET_SPECS[sheet]:
            where = f"sheet {sheet}, {spec.label}"
            if spec.when and not _conditions_hold(spec.when, sheet, labels):
                values[spec.key] = None                # not used with the choices made
                continue
            raw_value = raw[sheet].get(spec.key)
            if raw_value is None:
                default = _default(spec, sheet, labels)
                if default is None:
                    if spec.required:
                        log.error("CHK-PARAM-REQUIRED", f"{spec.label} is required", PARAMETERS_FILE, where,
                                  hint=f"fill it in (example: {spec.example})" if spec.example else "fill it in")
                    values[spec.key] = None
                    continue
                raw_value = default
            values[spec.key] = _check_value(spec, raw_value, sheet, labels, inputs_dir, log, where)
        settings.values[sheet] = values

    _check_notus(settings, log)
    _check_peril_code(settings, log)
    return settings


def _check_value(spec, raw_value, sheet, labels, inputs_dir, log, where):
    if spec.kind == "choice":
        label = _choice_label(spec, raw_value)
        if label is None:
            log.error("CHK-PARAM-CHOICE", f"{spec.label}: {raw_value!r} is not in the list", PARAMETERS_FILE, where,
                      hint=f"choose one of: {', '.join(spec.choices)}")
            return None
        if spec.only_value_when:
            conditions, only, reason = spec.only_value_when
            if _conditions_hold(conditions, sheet, labels) and label != only:
                log.error("CHK-PARAM-ONLY-VALUE", f"{spec.label}: {label} not allowed. {reason}", PARAMETERS_FILE,
                          where, hint=f"choose {only}")
                return None
        return spec.choices[label]
    if spec.kind in ("int", "float"):
        return _check_number(spec, raw_value, sheet, log, where)
    if spec.kind in ("folder", "file"):
        return _check_path(spec, raw_value, inputs_dir, log, where)
    return str(raw_value).strip()


def _check_notus(settings, log):
    """The Notus folder must hold exactly one CSV whose name holds Notus_cube; the setting becomes that file."""
    import_values = settings.values.get("Import")
    if not import_values or import_values.get("notus_folder") is None:
        return
    folder = import_values["notus_folder"]
    found = sorted(path for path in folder.iterdir()
                   if path.is_file() and path.suffix.lower() == ".csv" and NOTUS_PATTERN.lower() in path.name.lower())
    where = "sheet Import, Notus cube folder"
    if len(found) != 1:
        names = ", ".join(path.name for path in found) or "none"
        log.error("CHK-NOTUS-FILE", f"the Notus folder must hold exactly one CSV whose name holds {NOTUS_PATTERN}: "
                  f"{len(found)} found ({names}) in {folder}", PARAMETERS_FILE, where,
                  hint="keep only the Notus cube of the run in this folder, or empty the cell (no Notus cube)")
        import_values["notus_cube"] = None
        return
    import_values["notus_cube"] = found[0]


def _check_peril_code(settings, log):
    """The Clymene peril code, given or the default of the peril (TE / CF); stored as its upper-case code."""
    import_values = settings.values.get("Import")
    if import_values is None:
        return
    given = import_values.get("clymene_peril_code")
    where = "sheet Import, Clymene peril code"
    if given is None:
        import_values["clymene_peril_code"] = DEFAULT_CODE.get(settings.peril)
        return
    code = peril_code(given)
    if code is None:
        log.error("CHK-PERIL-CODE", f"Clymene peril code {given!r} unknown: the tool would keep no layer",
                  PARAMETERS_FILE, where,
                  hint=f"empty the cell (TE / CF), or give one of: {', '.join(PERILS)}")
        import_values["clymene_peril_code"] = None
        return
    if code in SAME_ID_AS_ANOTHER_PERIL:
        other = next(c for c in SAME_ID_AS_ANOTHER_PERIL if c != code)
        log.warning("CHK-PERIL-CODE", f"Clymene peril code {code} has the same id ({PERILS[code][0]}) as {other} "
                    "in the R tool: the layers of both perils are kept", PARAMETERS_FILE, where,
                    hint="known R bug, kept for the parity; to be fixed after the migration")
    import_values["clymene_peril_code"] = code
