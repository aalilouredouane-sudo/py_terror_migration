"""Step of the YELT run: python main.py <inputs> <outputs> yelt.

R equivalent: run_yelt.R of the R tool without interface, up to the simulation (yelt/3 - retreatement_yelt_first.R,
yelt/3 -load_hazard_generators.R, yelt/3 - yelt_generation.R and get_YELT of yelt/3 - yelt_functions.R):

    ELTs        the ELTs of the allocated areas, from the ELT run (run_info.json), read and weighted as R
                (tc/yelt/elts.py); Terrorism with the predefined weights: details/weighted_elts/<area>.csv
    simulation  every RunID of the allocation (tc/yelt/simulation.py), numpy draws from the seed 0
    details     details/yelt_full_size/, the files R writes in YELT/YELT_Central/YELT_full_size/Macro_Zones/, with
                R's names and format, for each RunID and macro zone:
                  RunID_<run>_YELT_PureProperty_full_size_simulated_KPI.csv          Area, Sim_size, Mean, Var, TVar
                  RunID_<run>_<zone>_<years>_YELT_PureProperty_full_size_99.5_Scenario_detail.csv
                                                     events of the year at the 99.5 % of the yearly losses
                  RunID_<run> - <zone> - MM_Frequency_simulated_correlation.csv  correlation of the simulated
                                                     numbers of events of the countries (3 decimals)
                run_info.json: outputs.yelt, the years and the KPI of each RunID and macro zone (with the standard
                deviation of the yearly losses, not in R)
    downsizing  for each RunID (tc/downsizing), as yelt/3 - report_downsizing.R lines 1-965:
                  details/yelt_full_size/RunID_<run>_YELT_Complete_full_size_simulated_KPI.csv and
                  RunID_<run>_<years>_YELT_Complete_full_size_99.5_Scenario_detail.csv: KPI of the YELT in catfile
                  LoBs; RunID_<run>_<years>_trials_YELT_full_size.csv (Full-size YELT = Yes)
                  details/downsizing/RunID_<run>_Final_YELT_Complete_simulation_downsizing_convergence.csv
                  details/downsizing/RunID_<run>_AEP_OEP.csv and RunID_<run>_YELT_convergence.csv: AEP, OEP and
                  STEC of the downsized years (total, catfile LoB, STEC LoB) and of the first N simulated years
                  (tc/downsizing/metrics.py, report_downsizing.R lines 1085-1372)
                  catfiles/RunID_<run>/f1_ and f2_MM_<entity>_<entity>_<TE|CF>_<TE|CF>_000000_<currency>_<suffix>.csv,
                  suffix: each segment, no_segment, pool_property
                run_info.json: outputs.yelt.downsizing, the catfiles, mean, AEP 200 and STEC of each RunID;
                outputs.yelt.seconds, the seconds of the simulation and of the downsizing

The inputs (allocation, areas, weights, hazard, mapping, supplementation) were read and checked before the step
(tc/inputs/run_inputs.py). The ELTs are weighted at the start of the step: a problem found there (CHK-YELT-*,
CHK-AREA-NO-WEIGHT, CHK-AREA-CITY) stops the run as an input error (exit 1), before the simulation.

supplementation  with Supplementation = Yes (sheet YELT), before the downsizing: the LoBs of the supplementation
                added to the YELT of every RunID (tc/supplementation/run.py, R run_yelt.R lines 248-436),
                details/supplementation/RunID_<run>/; the downsizing, the catfiles and the figures then take the
                supplemented YELT (R yearly_complete), the figures split into property and supplement;
                run_info.json: outputs.yelt.supplementation (LoBs and events of each RunID) and
                outputs.yelt.seconds.supplementation
"""

import time

from tc.common.csv_format import fwrite_number, fwrite_text
from tc.common.issues import ERROR
from tc.common.layout import (CATFILES_DIR, DOWNSIZING_DIR, SUPPLEMENTATION_DIR, WEIGHTED_ELTS_DIR, YELT_DETAILS_DIR,
                              YELT_FULL_SIZE_DIR)
from tc.common.logs import get_logger
from tc.downsizing.catfiles import write_catfiles
from tc.downsizing.lobs import BASE_COLUMNS, catfile_lob_yelt, catfile_lobs_of, check_segments, segments_of
from tc.downsizing.metrics import (COMPLETE, CONVERGENCE_TRIALS_FILE, FIGURES_FILE, TOTAL, convergence,
                                   convergence_trials_csv, figures_csv, run_figures)
