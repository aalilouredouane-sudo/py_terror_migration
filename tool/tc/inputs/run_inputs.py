"""Input files of a run, read and checked after the settings and before the step.

What each run type reads (filled through phase 1):

    import  the 11 Clymene o-files of the o-file folder: found by the end of their name, their columns checked
            (the rows are read in phase 2, in a stream with the filters of the import); the Notus cube when
            given, read and checked (per site B, C, I values, TIV and NIV)
    elt     the import run (tc/inputs/chaining.py: a completed import run of the same entity, peril and
            currency); the area files of the ELT area folder (the allocation is not read by the ELT); the
            vulnerability of the run (tc/vulnerability/tables.py: charges, curves of each charge; Terrorism: the
            damage curves of referentials.xlsx checked)
    yelt    the ELT run (chaining.py, as the import run for the ELT); YELT_areas_allocation.csv of the YELT
            area folder, or of the copy of the area folder of the ELT run when it is empty; every allocated
            area must have an ELT, no severity type beyond the largest TNT of its ELTs; Terrorism with the
            predefined weights:
            also the area files of that folder (the YELT weights the points of the maps) and the weights of the
            targets (referentials.xlsx, or the weights file of the parameters, tc/inputs/weights.py); the frequency and
            severity files of the hazard folder, matched with the allocation and the severity floor; the
            Clymene STEC LoB mapping, matched with the LoBs of the ELTs and of the supplementation; with the
            supplementation, the files of the supplementation folder (miss factors, correlation with the
            property correlation, scenarios and laws, custom table), its LoB names apart from those of the ELTs
    decision-helper  the inputs of yelt (same sheets YELT and Supplementation) but the Clymene mapping (no catfile);
            the supplementation folder always, whatever the choice Supplementation of the sheet YELT, with
            Distributions_LoB.csv optional (the current laws only: DH-CURRENT-LAW, tc/inputs/supplementation.py)

Every problem is added to the IssueLog; what was read is returned in a dict for the step.
"""

from tc.inputs.areas import check_weighted_maps, read_allocation, read_areas
from tc.inputs.catfile_mapping import check_mapping_lobs, read_catfile_mapping
from tc.inputs.chaining import (check_elt_areas, check_elt_files, check_previous_run, check_supplementation_names,
                                elt_lobs, snapshot_folder)
from tc.inputs.hazard import check_hazard_links, read_hazard
from tc.inputs.ofiles import check_ofile_columns, find_ofiles, read_notus_cube
from tc.inputs.parameters import ELT_SHEET, GENERAL_SHEET, IMPORT_SHEET, SUPPLEMENTATION_SHEET, YELT_SHEET
from tc.inputs.supplementation import read_supplementation
from tc.inputs.weights import check_class_weights, read_weights_file, referential_weights
from tc.vulnerability.tables import vulnerability_tables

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
        data["import_run"] = check_previous_run(settings, ELT_SHEET, "import_run", "import", log)
        folder = settings.get(ELT_SHEET, "area_folder")
        if folder is not None:
            data["areas"] = read_areas(folder, log, terrorism=terrorism, industrial=industrial,
                                       known_profiles=lists["profiles"], known_targets=lists["targets"])
        data["vulnerability"] = vulnerability_tables(settings, referentials, log)

    elif settings.run_type in ("yelt", "decision-helper"):
        decision_helper = settings.run_type == "decision-helper"
        elt_run = settings.get(YELT_SHEET, "elt_run")
        elt_info = check_previous_run(settings, YELT_SHEET, "elt_run", "elt", log)
        data["elt_run"] = elt_info
        folder = settings.get(YELT_SHEET, "area_folder")
        if folder is None and elt_info is not None:            # empty: the areas of the ELT run
            folder = snapshot_folder(elt_info, elt_run, ELT_SHEET, "area_folder")
            if folder is None or not folder.is_dir():
                log.error("CHK-CHAIN-AREAS", f"the area folder of the YELT is empty and the ELT run {elt_run.name} "
                          "has no copy of its area folder", "parameters.xlsx", "sheet YELT, area folder",
                          hint="give the area folder of the YELT (with YELT_areas_allocation.csv)")
                folder = None
        if folder is not None:
            allocation = read_allocation(folder, log, frequency_countries=lists["countries"] if terrorism else None)
            data["allocation"] = allocation
            if terrorism and settings.get(YELT_SHEET, "weighting") == PREDEFINED_WEIGHTS:
                areas = read_areas(folder, log, terrorism=True, known_profiles=lists["profiles"],
                                   known_targets=lists["targets"])
                data["areas"] = areas
                weights_file = settings.get(YELT_SHEET, "weights_file")
                weights = read_weights_file(weights_file, log) if weights_file else referential_weights(referentials)
                data["weights"] = weights
                if allocation is not None:
                    regions = set(weights.regions) if weights is not None else None
                    check_weighted_maps(allocation, areas, lists["cities"], regions, log)
        hazard_folder = settings.get(YELT_SHEET, "hazard_folder")
        if hazard_folder is not None:
            hazard = read_hazard(hazard_folder, log)
            data["hazard"] = hazard
            if data.get("allocation") is not None:
                check_hazard_links(hazard, data["allocation"], settings.get(YELT_SHEET, "severity_floor"), log,
                                   hazard_folder.name)
                if data.get("areas") is not None and data.get("weights") is not None:
                    check_class_weights(data["allocation"], data["areas"], lists["cities"], data["weights"], hazard,
                                        settings.get(YELT_SHEET, "severity_floor"), log)
        mapping_file = settings.get(YELT_SHEET, "clymene_mapping_file")
        if mapping_file is not None and not decision_helper:
            data["catfile_mapping"] = read_catfile_mapping(mapping_file, log)
        supplementation_folder = settings.get(SUPPLEMENTATION_SHEET, "supplementation_folder")
        if (decision_helper or settings.get(YELT_SHEET, "supplementation")) and supplementation_folder is not None:
            data["supplementation"] = read_supplementation(
                supplementation_folder, log, settings.get(SUPPLEMENTATION_SHEET, "property_correlation"),
                current_laws_only=decision_helper)
        if elt_info is not None:
            _check_against_elt_run(settings, data, elt_info, elt_run, log)
    return data


def _check_against_elt_run(settings, data, elt_info, elt_run, log):
    """YELT inputs against the ELTs of the ELT run: allocated areas and charges, LoBs of the mapping and of the
    supplementation (left out when the file they need had errors)."""
    if data.get("allocation") is not None:
        check_elt_areas(elt_info, data["allocation"], data.get("hazard"), log, elt_run.name)
        check_elt_files(elt_info, data["allocation"], elt_run, log)
    lobs = elt_lobs(elt_info)
    supplementation = data.get("supplementation")
    if supplementation is not None:
        check_supplementation_names(supplementation, lobs, log)
    asked = settings.get(YELT_SHEET, "supplementation")
    if data.get("catfile_mapping") is not None and (not asked or supplementation is not None):
        check_mapping_lobs(data["catfile_mapping"], lobs, log, supplementation.lobs if supplementation else ())
