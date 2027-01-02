"""Calibration of the supplemented LoBs of a RunID: frequency from its YELT, law of each LoB.

R (run_yelt.R lines 248-436, the Shiny sequence of server.R suppf_button, supplementation_action, suppp_button):
for each RunID, supplementation/3 - fit_frequency.R and 3 - fit_scenar_param.R (frequency from the YELT), then for
each fitted LoB 3 - fit_scenar.R (the four laws fitted, the law of Distributions_LoB.csv kept), then for each custom
LoB 3 - fit_custom.R (its percentile table):

    frequency      the number of events with a loss (TOTAL_LOSS > 0) of each year of the YELT of the RunID: their
                   mean and variance; Poisson when mean >= variance, else Negative Binomial (method of moments)
                   (tc/supplementation/frequency.py)
    LoB frequency  thinned by the miss factor of the LoB (frequency.thin)
    fitted LoB     the four laws fitted on its two scenarios with the LoB frequency (tc/supplementation/fitting.py),
                   the law of Distributions_LoB.csv used for the simulation
    custom LoB     its percentile table (Multiline_loss_custom.csv), as is

Corrected R faults (decisions of 2027-01-01, R tool KNOWN_ISSUES):
    YELT-07  with several RunIDs, R fits the LoBs of the first RunID only and never reaches the simulation (no
             catfile): here every RunID is calibrated on its own YELT;
    YELT-06  a supplementation with fitted and custom LoBs stops R: here both kinds are calibrated;
    YELT-24  R reads the custom LoBs 1, 3, 5... only (and stops with two or more): here every custom LoB.

Checks (IssueLog):
    CHK-SUPP-FREQUENCY      no event with a loss in the YELT of a RunID: nothing to calibrate (error; R divides by
                            zero)
    CHK-SUPP-RP             a return period of the scenarios of a LoB below the smallest one its frequency allows
                            (1 / P(at least one event)): the fit is degenerate (warning; R fits all the same,
                            YELT-09)
    CHK-SUPP-FIT            the law of a LoB cannot be fitted on its scenarios (error; R stops later)
    CHK-SUPP-SCENARIO-GAP   the fitted law misses a scenario loss by more than 1 % (warning)
    CHK-SUPP-BOUNDED-LAW    the fitted law cannot reach the PML of the LoB (GPD with a negative shape) (warning)
"""

import math
from dataclasses import dataclass, field

from tc.inputs.supplementation import DISTRIBUTIONS_FILE, SCENARIOS_FILE
from tc.supplementation.fitting import (FITTED_LAWS, SCENARIO_GAP_TOLERANCE, fit_law, fitted_return_periods,
                                        reproduces_scenarios, scenario_losses)
from tc.supplementation.frequency import minimum_return_period, thin, yelt_counts, yelt_frequency
from tc.supplementation.laws import Custom, SeverityLaw


@dataclass(frozen=True)
class Scenario:
    """The two scenario points of a fitted LoB (Multiline_loss_scenarios.csv)."""
    threshold: float
    return_period_1: float
    loss_1: float
    return_period_2: float
    loss_2: float
    pml: float


@dataclass
class LobCalibration:
    name: str
    miss_factor: float
    pml: float                     # Limit of the scenarios, or the last loss of the custom table
    frequency: object              # FrequencyModel of the LoB (thinned by its miss factor)
    law: SeverityLaw
    severity: object = None        # law used for the simulation (None if the chosen fit failed)
    scenario: Scenario = None      # fitted LoB
    fits: dict = field(default_factory=dict)   # law -> FitResult, in the order of FITTED_LAWS (fitted LoB)
    fitted_return_periods: tuple = ()          # chosen law: return periods of Loss1, Loss2

    @property
    def custom(self):
        return self.law is SeverityLaw.CUSTOM


@dataclass
class RunCalibration:
    """Calibration of the supplemented LoBs of a RunID, the LoBs in the order of the correlation matrix."""
    run_id: str
    frequency: object              # FrequencyModel of the events with a loss of the YELT
    years: int                     # years of the YELT
    events_with_loss: int
    lobs: dict = field(default_factory=dict)   # LoB -> LobCalibration

    @property
    def complete(self):
        return all(lob.severity is not None for lob in self.lobs.values())


def scenario_of(values):
    """Scenario of a row of Supplementation.scenarios."""
    return Scenario(values["threshold"], values["return_period_1"], values["loss_1"], values["return_period_2"],
                    values["loss_2"], values["limit"])


def calibrate_run(run_id, table, supplementation, log):
    """RunCalibration of a RunID from its YELT (columns YEAR and TOTAL_LOSS); None when the YELT has no event with a
    loss (CHK-SUPP-FREQUENCY). A LoB whose law cannot be fitted has no severity (CHK-SUPP-FIT)."""
    years, losses = table["YEAR"].to_numpy(), table["TOTAL_LOSS"].to_numpy(dtype=float)
    counts = yelt_counts(years, losses)
    if counts.sum() == 0:
        log.error("CHK-SUPP-FREQUENCY", f"RunID {run_id}: no event with a loss in the YELT, the supplemented LoBs "
                  "cannot be calibrated (their frequency is the one of the events with a property loss)",
                  supplementation.folder.name, hint="check the ELTs and the allocation of the RunID")
        return None
    frequency = yelt_frequency(years, losses)
    result = RunCalibration(run_id, frequency, len(counts), int(counts.sum()))
    for name in supplementation.lobs:
        miss_factor = supplementation.miss_factors[name]
        lob_frequency = thin(frequency, miss_factor)
        if name in supplementation.custom_losses:
            lob = LobCalibration(name, miss_factor, supplementation.limit(name), lob_frequency, SeverityLaw.CUSTOM,
                                 Custom(supplementation.custom_percentiles, supplementation.custom_losses[name]))
        else:
            lob = _fitted_lob(run_id, name, scenario_of(supplementation.scenarios[name]), miss_factor, lob_frequency,
                              SeverityLaw(supplementation.laws[name]), log)
        result.lobs[name] = lob
    return result


