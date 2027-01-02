"""The yearly losses of a RunID and the downsizing to the 50,000 years of the catfiles, as R
(yelt/3 - report_downsizing.R lines 382-527):

    yearly losses   AEP: the sum of the losses of the events of each year; OEP: the largest (years without event:
                    0, every year of the YELT has a row)
    downsizing      the years sorted by AEP (ties in the order of the years: R keyby YEAR then setorder, stable);
                    one year kept every simulated years / 50,000, the last of each block: positions k * step,
                    k = 1..50,000 (R seq(0, n, by = n / 50000), position 0 giving no row); the catfiles keep
                    these years in their order (R sort)
    return period   (RETURN_PERIODS; with the supplementation SUPPLEMENTATION_RETURN_PERIODS, as R) the AEP of a
                    return period RP is the value at the position ceiling(n (1 - 1 / RP)) of the
                    sorted AEPs (R order(...)[ceiling(n * (1 - 1 / RP))])
    convergence     RunID_<run>_Final_YELT_Complete_simulation_downsizing_convergence.csv: AEP of each RP, mean
                    (PP_mean) and standard deviation (PP_sd) of the yearly losses, simulated and downsized (R);
                    the tool adds the STEC (AEP 200 - mean) of both (decision of 2026-12-31: the STEC of the
                    catfiles is computed on the 50,000 downsized years)

The number of simulated years is a multiple of 50,000 (CHK-PARAM-RANGE; R stops otherwise, YELT-21).
"""

import math

import numpy as np

from tc.common.csv_format import fwrite_number

CATFILE_YEARS = 50_000                                     # R catfile_target_size
RETURN_PERIODS = (2, 5, 10, 20, 25, 50, 100, 200, 500, 1000)   # R RP (yelt/3 - yelt_generation.R line 104)
# With the supplementation, supplementation/3 - random_loss_generator.R line 37 replaces the global RP of R before the
# downsizing: its return periods are those of the convergence file and of the figures (reproduced as R).
SUPPLEMENTATION_RETURN_PERIODS = (2, 3, 5, 7, 10, 11, 13, 14, 17, 20, 25, 33, 50, 100, 111, 125, 143, 167, 200, 250,
                                  333, 500, 1000, 2000, 10000)
STEC_RETURN_PERIOD = 200
CONVERGENCE_FILE = "RunID_{run}_Final_YELT_Complete_simulation_downsizing_convergence.csv"


def yearly_losses(years, totals, n_years):
    """(AEP, OEP) of the years 1..n_years: sum and largest of the totals of the events of each year."""
    years = np.asarray(years, dtype=np.int64)
    totals = np.asarray(totals, dtype=float)
    aep = np.bincount(years, weights=totals, minlength=n_years + 1)[1:]
    oep = np.zeros(n_years + 1)
    np.maximum.at(oep, years, totals)
    return aep, oep[1:]


def downsized_years(aep, target=CATFILE_YEARS):
    """The years kept (1-based, sorted): one every len(aep) / target in the years sorted by AEP (stable)."""
    n_years = len(aep)
    if n_years % target:
        raise ValueError(f"{n_years:,} simulated years are not a multiple of {target:,} (CHK-PARAM-RANGE)")
    step = n_years // target
    order = np.argsort(aep, kind="stable")
    return np.sort(order[step - 1::step] + 1)


def return_period_values(values, return_periods=RETURN_PERIODS):
    """The value of each return period: position ceiling(n (1 - 1 / RP)) of the sorted values."""
    ordered = np.sort(np.asarray(values, dtype=float), kind="stable")
    n_years = len(ordered)
    return [float(ordered[int(np.ceil(n_years * (1 - 1 / rp))) - 1]) for rp in return_periods]


def mean(values):
    """Mean of yearly losses, the sum exactly rounded (R's mean adds in long double)."""
    return math.fsum(values) / len(values)


def stec(values):
    """STEC of yearly losses: AEP of the 200-year return period minus the mean."""
    return return_period_values(values, (STEC_RETURN_PERIOD,))[0] - mean(values)


def convergence_csv(aep, kept, return_periods=RETURN_PERIODS):
    """The convergence file of a RunID (write.csv, quote = FALSE): R's rows, then the STEC of both."""
    downsized = aep[kept - 1]
    lines = ["RP,Gross_AEP,Gross_AEP_dwnzd"]
    for rp, full, small in zip(return_periods, return_period_values(aep, return_periods),
                               return_period_values(downsized, return_periods)):
        lines.append(f"{rp},{fwrite_number(full)},{fwrite_number(small)}")
    lines.append(f"PP_mean,{fwrite_number(mean(aep))},{fwrite_number(mean(downsized))}")
    lines.append(f"PP_sd,{fwrite_number(float(np.std(aep, ddof=1)))},"
                 f"{fwrite_number(float(np.std(downsized, ddof=1)))}")
    lines.append(f"STEC,{fwrite_number(stec(aep))},{fwrite_number(stec(downsized))}")
    return "\n".join(lines) + "\n"
