"""Files of the supplementation of a RunID, in details/supplementation/RunID_<run>/, with R's names and format.

R writes them in Outputs/1.Frequency/Supp_Central, Outputs/2.Severity/Supp_Central (overwritten by each RunID and, for
the files without LoB name, by each LoB) and Outputs/3.Reporting/Supp_Central/<run> - Supp procedure:

    Frequency.csv                   frequency of the events with a loss of the YELT (R write.distr "liability":
                                    Distribution, Mean; Negative Binomial: Mean, Variance, Param.NB.r, Param.NB.p)
    Severity_<LoB>.csv              the law of each LoB (R write.distr "liability": the ReMetrica parameters);
                                    custom LoB: Distribution, filename and its table Severity_<LoB>_table.csv
                                    (R: "Custom Distribution-<date and time>.csv" with its absolute path, shared by
                                    the custom LoBs written in the same second, multiline BUG-008: corrected)
    fitting_errors_<LoB>.csv        fitted LoB: each law, its fitting error (rounded to 0.01) and its share of losses
                                    above the PML, sorted by error (R write.csv of a text matrix: every cell quoted)
    lob_freq_info_<LoB>.csv         fitted LoB: the frequency of the YELT and the one of the LoB
    Ren<YY>_<entity>_<entity>_<TE|CF>_<currency>_<entity>_Suppl_AEP_by_LoBs.csv, _Suppl_OEP_by_LoBs.csv
                                    AEP and OEP of each supplemented LoB at the return periods 1 to 1,000 and 2,000
    ..._Suppl_OEP_conv_checks.csv   scenario and simulated losses of each LoB (R Scenarios_RP, in millions)
    correlation_matrix.csv, empirical_correlation.csv, empirical_correlation_miss_factors.csv
                                    the matrix of the copula (LoBs and Property) and the correlations of the
                                    simulated normals of the two copulas (R: sheet Multiline_detail of the result
                                    workbook, phase 8)

Not written (R's pictures and copies): Scenarios*.jpeg, fitted_models*.jpeg, AEP_OEP_plot.png, option_choices*.csv
(the names of the four laws), fitting_errors.csv and lob_freq_info.csv (copies of the last LoB), the copy of
Outputs in Supp/Supp_Central/<run> - Supp procedure.

Numbers as R writes them (15 significant digits, scipen 20: tc.common.csv_format.fwrite_number); a missing number
NA (write.csv), NaN in the text matrices (as.character). R quotes the return periods of the scenario check when a
custom LoB is present (a text column): here always numbers.
"""

import math

import numpy as np

from tc.common.csv_format import fwrite_number
from tc.supplementation.fitting import _gpd_cdf, _plnorm, _pweibull, _rtp_cdf
from tc.supplementation.frequency import POISSON
from tc.supplementation.laws import SeverityLaw
from tc.supplementation.simulation import CURVE_RETURN_PERIODS

PERIL_CODES = {"Terrorism": "TE", "Conflagration": "CF"}
TARGET_YEAR = "YY"           # R I.Main$Target.year (supplementation/3 - generalfunctions.R line 88)
R_LAW_LABELS = {SeverityLaw.LOGNORMAL: "Lognormale", SeverityLaw.WEIBULL: "Weibull",
                SeverityLaw.GPD: "Generalized Pareto", SeverityLaw.PARETO_RT: "Pareto Right Truncated"}
R_FREQUENCY_LABELS = {POISSON: "Poisson"}          # R: "NB" for the Negative Binomial
CONV_CHECK_COLUMNS = ("LoB", "RP1", "Loss_RP1", "Mod_Loss_RP1", "RP2", "Loss_RP2", "Mod_Loss_RP2", "RP_Criterion",
                      "Loss_RP_Criterion", "Mod_Loss_RP_Criterion")


def number(value):
    """A number of write.csv / write.table: 15 significant digits, missing as NA."""
    return "NA" if value is None or (isinstance(value, float) and math.isnan(value)) else fwrite_number(float(value))


def text_number(value):
    """A number turned into text by R (as.character): NaN for a missing number."""
    return "NaN" if value is None or math.isnan(value) else fwrite_number(float(value))


def quoted(text):
    return '"' + str(text).replace('"', '""') + '"'


def lines(rows):
    return "\n".join(",".join(row) for row in rows) + "\n"


def file_prefix(entity, peril, currency):
    """R paste("Ren<year>", entity, subentity, peril code, currency, zone, sep = "_") (I.Main of
    supplementation/3 - generalfunctions.R: subentity and zone are the entity)."""
    return f"Ren{TARGET_YEAR}_{entity}_{entity}_{PERIL_CODES[peril]}_{currency}_{entity}"


def frequency_csv(frequency):
    """R write.distr(Freq, type = "liability"): without the Variance of the negative binomial the multiline tool
    adds (R's get.var reads a misspelt slot)."""
    name = "Poisson" if frequency.distribution == POISSON else "Negative Binomial"
    parameters = {key: value for key, value in frequency.remetrica_parameters().items() if key != "Variance"}
    return lines([["Distribution", *parameters], [name, *[number(v) for v in parameters.values()]]])


def severity_csv(lob):
    """R write.distr(Sev, type = "liability"); custom LoB: (file, table file)."""
    severity = lob.severity
    if lob.custom:
        table = f"Severity_{lob.name}_table.csv"
        return (lines([["Distribution", "filename"], [severity.remetrica_name, table]]),
                lines([[number(p), number(loss)] for p, loss in zip(severity.percentiles, severity.losses)]))
    parameters = severity.remetrica_parameters()
    return lines([["Distribution", *parameters], [severity.remetrica_name, *[number(v) for v in parameters.values()]]]), None


