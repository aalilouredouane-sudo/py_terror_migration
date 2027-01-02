"""Decision helper: what each severity law implies for a supplemented LoB, and the law proposed.

Copy of the multiline tool (multiline/decision/analysis.py, decision of 2026-12-25: no link between the two tools),
adapted to the TC tool: the frequency of a LoB is not a parameter but the one of the events with a loss of the YELT
of each RunID (tc/supplementation/frequency.py yelt_frequency, thinned by the miss factor of the LoB), so the laws
are fitted for every RunID and a LoB has one advice per RunID. R has no decision helper for the TC tool: its Shiny
tab "Severity choice" showed the fitting error of the four laws (the one kept here as "fitting error", R's rounded
value) and left the choice to the user.

For a fitted LoB, the Lognormal, the Weibull and the Generalized Pareto (GPD) have two parameters for two scenario
points: each of them goes exactly through both scenarios, their fitting error is 0 and cannot tell them apart. The
laws differ outside the two points: below RP1, beyond RP2 and on the mean. The decision helper therefore shows, for
every law and every RunID:

    reproduces      the OEP of the LoB goes through both scenarios (within 1e-6)
    fitting error   R's fitting error (sum of the squared return period gaps, rounded to 0.01 as R shows it)
    mean event loss mean loss of an event, capped at the PML as in the simulation
    mean annual     LoB frequency x mean event loss (the contribution of the LoB to the mean)
    OEP             loss at RP 2, 3 and 5 to 2000 (RETURN_PERIODS), capped at the PML
    PML RP          return period at which the OEP of the LoB reaches the PML (inf if never)
    above PML       share of the events of the LoB above the PML (capped at the PML by the simulation)
    shape           GPD only: xi, the tail index implied by the two scenarios

and, for the LoB, the share of its events beyond each scenario loss ("1 event in N exceeds Loss1"): the scenarios
are points of the OEP (largest loss of the year), the frequency of the LoB decides which share of the events they
leave above them, hence the shape of the severity: P(X > Loss) = 1 - pgf^-1(1 - 1 / RP).

It proposes the Lognormal (DEFAULT_LAW) for a LoB when it reproduces the scenarios in every RunID (one law per LoB:
Distributions_LoB.csv is shared by the RunIDs), for the reasons of the multiline study (middle law of the three in
about half of the LoBs, never degenerate, tail steadier than the GPD one when a scenario moves). The proposal is a
default, not a verdict: the flags say where the choice matters or where the scenarios look inconsistent.

Flags (warnings, location = the LoB, message starting with its RunID):

    DH-LAW-MATTERS   the three laws differ by more than SPREAD_LIMIT at RP 200: the choice changes the result
    DH-GPD-HEAVY     GPD xi >= 1: the scenarios imply an infinite mean (Loss2 very large against Loss1)
    DH-GPD-BOUNDED   GPD xi < 0 with an upper bound below the PML: the scenarios imply that losses stop before it
    DH-PML-REACHED   the proposed or the current law reaches the PML at or before RP 200
    DH-NO-PROPOSAL   the default law does not reproduce the scenarios: no law proposed for the LoB

Checks of the yelt run also given here (same codes, tc/supplementation/calibration.py): CHK-SUPP-FREQUENCY (error:
no event with a loss in the YELT of a RunID, the RunID is not analysed) and CHK-SUPP-RP (warning: a scenario return
period below the smallest one the frequency of the LoB allows, the fits are degenerate).
"""

import math
from dataclasses import dataclass, field

import numpy as np
from scipy.integrate import quad

from tc.inputs.supplementation import DISTRIBUTIONS_FILE, SCENARIOS_FILE
from tc.supplementation.calibration import scenario_of
from tc.supplementation.fitting import FITTED_LAWS, fit_law, reproduces_scenarios
from tc.supplementation.frequency import minimum_return_period, thin, yelt_counts, yelt_frequency
from tc.supplementation.laws import SeverityLaw
from tc.supplementation.oep import oep_loss, oep_return_period

