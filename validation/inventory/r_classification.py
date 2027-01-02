"""Classification of every R file, code section and function of the R tool: where it goes in the
Python tool, in which migration phase, or why it is not migrated.

Read together with scan_r_tool.py (the facts: files, functions, callers, live or dead). The tests
of the inventory (validation/tests/test_inventory.py) check that:
    - every R file has a status;
    - in every live file, every code line outside the functions belongs to exactly one section;
    - every top-level R function has a status, and no classified function is missing from the scan;
    - a function or file the scan finds dead is never "Planned" (it would migrate dead code).
docs/r_inventory.md is generated from this module and the scan (build_r_inventory.py).

Statuses:
    Planned (phase N)       to migrate in phase N (target: Python module planned)
    Migrated (phase N)      migrated in phase N, same purpose and design (target: the Python module)
    Replaced (phase N)      same purpose, new design, done in or planned for phase N (the reason is given)
    Dropped (dead code)     never run by the R tool (the scan finds no live caller, or the file is never loaded)
    Dropped (decision)      removed on purpose, the decision is given (AoC, weighting 2, spline...)
    Not migrated (debug)    traces of development (timing, memory listing, commented saves)

Tags used in the notes:
    AoC        analysis of change: post-migration topic (decision of 2026-12-26), every branch where
               id_run is not "Central" or AOC == "Yes" is left out
    DEC-xx     decisions recorded in KNOWN_ISSUES.md of the R tool
    TODO-DOC   to check against the Clymene documentation after the migration
"""

PLANNED = "Planned (phase {})"
MIGRATED = "Migrated (phase {})"
REPLACED = "Replaced (phase {})"
DEAD = "Dropped (dead code)"
DECISION = "Dropped (decision)"
DEBUG = "Not migrated (debug)"

AOC = "AoC: post-migration topic, left out"


def planned(phase):
    return PLANNED.format(phase)


def migrated(phase):
    return MIGRATED.format(phase)


def replaced(phase):
    return REPLACED.format(phase)


# ------------------------------------------------------------------------------------------ files
# path -> (status of the file, note). A live file's status is "Live": its sections and functions
# carry the classification.
LIVE = "Live"
FILES = {
    "run_import.R": (LIVE, "runner of the import step (headless layer)"),
    "run_elt.R": (LIVE, "runner of the ELT step (headless layer)"),
    "run_yelt.R": (LIVE, "runner of the YELT step, with the supplementation (headless layer)"),
    "run_visualisation.R": (LIVE, "runner of the maps (headless layer)"),
    "headless/common.R": (LIVE, "shared code of the runners: parameters, output folder, log, packages"),
    "headless/DistributionS4_fallback.R": (
        LIVE, "recoded stand-in of the AXA package DistributionS4 (not available outside AXA): the "
              "laws used by the supplementation; the multiline tool has ported them"),
    "start/0 - inialization_variable.R": (LIVE, "global constants and the hazard laws (frequency, TNT severity)"),
    "start/0 - functions_load_gross_clymene_exposure.R": (
        LIVE, "Excel reading and the Clymene peril nomenclature"),
    "start/0 - functions_vulnerability.R": (
        LIVE, "mixes physics (distances, blast, damage curves), ELT engine, net loss and exposure reports: "
              "split by step in Python"),
    "start/0 - niv_aoc_last_year.R": (DEAD, "never loaded by the runners; NIV of year N-1 for the AoC (" + AOC + ")"),
    "icd/1 - load_exposure_data_1.R": (LIVE, "import: o-files, values, NIV, mapping files"),
    "icd/1 - load_mapped_data.R": (LIVE, "import: reads the mapping files back, saves the exposure"),
    "icd/1- functions_load_gross_clymene_exposure.R": (
        DEAD, "never loaded: older copy of start/0 - functions_load_gross_clymene_exposure.R"),
    "elt/2 - advance_inputs.R": (LIVE, "TNT charges and impact distance of each peril"),
    "elt/2 - retreatement_elt_first.R": (LIVE, "ELT inputs: exposure, referential, areas"),
    "elt/2 - vulnerability_property.R": (LIVE, "ELT: grids, exposed sites, losses per point and TNT"),
    "yelt/3 - retreatement_yelt_first.R": (LIVE, "YELT inputs: referential, ELTs"),
    "yelt/3 -load_hazard_generators.R": (LIVE, "YELT inputs: frequency and severity files"),
    "yelt/3 - yelt_generation.R": (LIVE, "YELT: allocation, weights, simulation call"),
    "yelt/3 - yelt_functions.R": (LIVE, "YELT simulation engine"),
    "yelt/3 - random_loss_generatorF.R": (LIVE, "correlated sampling, used by the YELT and the supplementation"),
    "yelt/3 - report_downsizing.R": (LIVE, "downsizing, catfiles, result report"),
    "yelt/3 - report_downsizing_functions.R": (LIVE, "AEP / OEP per LoB, segment and city; catfile formats"),
    "supplementation/3 - generalfunctions.R": (LIVE, "supplementation helpers (multiline code)"),
    "supplementation/3 - datatreatment.R": (LIVE, "supplementation inputs (multiline format)"),
    "supplementation/3 - fit_frequency.R": (LIVE, "supplementation frequency"),
    "supplementation/3 - fit_scenar_param.R": (LIVE, "supplementation calibration driver"),
    "supplementation/3 - fit_scenar.R": (LIVE, "supplementation fit of each LoB on its 2 scenarios"),
    "supplementation/3 - fit_scenar_poisson.R": (LIVE, "fits under a Poisson frequency"),
    "supplementation/3 - fit_scenar_negbin.R": (LIVE, "fits under a negative binomial frequency"),
    "supplementation/3 - fit_custom.R": (LIVE, "custom LoBs (percentile tables)"),
    "supplementation/3 - random_loss_generator.R": (LIVE, "simulation of the supplemented LoBs, insertion in the YELT"),
    "supplementation/3 - random_loss_generatorF.R": (
        DEAD, "never loaded: older copy of yelt/3 - random_loss_generatorF.R"),
    "supplementation/3 - save_inputs.R": (LIVE, "copies the supplementation inputs to the outputs"),
    "supplementation/3 - scenar_graphicalfunctions.R": (LIVE, "plots of the scenario fits"),
    "supplementation/3 - aoc_supplementation.R": (DEAD, "never loaded: supplementation of the AoC steps (" + AOC + ")"),
    "data_visualisation/4 - inputs_exposure_visualisation_retreatment.R": (LIVE, "maps: exposure inputs"),
    "data_visualisation/4 - exposure_visualisation.R": (LIVE, "maps: exposed sites"),
    "data_visualisation/4 - inputs_ELT_visualisation_retreatment.R": (LIVE, "maps: ELT inputs"),
    "data_visualisation/4 - TNT_cost_visualisation.R": (LIVE, "maps: loss per grid point and TNT"),
    "data_visualisation/4 - TNT_cost_visualisation_indus.R": (LIVE, "maps: loss per industrial site"),
    "data_visualisation/4 - inputs_weighted_map_visualisation_retreatment.R": (LIVE, "maps: weighted map inputs"),
    "data_visualisation/4 - weighted_maps_visualisation.R": (LIVE, "maps: weight of each grid point"),
}

