"""Parameter workbook: parameters.xlsx at the root of the input folder.

The workbook is filled once per entity and peril. Each run type reads only its sheets:

    import            General + Import
    elt               General + ELT
    yelt              General + YELT (+ Supplementation when the supplementation is asked)
    decision-helper   General + YELT + Supplementation (the YELT is simulated for the frequency)

Sheets:
    Read me          how to fill the workbook, colours and checks (not read by the tool)
    General          entity, peril, currency, referentials: shared by every run type
    Import, ELT, YELT, Supplementation
                     one row per setting:
                     A key (hidden) | B section | C parameter | D value | E unit | F description | G check | H example
    Lists            (hidden) allowed values of the drop-down lists

One list of parameter specifications drives both the generation of the workbook (layout,
drop-down lists, live checks in Excel) and its reading, so the two can never diverge.
Values are found by their key (hidden column A): rows can be moved or relabelled without
breaking the reading. Built as the parameters.xlsx of the multiline tool.

The R tool read one CSV of parameters per step (templates/parameters_*.csv of the R repo).
The R name of each setting kept is ParameterSpec.r_name; R_SETTINGS_NOT_KEPT gives the others
and why.
"""

from dataclasses import dataclass, field
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from tc import __version__
from tc.common.layout import PARAMETERS_FILE

README_SHEET = "Read me"
GENERAL_SHEET = "General"
IMPORT_SHEET = "Import"
ELT_SHEET = "ELT"
YELT_SHEET = "YELT"
SUPPLEMENTATION_SHEET = "Supplementation"
LISTS_SHEET = "Lists"
FIRST_ROW = 6                     # first setting row of a settings sheet
HEADERS = ("key", "Section", "Parameter", "Value", "Unit", "Description", "Check", "Example")

YES_NO = {"Yes": True, "No": False}
TERRORISM, CONFLAGRATION = "Terrorism", "Conflagration"
GAS_LEAK, INDUSTRIAL = "Gas leak", "Industrial site failure"


@dataclass(frozen=True)
class ParameterSpec:
    """One setting: label, kind, allowed values, default, and when it is used."""
    key: str
    section: str
    label: str
    kind: str                     # "choice", "int", "float", "text", "folder", "file"
    description: str
    unit: str = ""
    choices: dict = None          # kind "choice": label shown -> value used by the tool
    required: bool = True         # False: may stay empty (empty_means says what empty does)
    default: object = None        # written in the cell of the template, and used when the cell is emptied
    default_by: tuple = ()        # ((conditions, value), ...): default depending on other settings, the first
                                  # whose conditions hold; default applies otherwise
    empty_means: str = ""         # what an empty optional cell does
    minimum: float = None         # inclusive
    maximum: float = None         # inclusive
    above: float = None           # exclusive lower bound
    multiple_of: float = None     # the value must be a multiple of this number
    when: tuple = ()              # conditions ((key, (values...)), ...): used only when every condition holds
    only_value_when: tuple = ()   # (conditions, value, reason): the only value allowed when the conditions hold
    example: str = ""
    r_name: str = None            # name of the setting in the CSV parameters of the R tool
    note: str = field(default="", compare=False)   # mock-up only: what changed from R


# Settings of the R parameter files (templates/parameters_*.csv of the R tool) with no setting here
R_SETTINGS_NOT_KEPT = {
    "output_folder": "given in the command: python main.py <inputs> <outputs> <run>",
    "mapping_folder": "second pass of the custom mapping: python main.py <inputs> <outputs> import mapping=yes",
    "import_output_folder": "second pass of the custom mapping: the import run waiting for its mapping",
    "job_size": "grid points per parallel job of the R ELT: internal to the Python ELT (phase 4)",
    "interpolation": "linear interpolation only (DEC-03: spline and x_log_linear not migrated)",
    "supplementation_format": "the format of every CSV is detected (tc.common.csv_format)",
    "supplementation_distributions": "Distributions_LoB.csv of the supplementation folder, as in the multiline "
                                     "tool (written by the decision helper)",
    "visualise_exposure": "the maps are part of report.html (phase 8)",
    "visualise_elt": "the maps are part of report.html (phase 8)",
    "visualise_weighted_maps": "the maps are part of report.html (phase 8)",
    "elt_conflagration_type": "maps: the conflagration type of the sheet General",
}

NOTUS_PATTERN = "Notus_cube"      # the Notus cube is the CSV of the Notus folder whose name holds this text


def _choices(*labels):
    return {label: label for label in labels}


# ---------------------------------------------------------------------------- specifications
_IS_TERRORISM = (("peril", (TERRORISM,)),)
_IS_CONFLAGRATION = (("peril", (CONFLAGRATION,)),)
_IS_INDUSTRIAL = (("peril", (CONFLAGRATION,)), ("conflagration_type", (INDUSTRIAL,)))
_AREA_FILES = ("one CSV per area (V1, lon, lat, PROFILE, WEIGHT) and YELT_areas_allocation.csv (macro zone, area, "
               "severity type, then one row of weights per RunID; the weights of each macro zone sum to 1)")

