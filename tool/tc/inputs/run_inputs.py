"""Input files of a run, read and checked after the settings and before the step.

What each run type reads (filled through phase 1):

    import  the 11 Clymene o-files of the o-file folder: found by the end of their name, their columns checked
            (the rows are read in phase 2, in a stream with the filters of the import); the Notus cube when
            given, read and checked (per site B, C, I values, TIV and NIV)
    elt     the area files of the ELT area folder (the allocation is not read by the ELT)
    yelt    YELT_areas_allocation.csv of the YELT area folder; Terrorism with the predefined weights:
            also the area files of that folder (the YELT weights the points of the maps); the frequency and
            severity files of the hazard folder, matched with the allocation and the severity floor; the
            Clymene STEC LoB mapping (matched with the LoBs of the ELTs and of the supplementation once the
            chaining of the runs is in place); with the supplementation, the files of the supplementation
            folder (miss factors, correlation with the property correlation, scenarios and laws, custom table)

The YELT area folder may be left empty in parameters.xlsx (the area folder of the ELT run): the
allocation is then read from the ELT run, once the chaining of the runs is in place.

Every problem is added to the IssueLog; what was read is returned in a dict for the step.
"""

from tc.inputs.areas import check_weighted_maps, read_allocation, read_areas
from tc.inputs.catfile_mapping import read_catfile_mapping
from tc.inputs.hazard import check_hazard_links, read_hazard
from tc.inputs.ofiles import check_ofile_columns, find_ofiles, read_notus_cube
from tc.inputs.parameters import ELT_SHEET, GENERAL_SHEET, IMPORT_SHEET, SUPPLEMENTATION_SHEET, YELT_SHEET
from tc.inputs.supplementation import read_supplementation

PREDEFINED_WEIGHTS = 1                 # value of the weighting choice "Predefined weights"
IGNORED_TARGET = "-99"                 # Shortname of the targets left out of the weights (WEIGHT_TARGETS)


def _referential_lists(referentials):
    """Values of referentials.xlsx the checks of the areas need."""
    return {
        "profiles": set(referentials["AREA_PROFILES"]["PROFILE"]),
        "targets": {str(code) for code in referentials["WEIGHT_TARGETS"]["Shortname"]} - {IGNORED_TARGET},
        "cities": dict(zip(referentials["CITIES"]["Name"], referentials["CITIES"]["Continent"])),
        "regions": set(referentials["WEIGHTS"]["Region"]),
        "countries": list(referentials.frequency_correlation.columns),
    }


def load_run_inputs(settings, referentials, log):
    """Read and check the input files of the run type of settings; returns {name: what was read}."""
    terrorism = settings.peril == "Terrorism"
    industrial = settings.get(GENERAL_SHEET, "conflagration_type") == 2
    lists = _referential_lists(referentials)
    data = {}

    if settings.run_type == "import":
        folder = settings.get(IMPORT_SHEET, "ofiles_folder")
        if folder is not None:
            data["ofile_layouts"] = check_ofile_columns(find_ofiles(folder, log), log)
        cube = settings.get(IMPORT_SHEET, "notus_cube")
        if cube is not None:
            data["notus"] = read_notus_cube(cube, log)

    elif settings.run_type == "elt":
        folder = settings.get(ELT_SHEET, "area_folder")
        if folder is not None:
            data["areas"] = read_areas(folder, log, terrorism=terrorism, industrial=industrial,
                                       known_profiles=lists["profiles"], known_targets=lists["targets"])

    elif settings.run_type == "yelt":
        folder = settings.get(YELT_SHEET, "area_folder")
        if folder is not None:
            allocation = read_allocation(folder, log, frequency_countries=lists["countries"] if terrorism else None)
            data["allocation"] = allocation
            if terrorism and settings.get(YELT_SHEET, "weighting") == PREDEFINED_WEIGHTS:
                areas = read_areas(folder, log, terrorism=True, known_profiles=lists["profiles"],
                                   known_targets=lists["targets"])
                data["areas"] = areas
                if allocation is not None:
                    # a weights file given in the parameters replaces WEIGHTS: its regions are checked in phase 5
                    regions = None if settings.get(YELT_SHEET, "weights_file") else lists["regions"]
                    check_weighted_maps(allocation, areas, lists["cities"], regions, log)
        hazard_folder = settings.get(YELT_SHEET, "hazard_folder")
        if hazard_folder is not None:
            hazard = read_hazard(hazard_folder, log)
            data["hazard"] = hazard
            if data.get("allocation") is not None:
                check_hazard_links(hazard, data["allocation"], settings.get(YELT_SHEET, "severity_floor"), log,
                                   hazard_folder.name)
        mapping_file = settings.get(YELT_SHEET, "clymene_mapping_file")
        if mapping_file is not None:
            data["catfile_mapping"] = read_catfile_mapping(mapping_file, log)
        supplementation_folder = settings.get(SUPPLEMENTATION_SHEET, "supplementation_folder")
        if settings.get(YELT_SHEET, "supplementation") and supplementation_folder is not None:
            data["supplementation"] = read_supplementation(
                supplementation_folder, log, settings.get(SUPPLEMENTATION_SHEET, "property_correlation"))
    return data