# ---------------------------------------------------------------------------------------- sections
# Code outside the functions of each live file, by line range (first, last, both included).
# path -> list of (first, last, what, status, python target, note)
SECTIONS = {
    "run_import.R": [
        (1, 120, "command line, parameter file, checks, output folder, log", replaced(1),
         "main.py, tc/inputs/parameters.py, tc/run/orchestration.py", "parameters.xlsx (sheet Import) instead of a CSV"),
        (121, 174, "global variables of the Shiny server, sourcing of the import scripts, pass 1 / pass 2",
         replaced(2), "tc/exposure/run.py", "import, then import mapping=yes (decision of 2026-12-26)"),
    ],
    "run_elt.R": [
        (1, 70, "command line, parameter file, checks, output folder, log", replaced(1),
         "main.py, tc/inputs/parameters.py, tc/run/orchestration.py", "parameters.xlsx (sheet ELT)"),
        (71, 152, "global variables of the Shiny server, sourcing of the ELT scripts", replaced(4),
         "tc/elt/run.py", "id_run = Central, AOC = No: the only path migrated; ELT-005, ELT-006"),
    ],
    "run_yelt.R": [
        (1, 149, "command line, parameter file, checks, supplementation choices, output folder, log",
         replaced(1), "main.py, tc/inputs/parameters.py, tc/run/orchestration.py",
         "parameters.xlsx (sheet YELT); law of each fitted LoB from the distributions file (decision of 2026-12-25)"),
        (150, 247, "global variables of the Shiny server, sourcing of the YELT scripts", replaced(5),
         "tc/yelt/run.py", "hl_persist works around the rm(list=ls()) of report_downsizing.R: not needed"),
        (248, 436, "supplementation: tab and button of the Shiny server, replayed", replaced(7),
         "tc/supplementation/run.py", "one call instead of the replay of the Shiny events"),
    ],
    "run_visualisation.R": [
        (1, 118, "command line, parameter file, maps of the chosen kind", replaced(8),
         "tc/reporting/maps.py", "no separate step: the maps go into the report of each run (decision of 2026-12-25)"),
    ],
    "headless/common.R": [
        (1, 369, "package list, parameter reading, output folder, log, sourcing of the start scripts",
         replaced(0), "main.py (packages), tc/common/logs.py, tc/run/orchestration.py",
         "the parameter reading itself is phase 1 (parameters.xlsx)"),
    ],
    "headless/DistributionS4_fallback.R": [
        (1, 1433, "S4 classes and methods of the severity and frequency laws", replaced(7),
         "tc/supplementation/ (copy of the multiline port of DistributionS4)",
         "the multiline port is proven against R; the real DistributionS4 is checked on the AXA PC (ENV-01)"),
    ],
    "start/0 - inialization_variable.R": [
        (1, 15, "global options and constants: metric names, decimal mark, catfile_target_size = 50 000",
         migrated(6), "tc/downsizing/years.py CATFILE_YEARS", "the simulated years are checked against it "
         "(CHK-PARAM-RANGE: multiple of 50,000, YELT-21); DWN-001"),
        (16, 219, "functions only (see the functions)", planned(5), "-", ""),
    ],
    "start/0 - functions_load_gross_clymene_exposure.R": [
        (1, 147, "functions only (see the functions)", migrated(1), "-", "each function has its own phase (1 or 2)"),
    ],
    "start/0 - functions_vulnerability.R": [
        (1, 1306, "functions only (see the functions)", planned(3), "-", ""),
    ],
    "icd/1 - load_exposure_data_1.R": [
        (1, 17, "sourcing of the functions, working folder", replaced(2), "tc/exposure/run.py", ""),
        (18, 38, "Clymene peril of the run and its parents / children", migrated(2),
         "tc/inputs/perils.py (run_peril_ids)", "IMP-002"),
        (39, 53, "Clymene referential; terrorism frequency correlation matrix cleaned", migrated(1),
         "tc/inputs/referentials.py", "referentials.xlsx (phase 1 proposal)"),
        (54, 73, "column names and types of the o-files", replaced(1), "tc/inputs/ofiles.py (schema in the code)",
         "CLYMENE_OFILE_REFERENCE.xlsx becomes a schema in the code"),
        (74, 84, "the 11 o-files found by name in the o-file folder", replaced(1), "tc/inputs/ofiles.py (find_ofiles)",
         "an o-file missing or found twice becomes CHK-OFILE-MISSING / CHK-OFILE-TWICE (OFL-003)"),
        (85, 186, "the 11 o-files read (NULL as NA, columns selected) and filtered on the peril, the layers, the "
                  "contracts, the exclusions", migrated(2),
         "tc/exposure/portfolio.py (read_portfolio), tc/inputs/ofiles.py (read_ofile: reading and types, phase 1)",
         "polars streaming, each filter applied while reading (IMP-001); CHE: same 100 million values as R, 4 "
         "times faster, 0.9 GB less (BEN-001); LAYER_COVERED_PERIL kept only for the import"),
        (187, 190, "count of filled cells per o-file column (import report)", migrated(2),
         "tc/exposure/reports.py (non_empty_fields, write_non_empty_fields)",
         "import_reports/ofiles_non_empty_fields.xlsx; same counts as R (IMP-014, BEN-006)"),
        (191, 260, "site attributes (country, occupancy, entity, LoB...), split of the values by coverage, "
                   "default STEC_LOB / SEGMENT / MULTISITE", migrated(2), "tc/exposure/sites.py (add_site_attributes)",
         "IMP-003; CHE: same 57 million values as R, 13 times faster (BEN-002). The split (Alpha, Beta) stays hard "
         "coded per LobTypeId as R (same values as the alpha / beta of the LOB sheet, read from there after the "
         "migration); a LoB without coefficient is split with -1 as R, reported by CHK-SITE-SPLIT (IMP-004, R tool "
         "KNOWN_ISSUES IMP-24)"),
        (261, 277, "NIV: financial conditions when there is no Notus cube", migrated(2),
         "tc/exposure/niv.py (add_niv, niv_from_conditions)",
         "IMP-005 / IMP-007; CHE: same 63 million values as R within 0.01 EUR or 1e-9, 13 times faster, 3.2 GB less (BEN-003). "
         "The R reading of the conditions is kept and reported by CHK-NIV-* (R tool KNOWN_ISSUES IMP-20 to IMP-28)"),
        (278, 285, "Notus cube (AXA XL) read and summed per site (B, C, I values, TIV, NIV)", replaced(1),
         "tc/inputs/ofiles.py (read_notus_cube)",
         "NOT-001 / NOT-002; a site without a coverage or with one twice becomes CHK-NOTUS-COVERAGE"),
        (286, 294, "Notus values merged on the sites; RESOLUTION", migrated(2), "tc/exposure/niv.py (niv_from_notus)",
         "IMP-006; the inner join is kept (a site missing from the cube is left out) and reported by CHK-NOTUS-SITES"),
        (295, 297, "pre-mapping exposure summary", migrated(2),
         "tc/exposure/reports.py (exposure_summary), tc/exposure/run.py",
         "import_reports/premapping_exposure_summary.xlsx; the twelve tables of R (IMP-014, IMP-015, BEN-006)"),
        (298, 328, "mapping files written (split every site_file_split rows), exposure kept for pass 2",
         migrated(2), "tc/exposure/mapping.py (write_mapping_files), tc/exposure/run.py",
         "IMP-008, IMP-010; custom mapping only (the default mapping is applied without files); the first pass also "
         "saves the exposure (Parquet) for import mapping=yes; no empty last file (IMP-01)"),
    ],
    "icd/1 - load_mapped_data.R": [
        (1, 88, "mapping files read back, checked complete, merged on the sites; structure and geocoding mapped; "
                "exposure saved (RData)", migrated(2), "tc/exposure/mapping.py (read_mapping_files, apply_mapping), "
                "tc/exposure/run.py (write_exposure)",
         "IMP-008 to IMP-011, BEN-004; the inner joins are kept and reported (CHK-SITEMAP-MISSING / -TWICE, "
         "CHK-GEOCODE-LEVEL), an empty value names its file and row (CHK-SITEMAP-EMPTY); RData replaced by Parquet"),
    ],
    "elt/2 - advance_inputs.R": [
        (1, 35, "TNT charges simulated (resolution) and impact distance per peril", migrated(3),
         "tc/vulnerability/charges.py (vulnerability_constants)",
         "VUL-003; Gas leak 5,000 m used by R (ELT-02 not a bug); nonZeroLoss_TNT_threshold never read"),
    ],
    "elt/2 - retreatement_elt_first.R": [
        (1, 69, "exposure loaded from the import (RData), referential, structure and geocoding mapping",
         replaced(4), "tc/elt/exposure.py (read_exposure, prepare_sites)",
         "exposure/ of the import run (Parquet) read by columns instead of the RData; ELT-001"),
        (70, 257, "areas of the AoC steps (old and new maps)", DECISION, "-", AOC),
        (258, 293, "areas read (one CSV per area), copied to the outputs", migrated(1),
         "tc/inputs/areas.py, tc/run/run_info.py (inputs snapshot)", "ARE-001 to ARE-005"),
    ],
    "elt/2 - vulnerability_property.R": [
        (1, 17, "macro LoBs not modelled removed (e.g. motor)", migrated(4), "tc/elt/exposure.py (prepare_sites)",
         "LoB flag read by its name (RFD-002); ELT-001"),
        (18, 22, "structure lists of the terrorism damage curves (RData)", replaced(1),
         "tc/inputs/referentials.py", "list_struct_TE.RData becomes a table"),
        (23, 34, "modelled exposure summary, written for the AoC steps only", DECISION, "-",
         AOC + "; the standard run never writes it"),
        (35, 50, "multisite and badly geocoded sites left out, exposure restricted, impact distances, segments",
         migrated(4), "tc/elt/exposure.py (prepare_sites, restrict_tables, loss_columns)", "ELT-001"),
        (51, 954, "grids and exposed sites of the AoC steps (8 copies of the same code)", DECISION, "-", AOC),
        (955, 1104, "area grids (map points or square grid, industrial square), exposed sites per area "
                    "(rectangle widened by the impact distance)", migrated(4), "tc/elt/grid.py",
         "same grids and sites as R (ELT-002); swapped sides of the boxes reproduced (KNOWN_ISSUES ELT-06, "
         "CHK-ELT-GRID); distance control on the sites left out (ELT-13, CHK-ELT-REACH)"),
        (1105, 1121, "ELT output folders (Central and AoC)", replaced(4), "tc/common/layout.py", "Central only"),
        (1122, 1137, "number of cores, memory listing, data.table threads", replaced(4),
         "tc/elt/losses.py (cores, EventEngine)", "processes instead of a PSOCK cluster; list_obj_sizes is a debug "
         "trace"),
        (1138, 1329, "per area: batches of grid points, losses computed in parallel (temporary CSV files, merged), "
                     "ELT written", replaced(4), "tc/elt/losses.py, tc/elt/table.py, tc/elt/run.py",
         "no temporary CSV: results gathered in memory in a fixed order, rounded to 15 digits as R; ELT-003 to "
         "ELT-006, BEN-007"),
    ],
    "yelt/3 - retreatement_yelt_first.R": [
        (1, 15, "Clymene referential; terrorism frequency correlation matrix", migrated(1), "tc/inputs/referentials.py",
         "RFD-001, RFD-002"),
        (16, 20, "ELT files listed; entity, peril, currency and area cut out of their names", replaced(1),
         "tc/inputs/chaining.py (run_info.json of the ELT run)", "YELT-26; CHN-001 to CHN-004"),
        (21, 45, "ELTs read: NA LAT and duplicated rows dropped, metric columns dropped, WEIGHT / PROFILE added",
         migrated(5), "tc/yelt/elts.py read_yelt_elt", "YLT-003, YLT-004; only the allocated areas are read"),
        (46, 62, "segment and LoB columns of the YELT", planned(6), "-",
         "segments of the catfiles; YELT-20: ELT columns must match (CHK-CHAIN-LOBS, phase 5)"),
        (63, 87, "areas copied to the outputs, per AoC step", DECISION, "-", AOC),
        (88, 100, "ELTs copied to the outputs (Central)", replaced(5), "tc/yelt/run.py, tc/inputs/chaining.py",
         "the YELT run reads the ELTs in the ELT run it names in run_info.json, without a copy; CHK-CHAIN-FILE "
         "if an ELT file left that folder"),
        (101, 144, "areas of the AoC step 2 (old weights, new maps)", DECISION, "-", AOC),
        (145, 160, "area files read (read.csv, upper-case column names)", migrated(5),
         "tc/inputs/areas.py (read as the ELT run), tc/yelt/elts.py", "ARE-001; YLT-003, YLT-004"),
    ],
    "yelt/3 -load_hazard_generators.R": [
        (1, 68, "hazard of the AoC steps 4 and 5", DECISION, "-", AOC),
        (69, 125, "frequency and severity files read per macro zone and severity type, tested, copied",
         migrated(1), "tc/inputs/hazard.py", "YELT-16: zero frequency becomes a check"),
    ],
    "yelt/3 - yelt_generation.R": [
        (1, 5, "allocation of the areas read", replaced(1), "tc/inputs/areas.py (read_allocation)",
         "read as R (ARE-001), checked before the run: CHK-ALLOC-* (ARE-003)"),
        (6, 18, "cities referential, weights file (or WEIGHTS_DISTRIBUTION of www) read, class names",
         migrated(5), "tc/inputs/weights.py, tc/inputs/run_inputs.py",
         "YLT-003, YLT-004; the weights file is checked (CHK-WEIGHTS-FILE)"),
        (19, 59, "allocation of the areas to the RunIDs and macro zones (area_program)", migrated(1),
         "tc/inputs/areas.py Allocation.zones", "ARE-001; MatchPersoFunction: exact float match of cut_area"),
        (60, 99, "input parameters saved per AoC step", DECISION, "-", AOC),
        (100, 113, "constants (number of trials, return periods), folder YELT_full_size/Macro_Zones", migrated(5),
         "tc/yelt/run.py, tc/common/layout.py YELT_DETAILS_DIR",
         "details/yelt_full_size of the run folder (YLT-006); N_trials only served the disabled sensitivities"),
        (114, 130, "folder YELT_downsized_final", migrated(6), "tc/common/layout.py CATFILES_DIR, DOWNSIZING_DIR",
         "catfiles/RunID_<run> and details/downsizing of the run folder (DWN-001)"),
        (131, 220, "weighting 0 (equiprobable) and 1 (weights of the OSM referential), Weighted_ELTs written",
         migrated(5), "tc/yelt/elts.py weight_elt / write_weighted_elt",
         "YLT-003, YLT-004; whole-code target match, CHK-YELT-MAP-POINT, CHK-AREA-NO-WEIGHT"),
        (221, 289, "weighting 2 (from the area profiles)", DECISION, "-", "DEC-01: does not work (YELT-11 / YELT-12)"),
        (290, 305, "YELT simulated (seed 0), convergence seeds disabled", migrated(5), "tc/yelt/simulation.py",
         "YLT-005; the 9 convergence seeds stay out (decision of 2026-12-25)"),
        (306, 324, "ELT columns cleaned, LoBs of the catfiles", migrated(5), "tc/inputs/chaining.py elt_lobs",
         "LoBs recorded by the ELT run (run_info.json), CHK-CHAIN-LOBS (YELT-20)"),
    ],
    "yelt/3 - yelt_functions.R": [
        (1, 462, "functions only (see the functions)", planned(5), "-", ""),
    ],
    "yelt/3 - random_loss_generatorF.R": [
        (1, 236, "functions only (see the functions)", planned(5), "-", ""),
    ],
    "yelt/3 - report_downsizing.R": [
        (1, 34, "start: mapping of the LoBs saved", migrated(6), "tc/yelt/run.py downsize",
         "not copied: parameters.xlsx of the run names the mapping file"),
        (35, 36, "Clymene STEC LoB mapping read, column names in lower case", replaced(1),
         "tc/inputs/catfile_mapping.py", "MAP-001; columns Clymene_LoB or Harp_Clymene_Lob"),
        (37, 75, "per RunID: YELT with the supplemented LoBs, supplemented LoBs listed for the report",
         migrated(7), "tc/yelt/run.py downsize (supplemented YELT), tc/downsizing/metrics.py run_figures",
         "SPL-001, SPL-009; return periods of the supplementation (YELT-41)"),
        (76, 290, "per RunID: YELT in catfile LoBs, full-size YELT (option), Complete KPI and 99.5 % scenario",
         migrated(6), "tc/downsizing/lobs.py, tc/yelt/run.py downsize",
         "DWN-001; AoC branches inside are left out (" + AOC + ")"),
        (291, 965, "per macro zone: downsizing to 50 000 years, convergence file, catfiles per segment, no_segment "
                   "and pool_property (f1, f2)", migrated(6), "tc/downsizing/years.py, tc/downsizing/catfiles.py",
         "DWN-001, DWN-002; EVENTID from the first event ID (YELT-36), no_segment from the mapping rows (YELT-37), "
         "pool without its rows without loss only (YELT-38); STEC added to the convergence file; AoC left out"),
        (966, 1017, "input parameters saved per AoC step", DECISION, "-", AOC),
        (1018, 1071, "AoC results per LoB", DECISION, "-", AOC),
        (1072, 1470, "result report workbook: AEP / OEP, hazard, cities, per LoB, convergence and correlation checks",
         planned(8), "tc/reporting/result_report.py", "AoC template parts left out; the figures of Summary, "
         "Detail_per_lobs and YELT_Convergence are computed in phase 6 (tc/downsizing/metrics.py, DWN-003)"),
        (1471, 1480, "AoC template completed", DECISION, "-", AOC),
    ],
    "yelt/3 - report_downsizing_functions.R": [
        (1, 214, "functions only (see the functions)", planned(6), "-", ""),
    ],
    "supplementation/3 - generalfunctions.R": [
        (1, 108, "functions only (see the functions)", replaced(7), "-", ""),
    ],
    "supplementation/3 - datatreatment.R": [
        (1, 110, "supplementation input files read (multiline format, English / French / German)",
         replaced(1), "tc/inputs/supplementation.py",
         "format found per file; LoBs in the order of the correlation matrix, as R (SUP-001)"),
    ],
    "supplementation/3 - fit_frequency.R": [
        (1, 63, "frequency of the supplemented LoBs", replaced(7), "tc/supplementation/frequency.py (multiline)", ""),
    ],
    "supplementation/3 - fit_scenar_param.R": [
        (1, 50, "calibration driver: output folders, settings", replaced(7), "tc/supplementation/calibration.py", ""),
        (51, 84, "calibration saved per AoC step", DECISION, "-", AOC + " (the Central branch is kept)"),
        (85, 101, "fitted and custom LoBs calibrated", replaced(7), "tc/supplementation/calibration.py", ""),
    ],
    "supplementation/3 - fit_scenar.R": [
        (1, 315, "fit of each LoB on its 2 scenarios with the chosen law, plots, error tables",
         replaced(7), "tc/supplementation/fitting.py, calibration.py, outputs.py (multiline fits)",
         "SPL-002; every law fitted, the chosen one from Distributions_LoB.csv; plots not written; the choice "
         "helped by the decision helper (tc/decision, DHL-001)"),
    ],
    "supplementation/3 - fit_scenar_poisson.R": [
        (1, 569, "functions only (see the functions)", replaced(7), "-", ""),
    ],
    "supplementation/3 - fit_scenar_negbin.R": [
        (1, 474, "functions only (see the functions)", replaced(7), "-", ""),
    ],
    "supplementation/3 - fit_custom.R": [
        (1, 62, "custom LoBs: percentile tables", replaced(7), "tc/supplementation/calibration.py, laws.py Custom",
         "SPL-001; YELT-24 corrected: every custom LoB"),
        (63, 96, "custom fits saved per AoC step", DECISION, "-", AOC + " (the Central branch is kept)"),
        (97, 100, "clean-up", replaced(7), "-", ""),
    ],
    "supplementation/3 - random_loss_generator.R": [
        (1, 287, "simulation of the supplemented LoBs per RunID, correlated with the property total, inserted "
                 "in the YELT by rank", replaced(7), "tc/supplementation/simulation.py, copula.py, outputs.py, run.py",
         "SPL-001, SPL-003, SPL-008; YELT-07 (several RunIDs) and YELT-40 (miss factors correlated at 1) corrected"),
    ],
    "supplementation/3 - save_inputs.R": [
        (1, 23, "supplementation inputs copied to the outputs", replaced(1), "tc/run/orchestration.py (inputs snapshot)", ""),
    ],
    "supplementation/3 - scenar_graphicalfunctions.R": [
        (1, 113, "functions only (see the functions)", replaced(8), "-", ""),
    ],
    "data_visualisation/4 - inputs_exposure_visualisation_retreatment.R": [
        (1, 125, "exposure inputs of the maps", replaced(8), "tc/reporting/maps.py", "reads the import outputs"),
    ],
    "data_visualisation/4 - exposure_visualisation.R": [
        (1, 74, "map of the exposed sites", replaced(8), "tc/reporting/maps.py", "folium, as py_osm_maps"),
    ],
    "data_visualisation/4 - inputs_ELT_visualisation_retreatment.R": [
        (1, 47, "ELT inputs of the maps", replaced(8), "tc/reporting/maps.py", ""),
    ],
    "data_visualisation/4 - TNT_cost_visualisation.R": [
        (1, 54, "map of the loss per grid point and TNT", replaced(8), "tc/reporting/maps.py", ""),
    ],
    "data_visualisation/4 - TNT_cost_visualisation_indus.R": [
        (1, 80, "map of the loss per industrial site", replaced(8), "tc/reporting/maps.py", ""),
    ],
    "data_visualisation/4 - inputs_weighted_map_visualisation_retreatment.R": [
        (1, 29, "inputs of the weighted maps", replaced(8), "tc/reporting/maps.py", ""),
    ],
    "data_visualisation/4 - weighted_maps_visualisation.R": [
        (1, 138, "map of the weight of each grid point", replaced(8), "tc/reporting/maps.py", "VIS-01"),
    ],
}

