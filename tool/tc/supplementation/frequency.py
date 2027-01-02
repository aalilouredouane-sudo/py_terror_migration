"""Frequency of the supplemented LoBs: the number of events with a property loss per year of the YELT.

R: supplementation/3 - fit_scenar_param.R (per RunID: the number of events with TOTAL_LOSS > 0 of each year of the
YELT, their mean and variance), 3 - fit_frequency.R (writeFrequency, fit.MME.nbinom), 3 - fit_scenar.R lines 22-31
(the frequency of a LoB, thinned by its miss factor). The model is a copy of the multiline tool
(multiline/frequency/laws.py), from its technical documentation (P_GMS_S6_M_F_CAT_Man_Made_Modelling), frequency
section:
  * Poisson when mean >= variance (the variance is then ignored), otherwise Negative
    Binomial calibrated by the method of moments: p = mean / variance,
    r = mean * p / (1 - p), so that P(N = k) = C(k + r - 1, k) p^r (1 - p)^k.
  * Per LoB, each event hits the LoB with probability 1 - miss factor (independent
    thinning). The thinned count stays Poisson / Negative Binomial with
      Poisson : lambda_LoB = (1 - mf) * lambda
      NegBin  : mean_LoB = (1 - mf) * mean,
                variance_LoB = (1 - mf) * (variance - (variance - mean) * mf)
"""

import math
from dataclasses import dataclass

import numpy as np

POISSON = "Poisson"
NEGATIVE_BINOMIAL = "Negative Binomial"


@dataclass(frozen=True)
class FrequencyModel:
    """Annual number of events: Poisson or Negative Binomial, with its mean and variance."""
    distribution: str
    mean: float
    variance: float

    @property
    def p(self):
        """Negative Binomial probability parameter (R dnbinom 'prob')."""
        return self.mean / self.variance

    @property
    def r(self):
        """Negative Binomial size parameter (R dnbinom 'size')."""
        p = self.p
        return self.mean * p / (1.0 - p)

    def probability_of_no_event(self):
        if self.distribution == POISSON:
            return math.exp(-self.mean)
        return self.p ** self.r

    def probability_of_at_least_one_event(self):
        return 1.0 - self.probability_of_no_event()

    def pgf(self, t):
        """Probability generating function E[t^N], vectorised (R get.fmgf).

        With F the severity cdf, pgf(F(x)) = P(no event above x in the year), so the
        annual exceedance probability of x (OEP) is 1 - pgf(F(x)).
        """
        t = np.asarray(t, dtype=float)
        if self.distribution == POISSON:
            result = np.exp(self.mean * (t - 1.0))
        else:
            result = (self.p / (1.0 - (1.0 - self.p) * t)) ** self.r
        return float(result) if result.ndim == 0 else result

    def inverse_pgf(self, y):
        """t such that pgf(t) = y, vectorised (R get.Inv.fmgf).

        Defined for y in [P(N = 0), 1]; a smaller y (return period below the smallest
        feasible one) gives a negative t, i.e. no severity quantile.
        """
        y = np.asarray(y, dtype=float)
        with np.errstate(divide="ignore", invalid="ignore"):
            if self.distribution == POISSON:
                result = 1.0 + np.log(y) / self.mean
            else:
                root = y ** (1.0 / self.r)
                result = (root - self.p) / ((1.0 - self.p) * root)
        return float(result) if result.ndim == 0 else result

    def parameters(self):
        """Parameters with the R slot names."""
        if self.distribution == POISSON:
            return {"mean": self.mean}
        return {"r": self.r, "p": self.p}

    def remetrica_parameters(self):
        """Parameters of the R "liability" export (Frequency.csv).

        R wrote no Variance for the Negative Binomial (get.var read a misspelt slot);
        it is written here.
        """
        if self.distribution == POISSON:
            return {"Mean": self.mean}
        return {"Mean": self.mean, "Variance": self.variance, "Param.NB.r": self.r, "Param.NB.p": self.p}


def yelt_counts(years, losses):
    """Number of events with a loss (> 0) of each year of a YELT, over the years of its rows (R keyby = YEAR: the
    years without event have their row No_Attacks)."""
    present, index = np.unique(np.asarray(years, dtype=np.int64), return_inverse=True)
    return np.bincount(index, weights=(np.asarray(losses, dtype=float) > 0).astype(float), minlength=len(present))


def r_mean(values):
    """R mean(): sum / n, then one correction pass."""
    values = np.asarray(values, dtype=float)
    mean = math.fsum(values) / len(values)
    return mean + math.fsum(values - mean) / len(values)


def r_var(values):
    """R var(): two-pass variance with n - 1."""
    values = np.asarray(values, dtype=float)
    deviations = values - r_mean(values)
    return math.fsum(deviations * deviations) / (len(values) - 1)


def yelt_frequency(years, losses):
    """FrequencyModel of a RunID: mean and variance of the yearly numbers of events with a loss (R
    fit_scenar_param.R), Poisson when mean >= variance."""
    counts = yelt_counts(years, losses)
    return peril_frequency(r_mean(counts), r_var(counts))


def peril_frequency(mean, variance):
    """Frequency model from the annual mean and variance (R: distribution Poisson when mean >= var)."""
    if mean >= variance:
        return FrequencyModel(POISSON, mean, mean)
    return FrequencyModel(NEGATIVE_BINOMIAL, mean, variance)


def thin(model, miss_factor):
    """Frequency of the events that hit a LoB with the given miss factor."""
    hit = 1.0 - miss_factor
    if model.distribution == POISSON:
        return FrequencyModel(POISSON, hit * model.mean, hit * model.mean)
    variance = hit * (model.variance - (model.variance - model.mean) * miss_factor)
    return FrequencyModel(NEGATIVE_BINOMIAL, hit * model.mean, variance)


def minimum_return_period(model):
    """Smallest return period a LoB scenario can have (OEP of the smallest loss).

    A loss at return period RP has an annual exceedance probability 1/RP, which can
    never exceed the probability of having at least one event in the year.
    """
    probability = model.probability_of_at_least_one_event()
    return math.inf if probability <= 0 else 1.0 / probability
