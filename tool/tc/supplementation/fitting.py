"""Calibration of the LoB severities on their two OEP scenarios.

For a scenario LoB, the four laws are fitted so that the OEP curve of the LoB (its
thinned frequency combined with the severity) goes through the two scenario points
(RP1, Loss1) and (RP2, Loss2):

    Lognormal, Weibull     closed form (two quantile equations), else Nelder-Mead
    Generalized Pareto     Newton on xi (closed form for sigma), else Nelder-Mead
    Pareto right truncated threshold and PML imposed: only alpha is free, Nelder-Mead

The fitting error is the R one: sum over the scenarios of (fitted RP - scenario RP)^2,
0 when the curve goes exactly through both points. The law used for the LoB is the one
chosen in Distributions_LoB.csv; custom LoBs take their percentile table as is.

Copy of the multiline tool (multiline/severity/fitting.py, decision of 2026-12-25: no link between the two
tools). R sources of the TC tool: supplementation/3 - fit_scenar_poisson.R and 3 - fit_scenar_negbin.R, the same
functions as the multiline tool's 2-fit_scenarios_poisson.R and 2-fit_scenarios_negbin.R (only the names of the
frequency parameters differ). The fitting functions below are line-by-line ports, including the starting points,
the stopping rules and the Nelder-Mead of R's optim() (tc/supplementation/optimizer.py), so that Python finds the
same parameters as R. Each function names its R counterpart. Differences with R, as in the multiline tool
(validation/docs/r_differences.md, phase 7):

    * the Negative Binomial GPD fallback started Nelder-Mead from a 3-value vector (c(-0.5, Amount / 10): a
      dummy third parameter, multiline BUG-005); the 2-value start of the multiline tool is used;
    * a fit whose parameters do not define a valid law (e.g. sigma <= 0) is reported as failed; R kept it and
      produced a meaningless severity;
    * a failed chosen fit stops the run with a clear message (CHK-SUPP-FIT; R stopped with an obscure error);
    * whether a law reproduces the scenarios is judged on its OEP losses at RP1 and RP2. R's fitting error
      (squared return period gaps) is kept for display.
"""

import math
from dataclasses import dataclass

import numpy as np
from scipy.special import ndtr, ndtri
from scipy.stats import nbinom

from tc.supplementation.frequency import NEGATIVE_BINOMIAL, POISSON
from tc.supplementation.laws import GeneralizedPareto, Lognormal, ParetoRightTruncated, SeverityLaw, Weibull
from tc.supplementation.oep import oep_loss
from tc.supplementation.optimizer import OptimisationError, nelder_mead

ABSTOL = 1e-10                     # R: optim(..., control = list(abstol = 1e-10))
NEWTON_TOLERANCE = 1.49011611938477e-08
NEWTON_MAX_ITERATIONS = 101
NEGBIN_TERMS = np.arange(201.0)    # R BN.OEP.Compute: P(N = k) for k = 0..200
# in the order of R's fits (supplementation/3 - fit_scenar.R: 1) Lognormale, 2) Weibull, 3) Generalized Pareto,
# 4) Pareto Right Truncated)
FITTED_LAWS = (SeverityLaw.LOGNORMAL, SeverityLaw.WEIBULL, SeverityLaw.GPD, SeverityLaw.PARETO_RT)
CLOSED_FORM = "closed form"
NELDER_MEAD = "Nelder-Mead"
SCENARIO_LOSS_TOLERANCE = 1e-6     # a law reproduces a scenario when its OEP loss at RP is within 1e-6
SCENARIO_GAP_TOLERANCE = 0.01      # warning CHK-SUPP-SCENARIO-GAP when the chosen law misses a scenario loss by more


class FitError(ValueError):
    """The fitting function failed (R: try() returned an error, the law is dropped)."""


@dataclass(frozen=True)
class FitResult:
    """Result of the fit of one law on the scenario of one LoB."""
    law: SeverityLaw
    severity: object = None        # fitted law, None when the fit failed
    error: float = math.nan        # R fitting error: sum of squared return period gaps
    method: str = ""               # closed form / Nelder-Mead
    parameters: tuple = ()         # raw values returned by the fitting function (R fit[])
    message: str = ""              # why the fit failed

    @property
    def ok(self):
        return self.severity is not None

    @property
    def rounded_error(self):
        """Error as displayed by R: round(100 * error) / 100."""
        return round(100.0 * self.error) / 100.0 if self.ok else math.nan


