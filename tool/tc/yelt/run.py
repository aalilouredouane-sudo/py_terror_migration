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

The inputs (allocation, areas, weights, hazard, mapping, supplementation) were read and checked before the step
(tc/inputs/run_inputs.py). The ELTs are weighted at the start of the step: a problem found there (CHK-YELT-*,
CHK-AREA-NO-WEIGHT, CHK-AREA-CITY) stops the run as an input error (exit 1), before the simulation.

The downsizing to the catfiles (phase 6) and the supplementation (phase 7) are not migrated yet: the run ends after
the simulation and says so.
"""

import time

from tc.common.csv_format import fwrite_number, fwrite_text
from tc.common.issues import ERROR
from tc.common.layout import WEIGHTED_ELTS_DIR, YELT_DETAILS_DIR
from tc.common.logs import get_logger
from tc.inputs.chaining import elt_areas
from tc.inputs.parameters import YELT_SHEET
from tc.yelt.draws import NumpyDraws
from tc.yelt.elts import PREDEFINED, yelt_elts
from tc.yelt.simulation import (SCENARIO_COLUMNS, SimulationSettings, adjustment_factor, frequency_correlation_of,
                                simulate)

logger = get_logger("yelt")

EXIT_DONE, EXIT_INPUT_ERRORS = 0, 1
KPI_FILE = "RunID_{run}_YELT_PureProperty_full_size_simulated_KPI.csv"
SCENARIO_FILE = "RunID_{run}_{zone}_{years}_YELT_PureProperty_full_size_99.5_Scenario_detail.csv"
CORRELATION_FILE = "RunID_{run} - {zone} - MM_Frequency_simulated_correlation.csv"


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


def yelt_step(settings, run_dir, log, draws):
    """The YELT step with a source of draws (tests: the draws R made, tc.yelt.draws.GivenDraws)."""
    started = time.perf_counter()
    data = settings.files
    terrorism = settings.peril == "Terrorism"
    weighting = settings.get(YELT_SHEET, "weighting")
    allocation = data["allocation"]
    elt_run = settings.get(YELT_SHEET, "elt_run")
    allocated = set(allocation.allocated_areas())
    files = {area: elt_run / entry["file"] for area, entry in elt_areas(data["elt_run"]).items() if area in allocated}
    weighted_dir = run_dir / WEIGHTED_ELTS_DIR if terrorism and weighting == PREDEFINED else None
    elts = yelt_elts(files, weighting=weighting, terrorism=terrorism, referentials=settings.referentials, log=log,
                     areas=data.get("areas"), weights=data.get("weights"), weighted_dir=weighted_dir)
    if log.codes(ERROR):
        return EXIT_INPUT_ERRORS
    correlation, errors = frequency_correlation_of(settings.referentials, allocation.macro_zones, terrorism)
    if correlation is None:            # the matrix of referentials.xlsx is checked by the tests of the tool
        raise ValueError(f"FREQ_CORRELATION of referentials.xlsx: {'; '.join(errors)}")
    simulation = simulation_settings(settings)
    logger.info(f"YELT of {simulation.years:,} years, {len(allocation.run_ids)} RunID(s), "
                f"{len(set(allocation.macro_zones))} macro zone(s), {len(elts)} area(s)")
    results = simulate(allocation, elts, hazard=data["hazard"], correlation=correlation, settings=simulation,
                       weights=data.get("weights"), draws=draws, terrorism=terrorism)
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
    logger.info(f"Simulation complete in {time.perf_counter() - started:,.1f} s: {details}")
    logger.info("The downsizing to the catfiles (phase 6) and the supplementation (phase 7) are not migrated yet: "
                "the run ends after the simulation")
    return EXIT_DONE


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


def write_table(table, path):
    """A table as fwrite writes it: numbers with 15 significant digits, texts quoted as needed."""
    columns = [[fwrite_number(float(value)) for value in table[column]] if column != "AREA"
               else [fwrite_text(str(value)) for value in table[column]] for column in SCENARIO_COLUMNS]
    rows = [",".join(SCENARIO_COLUMNS)] + [",".join(row) for row in zip(*columns)]
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")


def correlation_csv(names, matrix):
    """write.csv of the rounded correlation, as R: quoted names, numbers with 15 significant digits, -0 as 0
    (fwrite_number)."""
    quoted = [f'"{name}"' for name in names]
    lines = [",".join(['""'] + quoted)]
    for name, row in zip(quoted, matrix):
        lines.append(",".join([name] + [fwrite_number(float(value)) for value in row]))
    return "\n".join(lines) + "\n"