GENERAL_SPECS = (
    ParameterSpec("entity", "IDENTIFICATION", "Entity", "text",
                  "AXA entity modelled: used in the names of the catfiles and of the reports.",
                  example="AXA_GIE", r_name="entity_name",
                  note="R: default AXA. Python: required (it names the catfiles)."),
    ParameterSpec("peril", "IDENTIFICATION", "Peril", "choice", "Peril modelled.",
                  choices=_choices(TERRORISM, CONFLAGRATION), example=TERRORISM, r_name="peril"),
    ParameterSpec("conflagration_type", "IDENTIFICATION", "Conflagration type", "choice",
                  "Conflagration only: gas leak (city areas) or industrial site failure (areas around industrial "
                  "sites).",
                  choices={GAS_LEAK: 1, INDUSTRIAL: 2}, when=_IS_CONFLAGRATION, example=GAS_LEAK,
                  r_name="conflagration_peril",
                  note='R: "Gaz leak", repeated in the Import and ELT files. Python: given once.'),
    ParameterSpec("currency", "IDENTIFICATION", "Currency", "text",
                  "Currency of the exposure (labels of the outputs only, no conversion).",
                  default="EUR", example="EUR", r_name="currency"),
)

IMPORT_SPECS = (
    ParameterSpec("ofiles_folder", "EXPOSURE", "Clymene o-files folder", "folder",
                  "Folder of the Clymene o-files (output.FILE_SITE.txt, output.FILE_CONTRACT.txt...). Absolute, or "
                  "relative to this workbook.",
                  example=r"D:\TC\inputs\ofiles", r_name="exposure_folder"),
    ParameterSpec("notus_folder", "EXPOSURE", "Notus cube folder", "folder",
                  f"AXA XL only: folder of the Notus cube, the CSV whose name holds \"{NOTUS_PATTERN}\" (columns "
                  "SiteId, Coverage, GulExposure, NetExposure). It gives the B/C/I values and the NIV of each site "
                  "instead of the financial conditions of the o-files.",
                  required=False, empty_means="no Notus cube", example=r"D:\TC\inputs\notus",
                  r_name="notus_cube", note="R: path of the CSV. Python: its folder, the CSV is found by its name."),
    ParameterSpec("clymene_peril_code", "EXPOSURE", "Clymene peril code", "text",
                  "Optional, advanced: Clymene peril of the layers kept (the o-files hold several perils). The "
                  "layers of this peril, of its parent perils (e.g. ALL) and of its child perils are kept.",
                  required=False, empty_means="TE for Terrorism, CF for Conflagration", example="TE",
                  r_name="clymene_peril_iso2"),
    ParameterSpec("industrial_threshold", "EXPOSURE", "Industrial site threshold", "float",
                  "Industrial site failure: an industrial site that can fail (Seveso, industrial type 2 of the "
                  "occupancy) becomes an area when its NIV reaches this amount.",
                  unit="currency", default=10_000_000, above=0, when=_IS_INDUSTRIAL, example="10,000,000",
                  r_name="industrial_extraction_threshold"),
    ParameterSpec("mapping_mode", "MAPPING", "Mapping of the sites", "choice",
                  "Segment and STEC LoB of each site, used to split the catfiles. Default: SEGMENT = Property, "
                  "STEC_LOB = Entity#LoB#BusinessUnit#Network (Clymene names), MULTISITE = FALSE, in one run. "
                  "Custom: the import writes one list of the sites to edit and stops; edit SEGMENT, STEC_LOB and "
                  "MULTISITE, then run \"import mapping=yes\".",
                  choices={"Default": "default", "Custom": "custom"}, default="Default", example="Default",
                  r_name="mapping_mode"),
    ParameterSpec("sites_per_mapping_file", "MAPPING", "Sites per mapping file", "int",
                  "Custom mapping: the list of the sites to edit is cut into files of this number of sites, so that "
                  "each file opens in Excel (at most 1,048,575 rows).",
                  unit="sites", default=1_000_000, minimum=1, maximum=1_048_575,
                  when=(("mapping_mode", ("Custom",)),), example="1,000,000", r_name="site_file_split",
                  note="R: also written in default mode. Python: custom mapping only."),
)

