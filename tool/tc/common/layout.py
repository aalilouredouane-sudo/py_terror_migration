"""Names of the input files and layout of a run folder (files and folders a run writes).

Every module takes these names from here, so that a file is named in one place only.

<outputs>/<run type>_<date>/        one folder per run (python main.py <inputs> <outputs> <type>)
    report.html                     report of the run (phase 8)
    summary.xlsx                    main figures and every issue of the run (phase 8)
    logs/
        run.log                     every message of the run, with its time (console: short version)
        input_checks.csv            every error and warning found in the inputs
    run_info.json                   what the run is and wrote, read by the next runs (tc/run/run_info.py)
    inputs_snapshot/                copy of parameters.xlsx and of the small inputs of the run

    import run:
        exposure/                   one Parquet file per exposure table used after the import
        custom_mapping/             files to edit between the two passes of the custom mapping
        industrial_sites_areas/     one area per extracted industrial site and YELT_areas_allocation.csv
                                    (industrial site failure)
        industrial_sites_selection.csv  the default selection among these areas
        import_reports/             ofiles_non_empty_fields.xlsx, premapping_exposure_summary.xlsx,
                                    industrial_sites_exposures.xlsx (industrial site failure)
    elt run:
        elt/                        one event loss table (CSV) per area
    yelt run:
        catfiles/RunID_<run>/       the ReMetrica catfiles of each RunID (the deliverable), with R's names, in the
                                    formats f1 (; and decimal comma) and f2 (, and decimal point)
                                    (R: YELT/YELT_Central/YELT_downsized_final/RunID_<run>)
        details/                    technical tables (curves, STEC, KPI...), one CSV per table
            weighted_elts/          Terrorism with the predefined weights: the ELTs weighted as R writes them
                                    (R: Inputs/Weighted_ELTs/Run_Central)
            yelt_full_size/         KPI and 99.5 % scenario of each RunID in catfile LoBs, and its full-size YELT
                                    when asked (R: YELT/YELT_Central/YELT_full_size)
                macro_zones/        KPI, 99.5 % scenario and simulated correlation of each RunID and macro zone,
                                    with R's names (R: YELT/YELT_Central/YELT_full_size/Macro_Zones)
            downsizing/             convergence of the downsizing of each RunID (R: in YELT_downsized_final),
                                    its AEP, OEP and STEC and the convergence of the YELT (R: sheets of the
                                    result workbook RenYY_..._Results_template)
            supplementation/RunID_<run>/  with the supplementation: the calibration of the supplemented LoBs
                                    (frequency, laws, fitting errors) and its checks on the simulated LoBs
                                    (R: Outputs/1.Frequency, 2.Severity and 3.Reporting/Supp_Central)
    decision-helper run:
        decision_helper.html        the severity law of each supplemented LoB: one self-contained page, a card per
                                    RunID and LoB (OEP of every law against the scenarios and the PML, flags)
        decision_helper.xlsx        Read me, LoBs, Laws (the two tables of details/)
        proposed_inputs/Distributions_LoB.csv   the law proposed for each fitted LoB, to copy into the
                                    supplementation folder
        details/decision_helper_lobs.csv, details/decision_helper_laws.csv   one row per RunID and LoB, one row
                                    per RunID, LoB and law

The folders of each step are filled in the phase that migrates the step; this module grows with them.
"""

# ---------------------------------------------------------------------------------- input folder
PARAMETERS_FILE = "parameters.xlsx"        # at the root of the input folder

# ------------------------------------------------------------------------------------ run folder
LOGS_DIR = "logs"
RUN_LOG_FILE = f"{LOGS_DIR}/run.log"
CHECKS_FILE = f"{LOGS_DIR}/input_checks.csv"
SNAPSHOT_DIR = "inputs_snapshot"
RUN_INFO_FILE = "run_info.json"
REPORT_FILE = "report.html"
SUMMARY_FILE = "summary.xlsx"

EXPOSURE_DIR = "exposure"
CUSTOM_MAPPING_DIR = "custom_mapping"
INDUSTRIAL_AREAS_DIR = "industrial_sites_areas"
INDUSTRIAL_SELECTION_FILE = "industrial_sites_selection.csv"
IMPORT_REPORTS_DIR = "import_reports"
NON_EMPTY_FIELDS_FILE = "ofiles_non_empty_fields.xlsx"
EXPOSURE_SUMMARY_FILE = "premapping_exposure_summary.xlsx"
INDUSTRIAL_REPORT_FILE = "industrial_sites_exposures.xlsx"
ELT_DIR = "elt"
CATFILES_DIR = "catfiles"
DETAILS_DIR = "details"
WEIGHTED_ELTS_DIR = f"{DETAILS_DIR}/weighted_elts"
YELT_FULL_SIZE_DIR = f"{DETAILS_DIR}/yelt_full_size"
YELT_DETAILS_DIR = f"{YELT_FULL_SIZE_DIR}/macro_zones"
DOWNSIZING_DIR = f"{DETAILS_DIR}/downsizing"
SUPPLEMENTATION_DIR = f"{DETAILS_DIR}/supplementation"
DECISION_REPORT_FILE = "decision_helper.html"
DECISION_EXCEL_FILE = "decision_helper.xlsx"
PROPOSED_INPUTS_DIR = "proposed_inputs"
DECISION_LOBS_TABLE = f"{DETAILS_DIR}/decision_helper_lobs.csv"
DECISION_LAWS_TABLE = f"{DETAILS_DIR}/decision_helper_laws.csv"