# ------------------------------------------------------------------------------- R helpers
# Same floating point operations as the R functions they replace.

def _f(x):
    return np.float64(x)


def r_mean(values):
    """R mean(): sum / n, then one correction pass."""
    values = np.asarray(values, dtype=float)
    mean = np.add.accumulate(values)[-1] / len(values)
    return mean + np.add.accumulate(values - mean)[-1] / len(values)


def _plnorm(q, meanlog, sdlog):
    q = np.asarray(q, dtype=float)
    if not sdlog >= 0:
        return np.full(q.shape, np.nan)
    with np.errstate(all="ignore"):
        return np.where(q > 0, ndtr((np.log(np.where(q > 0, q, 1.0)) - meanlog) / sdlog), 0.0)


def _pweibull(q, shape, scale):
    q = np.asarray(q, dtype=float)
    if not (shape > 0 and scale > 0):
        return np.full(q.shape, np.nan)
    with np.errstate(all="ignore"):
        return np.where(q > 0, -np.expm1(-np.power(np.where(q > 0, q, 0.0) / scale, shape)), 0.0)


def _gpd_cdf(x, threshold, xi, sigma):
    """R get.cdf(GPareto): the formula, evaluated even outside the support."""
    with np.errstate(all="ignore"):
        if xi == 0:
            return 1.0 - np.exp(-(x - threshold) / sigma)
        return 1.0 - np.power(1.0 + xi * (x - threshold) / sigma, -1.0 / xi)


def _rtp_cdf(x, threshold, pml, alpha):
    """R get.cdf(RTPareto)."""
    out = []
    for value in np.atleast_1d(x):
        if value <= threshold:
            out.append(0.0)
        elif value < pml:
            out.append((1.0 - (threshold / value) ** alpha) / (1.0 - (threshold / pml) ** alpha))
        else:
            out.append(1.0)
    return np.array(out)


def _negbin_no_event_above(cdf_value, frequency):
    """R BN.OEP.Compute: sum over k = 0..200 of P(N = k) F^k (sequential sum, as R).

    For F = 1 (a loss at or beyond the PML of a Pareto RT) the exact value 1 is returned:
    R's sum of the probabilities gives 1 or 1 - 1e-16 depending on rounding, so its fit
    either stopped or returned rounding noise (the Poisson fit always stops).
    """
    if cdf_value == 1.0:
        return 1.0
    terms = nbinom.pmf(NEGBIN_TERMS, frequency.r, frequency.p) * np.power(cdf_value, NEGBIN_TERMS)
    return np.add.accumulate(terms)[-1]


class _Table:
    """R tab_OEP: the two scenario points of a LoB."""

    def __init__(self, scenario):
        self.return_periods = np.array([scenario.return_period_1, scenario.return_period_2], dtype=float)
        self.amounts = np.array([scenario.loss_1, scenario.loss_2], dtype=float)
        self.threshold = _f(scenario.threshold)
        self.pml = _f(scenario.pml)
        self.oep = 1.0 - 1.0 / self.return_periods
        self.target = 1.0 / (1.0 - self.oep)

    def error(self, inverse_fitted_rp):
        """Fitting error from the fitted annual exceedance probabilities (their inverse is the fitted RP)."""
        with np.errstate(all="ignore"):
            return self.error_from_ratio(1.0 / inverse_fitted_rp)

    def error_from_ratio(self, fitted_rp):
        """R resid: sum of the squared gaps between the fitted and the scenario return periods; a NaN
        gap counts 0 below RP 2 (R), else the error is infinite."""
        with np.errstate(all="ignore"):
            resid = 1.0 * (fitted_rp - self.target) ** 2
        resid = np.where((self.oep < 0.5) & np.isnan(resid), 0.0, resid)
        if np.any(np.isnan(resid)):
            return math.inf
        return float(np.add.accumulate(resid)[-1])


