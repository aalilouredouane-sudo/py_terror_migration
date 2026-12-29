"""Clymene perils: codes, ids, parents and children.

Copy of the R functions nomenclature_peril, perils_parents and perils_enfants
(icd/1- functions_load_gross_clymene_exposure.R). The import keeps the layers whose peril is the
peril of the run, one of its parents or one of its children (phase 2).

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
