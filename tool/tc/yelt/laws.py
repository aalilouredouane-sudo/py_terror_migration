"""Laws of the hazard of a YELT run, as R: TNT charge of an event, number of events per year, correlation of the
numbers of events of the macro zones.

R equivalent:
    start/0 - inialization_variable.R lines 78-116 (p_sev, q_sev) and 178-189 (q_freq);
    yelt/3 - random_loss_generatorF.R lines 132-205 (reduce_correlation_matrix);
    yelt/3 - yelt_functions.R lines 47-84 (get_correlated_frequency, get_correlated_freq_sample), less the draws
    (tc.yelt.draws) and the frequency of one macro zone (q_freq).

TNT charge (kg) of a severity type (tc.inputs.hazard.Severity), a mixture of a uniform law of weight w1 and a
generalized Pareto law (GPD, evir 1.7.4) of weight w2, capped:

    p_sev(x)   w1 * punif(x, min, max)                      x <= mu
               w1 + w2 * (1 - (1 + xi (x - mu) / beta)^(-1/xi))   x > mu
               1                                            x >= cap
    q_sev(q)   qunif(q / w1, min, max)                      q <= w1
               min(mu + beta / xi ((1 - p)^(-xi) - 1), cap) with p = (q - w1) / w2, q > w1

As R: the uniform part is read up to mu, not up to its maximum (R tool: CHK-SEV-JOIN when they differ); xi = 0
gives NaN (R's evir formulas divide by xi). A severity without GPD part (w2 = 0) has no GPD term (R: w2 times the
GPD of the file, 0 when the file gives numbers).

Number of events of a macro zone in a year (tc.inputs.hazard.Frequency), quantile of q:

    var = 0          mean (R qnorm(q, mean, 0): -inf at q = 0, +inf at q = 1)
    mean >= var      Poisson of parameter mean
    mean < var       negative binomial, size mean^2 / (var (1 - mean / var)), probability mean / var

The quantiles are scipy's. R's differ only for q within 64 machine epsilons of a value of the distribution
function (R moves q down by 64 epsilons to be sure of the left continuity) or q above 1 - 2.2e-16 (R: infinity),
which a draw never meets in practice.

Correlation of the macro zones (FREQ_CORRELATION of the referentials in Terrorism, identity in Conflagration):
the countries fully correlated with an earlier one (correlation 1) are merged, the matrix of the others is
factorized (Cholesky, lower), the normals of the draws are correlated by it and turned into uniforms (normal
distribution function), and each merged country takes the uniforms of its country. As R, the matrix must be
symmetric, positive semi-definite (eigenvalues below -1e-8 refused, matrixcalc 1.0.3), and the rows of two fully
correlated countries equal; the Cholesky factor needs the merged matrix positive definite (R chol stops
otherwise).
"""

from dataclasses import dataclass

import numpy as np
from scipy import stats

PSD_TOLERANCE = 1e-8          # matrixcalc::is.positive.semi.definite: |eigenvalue| < 1e-8 counted as 0


# ---------------------------------------------------------------------------- TNT charge

def _punif(x, low, high):
    """R punif (lower tail): 1 at and above high, 0 at and below low, NaN if high < low."""
    if high < low or not (np.isfinite(low) and np.isfinite(high)):
        return np.full_like(x, np.nan)
    with np.errstate(invalid="ignore", divide="ignore"):
        inside = (x - low) / (high - low)
    return np.where(x >= high, 1.0, np.where(x <= low, 0.0, inside))


def _qunif(p, low, high):
    """R qunif: NaN for p outside [0, 1] (or NaN), low when high equals low."""
    if high < low or not (np.isfinite(low) and np.isfinite(high)):
        return np.full_like(p, np.nan)
    if high == low:
        return np.where((p >= 0) & (p <= 1), low, np.nan)
    return np.where((p >= 0) & (p <= 1), low + p * (high - low), np.nan)


def p_sev(x, severity):
    """Probability that the TNT charge of an event is at most x kg (R p_sev)."""
    x = np.asarray(x, dtype=float)
    result = x.copy()
    s = severity
    below, above, capped = x <= s.mu, x > s.mu, x >= s.cap
    result[below] = _punif(x[below], s.uniform_min, s.uniform_max) * s.uniform_weight
    if s.gpd_weight > 0:
        xi = np.float64(s.xi)                     # numpy division: xi = 0 gives inf and NaN as in R, no exception
        with np.errstate(invalid="ignore", divide="ignore", over="ignore"):
            gpd = 1 - (1 + (xi * (x[above] - s.mu)) / s.beta) ** (-1 / xi)
        result[above] = s.uniform_weight + gpd * s.gpd_weight
    else:
        result[above] = s.uniform_weight
    result[capped] = 1.0
    return result


