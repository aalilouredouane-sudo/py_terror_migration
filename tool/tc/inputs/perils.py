"""Clymene perils: codes, ids, parents and children.

Copy of the R functions nomenclature_peril, perils_parents, ajout_perils_parents, perils_enfants and
ajout_perils_enfants (start/0 - functions_load_gross_clymene_exposure.R). The import keeps the layers whose peril
is the peril of the run, one of its parents or one of its children (run_peril_ids, PERIL_ID of icd/1 -
load_exposure_data_1.R lines 18-37).

R bug reproduced (policy (a) of the migration, warned when used): DROUGHT (DG) and WILDFIRE (WF)
both have the id 17 in R. Codes that R does not know (e.g. FI, Fire) are refused instead of giving
the id 0 and an empty exposure.
"""

# code -> (Clymene PerilTypeId, name), in the order of nomenclature_peril
PERILS = {
    "ALL": (1, "ALL"),
    "WSS": (2, "WINDSTORM_WITH_STORM_SURGE"),
    "WS": (3, "WINDSTORM_ONLY"),
    "SS": (4, "STORM_SURGE"),
    "EQ": (5, "EARTHQUAKE"),
    "GS": (6, "GROUND_SHAKING"),
    "FF": (7, "FIRE_FOLLOWING"),
    "SL": (8, "SPRINKLER_LEAKAGE"),
    "FL": (9, "FLOOD"),
    "TH": (10, "TORNADO_HAIL"),
    "SU": (11, "SUBSIDENCE"),
    "TE": (12, "TERRORISM"),
    "RI": (13, "RIOT"),
    "CF": (14, "CONFLAGRATION"),
    "FZ": (15, "FREEZE"),
    "DG": (17, "DROUGHT"),
    "WF": (17, "WILDFIRE"),        # R: 17 as DROUGHT (bug kept for parity, warned)
    "FP": (18, "FIRE_PROPERTY"),
}
SAME_ID_AS_ANOTHER_PERIL = {"DG", "WF"}
DEFAULT_CODE = {"Terrorism": "TE", "Conflagration": "CF"}


def peril_code(value):
    """Upper-case code of a peril given by its code or its name (as R), or None when unknown."""
    text = str(value).strip().upper()
    if text in PERILS:
        return text
    for code, (_id, name) in PERILS.items():
        if text == name:
            return code
    return None


# perils_parents: a code of the first list adds its parents (the second list)
_PARENTS = (
    (("WS", "SS"), ("WSS",)),
    (("SL", "FF", "GS"), ("EQ",)),
    (("FP",), ("FP",)),
    (("FI",), ("FI",)),
    (("WSS", "EQ", "FL", "TH", "SU", "TE", "FP", "RI", "WF", "CF", "FZ", "DG", "FI"), ("ALL",)),
)
# perils_enfants: a code adds its children
_CHILDREN = (
    ("ALL", ("WSS", "EQ", "FL", "TH", "SU", "TE", "RI", "WF", "CF", "FZ", "DG", "FP")),
    ("EQ", ("GS", "FF", "SL")),
    ("WSS", ("WS", "SS")),
    ("CF", ("CF",)),
    ("FP", ("FP",)),
    ("FI", ("FI",)),
)


def _unique(codes):
    return list(dict.fromkeys(codes))


def perils_parents(codes):
    """Parents of the codes, without the codes themselves (R perils_parents). Each rule sees the codes added by
    the rules before it, as in R."""
    found = list(codes)
    for members, parents in _PARENTS:
        if any(code in found for code in members):
            found += parents
    return _unique(code for code in found if code not in codes)


def perils_children(codes):
    """Children of the codes, without the codes themselves (R perils_enfants)."""
    found = list(codes)
    for code, children in _CHILDREN:
        if code in found:
            found += children
    return _unique(code for code in found if code not in codes)


def run_peril_ids(code):
    """Clymene PerilTypeIds of a run (R PERIL_ID): the peril, its parents and its children. TE: 12 and 1 (ALL);
    CF: 14 and 1."""
    with_parents = _unique([code] + perils_parents([code]))
    with_children = _unique([code] + perils_children([code]))
    return _unique(PERILS[c][0] if c in PERILS else 0 for c in with_parents + with_children)