from tc.downsizing.years import (CONVERGENCE_FILE, RETURN_PERIODS, SUPPLEMENTATION_RETURN_PERIODS, convergence_csv,
                                 downsized_years, stec, yearly_losses)
from tc.inputs.chaining import elt_areas
from tc.inputs.parameters import GENERAL_SHEET, SUPPLEMENTATION_SHEET, YELT_SHEET
from tc.supplementation.run import supplement
from tc.yelt.draws import NumpyDraws
from tc.yelt.elts import PREDEFINED, yelt_elts
from tc.yelt.simulation import (SCENARIO_COLUMNS, TOTAL_COLUMN, SimulationSettings, adjustment_factor,
                                frequency_correlation_of, kpi, simulate)

logger = get_logger("yelt")

EXIT_DONE, EXIT_INPUT_ERRORS = 0, 1
KPI_FILE = "RunID_{run}_YELT_PureProperty_full_size_simulated_KPI.csv"
SCENARIO_FILE = "RunID_{run}_{zone}_{years}_YELT_PureProperty_full_size_99.5_Scenario_detail.csv"
CORRELATION_FILE = "RunID_{run} - {zone} - MM_Frequency_simulated_correlation.csv"
COMPLETE_KPI_FILE = "RunID_{run}_YELT_Complete_full_size_simulated_KPI.csv"
COMPLETE_SCENARIO_FILE = "RunID_{run}_{years}_YELT_Complete_full_size_99.5_Scenario_detail.csv"
FULL_YELT_FILE = "RunID_{run}_{years}_trials_YELT_full_size.csv"


def simulation_settings(settings):
    """SimulationSettings of the YELT sheet of parameters.xlsx."""
    value = lambda key: settings.get(YELT_SHEET, key)       # noqa: E731
    return SimulationSettings(
        years=int(value("simulated_years")), severity_floor=float(value("severity_floor")),
        factor=adjustment_factor(value("pgf") or 0.0, value("pea") or 0.0, value("dqr") or 0.0),
        materiality=float(value("loss_materiality_threshold")), first_event_id=int(value("first_event_id")))


def run_yelt(settings, run_dir, log, mapping_done=False):
    """The YELT step (see the module docstring); returns the exit code."""
    return yelt_step(settings, run_dir, log, NumpyDraws())


def property_yelt(settings, log, draws, weighted_dir=None):
    """(results {RunID: RunYelt}, frequency correlation, SimulationSettings) of the property YELT of every RunID, from
    the ELTs of the ELT run weighted and simulated as the yelt run does; None when the weighting of the ELTs found a
    problem (errors in the log). weighted_dir: where the weighted ELTs are written (Terrorism with the predefined
    weights), None: not written. Also used by the decision helper (tc/decision/run.py)."""
    data = settings.files
    terrorism = settings.peril == "Terrorism"
    weighting = settings.get(YELT_SHEET, "weighting")
    allocation = data["allocation"]
    elt_run = settings.get(YELT_SHEET, "elt_run")
    allocated = set(allocation.allocated_areas())
    files = {area: elt_run / entry["file"] for area, entry in elt_areas(data["elt_run"]).items() if area in allocated}
    if not (terrorism and weighting == PREDEFINED):
        weighted_dir = None
    elts = yelt_elts(files, weighting=weighting, terrorism=terrorism, referentials=settings.referentials, log=log,
                     areas=data.get("areas"), weights=data.get("weights"), weighted_dir=weighted_dir)
    if log.codes(ERROR):
        return None
    correlation, errors = frequency_correlation_of(settings.referentials, allocation.macro_zones, terrorism)
    if correlation is None:            # the matrix of referentials.xlsx is checked by the tests of the tool
        raise ValueError(f"FREQ_CORRELATION of referentials.xlsx: {'; '.join(errors)}")
    simulation = simulation_settings(settings)
    logger.info(f"YELT of {simulation.years:,} years, {len(allocation.run_ids)} RunID(s), "
                f"{len(set(allocation.macro_zones))} macro zone(s), {len(elts)} area(s)")
    results = simulate(allocation, elts, hazard=data["hazard"], correlation=correlation, settings=simulation,
                       weights=data.get("weights"), draws=draws, terrorism=terrorism)
    return results, correlation, simulation


