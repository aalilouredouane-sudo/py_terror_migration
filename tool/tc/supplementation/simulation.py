"""Losses of the supplemented LoBs added to the YELT of a RunID, and their checks.

R: supplementation/3 - random_loss_generator.R (one loop per RunID), functions of yelt/3 - random_loss_generatorF.R:

    events          the events of the YELT with a property loss (TOTAL_LOSS > 0), in their order; the others (no
                    attack, attack without loss) get 0 for every supplemented LoB
    copula          the correlation matrix of the LoBs with a "Property" column added, correlated at the property
                    correlation of the parameters with every LoB (R corr_prop_oth); one standard normal per
                    event and column of the reduced matrix (R rnorm, a matrix filled column by column), multiplied
                    by the Cholesky factor, then its normal cdf (tc/supplementation/copula.py)
    property order  the rows of uniforms sorted by their Property column; the event of rank r of the property
                    losses (R rank, ties.method = "first": the first of equal losses first) takes the row r: the
                    largest property loss goes with the largest supplemented losses, as far as the correlation goes
    losses          for each LoB, its quantile of the uniform (the law of its calibration), capped by its PML
    miss factors    one more copula, the LoBs correlated at the miss factor correlation of the parameters (R
                    mf_correlation): the loss of a LoB is kept when its uniform is above its miss factor, else 0
    YELT            the events with a loss, then the others, ordered by year (stable: in a year, the events with a
                    loss first, in their order), the supplemented LoBs after the LoBs of the ELTs, TOTAL_LOSS the sum
                    of every LoB

R takes apart the rows with AREA "No_attacks" (the YELT writes "No_Attacks": none) and those of the attacks without
loss (every other row with TOTAL_LOSS 0), adds back the first then the second: the same order as here.

Checks of the simulated LoBs (R lines 136-242, files of tc/supplementation/outputs.py):
    curves          AEP and OEP of each supplemented LoB on the years of the YELT, R quantile type 4 at the return
                    periods 1 to 1,000 and 2,000 (R RP2)
    scenarios       for each LoB, the scenario losses (custom LoB: the losses of its law at RP 100 and 200) and
                    the simulated ones (OEP at the same return periods, linear between two integer return periods;
                    none above 1,000: R reads the row of the return period in its table of 1,001 rows), and at
                    RP 200 the loss of its law and the simulated one; in millions
    correlations    the correlations of the simulated normals of each copula (R empirical_correlation_matrix and
                    _mf, the reduced matrices; shown in the result workbook, phase 8)

Corrected R fault (decision to confirm, R tool KNOWN_ISSUES YELT-40): with a miss factor correlation of 1, R reduces
the matrix of the miss factors to one column and gives no uniform to the other LoBs: all their losses are 0. Here
every LoB takes the uniform of its group (as the severity copula of R does).
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.special import ndtr

from tc.supplementation.copula import copula_factor
from tc.supplementation.oep import oep_loss
from tc.yelt.simulation import ID_COLUMNS, TOTAL_COLUMN

PROPERTY = "Property"
CURVE_RETURN_PERIODS = np.r_[np.arange(1, 1001), 2000].astype(float)     # R RP2
CHECK_RETURN_PERIODS = (100.0, 200.0)                                     # R RP_tmp
CRITERION_RETURN_PERIOD = 200.0


@dataclass
class SupplementedRun:
    """The YELT of a RunID with its supplemented LoBs and the checks of the simulation."""
    table: pd.DataFrame            # the YELT (Clymene LoB columns) with the supplemented LoBs
    lobs: list                     # the supplemented LoBs, in the order of the correlation matrix
    aep: np.ndarray                # (CURVE_RETURN_PERIODS, LoBs)
    oep: np.ndarray
    scenarios: list                # rows of the scenario check (scenario_rows)
    correlation: np.ndarray        # matrix of the copula, LoBs and Property
    reduced_names: list            # columns of the reduced matrix
    empirical: np.ndarray          # correlation of the simulated normals (reduced matrix)
    miss_factor_correlation: np.ndarray
    reduced_miss_names: list
    empirical_miss: np.ndarray
    events: int                    # events with a property loss


def correlated_uniforms(correlation, rows, draws):
    """(uniforms (rows, columns of the matrix), normals (rows, reduced columns), copula factor): R
    get_correlated_sample on the reduced matrix, each column given the uniform of its group (R Adjustment v3)."""
    copula = copula_factor(correlation)
    normals = draws.normal((rows, copula.factor.shape[1])) @ copula.factor.T
    return ndtr(normals)[:, copula.columns], normals, copula


def _reduced_names(names, copula):
    return [names[int(np.flatnonzero(copula.columns == column)[0])] for column in range(copula.factor.shape[1])]


def _empirical(normals):
    if len(normals) < 2:
        return np.full((normals.shape[1], normals.shape[1]), np.nan)
    return np.atleast_2d(np.corrcoef(normals, rowvar=False))


def r_rank_first(values):
    """R rank(values, ties.method = "first") - 1: position of each value in the stable ascending order."""
    order = np.argsort(values, kind="stable")
    ranks = np.empty(len(values), dtype=np.int64)
    ranks[order] = np.arange(len(values))
    return ranks


def supplement_run(table, calibration, correlation, property_correlation, miss_factor_correlation, draws):
    """SupplementedRun of a RunID. table: its YELT (Clymene LoB columns and TOTAL_LOSS), calibration: its
    RunCalibration (every LoB with a severity), correlation: the matrix of the LoBs (order of calibration.lobs),
    draws: the source of the normals of the RunID (two matrices: severities, then miss factors)."""
    names = list(calibration.lobs)
    lobs = [calibration.lobs[name] for name in names]
    size = len(names)
    total = table[TOTAL_COLUMN].to_numpy(dtype=float)
    positive = total > 0
    events = int(positive.sum())

    with_property = np.ones((size + 1, size + 1))
    with_property[:size, :size] = correlation
    with_property[:size, size] = with_property[size, :size] = property_correlation
    uniforms, normals, copula = correlated_uniforms(with_property, events, draws)
    uniforms = uniforms[np.argsort(uniforms[:, size], kind="stable")]
    pml = np.array([lob.pml for lob in lobs])
    sorted_losses = np.column_stack([np.minimum(lob.severity.quantile(uniforms[:, index]), pml[index])
                                     for index, lob in enumerate(lobs)]) if events else np.zeros((0, size))
    losses = sorted_losses[r_rank_first(total[positive])]

    miss_correlation = np.full((size, size), float(miss_factor_correlation))
    np.fill_diagonal(miss_correlation, 1.0)
    miss_uniforms, miss_normals, miss_copula = correlated_uniforms(miss_correlation, events, draws)
    miss_factors = np.array([lob.miss_factor for lob in lobs])
    losses = losses * (miss_uniforms > miss_factors)

    property_columns = [column for column in table.columns if column != TOTAL_COLUMN]
    supplemented = pd.concat([table.loc[positive, property_columns].reset_index(drop=True),
                              pd.DataFrame(losses, columns=names)], axis=1)
    others = pd.concat([table.loc[~positive, property_columns].reset_index(drop=True),
                        pd.DataFrame(np.zeros((int((~positive).sum()), size)), columns=names)], axis=1)
    complete = pd.concat([supplemented, others], ignore_index=True)
    complete = complete.iloc[np.argsort(complete["YEAR"].to_numpy(), kind="stable")].reset_index(drop=True)
    loss_columns = [column for column in complete.columns if column not in ID_COLUMNS]
    complete[TOTAL_COLUMN] = complete[loss_columns].to_numpy(dtype=float).sum(axis=1)

    aep, oep = lob_curves(complete, names)
    return SupplementedRun(complete, names, aep, oep, scenario_rows(calibration, oep),
                           with_property, _reduced_names(names + [PROPERTY], copula), _empirical(normals),
                           miss_correlation, _reduced_names(names, miss_copula), _empirical(miss_normals), events)


def r_quantile_type4(sample, probabilities):
    """R quantile(x, probs, type = 4): linear interpolation of the empirical cdf (same steps as R; copy of the
    multiline tool)."""
    values = np.sort(np.asarray(sample, dtype=float))
    probabilities = np.asarray(probabilities, dtype=float)
    size = len(values)
    fuzz = 4 * np.finfo(float).eps
    position = probabilities * size
    j = np.floor(position + fuzz).astype(np.int64)
    h = position - j
    h[np.abs(h) < fuzz] = 0.0
    padded = np.r_[values[0], values[0], values, values[-1], values[-1]]
    low, high = padded[j + 1], padded[j + 2]      # R x[j + 2], x[j + 3] (1-based)
    result = low.copy()
    result[h == 1] = high[h == 1]
    other = (h > 0) & (h < 1) & (low != high)
    result[other] = ((1 - h) * low + h * high)[other]
    return result


def lob_curves(table, names):
    """(AEP, OEP), (CURVE_RETURN_PERIODS, LoBs): R get_AEP_OEP on the years of the YELT, then quantile type 4."""
    present, index = np.unique(table["YEAR"].to_numpy(dtype=np.int64), return_inverse=True)
    values = table[names].to_numpy(dtype=float)
    aep = np.zeros((len(present), len(names)))
    oep = np.zeros((len(present), len(names)))
    np.add.at(aep, index, values)
    np.maximum.at(oep, index, values)
    probabilities = 1.0 - 1.0 / CURVE_RETURN_PERIODS
    return (np.column_stack([r_quantile_type4(aep[:, i], probabilities) for i in range(len(names))]),
            np.column_stack([r_quantile_type4(oep[:, i], probabilities) for i in range(len(names))]))


def _simulated_at(oep_column, return_period):
    """R: the row of the return period in the table of CURVE_RETURN_PERIODS (row k = RP k up to 1,000, row 1,001
    = RP 2,000), linear between the rows around a non-integer return period; NaN beyond the last row."""
    def row(number):
        return oep_column[number - 1] if 1 <= number <= len(oep_column) else np.nan
    low, high = int(np.floor(return_period)), int(np.ceil(return_period))
    if low == high:
        return row(low)
    return (high - return_period) * row(low) + (return_period - low) * row(high)


def scenario_rows(calibration, oep):
    """R Scenarios_RP: for each LoB, RP1, its loss (scenario; custom LoB: its law at RP 100), the simulated one,
    RP2 (custom: 200), its loss, the simulated one, RP 200, the loss of the law at RP 200 and the simulated one;
    losses in millions."""
    rows = []
    for index, (name, lob) in enumerate(calibration.lobs.items()):
        theory = oep_loss(lob.frequency, lob.severity, CHECK_RETURN_PERIODS, lob.pml)
        if lob.custom:
            points = ((CHECK_RETURN_PERIODS[0], theory[0]), (CHECK_RETURN_PERIODS[1], theory[1]))
        else:
            points = ((lob.scenario.return_period_1, lob.scenario.loss_1),
                      (lob.scenario.return_period_2, lob.scenario.loss_2))
        row = {"LoB": name}
        for number, (return_period, loss) in enumerate(points, start=1):
            row[f"RP{number}"] = return_period
            row[f"Loss_RP{number}"] = loss / 1e6
            row[f"Mod_Loss_RP{number}"] = _simulated_at(oep[:, index], return_period) / 1e6
        row["RP_Criterion"] = CRITERION_RETURN_PERIOD
        row["Loss_RP_Criterion"] = theory[1] / 1e6
        row["Mod_Loss_RP_Criterion"] = _simulated_at(oep[:, index], CRITERION_RETURN_PERIOD) / 1e6
        rows.append(row)
    return rows