def q_sev(q, severity):
    """TNT charge (kg) of the probability q (R q_sev), the inverse of p_sev."""
    q = np.asarray(q, dtype=float)
    result = q.copy()
    s = severity
    low, high = q <= s.uniform_weight, q > s.uniform_weight
    with np.errstate(invalid="ignore", divide="ignore"):
        result[low] = _qunif(q[low] / np.float64(s.uniform_weight), s.uniform_min, s.uniform_max)
    if high.any():
        p = (q[high] - s.uniform_weight) / np.float64(s.gpd_weight)
        xi = np.float64(s.xi)
        with np.errstate(invalid="ignore", divide="ignore", over="ignore"):
            gpd = s.mu + (s.beta / xi) * ((1 - p) ** (-xi) - 1)
        result[high] = np.minimum(gpd, s.cap)
    return result


# ---------------------------------------------------------------------------- number of events

def q_freq(q, frequency):
    """Number of events of the probability q in a year of the macro zone (R q_freq), as doubles."""
    q = np.asarray(q, dtype=float)
    mean, var = frequency.mean, frequency.var
    if var == 0:
        inside = np.where((q > 0) & (q < 1), float(mean), np.nan)
        return np.where(q == 0, -np.inf, np.where(q == 1, np.inf, inside))
    if mean >= var:
        values = stats.poisson.ppf(q, mean)
    else:
        values = stats.nbinom.ppf(q, mean ** 2 / (var * (1 - mean / var)), mean / var)
    return np.where(q == 0, 0.0, values)          # scipy: -1 at q = 0, R: 0


# ---------------------------------------------------------------------------- correlation of the macro zones

@dataclass(frozen=True)
class FrequencyCorrelation:
    """Correlation of the numbers of events of the countries, ready for the draws."""
    names: tuple            # every country, in the order of the matrix
    drawn: tuple            # indices (in names) of the countries drawn: the others are merged
    merged: tuple           # (index of the country, index of the merged country), in R's order
    cholesky: np.ndarray    # lower Cholesky factor of the matrix of the countries drawn

    def uniforms(self, normals):
        """Correlated uniforms, one column per country (R get_correlated_freq_sample and the merged countries of
        get_correlated_frequency): normals has one row per year and one column per country drawn."""
        normals = np.asarray(normals, dtype=float)
        drawn = stats.norm.cdf(normals @ self.cholesky.T)
        result = np.zeros((normals.shape[0], len(self.names)))
        result[:, list(self.drawn)] = drawn
        for country, merged in self.merged:
            result[:, merged] = result[:, country]
        return result


def frequency_correlation(matrix, names):
    """(FrequencyCorrelation or None, errors) of a correlation matrix of countries (R reduce_correlation_matrix
    then chol). The errors are those R stops on, in R's order, in plain words."""
    matrix = np.asarray(matrix, dtype=float)
    names = tuple(str(name) for name in names)
    n = len(names)
    if matrix.shape != (n, n):
        return None, [f"the correlation matrix is not square with one row and one column per country "
                      f"({n} countries, {matrix.shape[0]} x {matrix.shape[1] if matrix.ndim > 1 else 0})"]
    if np.isnan(matrix).any():
        return None, ["the correlation matrix has values that are not numbers"]
    errors = []
    if not np.array_equal(matrix, matrix.T):
        errors.append("the correlation matrix is not symmetrical")
    else:
        eigenvalues = np.linalg.eigvalsh(matrix)
        if (eigenvalues[np.abs(eigenvalues) >= PSD_TOLERANCE] < 0).any():
            errors.append("the correlation matrix is not positive semi definite i.e cannot be used as a correlation "
                          "matrix")
    drawn, merged = list(range(n)), []
    for j in range(1, n):
        for i in range(j):
            if matrix[i, j] == 1 and i in drawn and j in drawn:
                if not np.array_equal(matrix[i, :], matrix[:, j]):
                    errors.append(f"error from the correlation matrix: row {i + 1} should equal row {j + 1} as the "
                                  f"lobs are assumed to be 100% correlated")
                merged.append((i, j))
                drawn.remove(j)
    if errors:
        return None, errors
    reduced = matrix[np.ix_(drawn, drawn)]
    try:
        cholesky = np.linalg.cholesky(reduced)
    except np.linalg.LinAlgError:
        return None, ["the correlation matrix of the countries not fully correlated is not positive definite "
                      "(R chol stops)"]
    return FrequencyCorrelation(names, tuple(drawn), tuple(merged), cholesky), []


def simulated_correlation(uniforms):
    """Correlation of the normals behind the uniforms of the countries, to 3 decimals (R get_correlated_frequency:
    round(cor(qnorm(sample)), 3), written as MM_Frequency_simulated_correlation.csv)."""
    with np.errstate(invalid="ignore", divide="ignore"):
        correlation = np.corrcoef(stats.norm.ppf(uniforms), rowvar=False)
    return np.round(np.atleast_2d(correlation), 3)
