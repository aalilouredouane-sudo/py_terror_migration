"""AEP, OEP and STEC of a RunID, the figures of R's result report (yelt/3 - report_downsizing.R lines 1085-1182,
1329-1372, yelt/3 - report_downsizing_functions.R AEP_OEP_per_lob and AEP_OEP_per_lob_segment):

    yearly losses   for each year, AEP = sum of the losses of its events, OEP = the largest
    figures         mean of the AEP, standard deviation (n - 1), frequency of the years with a loss, AEP and OEP
                    of each return period (tc.downsizing.years.return_period_values), AEP 200, STEC = AEP 200 -
                    mean, on the 50,000 downsized years (as R: the years of the catfiles)
    levels          total        property (the LoBs of the ELTs), supplement (the LoBs of the supplementation:
                                 0 until phase 7, as R without supplementation) and complete, R's Summary_RunID
                    catfile_lob  each <Segment>_<LobSTEC>, R's "AEP at [lob x segment level]"
                    stec_lob     each LobSTEC, the sum of its catfile LoBs of every segment, R's "AEP at lob
                                 level" (R takes the columns by a text search: corrected, YELT-37)
    convergence     mean, AEP 200 and STEC of the first N simulated years (full size), N of R's grid capped at
                    the simulated years (yelt/3 - yelt_generation.R lines 101-102), R's YELT_Convergence

Files (details/downsizing, tc/yelt/run.py): RunID_<run>_AEP_OEP.csv, one row per level and name;
RunID_<run>_YELT_convergence.csv. The result workbook (phase 8) shows them.
"""

import math

import numpy as np

from tc.common.csv_format import fwrite_number, fwrite_text
from tc.downsizing.lobs import stec_lob_groups
from tc.downsizing.years import RETURN_PERIODS, STEC_RETURN_PERIOD, mean, return_period_values

TOTAL, CATFILE_LOB, STEC_LOB = "total", "catfile_lob", "stec_lob"
PROPERTY, SUPPLEMENT, COMPLETE = "property", "supplement", "complete"
FIGURES_FILE = "RunID_{run}_AEP_OEP.csv"
CONVERGENCE_TRIALS_FILE = "RunID_{run}_YELT_convergence.csv"
STATISTICS = ("mean", "sd", "non_zero_frequency", "aep_200", "stec")


def convergence_years(n_years):
    """R's N_trials: 1,000 to 9,000, 10,000 to 90,000, 100,000 to 900,000, 1,000,000 to 5,000,000 by 500,000,
    each at most the simulated years, without repeat."""
    grid = (list(range(1000, 10000, 1000)) + list(range(10000, 100000, 10000))
            + list(range(100000, 1000000, 100000)) + list(range(1000000, 5000001, 500000)))
    return list(dict.fromkeys(min(n, n_years) for n in grid))


def yearly_table(table, columns, n_years):
    """(AEP, OEP), arrays years x columns of the YELT table (YEAR 1..n_years; a year without event: 0)."""
    years = table["YEAR"].to_numpy(dtype=np.int64) - 1
    losses = table[columns].to_numpy(dtype=float)
    aep = np.zeros((n_years, len(columns)))
    oep = np.zeros((n_years, len(columns)))
    np.add.at(aep, years, losses)
    np.maximum.at(oep, years, losses)
    return aep, oep


def figures(aep, oep):
    """The figures of one yearly loss series."""
    aep_values = return_period_values(aep)
    series_mean = mean(aep)
    aep_200 = aep_values[RETURN_PERIODS.index(STEC_RETURN_PERIOD)]
    return {"mean": series_mean, "sd": float(np.std(aep, ddof=1)), "non_zero_frequency": float(np.mean(aep > 0)),
            "aep_200": aep_200, "stec": aep_200 - series_mean, "aep": aep_values, "oep": return_period_values(oep)}


def zero_figures():
    """The figures of a part without LoB (the supplement without supplementation, R: zeros)."""
    return {**{name: 0.0 for name in STATISTICS}, "aep": [0.0] * len(RETURN_PERIODS),
            "oep": [0.0] * len(RETURN_PERIODS)}


def run_figures(table, kept, mapping, n_years):
    """[(level, name, figures)] of a RunID on the downsized years. table: its YELT in catfile LoBs (with
    TOTAL_LOSS), kept: the years of the catfiles (tc.downsizing.years.downsized_years)."""
    lobs = mapping.catfile_lobs()
    aep, oep = yearly_table(table, lobs + ["TOTAL_LOSS"], n_years)
    aep, oep = aep[kept - 1], oep[kept - 1]
    complete = figures(aep[:, -1], oep[:, -1])
    results = [(TOTAL, PROPERTY, complete), (TOTAL, SUPPLEMENT, zero_figures()), (TOTAL, COMPLETE, complete)]
    results += [(CATFILE_LOB, lob, figures(aep[:, i], oep[:, i])) for i, lob in enumerate(lobs)]
    # the OEP of a STEC LoB is the largest event of the sum of its catfile LoBs: from the events, not the years
    for stec_lob, members in stec_lob_groups(mapping).items():
        summed = table[["YEAR"]].assign(_lob=table[members].to_numpy(dtype=float).sum(axis=1))
        lob_aep, lob_oep = yearly_table(summed, ["_lob"], n_years)
        results.append((STEC_LOB, stec_lob, figures(lob_aep[kept - 1, 0], lob_oep[kept - 1, 0])))
    return results


def figures_csv(results):
    """RunID_<run>_AEP_OEP.csv: level, name, the statistics, then AEP_<RP> and OEP_<RP>."""
    header = (["level", "name", *STATISTICS] + [f"AEP_{rp}" for rp in RETURN_PERIODS]
              + [f"OEP_{rp}" for rp in RETURN_PERIODS])
    lines = [",".join(header)]
    for level, name, values in results:
        numbers = [values[key] for key in STATISTICS] + values["aep"] + values["oep"]
        lines.append(",".join([level, fwrite_text(name)] + [fwrite_number(float(x)) for x in numbers]))
    return "\n".join(lines) + "\n"


def convergence(aep_full):
    """[(N, mean, AEP 200, STEC)] of the first N years of the full-size yearly losses, N of R's grid."""
    rows = []
    for n_years in convergence_years(len(aep_full)):
        head = aep_full[:n_years]
        aep_200 = return_period_values(head, (STEC_RETURN_PERIOD,))[0]
        head_mean = math.fsum(head) / n_years
        rows.append((n_years, head_mean, aep_200, aep_200 - head_mean))
    return rows


def convergence_trials_csv(rows):
    """RunID_<run>_YELT_convergence.csv: R's YELT_Convergence columns."""
    lines = ["N_simu,mean,AEP 200,STEC"]
    lines += [",".join([str(n)] + [fwrite_number(float(x)) for x in values]) for n, *values in rows]
    return "\n".join(lines) + "\n"