ELT_SPECS = (
    ParameterSpec("import_run", "INPUTS", "Import run folder", "folder",
                  "Folder of the import run whose exposure is used (import_<date> in the output folder).",
                  example=r"D:\TC\outputs\import_20270115_101500", r_name="mapped_exposure_folder",
                  note="R: <import run>/Inputs/Exposures (RData). Python: the import run folder (Parquet)."),
    ParameterSpec("area_folder", "INPUTS", "Area folder", "folder",
                  f"Areas of the run: {_AREA_FILES}. Industrial site failure: the sites chosen among those "
                  "written by the import (industrial_sites_areas), with their YELT_areas_allocation.csv.",
                  example=r"D:\TC\inputs\areas", r_name="area_folder"),
    ParameterSpec("tonnage_resolution", "MODEL", "TNT charges per point", "choice",
                  "Number of TNT charges simulated at each grid point. Terrorism: 12 only (the damage curves exist "
                  "for these 12 charges).",
                  choices={"8": 8, "12": 12, "25": 25, "50": 50, "100": 100}, default="12",
                  only_value_when=(_IS_TERRORISM, "12", "Terrorism: 12 only (damage curves)"),
                  example="12", r_name="tonnage_resolution",
                  note='R: also "Unknown" (stops the ELT, ELT-04) and "as FY20": removed. Terrorism: any other '
                       'value than 12 has no damage curve.'),
    ParameterSpec("damage_ratio_threshold", "MODEL", "Damage ratio threshold", "float",
                  "A damage ratio at or above this value is set to 1 (total loss).",
                  default=0.7, above=0, maximum=1, example="0.7", r_name="dr_threshold"),
    ParameterSpec("area_grid_resolution", "MODEL", "Area grid resolution", "float",
                  "Distance between two grid points of an area.",
                  unit="m", default=200, above=0, example="200", r_name="area_grid_resolution"),
    ParameterSpec("industrial_site_surface", "MODEL", "Industrial site surface", "float",
                  "Industrial site failure: side of the square around each industrial site.",
                  unit="m", default=200, above=0, when=_IS_INDUSTRIAL, example="200",
                  r_name="industrial_site_surface"),
    ParameterSpec("industrial_grid_resolution", "MODEL", "Industrial grid resolution", "float",
                  "Industrial site failure: distance between two grid points of an industrial site.",
                  unit="m", default=40, above=0, when=_IS_INDUSTRIAL, example="40",
                  r_name="industrial_grid_resolution"),
    ParameterSpec("threads", "PERFORMANCE", "Processor cores", "int",
                  "Number of cores used by the ELT. 0 = all cores but 2.",
                  unit="cores", default=0, minimum=0, example="0", r_name="threads",
                  note="R: also job_size (grid points per job): internal in Python."),
)