def _closed_form_possible(levels):
    """R: no NaN / Inf and no negative severity level."""
    return not (np.any(np.isnan(levels) | np.isinf(levels))) and not np.any(levels < 0)


def _needs_fallback(solution, check_all_negative=False):
    """R: NA, Inf, or a negative second parameter (both parameters for Weibull)."""
    values = np.asarray(solution, dtype=float)
    if np.any(np.isnan(values)) or np.any(np.isinf(values)):
        return True
    return bool(np.any(values < 0)) if check_all_negative else bool(values[1] < 0)


def _lognormal_closed_form(levels, amounts, threshold):
    """[meanlog, sdlog] putting the severity quantiles levels at amounts - threshold (two equations)."""
    a, u = amounts, threshold
    with np.errstate(all="ignore"):
        sigma = (np.log(a[0] - u) - np.log(a[1] - u)) / (ndtri(levels[0]) - ndtri(levels[1]))
        return [np.log(a[0] - u) - sigma * ndtri(levels[0]), sigma]


def _weibull_closed_form(levels, amounts, threshold):
    """[shape, scale] putting the severity quantiles levels at amounts - threshold (two equations)."""
    a, u = amounts, threshold
    with np.errstate(all="ignore"):
        shape = np.log(np.log(1.0 - levels[0]) / np.log(1.0 - levels[1])) * 1.0 / np.log((a[0] - u) / (a[1] - u))
        scale = (a[0] - u) / ((-np.log(1.0 - levels[0])) ** (1.0 / shape))
    return [shape, scale]


def _search_xi(mu, x1, p1, x2, p2):
    """R search_xi: Newton iterations on the GPD shape so that both quantiles match."""
    old = _f(0.5)
    with np.errstate(all="ignore"):
        target = np.log(_f(x1) - mu) - np.log(_f(x2) - mu)
        m1p1, m1p2 = 1.0 - _f(p1), 1.0 - _f(p2)
        lm1p1, lm1p2 = np.log(m1p1), np.log(m1p2)
        new, error, count = None, _f(2.0), 0
        while count < NEWTON_MAX_ITERATIONS:
            if math.isnan(error):
                raise FitError("Newton search of the GPD shape diverged (NaN)")   # R: while(NA) stops
            if not error > NEWTON_TOLERANCE:
                break
            count += 1
            l1, l2 = m1p1 ** -old, m1p2 ** -old
            l1m1, l2m1 = l1 - 1.0, l2 - 1.0
            objective = np.log(np.abs(l1m1)) - np.log(np.abs(l2m1)) - target
            derivative = l2 * lm1p2 / l2m1 - l1 * lm1p1 / l1m1
            new = old - objective / derivative
            error = np.abs(new - old)
            old = new
        return [new, new * (_f(x1) - mu) / (m1p1 ** -new - 1.0)]


def _optim(function, start):
    try:
        result = nelder_mead(function, start, abstol=ABSTOL)
    except OptimisationError as error:
        raise FitError(f"Nelder-Mead: {error}") from None
    return list(result.x)


# ------------------------------------------------------------------------------- Poisson

def fit_poisson_lognormal(table, frequency):
    """R fit.scenariosOEP.FPoisson.LogNormal. Returns ([meanlog, sdlog, error], method)."""
    lam = _f(frequency.mean)
    u, a = table.threshold, table.amounts
    with np.errstate(all="ignore"):
        levels = 1.0 + np.log(1.0 - 1.0 / table.return_periods) / lam

    def objective(p):
        if p[1] > 0:
            with np.errstate(all="ignore"):
                return table.error(1.0 - np.exp(-lam * (1.0 - _plnorm(a - u, p[0], p[1]))))
        return math.inf

    solution = [math.nan, math.nan]
    if _closed_form_possible(levels):
        solution = _lognormal_closed_form(levels, a, u)
    if _needs_fallback(solution):
        with np.errstate(all="ignore"):
            tmp = -1.0 + (1.0 + 2.0 * np.log((r_mean(a) - u) / lam)) ** 0.5
        solution = _optim(objective, [tmp, tmp])
        return solution[:2] + [objective(solution)], NELDER_MEAD
    return solution + [objective(solution)], CLOSED_FORM


