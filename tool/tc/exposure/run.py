"""Step of the import run: python main.py <inputs> <outputs> import [mapping=yes].

R equivalent: run_import.R of the R tool without interface (icd/1 - load_exposure_data_1.R then
icd/1 - load_mapped_data.R), whose RData <entity>_<peril>_Model_inputs_ready.RData becomes the folder exposure/ of the
run (one Parquet file per table used after the import).

    default mapping       o-files -> portfolio of the peril (portfolio.py) [-> import_reports/: non-empty fields of
                          the o-files] -> attributes and B / C / I values of the sites (sites.py) -> TIV and NIV
                          (niv.py) [-> import_reports/: exposure summary before the mapping (reports.py)] ->
                          [industrial site failure: industrial_sites_areas/ and import_reports/ industrial sites
                          report, from the sites before the mapping (industrial.py), as R] -> default mapping,
                          structure, geocoding (mapping.py) -> exposure/
    custom mapping,       the same until the NIV, reports included -> exposure/ (not mapped yet) and custom_mapping/
    first pass            (the files to edit); run_info.json says that the run waits for the second pass
    custom mapping,       the last first pass of the same output folder, entity, peril and currency: its exposure/
    second pass           and its edited custom_mapping/ -> [industrial areas again, from that exposure before the
    (import mapping=yes)  mapping: the same as the first pass, with their report] -> mapping, structure, geocoding ->
                          exposure/ of this run (the other reports stay in the first pass, as R)

The ELT reads the exposure/ of a completed import run that does not wait for the mapping (tc/inputs/chaining.py).
"""

from pathlib import Path

import polars as pl

from tc.common.layout import (CUSTOM_MAPPING_DIR, EXPOSURE_DIR, IMPORT_REPORTS_DIR, INDUSTRIAL_AREAS_DIR,
                              INDUSTRIAL_SELECTION_FILE)
from tc.common.logs import get_logger
from tc.exposure.industrial import industrial_sites, write_industrial_areas
from tc.exposure.mapping import apply_mapping, default_mapping, read_mapping_files, write_mapping_files
from tc.exposure.niv import add_niv
from tc.exposure.portfolio import Portfolio, read_portfolio
from tc.exposure.reports import write_exposure_summary, write_industrial_report, write_non_empty_fields
from tc.exposure.sites import add_site_attributes
from tc.inputs.chaining import read_run_info
from tc.inputs.parameters import GENERAL_SHEET, IMPORT_SHEET
from tc.inputs.perils import run_peril_ids
from tc.run.run_info import COMPLETED, IDENTITY_KEYS

logger = get_logger("exposure")

# Tables written to exposure/, in the order of R: every table used after the import (LAYER_COVERED_PERIL only
# selects the layers of the peril during the import, and is not written)
EXPOSURE_TABLES = ("LAYER", "LAYER_FAC", "LAYER_CONSTRAINT", "LAYER_SITE_CONSTRAINT", "CONTRACT", "SITE",
                   "SITE_CONSTRAINT", "SITE_FAC", "CONTRACT_SITE_CONSTRAINT")
EXIT_DONE, EXIT_INPUT_ERRORS = 0, 1
INDUSTRIAL = 2                 # conflagration_type of industrial site failure
SELECTION_COLUMNS = ("name", "Id", "NIV", "TIV", "Country", "Occupancy", "Latitude", "Longitude")


def write_industrial(settings, portfolio, run_dir, log):
    """Industrial site failure: the areas of the industrial sites reaching the threshold, their allocation and the
    default selection (tc/exposure/industrial.py), from the exposure before the mapping, as R."""
    found = industrial_sites(portfolio["SITE"], settings.referentials,
                             settings.get(IMPORT_SHEET, "industrial_threshold"), log)
    extracted = found["extracted"]
    if extracted.height:
        write_industrial_areas(extracted, run_dir / INDUSTRIAL_AREAS_DIR)
        positions = [position - 1 for position in found["selection"]]
        extracted[positions].select(SELECTION_COLUMNS).write_csv(run_dir / INDUSTRIAL_SELECTION_FILE)
        logger.info(f"Industrial site areas written in {run_dir / INDUSTRIAL_AREAS_DIR} ({extracted.height:,} areas; "
                    f"default selection of {len(positions)} in {INDUSTRIAL_SELECTION_FILE}). Copy the areas to "
                    "model into your area folder, edit YELT_areas_allocation.csv (rename SevXX) before the YELT.")
    add_report(settings, write_industrial_report(found, run_dir / IMPORT_REPORTS_DIR))
    settings.outputs["industrial_sites"] = {"folder": INDUSTRIAL_AREAS_DIR if extracted.height else None,
                                            "areas": extracted.height, "selected": len(found["selection"])}


def add_report(settings, path):
    """Record a report of import_reports/ in outputs.reports of run_info.json."""
    settings.outputs.setdefault("reports", []).append(f"{IMPORT_REPORTS_DIR}/{Path(path).name}")


