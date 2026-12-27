"""Names of the input files and layout of a run folder (files and folders a run writes).

Every module takes these names from here, so that a file is named in one place only.

<outputs>/<run type>_<date>/        one folder per run (python main.py <inputs> <outputs> <type>)
    report.html                     report of the run (phase 8)
    summary.xlsx                    main figures and every issue of the run (phase 8)
    logs/
        run.log                     every message of the run, with its time (console: short version)
        input_checks.csv            every error and warning found in the inputs
    inputs_snapshot/                copy of parameters.xlsx and of the input files read (phase 1)

    import run:
        exposure/                   one Parquet file per exposure table used after the import
        custom_mapping/             files to edit between the two passes of the custom mapping
        industrial_sites_areas/     one area per extracted industrial site (industrial site failure)
    elt run:
        elt/                        one event loss table (CSV) per area
    yelt run:
        catfiles/                   every ReMetrica catfile of the run (the deliverable)
        details/                    technical tables (curves, STEC, KPI...), one CSV per table

The folders of each step are filled in the phase that migrates the step; this module grows with them.
"""

# ---------------------------------------------------------------------------------- input folder
PARAMETERS_FILE = "parameters.xlsx"        # at the root of the input folder

# ------------------------------------------------------------------------------------ run folder
LOGS_DIR = "logs"
RUN_LOG_FILE = f"{LOGS_DIR}/run.log"
CHECKS_FILE = f"{LOGS_DIR}/input_checks.csv"
SNAPSHOT_DIR = "inputs_snapshot"
REPORT_FILE = "report.html"
SUMMARY_FILE = "summary.xlsx"

EXPOSURE_DIR = "exposure"
CUSTOM_MAPPING_DIR = "custom_mapping"
INDUSTRIAL_AREAS_DIR = "industrial_sites_areas"
ELT_DIR = "elt"
CATFILES_DIR = "catfiles"
DETAILS_DIR = "details"