def fit_poisson_weibull(table, frequency):
    """R fit.scenariosOEP.FPoisson.Weibull. Returns ([shape, scale, error], method)."""
    lam = _f(frequency.mean)
    u, a = table.threshold, table.amounts
    with np.errstate(all="ignore"):
        levels = 1.0 + np.log(1.0 - 1.0 / table.return_periods) / lam

    def error_function(p):
        if p[0] > 0 and p[1] > 0:
            with np.errstate(all="ignore"):
                return table.error(1.0 - np.exp(-lam * (1.0 - _pweibull(a - u, p[0], p[1]))))
        return 1e10

    def objective(p):   # p = (log scale, log shape)
        with np.errstate(all="ignore"):
            fitted = 1.0 / (1.0 - np.exp(-lam * np.exp(-(((a - u) / np.exp(p[0])) ** np.exp(p[1])))))
        return table.error_from_ratio(fitted)

    solution = [math.nan, math.nan]
    if _closed_form_possible(levels):
        solution = _weibull_closed_form(levels, a, u)
    if _needs_fallback(solution, check_all_negative=True):
        with np.errstate(all="ignore"):
            start = [np.log(-r_mean(a) / np.log(0.1)), 0.0]
        x = _optim(objective, start)
        error = objective(x)
        return [np.exp(x[1]), np.exp(x[0]), error], NELDER_MEAD
    return solution + [error_function(solution)], CLOSED_FORM


def fit_poisson_pareto_rt(table, frequency):
    """R fit.scenariosOEP.FPoisson.ParetoRT. Returns ([log alpha, error], method)."""
    lam = _f(frequency.mean)
    u, a, pml = table.threshold, table.amounts, table.pml

    def objective(p):
        alpha = np.exp(p[0])
        with np.errstate(all="ignore"):
            fitted = 1.0 / (1.0 - np.exp(-lam * (1.0 - (1.0 - (u / a) ** alpha) / (1.0 - (u / pml) ** alpha))))
        return table.error_from_ratio(fitted)

    x = _optim(objective, [0.0])
    return [x[0], objective(x)], NELDER_MEAD


def fit_poisson_gpd(table, frequency):
    """R fit.scenariosOEP.FPoisson.GPareto. Returns ([xi, sigma, error], method)."""
    lam = _f(frequency.mean)
    u, a = table.threshold, table.amounts
    with np.errstate(all="ignore"):
        levels = 1.0 + np.log(1.0 - 1.0 / table.return_periods) / lam

    def error_function(p):
        if p[1] > 0:
            with np.errstate(all="ignore"):
                cdf = 1.0 - (1.0 + p[0] * (a - u) / p[1]) ** (-1.0 / p[0])
                return table.error(1.0 - np.exp(lam * (cdf - 1.0)))
        return 1e10

    def objective(p):
        with np.errstate(all="ignore"):
            fitted = 1.0 / (1.0 - np.exp(-lam * (1.0 + p[0] * (a - u) / p[1]) ** (-1.0 / p[0])))
        return table.error_from_ratio(fitted)

    solution = [math.nan, math.nan]
    if _closed_form_possible(levels):
        solution = _search_xi(u, a[0], levels[0], a[1], levels[1])
    if _needs_fallback(solution):
        x = _optim(objective, [1.0, (r_mean(a) - u) / 10.0])
        return x[:2] + [objective(x)], NELDER_MEAD
    return solution + [error_function(solution)], CLOSED_FORM


# ------------------------------------------------------------------------------- Negative Binomial

def _negbin_levels(table, frequency):
    r, p = _f(frequency.r), _f(frequency.p)
    with np.errstate(all="ignore"):
        return (1.0 - p / (1.0 - 1.0 / table.return_periods) ** (1.0 / r)) / (1.0 - p)


def _negbin_error(table, frequency, cdf):
    """R fallback objective: fitted OEP from BN.OEP.Compute at each scenario amount."""
    no_event = np.array([_negbin_no_event_above(c, frequency) for c in cdf])
    with np.errstate(all="ignore"):
        return table.error_from_ratio(1.0 / (1.0 - no_event))


