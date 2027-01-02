"""Step of the decision helper run: python main.py <inputs> <outputs> decision-helper.

R has no such run: the Shiny tab "Severity choice" of the R tool showed the fitting error of the four laws for the
first RunID and the user chose a law per LoB. Here, as in the multiline tool, the decision helper shows what each law
implies and proposes one (tc/decision/analysis.py).

The inputs are the ones of the yelt run (sheets YELT and Supplementation, read and checked by
tc/inputs/run_inputs.py) without the Clymene mapping; Distributions_LoB.csv is optional (the current laws). The
frequency of a supplemented LoB comes from the YELT of its RunID, so the step first simulates the property YELT of
every RunID exactly as the yelt run does (tc/yelt/run.py property_yelt: same ELTs, settings and numpy draws from the
seed 0, hence the same frequency as the yelt run), without supplementation, downsizing or catfile, and writes
nothing of it. Then, for every RunID, it fits every law on every fitted LoB and writes the outputs
(tc/decision/outputs.py, layout in tc/common/layout.py).

run_info.json: outputs.decision_helper, the frequency of each RunID, the proposed law of each LoB and the flags;
outputs.decision_helper.seconds.
Exit code: 0 done (flags are warnings), 1 the weighting of the ELTs found a problem or a RunID has no event with a
loss (CHK-SUPP-FREQUENCY: nothing to calibrate, the yelt run would stop too); the outputs are written for the
RunIDs analysed.
"""

import time
from datetime import datetime

from tc.common.layout import DECISION_EXCEL_FILE, DECISION_REPORT_FILE, PROPOSED_INPUTS_DIR
from tc.common.logs import get_logger
from tc.decision.analysis import advise_runs
from tc.decision.outputs import build_content, write_page, write_proposed_inputs, write_tables, write_workbook
from tc.yelt.draws import NumpyDraws
from tc.yelt.run import property_yelt

logger = get_logger("decision")

EXIT_DONE, EXIT_INPUT_ERRORS = 0, 1


def run_decision_helper(settings, run_dir, log, mapping_done=False):
    """The decision helper step (see the module docstring); returns the exit code."""
    return decision_helper_step(settings, run_dir, log, NumpyDraws())


def decision_helper_step(settings, run_dir, log, draws):
    """The decision helper step with a source of draws."""
    started, clock = datetime.now(), time.perf_counter()
    supplementation = settings.files["supplementation"]
    simulated = property_yelt(settings, log, draws)
    if simulated is None:
        return EXIT_INPUT_ERRORS
    results = simulated[0]
    simulation_seconds = time.perf_counter() - clock
    advices = advise_runs(results, supplementation, log)
    for run_id, advice in advices.items():
        logger.info(f"RunID {run_id}: {advice.events_with_loss:,} events with a loss in {advice.years:,} years, "
                    f"{advice.frequency.distribution} frequency {advice.frequency.mean:.6g}")
        for lob in advice.lobs.values():
            if not lob.custom:
                logger.info(f"  {lob.name}: proposed {lob.proposed_law.value if lob.proposed_law else 'none'}, "
                            f"current {lob.current_law.value if lob.current_law else 'none'}"
                            + (f", flags {' '.join(lob.flags)}" if lob.flags else ""))
    content = build_content(settings, run_dir, log, supplementation, advices, list(results), started)
    write_page(run_dir / DECISION_REPORT_FILE, content)
    write_workbook(run_dir / DECISION_EXCEL_FILE, content)
    write_tables(run_dir, content)
    proposed = write_proposed_inputs(run_dir, supplementation, advices)
    first = next(iter(advices.values()), None)
    settings.outputs["decision_helper"] = {
        "frequency": {run_id: {"distribution": a.frequency.distribution, "mean": a.frequency.mean,
                               "variance": a.frequency.variance} for run_id, a in advices.items()},
        "proposed": ({name: (lob.proposed_law.value if lob.proposed_law else None)
                      for name, lob in first.lobs.items() if not lob.custom} if first else {}),
        "flags": {run_id: {name: lob.flags for name, lob in a.lobs.items() if lob.flags}
                  for run_id, a in advices.items() if any(lob.flags for lob in a.lobs.values())},
        "seconds": {"simulation": simulation_seconds, "total": time.perf_counter() - clock}}
    logger.info(f"Decision helper: {run_dir / DECISION_REPORT_FILE}")
    logger.info(f"Workbook: {run_dir / DECISION_EXCEL_FILE}")
    if proposed is not None:
        logger.info(f"Proposed laws: {run_dir / PROPOSED_INPUTS_DIR}")
    return EXIT_INPUT_ERRORS if len(advices) < len(results) else EXIT_DONE