YELT_SPECS = (
    ParameterSpec("elt_run", "INPUTS", "ELT run folder", "folder",
                  "Folder of the ELT run whose losses are simulated (elt_<date> in the output folder).",
                  example=r"D:\TC\outputs\elt_20270116_090000", r_name="elt_folder",
                  note="R: <elt run>/ELT/ELT_Central. Python: the ELT run folder."),
    ParameterSpec("area_folder", "INPUTS", "Area folder", "folder",
                  f"Areas of the run: {_AREA_FILES}.",
                  required=False, empty_means="the area folder of the ELT run", example=r"D:\TC\inputs\areas",
                  r_name="area_folder",
                  note="R: required. Python: empty = the area folder of the ELT run."),
    ParameterSpec("hazard_folder", "INPUTS", "Hazard folder", "folder",
                  "One frequency file per macro zone (*_Frequency_<zone>.csv: mean, var) and one severity file per "
                  "severity type (*_Severity_<type>.csv).",
                  example=r"D:\TC\inputs\hazard", r_name="hazard_folder"),
    ParameterSpec("clymene_mapping_file", "INPUTS", "Clymene STEC LoB mapping", "file",
                  "CSV LobSTEC, Segment, Entity, Network, BusinessUnit, LoBName, Clymene_LoB (formerly "
                  "Harp_Clymene_Lob): Clymene LoB of each segment and STEC LoB of the catfiles.",
                  example=r"D:\TC\inputs\Mapping_Clymene_STECLoB.csv", r_name="mapping_clymene_file",
                  note="R: last column Harp_Clymene_Lob only. Python: Clymene_LoB or Harp_Clymene_Lob."),
    ParameterSpec("weighting", "SIMULATION", "Epicentre weighting", "choice",
                  "Equiprobable: every grid point of an area has the same probability. Predefined weights: weights "
                  "of the targets of the area region (Terrorism; area named as a city of the referential).",
                  choices={"Equiprobable": 0, "Predefined weights": 1}, default="Equiprobable",
                  example="Equiprobable", r_name="weighting",
                  note="R: 0 / 1 / 2. Weighting 2 does not work (DEC-01): removed."),
    ParameterSpec("weights_file", "SIMULATION", "Weights file", "file",
                  "Predefined weights: own weights of the targets, same layout as the weights of the referential "
                  "(one sheet per region, Target_mapping, CLASSES_mapping).",
                  required=False, empty_means="the weights of the referential of the tool",
                  when=(("weighting", ("Predefined weights",)),), example=r"D:\TC\inputs\weights.xlsx",
                  r_name="weight_referential_file"),
    ParameterSpec("simulated_years", "SIMULATION", "Simulated years", "int",
                  "Number of simulated years before the downsizing to the 50,000 years of the catfile (one year "
                  "kept every simulated years / 50,000): a multiple of 50,000.",
                  unit="years", default=500_000, minimum=50_000, multiple_of=50_000, example="500,000",
                  r_name="yelt_trials",
                  note="R: no check, another value stops the downsizing after the simulation (YELT-21). Python: a "
                       "multiple of the 50,000 years of the catfile."),
    ParameterSpec("severity_floor", "SIMULATION", "Severity floor", "float",
                  "Charges below this value are not simulated: the charge of each event is drawn above it.",
                  unit="kg TNT", default=0, default_by=((_IS_TERRORISM, 250),), minimum=0,
                  example="250", r_name="severity_floor",
                  note="R: default 0. Python: default 250 kg for Terrorism, 0 for Conflagration."),
    ParameterSpec("loss_materiality_threshold", "SIMULATION", "Loss materiality threshold", "float",
                  "An event whose total loss (all LoBs, after PGF / PEA / DQR) is below this amount gets a loss "
                  "of 0: small events are left out of the catfiles.",
                  unit="currency", default=50_000, minimum=0, example="50,000", r_name="loss_materiality_threshold"),
    ParameterSpec("pgf", "ADJUSTMENTS", "Portfolio growth factor (PGF)", "float",
                  "Growth of the portfolio, applied to the losses: 0.05 = +5%. 0 = none.",
                  default=0, above=-1, example="0.05", r_name="pgf"),
    ParameterSpec("pea", "ADJUSTMENTS", "Portfolio exposure adjustment (PEA)", "float",
                  "Exposure adjustment, applied to the losses: 0.05 = +5%. 0 = none.",
                  default=0, above=-1, example="0", r_name="pea"),
    ParameterSpec("dqr", "ADJUSTMENTS", "Data quality risk (DQR)", "float",
                  "Data quality loading, applied to the losses: 0.05 = +5%. 0 = none.",
                  default=0, above=-1, example="0", r_name="dqr"),
    ParameterSpec("first_event_id", "CATFILE", "First event ID", "int", "Lowest event ID of the catfiles.",
                  default=1, minimum=1, example="1", r_name="start_event_id"),
    ParameterSpec("full_size_yelt", "OUTPUTS", "Full-size YELT", "choice",
                  "Also write the YELT of all simulated years (large file).",
                  choices=YES_NO, default="No", example="No", r_name="save_full_yelt"),
    ParameterSpec("supplementation", "OUTPUTS", "Supplementation", "choice",
                  "Add the LoBs of the sheet Supplementation to the catfiles.",
                  choices=YES_NO, default="No", example="No", r_name="run_supplementation"),
)

SUPPLEMENTATION_SPECS = (
    ParameterSpec("supplementation_folder", "INPUTS", "Supplementation folder", "folder",
                  "Files of the multiline tool: Multiline_miss_factors.csv, Multiline_severity_correlation_matrix.csv, "
                  "Multiline_loss_scenarios.csv and Distributions_LoB.csv (fitted LoBs), Multiline_loss_custom.csv "
                  "(custom LoBs).",
                  example=r"D:\TC\inputs\supplementation", r_name="supplementation_folder",
                  note="R: also supplementation_format (detected in Python) and supplementation_distributions "
                       "(Distributions_LoB.csv in the folder, as in the multiline tool)."),
    ParameterSpec("property_correlation", "MODEL", "Property correlation", "float",
                  "Correlation between the property losses of the YELT and the supplemented LoBs.",
                  default=0.75, minimum=0, maximum=1, example="0.75", r_name="supplementation_correlation"),
    ParameterSpec("miss_factor_correlation", "MODEL", "Miss factor correlation", "float",
                  "Correlation between the miss factors of the supplemented LoBs: 0 = each LoB is hit or missed by "
                  "an event independently of the others; close to 1 = the LoBs tend to be hit (or missed) together.",
                  default=0, minimum=0, maximum=1, example="0", r_name="mf_correlation",
                  note="R: in the YELT parameters, but used by the supplementation only."),
)

SHEET_SPECS = {
    GENERAL_SHEET: GENERAL_SPECS,
    IMPORT_SHEET: IMPORT_SPECS,
    ELT_SHEET: ELT_SPECS,
    YELT_SHEET: YELT_SPECS,
    SUPPLEMENTATION_SHEET: SUPPLEMENTATION_SPECS,
}

# sheets read by each run type (Supplementation by yelt only when the supplementation is asked)
RUN_TYPE_SHEETS = {
    "import": (GENERAL_SHEET, IMPORT_SHEET),
    "elt": (GENERAL_SHEET, ELT_SHEET),
    "yelt": (GENERAL_SHEET, YELT_SHEET, SUPPLEMENTATION_SHEET),
    "decision-helper": (GENERAL_SHEET, YELT_SHEET, SUPPLEMENTATION_SHEET),
}