def _negbin_closed_error(table, frequency, cdf):
    r, p = _f(frequency.r), _f(frequency.p)
    with np.errstate(all="ignore"):
        return table.error(1.0 - (p / (1.0 - cdf * (1.0 - p))) ** r)


def fit_negbin_lognormal(table, frequency):
    """R fit.scenariosOEP.BinNeg.LogNormal. Returns ([meanlog, sdlog, error], method)."""
    u, a = table.threshold, table.amounts
    levels = _negbin_levels(table, frequency)

    def error_function(p):
        if p[1] > 0:
            return _negbin_closed_error(table, frequency, _plnorm(a - u, p[0], p[1]))
        return 1e10

    def objective(p):
        if p[1] > 1e-8:
            return _negbin_error(table, frequency, [_plnorm(x - u, p[0], p[1]) for x in a])
        return 1e10

    solution = [math.nan, math.nan]
    if _closed_form_possible(levels):
        solution = _lognormal_closed_form(levels, a, u)
    if _needs_fallback(solution):
        with np.errstate(all="ignore"):
            tmp = -1.0 + np.sqrt(1.0 + 2.0 * np.log((r_mean(a) - u) / _f(frequency.mean)))
        x = _optim(objective, [tmp, tmp])
        return x[:2] + [objective(x)], NELDER_MEAD
    return solution + [error_function(solution)], CLOSED_FORM


def fit_negbin_weibull(table, frequency):
    """R fit.scenariosOEP.BinNeg.Weibull. Returns ([shape, scale, error], method)."""
    u, a = table.threshold, table.amounts
    levels = _negbin_levels(table, frequency)

    def error_function(p):
        if p[0] > 0 and p[1] > 0:
            return _negbin_closed_error(table, frequency, _pweibull(a - u, p[0], p[1]))
        return 1e10

    def objective(p):
        if 1e-08 < p[0] < 1e3:
            return _negbin_error(table, frequency, [_pweibull(x - u, p[0], p[1]) for x in a])
        return math.inf

    solution = [math.nan, math.nan]
    if _closed_form_possible(levels):
        solution = _weibull_closed_form(levels, a, u)
    if _needs_fallback(solution, check_all_negative=True):
        with np.errstate(all="ignore"):
            x = _optim(objective, [1.0, -r_mean(a) / np.log(0.1)])
        return x[:2] + [objective(x)], NELDER_MEAD
    return solution + [error_function(solution)], CLOSED_FORM


def fit_negbin_pareto_rt(table, frequency):
    """R fit.scenariosOEP.BinNeg.ParetoRT. Returns ([log alpha, error], method)."""
    u, a, pml = table.threshold, table.amounts, table.pml

    def objective(p):
        with np.errstate(all="ignore"):
            alpha = np.exp(p[0])
        if 1e-08 < alpha < 100:
            with np.errstate(all="ignore"):
                return _negbin_error(table, frequency, [_rtp_cdf(x, u, pml, alpha)[0] for x in a])
        return math.inf

    x = _optim(objective, [0.0])
    return [x[0], objective(x)], NELDER_MEAD


def fit_negbin_gpd(table, frequency):
    """R fit.scenariosOEP.BinNeg.GPareto. Returns ([xi, sigma, error], method).

    The Nelder-Mead fallback starts from (log xi, sigma) = (-0.5, (mean(Loss) - u) / 10), not from
    R's 3-value vector (BUG-005).
    """
    u, a = table.threshold, table.amounts
    r, p = _f(frequency.r), _f(frequency.p)
    with np.errstate(all="ignore"):
        levels = (1.0 - p * (1.0 - 1.0 / table.return_periods) ** (-1.0 / r)) / (1.0 - p)

    def error_function(q):
        if q[1] > 0:
            with np.errstate(all="ignore"):
                cdf = 1.0 - (1.0 + q[0] * (a - u) / q[1]) ** (-1.0 / q[0])   # R FGPD
            return _negbin_closed_error(table, frequency, cdf)
        return 1e10

    def objective(q):
        with np.errstate(all="ignore"):
            xi = np.exp(q[0])
        if 1e-08 < xi < 100:
            return _negbin_error(table, frequency, [_gpd_cdf(x, u, xi, q[1]) for x in a])
        return 1e10

    solution = [math.nan, math.nan]
    if _closed_form_possible(levels):
        solution = _search_xi(u, a[0], levels[0], a[1], levels[1])
    if _needs_fallback(solution):
        x = _optim(objective, [-0.5, (r_mean(a) - u) / 10.0])
        error = objective(x)
        with np.errstate(all="ignore"):
            return [np.exp(x[0]), x[1], error], NELDER_MEAD
    return solution + [error_function(solution)], CLOSED_FORM