def yelt_step(settings, run_dir, log, draws):
    """The YELT step with a source of draws (tests: the draws R made, tc.yelt.draws.GivenDraws)."""
    started = time.perf_counter()
    data = settings.files
    simulated = property_yelt(settings, log, draws, run_dir / WEIGHTED_ELTS_DIR)
    if simulated is None:
        return EXIT_INPUT_ERRORS
    results, correlation, simulation = simulated
    details = run_dir / YELT_DETAILS_DIR
    write_details(results, correlation, simulation, details)
    for run_id, run in results.items():
        events = int((run.table["AREA"] != "No_Attacks").sum())
        logger.info(f"RunID {run_id}: {events:,} events in {simulation.years:,} years, mean yearly loss "
                    f"{sum(zone.mean for zone in run.macro_zones.values()):,.0f}")
    settings.outputs["yelt"] = {"years": simulation.years, "kpi": {
        run_id: {zone: {"mean": yelt.mean, "yearly_sd": yelt.yearly_sd, "var": yelt.scenario_loss,
                        "tvar": yelt.tail_mean, "scenario_year": yelt.scenario_year}
                 for zone, yelt in run.macro_zones.items()} for run_id, run in results.items()}}
    seconds = settings.outputs["yelt"]["seconds"] = {"simulation": time.perf_counter() - started}
    logger.info(f"Simulation complete in {seconds['simulation']:,.1f} s: {details}")
    supplemented = None
    if settings.get(YELT_SHEET, "supplementation"):
        started = time.perf_counter()
        supplemented = supplement(results, data["supplementation"],
                                  property_correlation=settings.get(SUPPLEMENTATION_SHEET, "property_correlation"),
                                  miss_factor_correlation=settings.get(SUPPLEMENTATION_SHEET, "miss_factor_correlation"),
                                  draws=draws, run_dir=run_dir, log=log, entity=settings.get(GENERAL_SHEET, "entity"),
                                  peril=settings.peril, currency=settings.get(GENERAL_SHEET, "currency"))
        if supplemented is None:
            return EXIT_INPUT_ERRORS
        seconds["supplementation"] = time.perf_counter() - started
        settings.outputs["yelt"]["supplementation"] = {
            run_id: {"lobs": run.lobs, "events": run.events} for run_id, run in supplemented.items()}
        logger.info(f"Supplementation complete in {seconds['supplementation']:,.1f} s: "
                    f"{run_dir / SUPPLEMENTATION_DIR}")
    started = time.perf_counter()
    settings.outputs["yelt"]["downsizing"] = downsize(results, data["catfile_mapping"], simulation, settings, run_dir,
                                                      log, supplemented)
    seconds["downsizing"] = time.perf_counter() - started
    logger.info(f"Downsizing complete in {seconds['downsizing']:,.1f} s: {run_dir / CATFILES_DIR}")
    return EXIT_DONE