SHEET_TITLES = {
    GENERAL_SHEET: ("GENERAL", "Read by every run: the entity and the peril of the input folder."),
    IMPORT_SHEET: ("IMPORT", "Read by: python main.py <inputs> <outputs> import (and import mapping=yes)."),
    ELT_SHEET: ("ELT", "Read by: python main.py <inputs> <outputs> elt."),
    YELT_SHEET: ("YELT", "Read by: python main.py <inputs> <outputs> yelt, and by decision-helper."),
    SUPPLEMENTATION_SHEET: ("SUPPLEMENTATION", "Read by the yelt run when Supplementation = Yes (sheet YELT), and "
                                               "by python main.py <inputs> <outputs> decision-helper."),
}


def cell_addresses():
    """{key: (sheet, row)} of every setting. A key is unique within its sheet; the two
    area_folder settings (ELT, YELT) are told apart by their sheet."""
    addresses = {}
    for sheet, specs in SHEET_SPECS.items():
        for index, spec in enumerate(specs):
            addresses[(sheet, spec.key)] = (sheet, FIRST_ROW + index)
    return addresses


def _check_unique_keys():
    for sheet, specs in SHEET_SPECS.items():
        keys = [spec.key for spec in specs]
        if len(keys) != len(set(keys)):
            raise ValueError(f"duplicated key in sheet {sheet}")
        for spec in specs:
            conditions = [*spec.when, *(c for conds, _value in spec.default_by for c in conds),
                          *(spec.only_value_when[0] if spec.only_value_when else ())]
            for condition_key, _values in conditions:
                if _find_condition_sheet(condition_key, sheet) is None:
                    raise ValueError(f"{sheet}/{spec.key}: condition on unknown key {condition_key}")


def _find_condition_sheet(key, sheet):
    """Sheet of the setting a condition refers to: the same sheet first, then General."""
    for candidate in (sheet, GENERAL_SHEET):
        if any(spec.key == key for spec in SHEET_SPECS[candidate]):
            return candidate
    return None


# ---------------------------------------------------------------------------- styles
_TITLE = Font(bold=True, size=14, color="FFFFFF")
_TITLE_FILL = PatternFill("solid", fgColor="00008F")      # AXA blue
_HEADER_FILL = PatternFill("solid", fgColor="D9DDEF")
_INPUT_FILL = PatternFill("solid", fgColor="FFF2CC")      # yellow: to fill
_UNUSED_FILL = PatternFill("solid", fgColor="EDEDED")     # grey: not used with the choices made
_SECTION_FONT = Font(bold=True, color="00008F")
_NOTE_FONT = Font(italic=True, color="595959")
_EXAMPLE_FONT = Font(italic=True, color="8C8C8C")         # grey: example, not a value
_OK_FILL, _OK_FONT = PatternFill("solid", fgColor="E2F0D9"), Font(bold=True, color="2E7D32")
_KO_FILL, _KO_FONT = PatternFill("solid", fgColor="FBE2E2"), Font(bold=True, color="C62828")
_NA_FONT = Font(italic=True, color="7F7F7F")
_THIN = Side(style="thin", color="BFBFBF")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)


# ---------------------------------------------------------------------------- check formulas

def _reference(sheet, row, current_sheet):
    return f"D{row}" if sheet == current_sheet else f"'{sheet}'!$D${row}"


def _failures(spec, ref, list_ranges):
    """(condition, message) pairs for a non-empty cell, in evaluation order.

    Excel's IF evaluates only the branch taken, so a later condition such as INT(ref)
    is only evaluated once ISNUMBER(ref) is known to be true.
    """
    pairs = []
    if spec.kind == "choice":
        pairs.append((f"COUNTIF({list_ranges[spec.key]},{ref})=0", "not in the list"))
    if spec.kind in ("int", "float"):
        pairs.append((f"NOT(ISNUMBER({ref}))", "must be a number"))
        if spec.kind == "int":
            pairs.append((f"{ref}<>INT({ref})", "must be a whole number"))
        if spec.above is not None:
            pairs.append((f"{ref}<={_number(spec.above)}", f"must be > {_shown(spec.above)}"))
        if spec.minimum is not None:
            pairs.append((f"{ref}<{_number(spec.minimum)}", f"must be >= {_shown(spec.minimum)}"))
        if spec.maximum is not None:
            pairs.append((f"{ref}>{_number(spec.maximum)}", f"must be <= {_shown(spec.maximum)}"))
        if spec.multiple_of is not None:
            pairs.append((f"MOD({ref},{_number(spec.multiple_of)})<>0",
                          f"must be a multiple of {_shown(spec.multiple_of)}"))
    return pairs


def _nested_if(pairs, final):
    formula = final
    for condition, result in reversed(pairs):
        formula = f"IF({condition},{result},{formula})"
    return formula