def write_exposure(portfolio, folder):
    """One Parquet file per table of EXPOSURE_TABLES in folder."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    for table in EXPOSURE_TABLES:
        portfolio[table].write_parquet(folder / f"{table}.parquet")


def read_exposure(folder):
    """The portfolio written by write_exposure."""
    return Portfolio({table: pl.read_parquet(Path(folder) / f"{table}.parquet") for table in EXPOSURE_TABLES})


def gross_exposure(settings, log, run_dir):
    """The portfolio of the run until the NIV (before the mapping); None when the o-files have errors. Writes the
    report of the non-empty fields of the o-files (before any computation) and the exposure summary before the
    mapping, as R."""
    layouts = settings.files.get("ofile_layouts")
    code = settings.get(IMPORT_SHEET, "clymene_peril_code")
    portfolio = read_portfolio(layouts, run_peril_ids(code), log)
    if portfolio is None or log.has_errors:
        return None
    add_report(settings, write_non_empty_fields(portfolio, run_dir / IMPORT_REPORTS_DIR))
    add_site_attributes(portfolio, settings.referentials, log)
    logger.info("Computing the TIV and the NIV of the sites" + (" (Notus cube)" if settings.files.get("notus") is not None
                                                                else " (financial conditions of the o-files)"))
    portfolio = add_niv(portfolio, log, settings.files.get("notus"))
    if portfolio is not None:
        add_report(settings, write_exposure_summary(portfolio["SITE"], settings.referentials,
                                                    run_dir / IMPORT_REPORTS_DIR))
    return portfolio


def first_pass_run(settings, run_dir, log):
    """The folder of the first pass of the custom mapping for import mapping=yes: the last import run of the same
    output folder that completed, waits for the mapping, and has the same entity, peril and currency. None and an
    error when there is none."""
    identity = {key: settings.get(GENERAL_SHEET, key) for key in IDENTITY_KEYS}
    found = []
    for folder in Path(run_dir).parent.glob("import_*"):
        if folder == Path(run_dir) or not folder.is_dir():
            continue
        try:
            info = read_run_info(folder)
        except (OSError, ValueError):
            continue
        if (info.get("run_type") == "import" and info.get("status") == COMPLETED
                and (info.get("outputs") or {}).get("waiting_for_mapping") and info.get("identity") == identity):
            found.append((info.get("finished") or "", folder))
    if not found:
        log.error("CHK-MAPPING-FIRST-PASS", f"no first pass of the custom mapping in {Path(run_dir).parent} for "
                  f"{identity['entity']} {identity['peril']} ({identity['currency']})", "command line",
                  hint="run import first (custom mapping), edit the files of its custom_mapping folder, then run "
                       "import mapping=yes with the same output folder")
        return None
    return max(found)[1]


def run_import(settings, run_dir, log, mapping_done=False):
    """Step of the import run (tc/run/orchestration.py STEPS): exit code 0, or 1 when an input has errors."""
    run_dir = Path(run_dir)
    custom = settings.get(IMPORT_SHEET, "mapping_mode") == "custom"
    terrorism = settings.peril == "Terrorism"
    industrial = not terrorism and settings.get(GENERAL_SHEET, "conflagration_type") == INDUSTRIAL

    if mapping_done:
        first = first_pass_run(settings, run_dir, log)
        if first is None:
            return EXIT_INPUT_ERRORS
        logger.info(f"Second pass of the custom mapping: exposure and edited files of {first}")
        mapping = read_mapping_files(first / CUSTOM_MAPPING_DIR, log)
        if mapping is None:
            return EXIT_INPUT_ERRORS
        portfolio = read_exposure(first / EXPOSURE_DIR)
        settings.outputs["first_pass_run"] = first.name
        if industrial:
            write_industrial(settings, portfolio, run_dir, log)
    else:
        portfolio = gross_exposure(settings, log, run_dir)
        if portfolio is None:
            return EXIT_INPUT_ERRORS
        if industrial:
            write_industrial(settings, portfolio, run_dir, log)
        if custom:
            write_exposure(portfolio, run_dir / EXPOSURE_DIR)
            files = write_mapping_files(portfolio["SITE"], run_dir / CUSTOM_MAPPING_DIR,
                                        settings.get(IMPORT_SHEET, "sites_per_mapping_file"))
            settings.outputs["waiting_for_mapping"] = True
            logger.info(f"Custom mapping, first pass done: {len(files)} mapping file(s) written in "
                        f"{run_dir / CUSTOM_MAPPING_DIR}\n"
                        "Next:\n"
                        "  1. edit SEGMENT, STEC_LOB and MULTISITE (TRUE / FALSE) in these files, in place; keep one "
                        "row per site and the other columns as they are;\n"
                        "  2. run the second pass with the same inputs and outputs:\n"
                        f"     python main.py {settings.inputs_dir} {run_dir.parent} import mapping=yes")
            return EXIT_DONE
        mapping = default_mapping(portfolio["SITE"])

    apply_mapping(portfolio, mapping, settings.referentials, terrorism, log)
    write_exposure(portfolio, run_dir / EXPOSURE_DIR)
    sites = portfolio["SITE"]
    settings.outputs["exposure"] = {"folder": EXPOSURE_DIR, "sites": sites.height,
                                    "tiv": float(sites["TIV"].fill_null(0).sum()),
                                    "niv": float(sites["NIV"].fill_null(0).sum())}
    logger.info(f"Exposure written in {run_dir / EXPOSURE_DIR}: {sites.height:,} sites, TIV "
                f"{settings.outputs['exposure']['tiv']:,.0f}, NIV {settings.outputs['exposure']['niv']:,.0f}")
    return EXIT_DONE