def share_above_pml(law, fit, pml):
    """1 - cdf(PML) of a fitted law with R's cdf formulas (get.cdf of the DistributionS4 package): NaN where R
    gives NaN (GPD beyond its upper bound)."""
    severity = fit.severity
    with np.errstate(all="ignore"):
        if law is SeverityLaw.LOGNORMAL:
            cdf = _plnorm(np.array([pml - severity.threshold]), severity.meanlog, severity.sdlog)[0]
        elif law is SeverityLaw.WEIBULL:
            cdf = _pweibull(np.array([pml - severity.threshold]), severity.shape, severity.scale)[0]
        elif law is SeverityLaw.GPD:
            cdf = float(_gpd_cdf(np.float64(pml), severity.threshold, severity.xi, severity.sigma))
        else:
            cdf = _rtp_cdf(pml, severity.threshold, severity.pml, severity.alpha)[0]
    return 1.0 - float(cdf)


def fitting_errors_csv(lob, frequency_distribution):
    """R fitting_errors_<LoB>.csv: model, fitting error, share of losses above the PML, sorted by error (stable,
    failed fits last)."""
    prefix = R_FREQUENCY_LABELS.get(frequency_distribution, "NB")
    rows = []
    for index, (law, fit) in enumerate(lob.fits.items(), start=1):
        model = f"{index}) {prefix} - {R_LAW_LABELS[law]}"
        if fit.ok:
            rows.append((fit.rounded_error, [model, text_number(fit.rounded_error),
                                             text_number(share_above_pml(law, fit, lob.pml))]))
        else:
            rows.append((math.inf, [model, "Error", "Error"]))
    rows.sort(key=lambda row: (math.isnan(row[0]), row[0]))
    return lines([[quoted(c) for c in ("model", "fitting error", "Share of losses above PML")]]
                 + [[quoted(cell) for cell in row] for _, row in rows])


def lob_freq_info_csv(base, lob_frequency):
    """R lob_freq_info_<LoB>.csv: the frequency of the YELT (Basis) and the one of the LoB."""
    if base.distribution == POISSON:
        header = ("Basis or LoB", "Frequency distrib", "Frequency mean")
        rows = [("Basis", base.distribution, text_number(base.mean)),
                ("LoB", base.distribution, text_number(lob_frequency.mean))]
    else:
        header = ("Basis or LoB", "Frequency distrib", "Frequency mean", "Frequency var", "r", "p")
        rows = [(name, base.distribution, text_number(f.mean), text_number(f.variance), text_number(f.r),
                 text_number(f.p)) for name, f in (("Basis", base), ("LoB", lob_frequency))]
    return lines([[quoted(c) for c in header]] + [[quoted(c) for c in row] for row in rows])


def curves_csv(lobs, values):
    """R Suppl_AEP_by_LoBs.csv / Suppl_OEP_by_LoBs.csv: RP, then one column per LoB."""
    return lines([[quoted("RP"), *[quoted(lob) for lob in lobs]]]
                 + [[number(rp), *[number(v) for v in row]] for rp, row in zip(CURVE_RETURN_PERIODS, values)])


def conv_checks_csv(rows):
    """R Suppl_OEP_conv_checks.csv (Scenarios_RP)."""
    return lines([[quoted(c) for c in CONV_CHECK_COLUMNS]]
                 + [[quoted(row["LoB"]), *[number(row[c]) for c in CONV_CHECK_COLUMNS[1:]]] for row in rows])


def matrix_csv(names, matrix):
    """A correlation matrix as write.csv writes it: names quoted in the first line and column."""
    return lines([['""', *[quoted(name) for name in names]]]
                 + [[quoted(name), *[number(v) for v in row]] for name, row in zip(names, matrix)])


def write_run_files(folder, calibration, supplemented, *, entity, peril, currency):
    """Write the files of a RunID (see the module docstring); returns the names written."""
    folder.mkdir(parents=True, exist_ok=True)
    files = {"Frequency.csv": frequency_csv(calibration.frequency)}
    for lob in calibration.lobs.values():
        severity, table = severity_csv(lob)
        files[f"Severity_{lob.name}.csv"] = severity
        if table is not None:
            files[f"Severity_{lob.name}_table.csv"] = table
        if not lob.custom:
            files[f"fitting_errors_{lob.name}.csv"] = fitting_errors_csv(lob, calibration.frequency.distribution)
            files[f"lob_freq_info_{lob.name}.csv"] = lob_freq_info_csv(calibration.frequency, lob.frequency)
    prefix = file_prefix(entity, peril, currency)
    files[f"{prefix}_Suppl_OEP_conv_checks.csv"] = conv_checks_csv(supplemented.scenarios)
    files[f"{prefix}_Suppl_AEP_by_LoBs.csv"] = curves_csv(supplemented.lobs, supplemented.aep)
    files[f"{prefix}_Suppl_OEP_by_LoBs.csv"] = curves_csv(supplemented.lobs, supplemented.oep)
    files["correlation_matrix.csv"] = matrix_csv(supplemented.lobs + ["Property"], supplemented.correlation)
    files["empirical_correlation.csv"] = matrix_csv(supplemented.reduced_names, supplemented.empirical)
    files["empirical_correlation_miss_factors.csv"] = matrix_csv(supplemented.reduced_miss_names,
                                                                  supplemented.empirical_miss)
    for name, content in files.items():
        (folder / name).write_text(content, encoding="utf-8")
    return list(files)