def downsize(results, mapping, simulation, settings, run_dir, log, supplemented=None):
    """YELT in catfile LoBs, downsizing and catfiles of every RunID (see the module docstring), with the supplemented
    LoBs when supplemented ({RunID: SupplementedRun}); returns what run_info.json records of each RunID."""
    general = lambda key: settings.get(GENERAL_SHEET, key)       # noqa: E731
    check_segments(mapping, log)
    years = f"{simulation.years:.0e}"
    full_size, downsizing = run_dir / YELT_FULL_SIZE_DIR, run_dir / DOWNSIZING_DIR
    full_size.mkdir(parents=True, exist_ok=True)
    downsizing.mkdir(parents=True, exist_ok=True)
    outputs = {}
    for run_id, run in results.items():
        clymene = supplemented[run_id].table if supplemented else run.table
        supplement_lobs = supplemented[run_id].lobs if supplemented else ()
        table = catfile_lob_yelt(clymene, mapping)
        mean, scenario_year, scenario_loss, tail_mean, _ = kpi(table, simulation.years)
        (full_size / COMPLETE_KPI_FILE.format(run=run_id)).write_text(
            "Area,Sim_size,Mean,Var,TVar\n" + ",".join([f"RunID_{run_id}", fwrite_number(float(simulation.years)),
                                                        fwrite_number(mean), fwrite_number(scenario_loss),
                                                        fwrite_number(tail_mean)]) + "\n", encoding="utf-8")
        write_table(table[table["YEAR"] == scenario_year],
                    full_size / COMPLETE_SCENARIO_FILE.format(run=run_id, years=years))
        if settings.get(YELT_SHEET, "full_size_yelt"):
            write_table(table, full_size / FULL_YELT_FILE.format(run=run_id, years=years),
                        BASE_COLUMNS + catfile_lobs_of(table))
        aep, _ = yearly_losses(table["YEAR"].to_numpy(), table[TOTAL_COLUMN].to_numpy(), simulation.years)
        kept = downsized_years(aep)
        periods = SUPPLEMENTATION_RETURN_PERIODS if supplemented else RETURN_PERIODS
        (downsizing / CONVERGENCE_FILE.format(run=run_id)).write_text(convergence_csv(aep, kept, periods),
                                                                       encoding="utf-8")
        written = write_catfiles(table, clymene, kept, mapping, run_dir / CATFILES_DIR / f"RunID_{run_id}",
                                 entity=general("entity"), peril=settings.peril, currency=general("currency"),
                                 first_event_id=simulation.first_event_id,
                                 segments=segments_of(catfile_lobs_of(table)))
        results_figures = run_figures(table, kept, mapping, simulation.years, supplement_lobs)
        (downsizing / FIGURES_FILE.format(run=run_id)).write_text(figures_csv(results_figures, periods),
                                                                  encoding="utf-8")
        (downsizing / CONVERGENCE_TRIALS_FILE.format(run=run_id)).write_text(
            convergence_trials_csv(convergence(aep)), encoding="utf-8")
        complete = next(values for level, name, values in results_figures if (level, name) == (TOTAL, COMPLETE))
        outputs[run_id] = {"catfiles": written, "stec_full_size": stec(aep), "stec_downsized": complete["stec"],
                           "mean_downsized": complete["mean"], "aep_200_downsized": complete["aep_200"]}
        logger.info(f"RunID {run_id}: {len(kept):,} years kept, catfiles "
                    + ", ".join(f"{name} ({rows:,} rows)" for name, rows in written.items())
                    + f"; STEC {complete['stec']:,.0f} (full size {stec(aep):,.0f})")
    return outputs


def write_details(results, correlation, simulation, folder):
    """The files of R's YELT_full_size/Macro_Zones (see the module docstring), R's names and format."""
    folder.mkdir(parents=True, exist_ok=True)
    years = f"{simulation.years:.0e}"
    for run_id, run in results.items():
        lines = ["Area,Sim_size,Mean,Var,TVar"]
        for zone, yelt in run.macro_zones.items():
            lines.append(",".join([f"RunID_{run_id}_{zone}", fwrite_number(float(simulation.years)),
                                   fwrite_number(yelt.mean), fwrite_number(yelt.scenario_loss),
                                   fwrite_number(yelt.tail_mean)]))
            write_table(yelt.scenario_detail, folder / SCENARIO_FILE.format(run=run_id, zone=zone, years=years))
            (folder / CORRELATION_FILE.format(run=run_id, zone=zone)).write_text(
                correlation_csv(correlation.names, yelt.frequency_correlation), encoding="utf-8")
        (folder / KPI_FILE.format(run=run_id)).write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_table(table, path, names=SCENARIO_COLUMNS):
    """A table as fwrite writes it: numbers with 15 significant digits, texts quoted as needed."""
    columns = [[fwrite_number(float(value)) for value in table[column]] if column != "AREA"
               else [fwrite_text(str(value)) for value in table[column]] for column in names]
    rows = [",".join(names)] + [",".join(row) for row in zip(*columns)]
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")


def correlation_csv(names, matrix):
    """write.csv of the rounded correlation, as R: quoted names, numbers with 15 significant digits, -0 as 0
    (fwrite_number)."""
    quoted = [f'"{name}"' for name in names]
    lines = [",".join(['""'] + quoted)]
    for name, row in zip(quoted, matrix):
        lines.append(",".join([name] + [fwrite_number(float(value)) for value in row]))
    return "\n".join(lines) + "\n"