DEFAULT_LAW = SeverityLaw.LOGNORMAL
COMPARED_LAWS = (SeverityLaw.LOGNORMAL, SeverityLaw.WEIBULL, SeverityLaw.GPD)   # the two-parameter laws
KEY_RETURN_PERIOD = 200
TAIL_RETURN_PERIOD = 1000
SPREAD_LIMIT = 0.10          # DH-LAW-MATTERS when the compared laws differ by more at RP 200
RETURN_PERIODS = (2, 3, 5, 10, 20, 50, 100, 200, 500, 1000, 2000)   # as the multiline decision helper


@dataclass
class LawView:
    """What one fitted law implies for a LoB in a RunID."""

    law: SeverityLaw
    ok: bool                         # the fit succeeded
    reproduces: bool = False         # goes through both scenarios
    message: str = ""                # why the fit failed
    severity: object = None
    fitting_error: float = math.nan  # R's fitting error, rounded as R shows it
    mean_event_loss: float = math.nan     # capped at the PML
    mean_annual_loss: float = math.nan
    oep: tuple = ()                  # loss at RETURN_PERIODS, capped at the PML (NaN below the smallest RP)
    pml_return_period: float = math.nan   # inf when the law never reaches the PML
    share_above_pml: float = math.nan     # P(X > PML)
    shape: float = math.nan          # GPD xi


@dataclass
class LobAdvice:
    """Decision helper result for one LoB in one RunID."""
    run_id: str
    name: str
    custom: bool
    miss_factor: float
    frequency: object = None         # thinned frequency of the LoB
    scenario: object = None
    current_law: SeverityLaw = None  # Distributions_LoB.csv (None: no file, LoB missing or unknown law)
    proposed_law: SeverityLaw = None  # the law proposed for the LoB (the same in every RunID)
    laws: dict = field(default_factory=dict)   # SeverityLaw -> LawView
    spread_key: float = math.nan     # (max - min) / min of the compared laws at KEY_RETURN_PERIOD
    spread_tail: float = math.nan    # same at TAIL_RETURN_PERIOD
    events_per_exceedance: tuple = ()  # (N1, N2): 1 event of the LoB in N exceeds Loss1, Loss2
    flags: list = field(default_factory=list)  # codes raised for the LoB in this RunID

    @property
    def changes(self):
        """The proposed law differs from the current one."""
        return (self.proposed_law is not None and self.current_law is not None
                and self.proposed_law is not self.current_law)


@dataclass
class RunAdvice:
    """Decision helper result of a RunID: frequency of its YELT, one LobAdvice per LoB (order of the matrix)."""
    run_id: str
    frequency: object                # FrequencyModel of the events with a loss of the YELT
    years: int
    events_with_loss: int
    lobs: dict = field(default_factory=dict)   # LoB -> LobAdvice


def capped_mean(severity, threshold, pml):
    """E[min(X, PML)] = threshold + integral of the survival from the threshold to min(PML, upper bound)."""
    upper = min(pml, severity.upper_bound)
    if not upper > threshold:
        return float(upper)

    def survival(x):
        return float(severity.survival(np.asarray([x], dtype=float))[0])
    # breakpoints over the decades of the range help quad on long, steep tails
    start = max(threshold, 1.0)
    points = list(np.geomspace(start, upper, 12)[1:-1]) if upper > start * 10 else None
    area, _ = quad(survival, threshold, upper, limit=200, points=points)
    return float(threshold + area)