def _blank_result(spec):
    if spec.required and spec.default is None:
        return '"✖ Required"'
    if spec.default_by:
        cases = ", ".join(f"{_shown(value)} for {' and '.join(v for _k, values in conditions for v in values)}"
                          for conditions, value in spec.default_by)
        return f'"✔ (default: {cases}, {_shown(spec.default)} otherwise)"'
    if spec.default is not None:
        return f'"✔ (default: {_shown(spec.default)})"'
    return f'"✔ (empty: {spec.empty_means})"'


def _prefill(spec, sheet, addresses):
    """Value written in the cell of the template: the default (a formula when it depends on other
    settings), so that the user sees that the cell is already filled."""
    if spec.default_by:
        formula = _shown_formula_value(spec.default)
        for conditions, value in reversed(spec.default_by):
            formula = f"IF({_condition_formula(conditions, sheet, addresses)},{_shown_formula_value(value)},{formula})"
        return "=" + formula
    return spec.default


def _shown_formula_value(value):
    return _number(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else f'"{value}"'


def _number(value):
    """Number written in a formula: exact, never in scientific notation."""
    return str(int(value)) if float(value).is_integer() else repr(float(value))


def _shown(value):
    """Number shown in a message: 1,000,000 / 0.75."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return str(value)
    return f"{int(value):,}" if float(value).is_integer() else repr(float(value))


def _condition_formula(conditions, sheet, addresses):
    parts = []
    for key, values in conditions:
        condition_sheet = _find_condition_sheet(key, sheet)
        ref = _reference(*addresses[(condition_sheet, key)], sheet)
        tests = [f'{ref}="{value}"' for value in values]
        parts.append(tests[0] if len(tests) == 1 else "OR(" + ",".join(tests) + ")")
    return parts[0] if len(parts) == 1 else "AND(" + ",".join(parts) + ")"


def check_formula(spec, sheet, row, addresses, list_ranges):
    """Excel formula of the Check cell of a setting."""
    ref = f"D{row}"
    pairs = [(condition, f'"✖ {message.capitalize()}"') for condition, message in _failures(spec, ref, list_ranges)]
    if spec.only_value_when:
        conditions, value, reason = spec.only_value_when
        pairs.append((f"AND({_condition_formula(conditions, sheet, addresses)},{ref}<>{_shown_formula_value(_list_value(value))})",
                      f'"✖ {reason}"'))
    formula = f'IF({ref}="",{_blank_result(spec)},{_nested_if(pairs, chr(34) + "✔" + chr(34))})'
    if spec.when:
        # a setting not used with the choices made shows "– Not used", even with its default written in it
        formula = f'IF(NOT({_condition_formula(spec.when, sheet, addresses)}),"– Not used",{formula})'
    return "=" + formula


# ---------------------------------------------------------------------------- building

def _write_lists(workbook):
    """Hidden sheet with the allowed values; returns {key: absolute range}."""
    lists = workbook.create_sheet(LISTS_SHEET)
    lists.sheet_state = "hidden"
    ranges = {}
    column = 1
    for specs in SHEET_SPECS.values():
        for spec in specs:
            if spec.kind != "choice" or spec.key in ranges:
                continue
            letter = get_column_letter(column)
            lists.cell(row=1, column=column, value=spec.key).font = Font(bold=True)
            for index, name in enumerate(spec.choices, start=2):
                lists.cell(row=index, column=column, value=_list_value(name))
            ranges[spec.key] = f"{LISTS_SHEET}!${letter}$2:${letter}${len(spec.choices) + 1}"
            column += 1
    return ranges


def _list_value(name):
    """A choice that is a number ("12") is written as a number: Excel stores 12 typed in the cell
    as a number, and COUNTIF does not match the number 12 with the text "12"."""
    return int(name) if name.isdigit() else name


def _validation(spec, list_ranges):
    return DataValidation(
        type="list",
        formula1=f"={list_ranges[spec.key]}",
        allow_blank=True,
        showErrorMessage=True,
        errorTitle="Invalid value",
        error="Choose a value from the drop-down list.",
    )


def _status_colours(sheet, cells, first_cell):
    """Checks in green (✔), red (✖) or grey (– not used)."""
    rules = (("✖", _KO_FILL, _KO_FONT), ("✔", _OK_FILL, _OK_FONT), ("–", _UNUSED_FILL, _NA_FONT))
    for mark, fill, font in rules:
        sheet.conditional_formatting.add(cells, FormulaRule(formula=[f'LEFT({first_cell},1)="{mark}"'], fill=fill,
                                                            font=font, stopIfTrue=True))


README = (
    ("title", "TERRORISM & CONFLAGRATION – READ ME"),
    ("note", "One parameters.xlsx at the root of the input folder, filled once for one entity and one peril. Each run "
             "reads only its sheets."),
    ("section", "1. Fill the workbook"),
    ("sheet", GENERAL_SHEET, "entity, peril, currency: read by every run. Fill it first."),
    ("sheet", IMPORT_SHEET, "the Clymene o-files and the mapping of the sites (run import)."),
    ("sheet", ELT_SHEET, "the import run to use, the areas and the model settings (run elt)."),
    ("sheet", YELT_SHEET, "the ELT run to use, hazard, simulation settings, catfile (run yelt, and run "
                          "decision-helper for the frequency of the supplemented LoBs)."),
    ("sheet", SUPPLEMENTATION_SHEET, "the LoBs added to the catfiles (run yelt with Supplementation = Yes, and run "
                                     "decision-helper)."),
    ("text", "Fill the sheets of the runs you launch, until the status at the top of each sheet shows ✔. The cells "
             "with a default value are already filled with it: keep it if unsure (an emptied cell takes the default "
             "again). Folders and files: absolute paths, or relative to this workbook."),
    ("section", "Colours and checks"),
    ("legend", "Yellow cell", "to fill (drop-down list when the cell has one)", _INPUT_FILL, None),
    ("legend", "Grey italic text", "example (column Example), never used", None, _EXAMPLE_FONT),
    ("legend", "✔", "the value is valid (empty cell: the default is used)", _OK_FILL, _OK_FONT),
    ("legend", "✖", "to fix: the message says what is wrong", _KO_FILL, _KO_FONT),
    ("legend", "– Not used", "not used with the choices made (e.g. the industrial settings for Terrorism): "
                             "its value is ignored",
     _UNUSED_FILL, _NA_FONT),
    ("text", "Excel cannot see the folders and files: the run checks them, and every other rule, before it starts, "
             "and lists the problems in logs/input_checks.csv."),
    ("section", "2. Run the tool"),
    ("text", "Command prompt in the tool folder: python main.py path\\to\\inputs path\\to\\outputs <run>, with <run> = "
             "import, elt, yelt or decision-helper. Each run writes a new folder <run>_<date> in the output folder."),
    ("text", "Order: import, then elt (sheet ELT: the import run folder), then yelt (sheet YELT: the ELT run folder). "
             "Custom mapping: import stops after writing the mapping files; edit them, then run import mapping=yes "
             "(same workbook, nothing to change)."),
    ("text", "Outputs of a run: report.html (open it first), summary.xlsx, logs/ (run.log, input_checks.csv: every "
             "error and warning), and the files of the step (exposure/, elt/, catfiles/, details/)."),
)


def _build_readme_sheet(sheet):
    sheet.sheet_view.showGridLines = False
    sheet.column_dimensions["A"].width = 2
    sheet.column_dimensions["B"].width = 26
    sheet.column_dimensions["C"].width = 110
    row = 1
    for kind, *content in README:
        if kind == "title":
            for column in "BC":
                sheet[f"{column}{row}"].fill = _TITLE_FILL
            sheet[f"B{row}"] = content[0]
            sheet[f"B{row}"].font = _TITLE
        elif kind == "note":
            sheet[f"B{row}"] = content[0] + f" Template version {__version__}."
            sheet[f"B{row}"].font = _NOTE_FONT
            row += 1
        elif kind == "section":
            row += 1
            sheet[f"B{row}"] = content[0]
            sheet[f"B{row}"].font = Font(bold=True, size=12, color="00008F")
        elif kind == "text":
            sheet.merge_cells(f"B{row}:C{row}")
            sheet[f"B{row}"] = content[0]
            sheet[f"B{row}"].alignment = Alignment(wrap_text=True, vertical="top")
            sheet.row_dimensions[row].height = 30
        else:   # sheet, legend: two columns
            sheet[f"B{row}"], sheet[f"C{row}"] = content[0], content[1]
            sheet[f"C{row}"].alignment = Alignment(wrap_text=True, vertical="top")
            if kind == "sheet":
                sheet[f"B{row}"].font = Font(bold=True)
            else:
                fill, font = content[2], content[3]
                if fill is not None:
                    sheet[f"B{row}"].fill = fill
                if font is not None:
                    sheet[f"B{row}"].font = font
            for column in "BC":
                sheet[f"{column}{row}"].border = _BORDER
        row += 1


def _build_settings_sheet(sheet, name, values, addresses, list_ranges, with_notes):
    specs = SHEET_SPECS[name]
    last_row = FIRST_ROW + len(specs) - 1
    title, note = SHEET_TITLES[name]
    last_column = len(HEADERS) + (1 if with_notes else 0)
    for column in range(2, last_column + 1):
        sheet.cell(row=1, column=column).fill = _TITLE_FILL
    sheet["B1"] = f"TERRORISM & CONFLAGRATION – {title}"
    sheet["B1"].font = _TITLE
    sheet["B2"] = f"{note} Fill the yellow cells; examples in grey. Template version {__version__}."
    sheet["B2"].font = _NOTE_FONT
    failed = f'COUNTIF(G{FIRST_ROW}:G{last_row},"✖*")'
    sheet["B3"] = f'=IF({failed}=0,"✔ All checks OK","✖ "&{failed}&" check(s) to fix")'
    sheet["B3"].font = Font(bold=True, size=12)
    headers = HEADERS + (("Change from R (mock-up only)",) if with_notes else ())
    for col, header in enumerate(headers, start=1):
        cell = sheet.cell(row=FIRST_ROW - 1, column=col, value=header)
        cell.font, cell.fill, cell.border = Font(bold=True), _HEADER_FILL, _BORDER

    previous_section = None
    for index, spec in enumerate(specs):
        row = FIRST_ROW + index
        sheet.cell(row=row, column=1, value=spec.key)
        if spec.section != previous_section:
            sheet.cell(row=row, column=2, value=spec.section).font = _SECTION_FONT
            previous_section = spec.section
        sheet.cell(row=row, column=3, value=spec.label)
        value = values[spec.key] if spec.key in values else _prefill(spec, name, addresses)
        if spec.kind == "choice" and isinstance(value, str):
            value = _list_value(value)
        value_cell = sheet.cell(row=row, column=4, value=str(value) if isinstance(value, Path) else value)
        value_cell.fill = _INPUT_FILL
        if spec.kind == "int":
            value_cell.number_format = "#,##0"
        elif spec.kind == "float" and spec.unit == "currency":
            value_cell.number_format = "#,##0"
        sheet.cell(row=row, column=5, value=spec.unit)
        sheet.cell(row=row, column=6, value=spec.description)
        sheet.cell(row=row, column=7, value=check_formula(spec, name, row, addresses, list_ranges))
        sheet.cell(row=row, column=8, value=spec.example).font = _EXAMPLE_FONT
        if with_notes:
            sheet.cell(row=row, column=9, value=spec.note or "same as R").font = Font(color="7030A0")
        for col in range(2, last_column + 1):
            cell = sheet.cell(row=row, column=col)
            cell.border = _BORDER
            cell.alignment = Alignment(vertical="center", wrap_text=col in (6, 7, 9))
        if spec.kind == "choice":
            validation = _validation(spec, list_ranges)
            validation.add(value_cell)
            sheet.add_data_validation(validation)

    sheet.column_dimensions["A"].hidden = True
    widths = (16, 30, 34, 12, 70, 34, 34, 50)
    for col, width in zip("BCDEFGHI", widths[:last_column - 1]):
        sheet.column_dimensions[col].width = width
    _status_colours(sheet, f"G{FIRST_ROW}:G{last_row}", f"G{FIRST_ROW}")
    _status_colours(sheet, "B3", "B3")
    sheet.freeze_panes = f"A{FIRST_ROW}"


def build_parameters_workbook(path, values=None, with_notes=False):
    """Write parameters.xlsx.

    values    : {sheet: {key: value}} to fill in (template: empty cells, the defaults apply).
    with_notes: add the column "Change from R" (mock-up for the model owner, never delivered).
    """
    _check_unique_keys()
    values = values or {}
    workbook = Workbook()
    readme_sheet = workbook.active
    readme_sheet.title = README_SHEET
    _build_readme_sheet(readme_sheet)
    sheets = {name: workbook.create_sheet(name) for name in SHEET_SPECS}
    list_ranges = _write_lists(workbook)
    addresses = cell_addresses()
    for name, sheet in sheets.items():
        _build_settings_sheet(sheet, name, values.get(name, {}), addresses, list_ranges, with_notes)
    workbook.active = 0
    workbook.calculation.fullCalcOnLoad = True
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    workbook.save(path)


# ---------------------------------------------------------------------------- reading

def _clean(value):
    if isinstance(value, str):
        return value.strip() or None
    return value


def read_parameters_workbook(path, sheets=None):
    """Raw values of parameters.xlsx: {sheet: {key: value}}, None for an empty cell.

    sheets: the sheets to read (default: every settings sheet). Raises ValueError when one
    of them is missing; the checks of the values are done by the caller.
    """
    wanted = tuple(sheets or SHEET_SPECS)
    workbook = load_workbook(path, data_only=True, read_only=True)
    try:
        missing = [name for name in wanted if name not in workbook.sheetnames]
        if missing:
            raise ValueError(f"sheet(s) not found: {', '.join(missing)}")
        values = {}
        for name in wanted:
            sheet_values = {}
            for row in workbook[name].iter_rows(min_col=1, max_col=4, values_only=True):
                key = row[0]
                if isinstance(key, str) and key.strip() and key.strip() != HEADERS[0]:
                    sheet_values[key.strip()] = _clean(row[3])
            values[name] = sheet_values
        return values
    finally:
        workbook.close()


__all__ = ["PARAMETERS_FILE", "ParameterSpec", "SHEET_SPECS", "RUN_TYPE_SHEETS", "R_SETTINGS_NOT_KEPT",
           "build_parameters_workbook", "read_parameters_workbook"]