def _fitted_lob(run_id, name, scenario, miss_factor, frequency, law, log):
    lob = LobCalibration(name, miss_factor, scenario.pml, frequency, law, scenario=scenario)
    smallest = minimum_return_period(frequency)
    if scenario.return_period_1 < smallest:
        log.warning("CHK-SUPP-RP", f"RunID {run_id}: the return period {scenario.return_period_1:g} of the first "
                    f"scenario is below the smallest one the frequency of the LoB allows ({smallest:,.1f} years: "
                    f"{frequency.mean:.4g} events with a loss per year, miss factor {miss_factor:g}); the fit is "
                    "degenerate (as R)", SCENARIOS_FILE, name,
                    hint="give scenarios of return periods above 1 / frequency of the LoB")
    for fitted in FITTED_LAWS:
        lob.fits[fitted] = fit_law(fitted, scenario, frequency)
    chosen = lob.fits[law]
    if not chosen.ok:
        usable = [f"{other.value} (error {fit.rounded_error:g})" for other, fit in lob.fits.items() if fit.ok]
        log.error("CHK-SUPP-FIT", f"RunID {run_id}: the {law.value} law cannot be fitted on the scenarios: "
                  f"{chosen.message}", DISTRIBUTIONS_FILE, name,
                  hint="choose another law" + (f": {', '.join(usable)}" if usable else ""))
        return lob
    lob.severity = chosen.severity
    lob.fitted_return_periods = fitted_return_periods(frequency, chosen.severity, [scenario.loss_1, scenario.loss_2])
    _check_scenarios(run_id, lob, chosen, log)
    _check_upper_bound(run_id, lob, log)
    return lob


def _check_scenarios(run_id, lob, chosen, log):
    """CHK-SUPP-SCENARIO-GAP when the chosen law misses a scenario loss by more than 1 %."""
    scenario = lob.scenario
    losses = scenario_losses(lob.frequency, chosen.severity, scenario)
    gaps = []
    for rp, target, fitted, fitted_rp in zip((scenario.return_period_1, scenario.return_period_2),
                                             (scenario.loss_1, scenario.loss_2), losses, lob.fitted_return_periods):
        if not abs(fitted - target) <= SCENARIO_GAP_TOLERANCE * target:
            gaps.append(f"loss {fitted:,.0f} at RP {rp:g} instead of {target:,.0f} "
                        f"({target:,.0f} is reached at RP {fitted_rp:,.1f})")
    if gaps:
        exact = [law.value for law, fit in lob.fits.items()
                 if fit.ok and law is not lob.law and reproduces_scenarios(lob.frequency, fit.severity, scenario)]
        log.warning("CHK-SUPP-SCENARIO-GAP", f"RunID {run_id}: the fitted {lob.law.value} does not reproduce the "
                    f"scenarios: {'; '.join(gaps)}; fitting error {chosen.rounded_error:g}", SCENARIOS_FILE, lob.name,
                    hint=f"laws reproducing both scenarios: {', '.join(exact)}" if exact else "")


def _check_upper_bound(run_id, lob, log):
    """CHK-SUPP-BOUNDED-LAW when the chosen law cannot reach the PML (GPD with xi < 0)."""
    bound = lob.severity.upper_bound
    if not bound < lob.pml * (1 - 1e-9):
        return
    log.warning("CHK-SUPP-BOUNDED-LAW", f"RunID {run_id}: the fitted {lob.law.value} cannot exceed {bound:,.0f}, "
                f"below the PML {lob.pml:,.0f} (shape {lob.severity.parameters().get('ksi', math.nan):.3g})",
                DISTRIBUTIONS_FILE, lob.name,
                hint="if larger losses are possible, choose another law or review the scenarios")


def describe_lob(lob):
    """One line for the run log: law used, its parameters and the errors of every fit."""
    if lob.severity is None:
        return f"{lob.name}: {lob.law.value} failed"
    if lob.custom:
        parameters = (f"{len(lob.severity.percentiles)} percentiles, from {lob.severity.threshold:,.0f} to "
                      f"{lob.severity.upper_bound:,.0f}")
    else:
        parameters = ", ".join(f"{k} {v:.6g}" for k, v in lob.severity.parameters().items())
    text = f"{lob.name}: {lob.law.value} ({parameters}), {lob.frequency.mean:.4g} events per year"
    if lob.fits:
        text += "; fitting errors: " + ", ".join(
            f"{law.value} {fit.rounded_error:g}" if fit.ok else f"{law.value} failed" for law, fit in lob.fits.items())
    return text