def law_view(law, scenario, frequency):
    """Fit one law on the scenarios of a LoB and describe what it implies."""
    fit = fit_law(law, scenario, frequency)
    if not fit.ok:
        return LawView(law, ok=False, message=fit.message)
    severity, pml = fit.severity, scenario.pml
    mean_event = capped_mean(severity, scenario.threshold, pml)
    with np.errstate(divide="ignore", invalid="ignore"):
        oep = oep_loss(frequency, severity, np.asarray(RETURN_PERIODS, dtype=float), pml)
        pml_rp = float(oep_return_period(frequency, severity, pml * (1 - 1e-12)))
    if severity.upper_bound < pml:
        pml_rp = math.inf
    return LawView(law, ok=True, reproduces=reproduces_scenarios(frequency, severity, scenario), severity=severity,
                   fitting_error=fit.rounded_error, mean_event_loss=mean_event,
                   mean_annual_loss=frequency.mean * mean_event,
                   oep=tuple(float(v) for v in np.atleast_1d(oep)), pml_return_period=pml_rp,
                   share_above_pml=float(severity.survival(np.asarray([pml], dtype=float))[0]),
                   shape=float(severity.parameters().get("ksi", math.nan)) if law is SeverityLaw.GPD else math.nan)


def _at(view, return_period):
    return view.oep[RETURN_PERIODS.index(return_period)]


def _spread(views, return_period):
    values = [_at(v, return_period) for v in views]
    values = [v for v in values if math.isfinite(v) and v > 0]
    return max(values) / min(values) - 1.0 if len(values) >= 2 else math.nan