# --------------------------------------------------------------------------------------- functions
# Top-level functions (nested ones follow their parent). (path, name) -> (status, target, note)
_RUNNER_DIR = "hl_script_dir"
FUNCTIONS = {
    # runners and headless layer
    **{(runner, _RUNNER_DIR): (replaced(0), "main.py", "folder of the tool")
       for runner in ("run_import.R", "run_elt.R", "run_yelt.R", "run_visualisation.R")},
    ("run_yelt.R", "hl_read_dist_choices"): (replaced(1), "tc/inputs/supplementation.py",
                                              "law of each fitted LoB, in Distributions_LoB.csv (SUP-003)"),
    ("run_yelt.R", "hl_fitted_lobs"): (replaced(1), "tc/inputs/supplementation.py (Supplementation.fitted_lobs)", ""),
    ("run_yelt.R", "hl_get_dist_choice"): (replaced(1), "tc/inputs/supplementation.py (Supplementation.laws)",
                                           "a fitted LoB without law: CHK-SUPP-LOB-SETS"),
    ("run_yelt.R", "hl_tab_suppp"): (replaced(7), "tc/supplementation/run.py", "replay of a Shiny tab"),
    ("run_yelt.R", "supplementation_action"): (replaced(7), "tc/supplementation/run.py", "replay of a Shiny button"),
    ("run_yelt.R", "hl_suppp_button"): (replaced(7), "tc/supplementation/run.py", "replay of a Shiny button"),
    **{("headless/common.R", name): (replaced(0), target, note) for name, target, note in (
        ("hl_load_packages", "main.py ensure_dependencies", ""),
        ("hl_attach_packages", "main.py ensure_dependencies", ""),
        ("hl_read_params", "tc/inputs/parameters.py (phase 1)", "parameters.xlsx"),
        ("hl_get", "tc/inputs/parameters.py (phase 1)", ""),
        ("hl_get_bool", "tc/inputs/parameters.py (phase 1)", ""),
        ("hl_check_numbers", "tc/inputs/parameters.py (phase 1)", ""),
        ("hl_check_choice", "tc/inputs/parameters.py (phase 1)", ""),
        ("hl_check_dir", "tc/inputs/parameters.py (phase 1)", ""),
        ("hl_check_file", "tc/inputs/parameters.py (phase 1)", ""),
        ("hl_create_output", "tc/run/orchestration.py resolve_run_dir", ""),
        ("hl_now", "tc/common/logs.py", ""),
        ("hl_step", "tc/common/logs.py", ""),
        ("hl_warn", "tc/common/logs.py, tc/common/issues.py", ""),
        ("hl_source", "-", "no sourcing in Python"),
        ("hl_format_duration", "tc/common/logs.py", ""),
        ("hl_start_log", "tc/common/logs.py setup_logging", ""),
        ("hl_stop_log", "tc/common/logs.py close_logging", ""),
        ("hl_persist", "-", "works around rm(list=ls()) of report_downsizing.R"),
        ("hl_copy_params", "tc/run/orchestration.py (inputs snapshot, phase 1)", ""),
        ("hl_start_launch", "tc/run/orchestration.py", "replay of the Shiny start-up"),
        ("hl_common_params", "tc/inputs/parameters.py (phase 1)", ""),
    )},

    # DistributionS4 fallback: what the supplementation uses comes from the multiline port
    **{("headless/DistributionS4_fallback.R", name): (replaced(7), "tc/supplementation/laws.py (multiline port)", "")
       for name in (".tc_positional_init", "qgpd", "get.mean", "get.var", "get.quantile", "get.parameter",
                    "get.cdf", "get.OEP.fct", "get.Inv.fmgf", "get.RP.fct", "get.fmgf", "get.simulated.losses",
                    "fit.MME.GPareto", "is.square.matrix", "is.symmetric.matrix", "is.positive.semi.definite",
                    "quantile.f")},
    **{("headless/DistributionS4_fallback.R", name): (DEAD, "-", "not called by the TC tool")
       for name in ("qpareto", "get.L.fct", "get.min.RP", "get.OEP.table", "get.simulated.OEP.AEP", "read.distr",
                    "fit.MME.lnorm", "fit.MME.Weibull", "fit.MME.RTPareto", "fit.MLE.lnorm", "fit.MLE.Weibull",
                    "fit.MLE.RTPareto", "fit.MLE.GPareto")},

    # start/0 - inialization_variable.R
    ("start/0 - inialization_variable.R", "list_obj_sizes"): (DEBUG, "-", "memory listing printed during the ELT"),
    ("start/0 - inialization_variable.R", "set_colclass"): (
        DEAD, "-", "overwritten by the copy of start/0 - functions_load_gross_clymene_exposure.R, sourced later"),
    ("start/0 - inialization_variable.R", "usePackage"): (DEAD, "-", ""),
    ("start/0 - inialization_variable.R", "Summary_of_Input_parameters.addNew"): (
        DEAD, "-", "overwritten by the copy of supplementation/3 - generalfunctions.R, sourced later"),
    ("start/0 - inialization_variable.R", "p_sev"): (migrated(5), "tc/yelt/laws.py (p_sev)",
                                                     "cdf of the TNT mixture; YLT-001"),
    ("start/0 - inialization_variable.R", "q_sev"): (migrated(5), "tc/yelt/laws.py (q_sev)",
                                                     "quantile of the TNT mixture (uniform + GPD), cap; YLT-001"),
    ("start/0 - inialization_variable.R", "r_sev"): (replaced(1), "tc/inputs/hazard.py",
                                                     "used by R to test the severity file: its values are checked instead "
                                                     "(CHK-SEV-*)"),
    ("start/0 - inialization_variable.R", "OEP_"): (DEAD, "-", ""),
    ("start/0 - inialization_variable.R", "OEP_inv_"): (DEAD, "-", ""),
    ("start/0 - inialization_variable.R", "fit.MME.nbinom"): (
        DEAD, "-", "overwritten by the copy of supplementation/3 - fit_frequency.R, sourced later"),
    ("start/0 - inialization_variable.R", "q_freq"): (migrated(5), "tc/yelt/laws.py (q_freq)",
                                                      "fixed / Poisson / negative binomial; YLT-001"),
    ("start/0 - inialization_variable.R", "p_freq"): (DEAD, "-", ""),
    ("start/0 - inialization_variable.R", "r_freq"): (replaced(1), "tc/inputs/hazard.py",
                                                      "used by R to test the frequency file: its values are checked "
                                                      "instead (CHK-FREQ-*)"),

    # start/0 - functions_load_gross_clymene_exposure.R
    ("start/0 - functions_load_gross_clymene_exposure.R", "read_all_sheets"): (
        replaced(1), "tc/inputs/parameters.py, tc/inputs/referentials.py", "openpyxl"),
    ("start/0 - functions_load_gross_clymene_exposure.R", "set_colclass"): (
        replaced(1), "tc/inputs/ofiles.py (OFILE_TABLES)", "types set at reading (OFL-001)"),
    ("start/0 - functions_load_gross_clymene_exposure.R", "perils_parents"): (migrated(2), "tc/inputs/perils.py", "IMP-002"),
    ("start/0 - functions_load_gross_clymene_exposure.R", "ajout_perils_parents"): (migrated(2), "tc/inputs/perils.py", "IMP-002"),
    ("start/0 - functions_load_gross_clymene_exposure.R", "perils_enfants"): (migrated(2), "tc/inputs/perils.py", "IMP-002"),
    ("start/0 - functions_load_gross_clymene_exposure.R", "ajout_perils_enfants"): (migrated(2), "tc/inputs/perils.py", "IMP-002"),
    ("start/0 - functions_load_gross_clymene_exposure.R", "nomenclature_peril"): (
        migrated(1), "tc/inputs/perils.py (PERILS)",
        "an unknown code becomes CHK-PERIL-CODE; DROUGHT and WILDFIRE keep the id 17 of R, with a warning (SET-002)"),

    # start/0 - functions_vulnerability.R: split by step
    ("start/0 - functions_vulnerability.R", "earth.dist"): (migrated(3), "tc/vulnerability/geodesy.py (earth_dist)", "great-circle distance; VUL-001"),
    ("start/0 - functions_vulnerability.R", "dist.approx"): (migrated(3), "tc/vulnerability/geodesy.py (dist_approx)", "flat approximation; VUL-001"),
    ("start/0 - functions_vulnerability.R", "destruction_radius"): (DEAD, "-", "old step damage table"),
    ("start/0 - functions_vulnerability.R", "longAtDistance"): (migrated(3), "tc/vulnerability/geodesy.py (long_at_distance)", "VUL-001"),
    ("start/0 - functions_vulnerability.R", "latAtDistance"): (migrated(3), "tc/vulnerability/geodesy.py (lat_at_distance)", "VUL-001"),
    ("start/0 - functions_vulnerability.R", "DRArnaud"): (DEAD, "-", "old damage law"),
    ("start/0 - functions_vulnerability.R", "distanceReduite"): (migrated(3), "tc/vulnerability/blast.py (reduced_distance)", "scaled distance; VUL-002"),
    ("start/0 - functions_vulnerability.R", "surpressionFromDistanceReduite"): (
        migrated(3), "tc/vulnerability/blast.py (overpressure, overpressure_profile)",
        "overpressure (Lannoy); jump at z = 3 kept (KNOWN_ISSUES ELT-07); VUL-002"),
    ("start/0 - functions_vulnerability.R", "gridSpatial"): (
        migrated(4), "tc/elt/grid.py (raster_points)", "square grid of an area, raster 3.0.12 to 1e-12; ELT-002"),
    ("start/0 - functions_vulnerability.R", "rasterSpatial"): (DEAD, "-", ""),
    ("start/0 - functions_vulnerability.R", "hardened_structure_vulnerability"): (
        migrated(3), "tc/vulnerability/curves.py (hardened)",
        "conflagration curves (TODO-DOC: post-migration review); VUL-004"),
    ("start/0 - functions_vulnerability.R", "office_vulnerability"): (migrated(3), "tc/vulnerability/curves.py (office)", "VUL-004"),
    ("start/0 - functions_vulnerability.R", "domestic_vulnerability"): (migrated(3), "tc/vulnerability/curves.py (domestic)", "VUL-004"),
    ("start/0 - functions_vulnerability.R", "get_batch"): (
        replaced(4), "tc/elt/losses.py (_chunks)", "chunks of grid points sized by memory"),
    ("start/0 - functions_vulnerability.R", "stochLossCalculation"): (
        migrated(4), "tc/elt/losses.py (chunk_losses)", "losses per point x TNT x LoB (ELT-003, ELT-006); its "
        "curves (lines 262, 284-318), radius, "
        "search box and damage ratio lookup (lines 322-326, 352-384) migrated in phase 3: tc/vulnerability/curves.py, "
        "geodesy.search_box, VUL-004"),
    ("start/0 - functions_vulnerability.R", "restrict_exposure"): (
        migrated(4), "tc/elt/exposure.py (restrict_tables), tc/elt/losses.py (area_exposure)",
        "keeps the financial tables of the sites of an area (ELT only); empties CONTRACT_SITE_CONSTRAINT "
        "(PTF2$Contract, R tool KNOWN_ISSUES IMP-23), as R; ELT-001, ELT-003"),
    ("start/0 - functions_vulnerability.R", "assess_exposure"): (
        migrated(2), "tc/exposure/reports.py + tc/exposure/industrial.py",
        "exposure summary AND extraction of the industrial sites (Seveso 2) with their areas: split in two. "
        "Summary: tc/exposure/reports.py (IMP-014, BEN-006); industrial sites, areas, default selection and "
        "their Excel report: tc/exposure/industrial.py, reports.py (IMP-012, IMP-013, IMP-015, BEN-005). The maps "
        "(cities, top 10 / 100 industrial sites) come with the maps of phase 8; the ELT calls the same summary "
        "only in the AoC steps (elt/2 - vulnerability_property.R lines 23-34, not migrated)"),
    ("start/0 - functions_vulnerability.R", "exposure_reporting_city"): (
        migrated(2), "tc/exposure/reports.py (city_names, nearest_cities)",
        "nearest city of world.cities (package maps, now the sheet WORLD_CITIES of referentials.xlsx) with "
        "scipy cKDTree instead of SearchTrees (IMP-014); the two leaflet maps come with the maps of phase 8"),
    ("start/0 - functions_vulnerability.R", "get_NL1"): (
        migrated(2), "tc/exposure/niv.py (contract_net_loss)", "constraint tables; layer BLimit / BcLimit swapped as R "
        "(IMP-25), reported"),
    ("start/0 - functions_vulnerability.R", "get_NL2"): (
        migrated(2), "tc/exposure/niv.py (contract_net_loss)", "net loss of the contracts (plain polars sums: last-bit "
        "gaps from R's long double sums accepted); reused by the ELT (phase 4) with the damage ratios"),
    ("start/0 - functions_vulnerability.R", "get_net_loss_by_SITE"): (
        migrated(2), "tc/exposure/niv.py (niv_from_conditions)", "allocation to the sites by TIV; reused by the ELT"),
    ("start/0 - functions_vulnerability.R", "get_NIV_loss"): (
        migrated(2), "tc/exposure/niv.py (niv_from_conditions)", "IMP-005, BEN-003"),
    ("start/0 - functions_vulnerability.R", "computeLoss"): (
        migrated(4), "tc/elt/losses.py (event_losses)", "net loss of the damaged sites per event; ELT-003"),
    ("start/0 - functions_vulnerability.R", "computeExpo"): (
        migrated(4), "tc/elt/losses.py (_niv_sums)", "NIV_AXA, NIV_200, NIV_1000 of each point; ELT-005, ELT-006"),
    ("start/0 - functions_vulnerability.R", "get_net_loss_by_LOB"): (
        migrated(4), "tc/elt/losses.py (event_losses), tc/exposure/niv.py (contract_net_loss with the event as key)",
        "ELT-003"),
    ("start/0 - functions_vulnerability.R", "cleanOutliers"): (DEAD, "-", ""),
    ("start/0 - functions_vulnerability.R", "suppress_doublon_AREA"): (
        DECISION, "-", AOC + " (called in the AoC area merge only)"),

    # start/0 - niv_aoc_last_year.R (dead file)
    ("start/0 - niv_aoc_last_year.R", "sitesExposition"): (DEAD, "-", AOC),

    # icd/1- functions_load_gross_clymene_exposure.R (dead copy)
    **{("icd/1- functions_load_gross_clymene_exposure.R", name): (DEAD, "-", "older copy, never loaded")
       for name in ("read_all_sheets", "set_colclass", "perils_parents", "ajout_perils_parents", "perils_enfants",
                    "ajout_perils_enfants", "nomenclature_peril")},

    # elt/2 - vulnerability_property.R: the 8 copies of sitesExposition
    ("elt/2 - vulnerability_property.R", "sitesExposition"): (
        migrated(4), "tc/elt/grid.py (exposed_sites)",
        "one copy for the Central run (line 1067), 7 for the AoC steps (not migrated); ELT-002"),

    # yelt/3 - yelt_functions.R
    ("yelt/3 - yelt_functions.R", "MatchPersoFunction"): (migrated(1), "tc/inputs/areas.py Allocation.zones",
                                                           "ARE-001"),
    ("yelt/3 - yelt_functions.R", "get_spline"): (DECISION, "-", "DEC-03: spline interpolation not migrated"),
    ("yelt/3 - yelt_functions.R", "get_sim_QT"): (migrated(5), "tc/yelt/simulation.py kpi, MacroZoneYelt",
                                                   "mean, 99.5 % scenario, tail mean; YLT-005"),
    ("yelt/3 - yelt_functions.R", "get_correlated_frequency"): (
        migrated(5), "tc/yelt/laws.py (FrequencyCorrelation, simulated_correlation)",
        "correlated macro zones, merged countries, simulated correlation; YLT-001"),
    ("yelt/3 - yelt_functions.R", "get_correlated_freq_sample"): (
        migrated(5), "tc/yelt/laws.py (FrequencyCorrelation.uniforms), tc/yelt/draws.py",
        "normals drawn by the source of draws; YLT-001"),
    ("yelt/3 - yelt_functions.R", "get_YELT"): (
        migrated(5), "tc/yelt/simulation.py simulate",
        "events, epicentres, TNT, linear interpolation (x_log_linear and spline left out: DEC-03), factors, "
        "threshold; YLT-005 (R's draws given); files written in phase 5 part 4"),

    # yelt/3 - random_loss_generatorF.R
    ("yelt/3 - random_loss_generatorF.R", "get_multiline_losses"): (replaced(7), "tc/supplementation/simulation.py", ""),
    ("yelt/3 - random_loss_generatorF.R", "multiline_losses"): (DEAD, "-", ""),
    ("yelt/3 - random_loss_generatorF.R", "get_AEP_OEP"): (
        replaced(7), "tc/supplementation/simulation.py", "AEP / OEP of the supplemented simulation"),
    ("yelt/3 - random_loss_generatorF.R", "plot_AEP_OEP"): (DEAD, "-", ""),
    ("yelt/3 - random_loss_generatorF.R", "SMART_trials_incr_plus_1"): (DEAD, "-", ""),
    ("yelt/3 - random_loss_generatorF.R", "get_correlated_sample"): (
        replaced(7), "tc/supplementation/simulation.py correlated_uniforms", "Gaussian copula; SPL-003"),
    ("yelt/3 - random_loss_generatorF.R", "reduce_correlation_matrix"): (
        migrated(5), "tc/yelt/laws.py (frequency_correlation)",
        "frequency correlation; YLT-001. The supplementation (phase 7): tc/supplementation/copula.py, SPL-003"),
    ("yelt/3 - random_loss_generatorF.R", "new_maps_old_weight"): (DECISION, "-", AOC + " (step 2 only)"),

    # yelt/3 - report_downsizing_functions.R
    ("yelt/3 - report_downsizing_functions.R", "AEP_OEP_per_lob"): (migrated(6), "tc/downsizing/metrics.py run_figures",
                                                                    "DWN-003"),
    ("yelt/3 - report_downsizing_functions.R", "AEP_OEP_per_lob_segment"): (
        migrated(6), "tc/downsizing/metrics.py run_figures", "DWN-003; STEC LoBs from the mapping rows (YELT-37)"),
    ("yelt/3 - report_downsizing_functions.R", "catfile_segment"): (
        migrated(6), "tc/downsizing/catfiles.py segment_catfiles", "DWN-001; EVENTID from the first event ID (YELT-36)"),
    ("yelt/3 - report_downsizing_functions.R", "AEP_per_city"): (planned(8), "tc/reporting/result_report.py",
                                                                 "with the result workbook (decision of 2026-12-31)"),
    ("yelt/3 - report_downsizing_functions.R", "from_clymene_to_lob_catfile"): (
        migrated(6), "tc/downsizing/lobs.py catfile_lob_yelt",
        "DWN-001; YELT-25: a LoB missing from the mapping is an error (CHK-MAP-MISSING)"),
    ("yelt/3 - report_downsizing_functions.R", "from_ManMade_to_pool_catfile"): (
        migrated(6), "tc/downsizing/catfiles.py pool_catfile",
        "DWN-001, DWN-002; EVENTID from the first event ID (YELT-36), empty table fixed (YELT-38)"),

    # supplementation
    ("supplementation/3 - generalfunctions.R", "GF_dirOutput"): (replaced(7), "tc/common/layout.py", ""),
    ("supplementation/3 - generalfunctions.R", "destroy"): (replaced(7), "-", "memory clean-up, not needed"),
    ("supplementation/3 - generalfunctions.R", "OEP_builder"): (replaced(7), "tc/supplementation/oep.py (multiline)", ""),
    ("supplementation/3 - generalfunctions.R", "Summary_of_Input_parameters.addNew"): (
        replaced(8), "tc/reporting/summary.py", "input parameters in the report"),
    ("supplementation/3 - fit_frequency.R", "fit.MME.nbinom"): (replaced(7), "tc/supplementation/frequency.py (multiline)", ""),
    ("supplementation/3 - fit_frequency.R", "writeFrequency"): (replaced(7), "tc/supplementation/frequency.py (multiline)", ""),
    **{("supplementation/3 - fit_scenar_poisson.R", name): (replaced(7), "tc/supplementation/fitting.py (multiline)", "")
       for name in ("fit.scenariosOEP.FPoisson.LogNormal", "fit.scenariosOEP.FPoisson.Weibull",
                    "fit.scenariosOEP.FPoisson.ParetoRT", "fit.scenariosOEP.FPoisson.GPareto")},
    **{("supplementation/3 - fit_scenar_poisson.R", name): (DEAD, "-", "never called")
       for name in ("fit.scenariosOEP.LPoisson.LogNormal", "fit.scenariosOEP.LPoisson.Weibull",
                    "fit.scenariosOEP.LPoisson.ParetoRT", "fit.scenariosOEP.LPoisson.GPareto",
                    "fit.scenariosOEP.FPoisson.Custom")},
    **{("supplementation/3 - fit_scenar_negbin.R", name): (replaced(7), "tc/supplementation/fitting.py (multiline)", "")
       for name in ("BN.OEP.Compute", "fit.scenariosOEP.BinNeg.LogNormal", "fit.scenariosOEP.BinNeg.Weibull",
                    "fit.scenariosOEP.BinNeg.ParetoRT", "fit.scenariosOEP.BinNeg.GPareto")},
    ("supplementation/3 - fit_scenar_negbin.R", "fit.scenariosOEP.BinNeg.Custom"): (DEAD, "-", "never called"),
    ("supplementation/3 - scenar_graphicalfunctions.R", "trace.scenarios"): (
        replaced(8), "tc/reporting/report.py", "SVG charts as in the multiline report"),
    ("supplementation/3 - scenar_graphicalfunctions.R", "trace.fitted.models"): (replaced(8), "tc/reporting/report.py", ""),
    ("supplementation/3 - aoc_supplementation.R", "supplementation_action_for_aoc"): (DEAD, "-", AOC),
    **{("supplementation/3 - random_loss_generatorF.R", name): (DEAD, "-", "older copy, never loaded")
       for name in ("get_multiline_losses", "multiline_losses", "get_AEP_OEP", "plot_AEP_OEP",
                    "SMART_trials_incr_plus_1", "get_correlated_sample", "reduce_correlation_matrix")},
}
