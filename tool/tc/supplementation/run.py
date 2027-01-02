"""The supplementation of a YELT run: the non-property LoBs added to the YELT of every RunID.

R: run_yelt.R lines 248-436 (the Shiny sequence), supplementation/3 - fit_frequency.R, 3 - fit_scenar_param.R,
3 - fit_scenar.R, 3 - fit_custom.R, 3 - save_inputs.R, 3 - random_loss_generator.R. For each RunID, in the order of
the allocation:

    calibration   frequency from its YELT, law of each LoB (tc/supplementation/calibration.py)
    simulation    losses of the LoBs added to its YELT (tc/supplementation/simulation.py), from the draws of the
                  stream ("supplementation", k) of the k-th RunID (R: set.seed(0) once before the supplementation,
                  the RunIDs one after the other)
    files         details/supplementation/RunID_<run>/ (tc/supplementation/outputs.py)

The supplemented YELT of each RunID then goes to the downsizing and the catfiles (tc/yelt/run.py), R yearly_complete.
A RunID whose calibration fails (CHK-SUPP-FREQUENCY, CHK-SUPP-FIT) stops the run before any catfile.
"""

from tc.common.layout import SUPPLEMENTATION_DIR
from tc.common.logs import get_logger
from tc.supplementation.calibration import calibrate_run, describe_lob
from tc.supplementation.outputs import write_run_files
from tc.supplementation.simulation import supplement_run

logger = get_logger("supplementation")


def supplement(results, supplementation, *, property_correlation, miss_factor_correlation, draws, run_dir, log,
               entity, peril, currency):
    """{RunID: SupplementedRun} of the RunYelt of each RunID (results); None when a calibration failed (errors in
    the log)."""
    calibrations = {}
    for run_id, run in results.items():
        calibration = calibrate_run(run_id, run.table, supplementation, log)
        if calibration is None or not calibration.complete:
            return None
        calibrations[run_id] = calibration
        logger.info(f"RunID {run_id}: {calibration.events_with_loss:,} events with a loss in {calibration.years:,} "
                    f"years, {calibration.frequency.distribution} frequency {calibration.frequency.mean:.6g}")
        for lob in calibration.lobs.values():
            logger.info("  " + describe_lob(lob))
    supplemented = {}
    for index, (run_id, calibration) in enumerate(calibrations.items()):
        run = supplement_run(results[run_id].table, calibration, supplementation.correlation, property_correlation,
                             miss_factor_correlation, draws.stream(("supplementation", index)))
        folder = run_dir / SUPPLEMENTATION_DIR / f"RunID_{run_id}"
        write_run_files(folder, calibration, run, entity=entity, peril=peril, currency=currency)
        supplemented[run_id] = run
        logger.info(f"RunID {run_id}: losses of {len(run.lobs)} LoB(s) added to {run.events:,} events: {folder}")
    return supplemented