def events_per_exceedance(frequency, scenario):
    """(N1, N2): one event of the LoB in N exceeds Loss1, Loss2 (any law through the scenarios)."""
    rps = np.asarray([scenario.return_period_1, scenario.return_period_2], dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        exceedance = 1.0 - np.asarray(frequency.inverse_pgf(1.0 - 1.0 / rps), dtype=float)
        return tuple(float(v) for v in 1.0 / exceedance)


def _fitted_lob(advice, log):
    """Fits of every law on a fitted LoB of a RunID, its spreads, CHK-SUPP-RP."""
    scenario, frequency = advice.scenario, advice.frequency
    smallest = minimum_return_period(frequency)
    if scenario.return_period_1 < smallest:
        log.warning("CHK-SUPP-RP", f"RunID {advice.run_id}: the return period {scenario.return_period_1:g} of the "
                    f"first scenario is below the smallest one the frequency of the LoB allows ({smallest:,.1f} "
                    f"years: {frequency.mean:.4g} events with a loss per year, miss factor {advice.miss_factor:g}); "
                    "the fits are degenerate", SCENARIOS_FILE, advice.name,
                    hint="give scenarios of return periods above 1 / frequency of the LoB")
    advice.events_per_exceedance = events_per_exceedance(frequency, scenario)
    for law in FITTED_LAWS:
        advice.laws[law] = law_view(law, scenario, frequency)
    compared = [advice.laws[law] for law in COMPARED_LAWS if advice.laws[law].ok and advice.laws[law].reproduces]
    advice.spread_key = _spread(compared, KEY_RETURN_PERIOD)
    advice.spread_tail = _spread(compared, TAIL_RETURN_PERIOD)


def _flag(advice, log, code, message, hint="", file=SCENARIOS_FILE):
    advice.flags.append(code)
    log.warning(code, f"RunID {advice.run_id}: {message}", file, advice.name, hint)


def flag_lob(advice, log):
    """Flags of a fitted LoB of a RunID, once its proposed law is known (see the module docstring)."""
    default = advice.laws[DEFAULT_LAW]
    if advice.proposed_law is None:
        _flag(advice, log, "DH-NO-PROPOSAL",
              f"the {DEFAULT_LAW.value} does not reproduce the scenarios" if not (default.ok and default.reproduces)
              else f"the {DEFAULT_LAW.value} does not reproduce the scenarios in another RunID",
              "choose among the laws that reproduce them in every RunID, or review the scenarios", DISTRIBUTIONS_FILE)
    compared = [advice.laws[law] for law in COMPARED_LAWS if advice.laws[law].ok and advice.laws[law].reproduces]
    if advice.spread_key > SPREAD_LIMIT:
        values = sorted((_at(v, KEY_RETURN_PERIOD), v.law.value) for v in compared)
        _flag(advice, log, "DH-LAW-MATTERS", f"the laws differ by {advice.spread_key:.0%} at RP {KEY_RETURN_PERIOD} "
              f"({values[0][1]} {values[0][0]:,.0f} to {values[-1][1]} {values[-1][0]:,.0f})",
              "the choice of law changes the result: look at the curves and justify the law chosen", DISTRIBUTIONS_FILE)
    gpd, scenario = advice.laws[SeverityLaw.GPD], advice.scenario
    if gpd.ok and gpd.reproduces:
        if gpd.shape >= 1:
            _flag(advice, log, "DH-GPD-HEAVY", f"the GPD through the scenarios has a shape xi = {gpd.shape:.2f} >= 1 "
                  "(infinite mean): the scenarios imply an extremely heavy tail",
                  "check Loss2 against Loss1 (Loss2 may be too large, or RP2 too short)")
        elif gpd.shape < 0 and gpd.severity.upper_bound < scenario.pml:
            _flag(advice, log, "DH-GPD-BOUNDED", f"the GPD through the scenarios has a shape xi = {gpd.shape:.2f} < 0: "
                  f"losses stop at {gpd.severity.upper_bound:,.0f}, below the PML {scenario.pml:,.0f}",
                  "check the PML and the scenarios (Loss2 may be too close to Loss1)")
    roles = {}
    for law, role in ((advice.proposed_law, "proposed"), (advice.current_law, "current")):
        view = advice.laws.get(law)
        if view is not None and view.ok and view.pml_return_period <= KEY_RETURN_PERIOD:
            roles.setdefault((view.pml_return_period, law), []).append(role)   # proposed and current: one part
    if roles:
        parts = [f"the {law.value} ({' and '.join(names)}) at RP {rp:,.0f}" for (rp, law), names in roles.items()]
        _flag(advice, log, "DH-PML-REACHED", f"the PML {scenario.pml:,.0f} is reached before RP {KEY_RETURN_PERIOD}: "
              + "; ".join(parts) + ": losses are capped at the PML in the STEC",
              "check the PML against the scenarios: is it really reached that often?")


def advise_runs(results, supplementation, log):
    """{RunID: RunAdvice} of the simulated YELT of every RunID (results: {RunID: RunYelt}); a RunID without event
    with a loss is left out (CHK-SUPP-FREQUENCY, error). The proposed law of a fitted LoB is DEFAULT_LAW when it
    reproduces the scenarios in every analysed RunID."""
    advices = {}
    current = supplementation.laws or {}
    for run_id, run in results.items():
        years, losses = run.table["YEAR"].to_numpy(), run.table["TOTAL_LOSS"].to_numpy(dtype=float)
        counts = yelt_counts(years, losses)
        if counts.sum() == 0:
            log.error("CHK-SUPP-FREQUENCY", f"RunID {run_id}: no event with a loss in the YELT, the supplemented "
                      "LoBs cannot be calibrated (their frequency is the one of the events with a property loss)",
                      supplementation.folder.name, hint="check the ELTs and the allocation of the RunID")
            continue
        frequency = yelt_frequency(years, losses)
        advice = RunAdvice(run_id, frequency, len(counts), int(counts.sum()))
        for name in supplementation.lobs:
            miss_factor = supplementation.miss_factors[name]
            custom = name in supplementation.custom_losses
            law = current.get(name)
            lob = LobAdvice(run_id, name, custom, miss_factor, thin(frequency, miss_factor),
                            None if custom else scenario_of(supplementation.scenarios[name]),
                            SeverityLaw(law) if law else None)
            if not custom:
                _fitted_lob(lob, log)
            advice.lobs[name] = lob
        advices[run_id] = advice
    for name in supplementation.fitted_lobs():
        lobs = [advice.lobs[name] for advice in advices.values()]
        proposed = DEFAULT_LAW if lobs and all(lob.laws[DEFAULT_LAW].ok and lob.laws[DEFAULT_LAW].reproduces
                                               for lob in lobs) else None
        for lob in lobs:
            lob.proposed_law = proposed
            flag_lob(lob, log)
    return advices