# ------------------------------------------------------------------------------- driver

FIT_FUNCTIONS = {
    POISSON: {
        SeverityLaw.LOGNORMAL: fit_poisson_lognormal,
        SeverityLaw.WEIBULL: fit_poisson_weibull,
        SeverityLaw.PARETO_RT: fit_poisson_pareto_rt,
        SeverityLaw.GPD: fit_poisson_gpd,
    },
    NEGATIVE_BINOMIAL: {
        SeverityLaw.LOGNORMAL: fit_negbin_lognormal,
        SeverityLaw.WEIBULL: fit_negbin_weibull,
        SeverityLaw.PARETO_RT: fit_negbin_pareto_rt,
        SeverityLaw.GPD: fit_negbin_gpd,
    },
}


def _build_severity(law, values, scenario):
    """Distribution object from the values returned by the fitting function (R new(...))."""
    if law is SeverityLaw.LOGNORMAL:
        return Lognormal(scenario.threshold, float(values[0]), float(values[1]))
    if law is SeverityLaw.WEIBULL:
        return Weibull(scenario.threshold, float(values[0]), float(values[1]))
    if law is SeverityLaw.PARETO_RT:
        return ParetoRightTruncated(scenario.threshold, scenario.pml, float(np.exp(values[0])))
    return GeneralizedPareto(scenario.threshold, float(values[0]), float(values[1]))


def fit_law(law, scenario, frequency):
    """Fit one law on the scenario of a LoB; never raises (a failed fit has ok = False)."""
    if law is SeverityLaw.PARETO_RT and scenario.loss_2 >= scenario.pml:
        return FitResult(law, message="Loss2 equals the PML: a Pareto Right Truncated puts no probability beyond "
                                      "its PML, so Loss2 cannot have a finite return period")
    table = _Table(scenario)
    try:
        values, method = FIT_FUNCTIONS[frequency.distribution][law](table, frequency)
    except FitError as error:
        return FitResult(law, message=str(error))
    values = tuple(float(v) for v in values)
    error = values[-1]
    try:
        severity = _build_severity(law, values, scenario)
    except ValueError as invalid:
        return FitResult(law, error=error, method=method, parameters=values,
                         message=f"the fitted parameters do not define a valid law ({invalid})")
    if not math.isfinite(error) and not reproduces_scenarios(frequency, severity, scenario):
        return FitResult(law, error=error, method=method, parameters=values,
                         message="the fitted law cannot reproduce the scenarios (infinite fitting error)")
    return FitResult(law, severity, error, method, values)


def scenario_losses(frequency, severity, scenario):
    """OEP losses of the fitted law at RP1 and RP2 (well conditioned, unlike the return periods
    of the losses when a bounded law ends just above Loss2)."""
    return tuple(float(v) for v in oep_loss(frequency, severity, [scenario.return_period_1, scenario.return_period_2]))


def reproduces_scenarios(frequency, severity, scenario, tolerance=SCENARIO_LOSS_TOLERANCE):
    """True when the OEP losses at RP1 and RP2 equal Loss1 and Loss2 within the tolerance."""
    losses = scenario_losses(frequency, severity, scenario)
    return all(abs(fitted - target) <= tolerance * target
               for fitted, target in zip(losses, (scenario.loss_1, scenario.loss_2)))


def fitted_return_periods(frequency, severity, losses):
    """Return periods of the losses on the OEP curve of the LoB: 1 / (1 - pgf(F(x)))."""
    no_event = frequency.pgf(severity.cdf(np.asarray(losses, dtype=float)))
    with np.errstate(divide="ignore"):
        return tuple(float(v) for v in 1.0 / (1.0 - np.atleast_1d(no_event)))
