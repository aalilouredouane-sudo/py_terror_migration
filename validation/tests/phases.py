"""Migration phases: which tests prove which phase, and which part of the R tool each phase covers.

Single source of the evidence package (validation/build_evidence_package.py) and of TST-004,
which checks that every test belongs to exactly one phase.

The R coverage of a phase comes from the inventory (validation/inventory/r_classification.py):
every R section and function whose status names the phase. The rows below ("r_evidence") give,
for the R elements the phase has migrated or replaced, the tests that prove them.

R statuses (see r_classification.py):
    Planned (phase N)       not migrated yet: belongs to phase N
    Migrated (phase N)      migrated in phase N, same purpose and design
    Replaced (phase N)      same purpose, new design, done in or planned for phase N
    Dropped (dead code)     never run by the R tool
    Dropped (decision)      removed on purpose (AoC, weighting 2, spline...)
    Not migrated (debug)    traces of development
"""


def _ids(prefix, numbers):
    return [f"{prefix}-{n:03d}" for n in numbers]


PHASES = [
    {
        "id": 0,
        "name": "Foundation",
        "branch": "phase-0-foundation",
        "scope": (
            "Project skeleton: entry point main.py (packages installed when missing, run types import / elt / "
            "yelt / decision-helper, option mapping=yes for the second pass of the custom mapping), dated run "
            "folder, console and run log, collection of the input problems, CSV reading in any regional format, "
            "traceable test framework (documented tests, recorded evidence, catalogue, reports, evidence "
            "package), inventory of the R tool (every file, section and function classified) and the R "
            "reference (index of the R outputs of the 145 test cases, exposure tables exported from the RData, "
            "full YELT before downsizing)."
        ),
        "python": ["main.py", "requirements.txt", "tc/common/issues.py", "tc/common/logs.py", "tc/common/layout.py",
                   "tc/common/csv_format.py", "tc/run/orchestration.py", "validation/paths.py",
                   "validation/run_tests.py", "validation/build_evidence_package.py", "validation/tests/evidence.py",
                   "validation/tests/phases.py", "validation/inventory/scan_r_tool.py",
                   "validation/inventory/r_classification.py", "validation/inventory/build_r_inventory.py",
                   "validation/parity/build_r_reference.py", "validation/parity/dump_r_exposure.R"],
        "tests": (_ids("TST", [1, 2, 3, 4]) + _ids("APP", [1, 2, 3, 4, 5, 6]) + _ids("LOG", [1, 2])
                  + _ids("CSV", [1, 2, 3, 4, 5]) + _ids("INV", [1, 2, 3, 4, 5]) + _ids("REF", [1, 2, 3, 4])),
        # (R element, Python, tests): the R elements replaced in this phase and their evidence
        "r_evidence": [
            ("run_*.R hl_script_dir, headless/common.R hl_load_packages / hl_attach_packages",
             "main.py (folder of the tool, ensure_dependencies)", "APP-003"),
            ("run_*.R command line", "main.py parse_arguments (run type, mapping=yes)", "APP-001"),
            ("headless/common.R hl_create_output", "tc/run/orchestration.py resolve_run_dir", "APP-002, APP-005"),
            ("headless/common.R hl_start_log / hl_stop_log / hl_step / hl_warn / hl_now / hl_format_duration",
             "tc/common/logs.py, tc/common/issues.py", "LOG-001, LOG-002, APP-002"),
            ("headless/common.R hl_start_launch, hl_source, hl_persist (error handling of a run)",
             "tc/run/orchestration.py run", "APP-004, APP-006"),
            ("CSV inputs read with a fixed separator by fread / read.csv", "tc/common/csv_format.py",
             "CSV-001..CSV-005"),
            ("the whole R tool (inventory)", "validation/docs/r_inventory.md", "INV-001..INV-005"),
            ("R outputs of the 145 test cases, exposure RData, full YELT", "R reference (validation/parity)",
             "REF-001..REF-004"),
        ],
    },
    {
        "id": 1,
        "name": "Inputs and checks",
        "branch": "phase-1-inputs",
        "scope": "parameters.xlsx, input reading, referentials, every R crash turned into a check.",
        "python": ["tc/inputs/parameters.py", "tc/inputs/settings.py", "tc/inputs/perils.py",
                   "tc/run/orchestration.py (settings read before the step)", "tc/inputs/referentials.py",
                   "referentials.xlsx", "validation/parity/build_referentials.py",
                   "validation/parity/dump_r_referentials.R", "tc/inputs/areas.py", "tc/inputs/run_inputs.py",
                   "tc/common/csv_format.py (read_csv_rows)", "validation/parity/dump_r_areas.R", "tc/inputs/hazard.py",
                   "validation/parity/dump_r_hazard.R", "tc/inputs/catfile_mapping.py",
                   "validation/parity/dump_r_mapping.R", "tc/inputs/ofiles.py", "validation/parity/dump_r_ofiles.R",
                   "tc/inputs/supplementation.py", "validation/parity/dump_r_supplementation.R",
                   "tc/run/run_info.py", "tc/inputs/chaining.py", "checks.md (catalogue of the checks)"],
        "tests": _ids("PAR", [1, 2, 3]) + _ids("SET", [1, 2, 3]) + _ids("RFD", [1, 2]) + _ids("ARE", [1, 2, 3, 4, 5])
                  + _ids("HAZ", [1, 2, 3, 4, 5]) + _ids("MAP", [1, 2, 3, 4]) + _ids("OFL", [1, 2, 3, 4, 5])
                  + _ids("NOT", [1, 2]) + _ids("SUP", [1, 2, 3, 4, 5])
                  + _ids("CHN", [1, 2, 3, 4]) + _ids("DOC", [1]),
        "r_evidence": [
            ("templates/parameters_*.csv, headless/common.R hl_read_params / hl_get / hl_check_choice / "
             "hl_check_numbers", "tc/inputs/parameters.py (parameters.xlsx)", "PAR-001, PAR-002, PAR-003"),
            ("run_*.R hl_check_dir / hl_check_file / hl_check_choice / hl_check_numbers, headless/common.R "
             "hl_common_params (checks of the parameters before the run)", "tc/inputs/settings.py",
             "SET-001, SET-002, SET-003"),
            ("icd/1- functions_load_gross_clymene_exposure.R nomenclature_peril (codes and ids of the perils; "
             "default TE / CF of icd/1 - load_exposure_data_1.R)", "tc/inputs/perils.py, tc/inputs/settings.py",
             "SET-001, SET-002"),
            ("www/ (CLYMENE_REFERENCE_TABLES.xlsx, WEIGHTS_DISTRIBUTION.xlsx, Referentiel_villes_osm.csv, "
             "Structure Lists/list_struct_TE.RData), read_all_sheets, frequency correlation of "
             "icd/1 - load_exposure_data_1.R lines 43-51", "referentials.xlsx, tc/inputs/referentials.py",
             "RFD-001, RFD-002"),
            ("elt/2 - retreatement_elt_first.R lines 258-293 (area files read), elt/2 - vulnerability_property.R "
             "lines 955-1050 (map or box, single point and industrial square), yelt/3 - yelt_generation.R lines "
             "1-58 (allocation, area_program, MatchPersoFunction) and 131-220 (weighted maps, CITIES), "
             "yelt/3 - yelt_functions.R get_correlated_frequency (macro zone in the correlation)",
             "tc/inputs/areas.py, tc/inputs/run_inputs.py", "ARE-001, ARE-002, ARE-003, ARE-004, ARE-005"),
            ("yelt/3 -load_hazard_generators.R lines 70-106 (frequency and severity files, names from the file "
             "name), start/0 - inialization_variable.R p_sev / q_sev / q_freq / r_freq (laws), yelt/3 - "
             "yelt_functions.R get_YELT (freqs[[Macro_Zone]], sev[[Sev_type]], severity floor)",
             "tc/inputs/hazard.py, tc/inputs/run_inputs.py", "HAZ-001, HAZ-002, HAZ-003, HAZ-004, HAZ-005"),
            ("yelt/3 - report_downsizing.R lines 35-36 (mapping read) and 66-75 (supplemented LoBs), "
             "yelt/3 - report_downsizing_functions.R from_clymene_to_lob_catfile and from_ManMade_to_pool_catfile",
             "tc/inputs/catfile_mapping.py, tc/inputs/run_inputs.py", "MAP-001, MAP-002, MAP-003, MAP-004"),
            ("icd/1 - load_exposure_data_1.R lines 59-72 (www/CLYMENE_OFILE_REFERENCE.xlsx: columns and types), "
             "74-84 (o-files found by name), 91-180 (fread na.strings = \"NULL\", select)",
             "tc/inputs/ofiles.py (OFILE_TABLES, find_ofiles, read_ofile), tc/inputs/run_inputs.py",
             "OFL-001, OFL-002, OFL-003, OFL-004, OFL-005"),
            ("icd/1 - load_exposure_data_1.R lines 278-287 (Notus cube aggregated per site, dplyr 1.0)",
             "tc/inputs/ofiles.py (read_notus_cube), tc/inputs/run_inputs.py", "NOT-001, NOT-002, OFL-004"),
            ("supplementation/3 - datatreatment.R (files read, LoBs ordered as the correlation matrix), "
             "run_yelt.R hl_read_dist_choices (law file), supplementation/3 - random_loss_generator.R lines 84-89 "
             "and random_loss_generatorF.R reduce_correlation_matrix (matrix with the property)",
             "tc/inputs/supplementation.py, tc/inputs/run_inputs.py", "SUP-001, SUP-002, SUP-003, SUP-004, SUP-005"),
            ("yelt/3 - retreatement_yelt_first.R lines 17-18 (entity, peril, currency, area cut out of the ELT file "
             "name), yelt/3 - yelt_functions.R get_YELT (ELT of each allocated area, TNT columns of the severity), "
             "report_downsizing_functions.R from_clymene_to_lob_catfile (LoBs of the ELTs)",
             "tc/run/run_info.py, tc/inputs/chaining.py, tc/inputs/run_inputs.py",
             "CHN-001, CHN-002, CHN-003, CHN-004"),
            ("every R crash of KNOWN_ISSUES.md of the R tool turned into a check, without message in R or found "
             "late (validation/docs/r_differences.md)", "tool/checks.md (catalogue of the 82 check codes)",
             "DOC-001"),
        ],
    },
    {"id": 2, "name": "Import", "branch": "phase-2-import", "scope": "Clymene exposure, NIV, mapping, Notus, "
     "industrial sites, Parquet exposure. Chaining: a real import run writes the run_info.json an ELT run accepts "
     "(outputs.waiting_for_mapping set by the first pass of the custom mapping, refused by the ELT: CHN-002).",
     "python": ["tc/inputs/perils.py (run_peril_ids)", "tc/exposure/portfolio.py", "validation/parity/dump_r_portfolio.R",
                "validation/parity/dump_r_perils.R", "validation/parity/run_tool_portfolio.py",
                "tc/exposure/sites.py", "validation/parity/dump_r_sites.R", "validation/parity/run_tool_sites.py",
                "tc/exposure/niv.py", "validation/parity/dump_r_niv.R", "validation/parity/run_tool_niv.py",
                "tc/exposure/mapping.py", "tc/exposure/run.py", "validation/parity/dump_r_import.R",
                "validation/parity/run_tool_import.py", "tc/exposure/industrial.py",
                "validation/parity/dump_r_industrial.R", "validation/parity/run_tool_industrial.py",
                "tc/exposure/reports.py", "validation/parity/dump_r_reports.R", "validation/parity/run_tool_reports.py"],
     "tests": _ids("IMP", [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16]) + _ids("BEN", [1, 2, 3, 4, 5, 6]),
     "r_evidence": [
         ("icd/1 - load_exposure_data_1.R lines 18-37 (PERIL_ID), start/0 - functions_load_gross_clymene_exposure.R "
          "perils_parents / ajout_perils_parents / perils_enfants / ajout_perils_enfants",
          "tc/inputs/perils.py run_peril_ids", "IMP-002"),
         ("icd/1 - load_exposure_data_1.R lines 86-185 (the 11 o-files read with fread and filtered on the peril, "
          "the layers, the contracts, the exclusions, the sites)",
          "tc/exposure/portfolio.py read_portfolio", "IMP-001, BEN-001"),
         ("icd/1 - load_exposure_data_1.R lines 191-257 (site attributes from the referentials and the contracts, "
          "split of Value / BcValue into B, C, I values, STEC_LOB, SEGMENT, MULTISITE, LayerOriginalId)",
          "tc/exposure/sites.py add_site_attributes", "IMP-003, IMP-004, BEN-002"),
         ("icd/1 - load_exposure_data_1.R lines 266-294 (NIV from the financial conditions or the Notus cube, "
          "RESOLUTION), start/0 - functions_vulnerability.R get_NIV_loss / get_NL1 / get_NL2 / get_net_loss_by_SITE",
          "tc/exposure/niv.py add_niv", "IMP-005, IMP-006, IMP-007, BEN-003"),
         ("icd/1 - load_exposure_data_1.R lines 301-317 (site mapping files cut every site_file_split sites), "
          "icd/1 - load_mapped_data.R lines 2-82 (files read back and checked complete, merged on the sites, LoB, "
          "structure and geocoding of the sites)",
          "tc/exposure/mapping.py write_mapping_files / read_mapping_files / apply_mapping",
          "IMP-008, IMP-009, IMP-010, BEN-004"),
         ("run_import.R (mapping_mode default, custom pass 1 / pass 2; RData Model_inputs_ready)",
          "tc/exposure/run.py run_import (import, import mapping=yes; exposure/ in Parquet)", "IMP-011, BEN-004"),
         ("start/0 - functions_vulnerability.R assess_exposure lines 684-829 (industrial sites of type 1 and 2, "
          "summaries, extraction above the threshold, area files, YELT_areas_allocation.csv, default selection), "
          "called at icd/1 - load_exposure_data_1.R line 296 on the portfolio before the mapping",
          "tc/exposure/industrial.py industrial_sites / write_industrial_areas, tc/exposure/run.py write_industrial",
          "IMP-012, IMP-013, BEN-005"),
         ("icd/1 - load_exposure_data_1.R lines 186-188 (non-empty fields of the o-files), start/0 - "
          "functions_vulnerability.R assess_exposure lines 576-678 (pre-mapping exposure summary, twelve tables) "
          "and 829 (industrial sites report), exposure_reporting_city lines 836-911 (nearest city of each site)",
          "tc/exposure/reports.py, tc/exposure/run.py (import_reports/), WORLD_CITIES of referentials.xlsx",
          "IMP-014, IMP-015, BEN-006, RFD-001"),
         ("run_import.R: the 26 import cases of the R test campaigns (R reference, cases/ and exposure/)",
          "python main.py <inputs> <outputs> import [mapping=yes] (tc.run.orchestration.run)", "IMP-016"),
     ]},
    {"id": 3, "name": "Vulnerability", "branch": "phase-3-vulnerability", "scope": "Distances, blast, damage "
     "curves, TNT charges.",
     "python": ["tc/vulnerability/geodesy.py", "tc/vulnerability/blast.py", "tc/vulnerability/charges.py",
                "tc/vulnerability/curves.py", "tc/vulnerability/tables.py", "tc/inputs/run_inputs.py (elt: vulnerability)",
                "validation/parity/dump_r_vulnerability.R"],
     "tests": _ids("VUL", [1, 2, 3, 4, 5]),
     "r_evidence": [
         ("start/0 - functions_vulnerability.R lines 12-41 (earth.dist, dist.approx) and 70-107 (longAtDistance, "
          "latAtDistance)",
          "tc/vulnerability/geodesy.py earth_dist / dist_approx / long_at_distance / lat_at_distance", "VUL-001"),
         ("start/0 - functions_vulnerability.R lines 122-141 (distanceReduite, surpressionFromDistanceReduite) and "
          "284-285 (overpressure at every meter of the radius), elt/2 - vulnerability_property.R line 46 "
          "(Epicenter_impact_dist)",
          "tc/vulnerability/blast.py reduced_distance / overpressure / overpressure_profile", "VUL-002"),
         ("elt/2 - advance_inputs.R (charges per peril and resolution, round(x, 1) of R 3.5.2, impact radius, "
          "AXA_NIV_distance), run as run_elt.R line 146 with the settings of lines 87-133",
          "tc/vulnerability/charges.py tnt_charges / vulnerability_constants / constants_of", "VUL-003"),
         ("start/0 - functions_vulnerability.R lines 187-229 (domestic, office, hardened vulnerability) and "
          "stochLossCalculation lines 262, 284-306 (Conflagration curves: DR_cap, cuts), 312-317 (Terrorism curves of "
          "list_struct_TE.RData), 322 (radius), 323-326 (search box), 352-360 and 367-384 (damage ratio of the sites)",
          "tc/vulnerability/curves.py conflagration_curves / terrorism_curves / search_radius / damage_ratios, "
          "tc/vulnerability/geodesy.py search_box, DAMAGE_CURVES_TE of referentials.xlsx", "VUL-004"),
         ("elt/2 - advance_inputs.R and the curves of stochLossCalculation (lines 262-322) for every charge of an "
          "ELT run; www/Structure Lists/list_struct_TE.RData loaded by elt/2 - vulnerability_property.R line 20",
          "tc/vulnerability/tables.py vulnerability_tables (built once per run, CHK-CURVES-TE), "
          "tc/inputs/run_inputs.py (ELT run)", "VUL-005"),
     ]},
    {"id": 4, "name": "ELT", "branch": "phase-4-elt", "scope": "ELT run (python main.py <inputs> <outputs> elt): "
     "exposure of the import run prepared as R, area grids and exposed sites, NIV and net losses of every grid point "
     "and TNT charge in parallel processes, ELT files written as R (fwrite format), three perils. Chaining: the ELT "
     "run records outputs.areas {area: {file, lobs, largest_tnt}} in run_info.json; CHN-004 runs on a real import "
     "and ELT run.",
     "python": ["tc/elt/exposure.py", "tc/elt/grid.py", "tc/elt/losses.py", "tc/elt/table.py", "tc/elt/run.py",
                "tc/exposure/niv.py (contract_net_loss with the event as key)",
                "tc/common/csv_format.py (fwrite_number, fwrite_text)", "tc/run/orchestration.py (elt step)",
                "validation/parity/dump_r_elt.R", "validation/parity/dump_r_events.R",
                "validation/parity/dump_r_fwrite.R", "validation/parity/run_tool_elt.py",
                "validation/tests/elt_cases.py"],
     "tests": _ids("ELT", [1, 2, 3, 4, 5, 6]) + _ids("BEN", [7]),
     "r_evidence": [
         ("elt/2 - retreatement_elt_first.R lines 1-69, elt/2 - vulnerability_property.R lines 1-17 and 35-50 "
          "(exposure of the ELT: LoB filter, multisite, geocoding, restrict_exposure, loss columns lines 959-961)",
          "tc/elt/exposure.py elt_exposure", "ELT-001"),
         ("elt/2 - vulnerability_property.R lines 955-1104 (AREA_extend, extendgrid, gridSpatial, sitesExposition)",
          "tc/elt/grid.py area_grids / raster_points / exposed_sites / unreached_sites", "ELT-002"),
         ("start/0 - functions_vulnerability.R computeLoss, get_net_loss_by_LOB (get_NL2 per event), "
          "elt/2 - vulnerability_property.R lines 1176-1187",
          "tc/elt/losses.py event_losses, tc/exposure/niv.py contract_net_loss(event=)", "ELT-003"),
         ("fwrite of the ELT files (elt/2 - vulnerability_property.R line 1301), read.csv of the area files",
          "tc/common/csv_format.py fwrite_number, tc/elt/table.py r_column", "ELT-004"),
         ("start/0 - functions_vulnerability.R stochLossCalculation, computeExpo, get_batch; elt/2 - "
          "vulnerability_property.R lines 1105-1329 (parallel loop, temporary files, weights, Terrorism join, "
          "ELT written); run_elt.R lines 71-152",
          "tc/elt/losses.py EventEngine / chunk_losses, tc/elt/table.py elt_table / write_elt, tc/elt/run.py",
          "ELT-005, ELT-006, BEN-007"),
     ]},
    {"id": 5, "name": "YELT", "branch": "phase-5-yelt", "scope": "Hazard, allocation, weights, simulation. Laws "
     "of the hazard (TNT charge, number of events, correlation of the macro zones) and the source of the draws "
     "(numpy PCG64 from a seed, or draws given by a test; R's generator is not reproduced).",
     "python": ["tc/yelt/laws.py", "tc/yelt/draws.py", "validation/parity/dump_r_laws.R",
                "tc/yelt/elts.py", "tc/inputs/weights.py", "tc/inputs/run_inputs.py (weights read for the YELT)",
                "tc/common/layout.py (WEIGHTED_ELTS_DIR)", "tc/common/csv_format.py (fwrite_number with scipen 20)",
                "validation/parity/dump_r_weights.R", "tc/yelt/simulation.py",
                "tc/yelt/draws.py (streams, uniforms below 1)", "validation/parity/dump_r_yelt.R",
                "tc/yelt/run.py", "tc/common/layout.py (YELT_DETAILS_DIR)", "tc/run/orchestration.py (step yelt)",
                "tc/inputs/chaining.py (CHK-CHAIN-LOBS, CHK-CHAIN-FILE)", "validation/tests/yelt_cases.py",
                "validation/parity/dump_r_yelt.R (plain: timed, draws not recorded)",
                "validation/parity/run_tool_yelt.py",
                "tc/inputs/weights.py (check_class_weights, point_class_weights moved from tc/yelt/elts.py)"],
     "tests": _ids("YLT", [1, 3, 4, 5, 6, 7, 8, 9, 10]) + _ids("BEN", [8]),
     "r_evidence": [
         ("start/0 - inialization_variable.R p_sev, q_sev, q_freq; yelt/3 - random_loss_generatorF.R "
          "reduce_correlation_matrix; yelt/3 - yelt_functions.R get_correlated_frequency, get_correlated_freq_sample",
          "tc/yelt/laws.py, tc/yelt/draws.py", "YLT-001"),
         ("yelt/3 - retreatement_yelt_first.R lines 17-45 (ELTs of the YELT read: NA LAT and duplicated rows "
          "dropped, metric columns dropped, WEIGHT and PROFILE added) and 145-157 (area files); yelt/3 - "
          "yelt_generation.R lines 6 (cities), 8-18 (weights) and 131-219 (weighting 0 or 1, class weights of the "
          "maps, TNT_SECONDARY_FLOOR, Weighted_ELTs written)",
          "tc/yelt/elts.py, tc/inputs/weights.py, tc/inputs/run_inputs.py", "YLT-003, YLT-004"),
         ("headless/common.R line 44 and server.R line 9 (options(scipen = 20) of the R runs, seen by fwrite)",
          "tc/common/csv_format.py fwrite_number", "ELT-004, YLT-003"),
         ("yelt/3 - yelt_functions.R get_YELT (lines 95-462, linear interpolation) and get_sim_QT (lines 28-43), "
          "called by yelt/3 - yelt_generation.R line 296 (seed 0)",
          "tc/yelt/simulation.py, tc/yelt/draws.py", "YLT-005"),
         ("run_yelt.R lines 150-247 (YELT step); yelt/3 - yelt_generation.R lines 107-113 (folder "
          "YELT_full_size/Macro_Zones) and yelt/3 - yelt_functions.R get_YELT (KPI, 99.5 % scenario and simulated "
          "correlation files of each macro zone)",
          "tc/yelt/run.py, tc/run/orchestration.py", "YLT-006"),
         ("the 46 YELT cases YLT-01 to YLT-46 of the R campaign (parameters and KPI files)",
          "tc/yelt/run.py, tc/inputs/run_inputs.py, tc/inputs/chaining.py", "YLT-007"),
         ("start/0 - inialization_variable.R q_freq, p_sev, q_sev; yelt/3 - yelt_functions.R get_YELT (numbers of "
          "events, areas, charges, epicentres) and get_correlated_freq_sample (correlation of the countries)",
          "tc/yelt/draws.py NumpyDraws, tc/yelt/simulation.py", "YLT-008"),
         ("yelt/3 - yelt_functions.R get_sim_QT (mean yearly loss of each macro zone; KPI files of 16 R cases)",
          "tc/yelt/simulation.py, tc/yelt/draws.py NumpyDraws", "YLT-009"),
         ("yelt/3 - retreatement_yelt_first.R lines 17-45, yelt/3 - yelt_generation.R lines 4-58 and 131-219, "
          "yelt/3 - yelt_functions.R get_YELT on the ELTs of a real entity (500,000 years)",
          "tc/yelt/run.py", "BEN-008"),
         ("yelt/3 - yelt_functions.R get_YELT (cut of the charges on the weight classes, epicentres among the points "
          "of weight > 0): stops of R on a class without weighted point and on charges beyond the classes",
          "tc/inputs/weights.py check_class_weights", "YLT-010"),
     ]},
    {"id": 6, "name": "Downsizing and catfiles", "branch": "phase-6-downsizing", "scope": "Downsizing, catfiles, "
     "AEP / OEP / STEC. The YELT run goes on after the simulation: YELT in catfile LoBs, its KPI, the 50,000 "
     "years of the catfiles, the catfiles (segments, no_segment, pool_property, formats f1 and f2) and the AEP, "
     "OEP and STEC of the result workbook (written in details/downsizing; the workbook is phase 8). Decisions of "
     "2026-12-31: EVENTID from the first event ID in every catfile (YELT-36), no_segment and the STEC LoBs from "
     "the rows of the mapping (YELT-37), pool_property without its rows without loss only (YELT-38), STEC of the "
     "full-size and downsized years in the convergence file.",
     "python": ["tc/downsizing/lobs.py", "tc/downsizing/years.py", "tc/downsizing/catfiles.py",
                "tc/downsizing/metrics.py", "tc/yelt/run.py (downsize)",
                "tc/common/layout.py (YELT_FULL_SIZE_DIR, DOWNSIZING_DIR)",
                "validation/parity/dump_r_yelt.R (report_downsizing.R lines 1-964)",
                "validation/parity/dump_r_catfiles.R", "validation/tests/yelt_cases.py (mapping, full-size YELT)"],
     "tests": _ids("DWN", [1, 2, 3]) + _ids("BEN", [9]),
     "r_evidence": [
         ("yelt/3 - report_downsizing.R lines 76-230 and report_downsizing_functions.R from_clymene_to_lob_catfile "
          "(YELT in catfile LoBs), get_sim_QT (Complete KPI and 99.5 % scenario), lines 382-527 (yearly AEP, the "
          "50,000 years, convergence file), 530-964 (catfiles: catfile_segment, no_segment, "
          "from_ManMade_to_pool_catfile, f1 and f2)",
          "tc/downsizing/lobs.py, years.py, catfiles.py, tc/yelt/run.py downsize", "DWN-001, DWN-002, BEN-009"),
         ("yelt/3 - report_downsizing.R lines 1085-1182 (Summary_RunID), 1329-1355 (Detail_per_lobs: "
          "AEP_OEP_per_lob, AEP_OEP_per_lob_segment), 1357-1372 (YELT_Convergence)",
          "tc/downsizing/metrics.py, tc/yelt/run.py downsize (details/downsizing, run_info.json)", "DWN-003"),
     ]},
    {"id": 7, "name": "Supplementation", "branch": "phase-7-supplementation", "scope": "Supplementation of the "
     "YELT: per RunID, the frequency of the events with a loss, the fit of the four laws on the scenarios of each "
     "LoB (modules of the multiline tool copied), custom LoBs, the losses drawn with a copula with the property "
     "and thinned by correlated miss factors, the Suppl_* files; the downsizing and the catfiles then take the "
     "supplemented YELT. Decisions of phase 7: several RunIDs (YELT-07), fitted and custom LoBs (YELT-06), two "
     "custom LoBs (YELT-24) and miss factors correlated at 1 (YELT-40) corrected; exact Pareto RT quantile "
     "(YELT-42); a LoB without law stops the run. Decision helper (python main.py <inputs> <outputs> decision-helper, modules of the multiline tool copied): the property YELT of every RunID simulated as the yelt run, every law fitted on every LoB with its frequency, the Lognormal proposed when it reproduces the scenarios in every RunID, flags DH-*, decision_helper.html / .xlsx and proposed_inputs/Distributions_LoB.csv.",
     "python": ["tc/supplementation/laws.py", "tc/supplementation/optimizer.py", "tc/supplementation/oep.py",
                "tc/supplementation/frequency.py", "tc/supplementation/fitting.py", "tc/supplementation/copula.py",
                "tc/supplementation/calibration.py", "tc/supplementation/simulation.py",
                "tc/supplementation/outputs.py", "tc/supplementation/run.py",
                "tc/yelt/run.py (supplement, downsize with the supplemented YELT)",
                "tc/yelt/draws.py (stream supplementation)", "tc/downsizing/years.py, metrics.py (return periods "
                "of the supplementation, property and supplement figures)",
                "validation/parity/dump_r_yelt.R (run_supplementation)",
                "validation/tests/yelt_cases.py (supplementation inputs, R's draws, r_arithmetic)",
                "tc/decision/analysis.py, outputs.py, run.py (decision helper)",
                "tc/reporting/html.py, excel.py, tables.py, assets/ (page of the decision helper, multiline base)",
                "tc/yelt/run.py (property_yelt)", "tc/inputs/run_inputs.py, supplementation.py, parameters.py "
                "(inputs of decision-helper, current laws only)"],
     "tests": _ids("SPL", [1, 2, 3, 4, 5, 6, 7, 8, 9]) + _ids("BEN", [10]) + _ids("DHL", [1, 2, 3, 4, 5, 6])
              + _ids("BEN", [11]),
     "r_evidence": [
         ("supplementation/3 - fit_scenar_param.R, 3 - fit_frequency.R (frequency of the YELT, thinning)",
          "tc/supplementation/frequency.py, calibration.py", "SPL-002"),
         ("supplementation/3 - fit_scenar.R, 3 - fit_custom.R, 3 - save_inputs.R (fits of the four laws, custom "
          "LoBs, Frequency / Severity / fitting_errors / lob_freq_info files)",
          "tc/supplementation/fitting.py, calibration.py, outputs.py", "SPL-001, SPL-002, SPL-006"),
         ("supplementation/3 - random_loss_generator.R (copula, ranks, miss factors, supplemented YELT, Suppl_* "
          "files), yelt/3 - random_loss_generatorF.R (reduce_correlation_matrix, get_correlated_sample)",
          "tc/supplementation/copula.py, simulation.py, outputs.py", "SPL-001, SPL-003, SPL-004, SPL-005, SPL-008"),
         ("run_yelt.R lines 248-436 (the Shiny sequence of the supplementation), yelt/3 - report_downsizing.R "
          "with Run_supplementation (yearly_complete, return periods of the supplementation)",
          "tc/supplementation/run.py, tc/yelt/run.py, tc/downsizing/metrics.py", "SPL-001, SPL-007, SPL-009"),
         ("run_yelt.R supplementation tab (fitting errors of the four laws shown, law chosen by the user): "
          "replaced by the decision helper", "tc/decision/analysis.py, outputs.py, run.py",
          "DHL-001, DHL-002, DHL-003, DHL-004, DHL-005, DHL-006, BEN-011"),
     ]},
    {"id": 8, "name": "Reports and maps", "branch": "phase-8-reports", "scope": "report.html, summary.xlsx, "
     "maps (among them the maps of the import: sites and NIV per city, top 10 and top 100 industrial sites).", "python": [], "tests": [], "r_evidence": []},
    {"id": 9, "name": "Finalisation and delivery", "branch": "phase-9-delivery", "scope": "End-to-end parity, "
     "templates, packaging, documentation, archiving. Chaining: import, ELT, YELT run one after the other on the "
     "cases of the R campaigns, each reading the previous run, compared with R up to the catfiles.", "python": [], "tests": [], "r_evidence": []},
]


def phase_of_tests():
    """{test id: phase id}; a test listed in two phases appears with the last one (TST-004 catches it)."""
    return {test_id: phase["id"] for phase in PHASES for test_id in phase["tests"]}


def r_coverage(phase_id):
    """Rows (kind, file, element, status, python, note) of the inventory whose status names the phase."""
    from r_classification import FUNCTIONS, SECTIONS

    marker = f"(phase {phase_id})"
    rows = []
    for path, sections in SECTIONS.items():
        for first, last, what, status, target, note in sections:
            if status.endswith(marker):
                rows.append(("section", path, f"lines {first}-{last}: {what}", status, target, note))
    for (path, name), (status, target, note) in FUNCTIONS.items():
        if status.endswith(marker):
            rows.append(("function", path, name, status, target, note))
    return rows
