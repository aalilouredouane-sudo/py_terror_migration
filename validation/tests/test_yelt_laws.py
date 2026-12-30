"""Laws of the hazard of a YELT run (tc/yelt/laws.py) and source of the draws (tc/yelt/draws.py): checked against
R 3.5.2 on the lines of the R tool (dump_r_laws.R) and against properties that do not depend on R."""

import subprocess
import tempfile
from pathlib import Path

import numpy as np
import polars as pl

from paths import PARITY_DIR, R_TEST_INPUTS, R_TOOL_DIR, r_environment, rscript
from tc.common.issues import IssueLog
from tc.inputs.hazard import read_frequency, read_severity
from tc.yelt.draws import GivenDraws, NumpyDraws
from tc.yelt.laws import frequency_correlation, p_sev, q_freq, q_sev, simulated_correlation
from tests.evidence import TraceableTestCase
from tests.test_import import read_r_frame, r_numbers

SEED = 20261230
LAW_TOLERANCE = 1e-12        # relative: R's x^y is computed in long double (powl), numpy's in double


def cdf(count, frequency):
    """Distribution function of the number of events at count (scipy)."""
    from scipy import stats
    if frequency.mean >= frequency.var:
        return stats.poisson.cdf(count, frequency.mean)
    return stats.nbinom.cdf(count, frequency.mean ** 2 / (frequency.var * (1 - frequency.mean / frequency.var)),
                            frequency.mean / frequency.var)

# Severity files of the R test inputs (each content once) and synthetic ones for the edges of the formulas.
R_SEVERITIES = ("terrorism/hazard_FAKE/MM_FAKE_Severity_Terror.csv",
                "conflagration_gas_leak/hazard_FAKE/MM_FAKE_Severity_GasLeak.csv",
                "conflagration_industrial/hazard_FAKE/MM_FAKE_Severity_Industrial.csv",
                "cases/hazard_te_cap_above_elt/hazard/MM_FAKE_Severity_Terror.csv",
                "cases/hazard_te_gpd_only/hazard/MM_FAKE_Severity_Terror.csv",
                "cases/hazard_te_uniform_only/hazard/MM_FAKE_Severity_Terror.csv",
                "cases/hazard_te_two_sevtypes/hazard/MM_FAKE_Severity_TerrorSmall.csv")
SEVERITY_HEADER = '"","sev_param1","sev_param2","sev_param3","size","b1"\n'
SYNTHETIC_SEVERITIES = {
    # bounded GPD (xi < 0): above mu + beta / |xi| = 750 kg the GPD formula gives NaN, as in R
    "xi_negative": '"1",0,250,NA,0.7,NA\n"2",-0.2,250,100,0.3,20001\n',
    # xi = 0: R's formulas divide by xi (NaN charges)
    "xi_zero": '"1",0,250,NA,0.7,NA\n"2",0,250,150,0.3,20001\n',
    # the uniform part goes beyond mu (CHK-SEV-JOIN): R reads it up to mu for p_sev
    "uniform_beyond_mu": '"1",10,400,NA,0.6,NA\n"2",0.5,250,80,0.4,5000\n',
    # uniform part of a single value
    "uniform_point": '"1",50,50,NA,0.5,NA\n"2",1.2,50,30,0.5,100000\n',
    # heavy tail, cap far away
    "heavy_tail": '"1",0,1000,NA,0.9,NA\n"2",1.5,1000,500,0.1,1e7\n',
}
FREQUENCIES = {
    "poisson_terror": (0.09, 0.09), "poisson_gas": (4.0, 4.0), "poisson_one": (1.0, 1.0),
    "poisson_industrial": (0.1, 0.1), "poisson_large": (60.0, 30.0), "poisson_tiny": (1e-6, 1e-6),
    "negbin_terror": (0.09, 0.1027), "negbin_high": (2.0, 3.0), "negbin_fra": (0.2, 0.25),
    "negbin_wide": (10.0, 100.0), "fixed": (3.0, 0.0),
}
COUNTRIES = ("CHE", "FRA", "DEU", "ITA")
CORRELATIONS = {
    # name: (matrix, countries, years)
    "identity": (np.eye(3), COUNTRIES[:3], 400),
    "correlated": (np.array([[1, 0.3, 0.5], [0.3, 1, 0.2], [0.5, 0.2, 1]]), COUNTRIES[:3], 400),
    "single": (np.eye(1), COUNTRIES[:1], 300),
    "one_pair_merged": (np.array([[1, 1, 0.3, 0.2], [1, 1, 0.3, 0.2], [0.3, 0.3, 1, 0.4], [0.2, 0.2, 0.4, 1]]),
                        COUNTRIES, 300),
    "three_merged": (np.array([[1, 0.2, 0.2, 0.2], [0.2, 1, 1, 1], [0.2, 1, 1, 1], [0.2, 1, 1, 1]]), COUNTRIES, 300),
    "not_symmetric": (np.array([[1, 0.3, 0.5], [0.31, 1, 0.2], [0.5, 0.2, 1]]), COUNTRIES[:3], 10),
    "not_positive": (np.array([[1, 0.9, -0.9], [0.9, 1, 0.9], [-0.9, 0.9, 1]]), COUNTRIES[:3], 10),
    "merged_rows_differ": (np.array([[1, 1, 0.3], [1, 1, 0.35], [0.3, 0.35, 1]]), COUNTRIES[:3], 10),
    # positive semi-definite but singular without full correlation: the third country is the sum of the others
    "singular": (np.array([[1, 0, 2 ** -0.5], [0, 1, 2 ** -0.5], [2 ** -0.5, 2 ** -0.5, 1]]), COUNTRIES[:3], 10),
}


def _hex(values):
    return [float(v).hex() for v in np.asarray(values, dtype=float)]


def _relative_gap(actual, wanted):
    """Largest relative gap between two arrays, NaN where both are NaN and infinities where both are equal
    counted as no gap; inf when NaN in one only or infinities differ."""
    actual, wanted = np.asarray(actual, dtype=float), np.asarray(wanted, dtype=float)
    same = (actual == wanted) | (np.isnan(actual) & np.isnan(wanted))
    if (~same & (np.isnan(actual) | np.isnan(wanted) | np.isinf(actual) | np.isinf(wanted))).any():
        return np.inf
    gap = np.abs(actual - wanted)[~same]
    scale = np.maximum(np.abs(actual), np.abs(wanted))[~same]
    return float(np.max(gap / scale)) if gap.size else 0.0


def severity_points(severity, rng):
    """x (kg) around every edge of the law, on a wide logarithmic range and at random."""
    edges = [severity.uniform_min, severity.uniform_max, severity.mu, severity.cap, 0.0, 250.0, 750.0]
    edges = [e for e in edges if np.isfinite(e)]
    near = [np.nextafter(e, direction) for e in edges for direction in (-np.inf, np.inf)]
    return np.concatenate([[-5.0, 1e-300], edges, near, np.logspace(-3, 8, 3000),
                           rng.uniform(0, 2 * max(edges), 2000)])


def probability_points(severity, rng):
    """q on [0, 1]: the weight of the uniform part and its neighbours, the ends, near 1, at random."""
    w = severity.uniform_weight
    edges = [0.0, 1.0, w, np.nextafter(w, 0), np.nextafter(w, 1), 0.5, 1 - 2 ** -53, 1 - 2 ** -52]
    near_one = 1 - np.logspace(-15, -1, 200)
    return np.clip(np.concatenate([edges, near_one, rng.uniform(0, 1, 5000)]), 0, 1)


def frequency_points(frequency, rng):
    """q on [0, 1]: random, near 0 and 1, and on the values of the distribution function and their neighbours."""
    from scipy import stats
    counts = np.arange(0, 200)
    if frequency.var == 0:
        cdf = np.array([0.5])
    elif frequency.mean >= frequency.var:
        cdf = stats.poisson.cdf(counts, frequency.mean)
    else:
        cdf = stats.nbinom.cdf(counts, frequency.mean ** 2 / (frequency.var * (1 - frequency.mean / frequency.var)),
                               frequency.mean / frequency.var)
    cdf = cdf[cdf < 1 - 1e-12]
    near = np.concatenate([cdf, np.nextafter(cdf, 0) * (1 - 1e-12), cdf * (1 + 1e-9), 1 - np.logspace(-13, -1, 100)])
    return np.concatenate([[0.0, 1.0, 1e-300, 0.5], rng.uniform(0, 1, 5000)]), np.clip(near, 0, 1)


class LawsTest(TraceableTestCase):

    def setUp(self):
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()
        super().tearDown()

    def severity_files(self):
        files = {f"r_{index}": R_TEST_INPUTS / path for index, path in enumerate(R_SEVERITIES, start=1)}
        for name, rows in SYNTHETIC_SEVERITIES.items():
            path = self.root / "severities" / f"MM_FAKE_Severity_{name}.csv"
            path.parent.mkdir(exist_ok=True)
            path.write_text(SEVERITY_HEADER + rows, encoding="utf-8")
            files[name] = path
        return files

    def frequency_files(self):
        files = {}
        for name, (mean, var) in FREQUENCIES.items():
            path = self.root / "frequencies" / f"MM_FAKE_Frequency_{name}.csv"
            path.parent.mkdir(exist_ok=True)
            path.write_text(f'"","mean","var"\n"1",{mean!r},{var!r}\n', encoding="utf-8")
            files[name] = path
        return files

    def test_laws_like_r(self):
        """[YLT-001] TNT charge, number of events and correlation of the macro zones follow R's laws

        Purpose: every event of the YELT takes its TNT charge from q_sev (above the floor given by p_sev), every
            year its number of events from q_freq of correlated uniforms; a law apart from R's moves every loss
            of the YELT, which no statistical test would see when the gap is small.
        Source: start/0 - inialization_variable.R lines 78-116 (p_sev, q_sev; evir 1.7.4) and 178-189 (q_freq),
            yelt/3 - random_loss_generatorF.R lines 132-205 (reduce_correlation_matrix; matrixcalc 1.0.3),
            yelt/3 - yelt_functions.R lines 47-84 (get_correlated_frequency with the normals given), evaluated by
            dump_r_laws.R (R 3.5.2); tc.yelt.laws on the same doubles. Inputs: the 7 severity files of the R
            test inputs and 5 synthetic ones (xi < 0, xi = 0, uniform beyond mu, uniform of one value, heavy
            tail), about 5,000 x and 5,200 q each, edges and their neighbouring doubles; 11 frequencies
            (Poisson, negative binomial, fixed), 5,300 q each and the values of the distribution function; 9
            correlation matrices (identity, correlated, one country, fully correlated countries merged, 4
            refused by R) with 300 to 400 years of given normals.
        Expected: p_sev and q_sev within relative 1e-12 of R (NaN where R's are); q_freq equal to R's on every
            random q, on the values of the distribution function equal but where R moves q down by 64 machine
            epsilons (counted); the same matrices refused; the uniforms of every country within 1e-12, the
            numbers of events equal, the simulated correlation (3 decimals) equal. Independent of R:
            q_sev(p_sev(x)) = x on the continuous parts; p_sev not decreasing, 1 at the cap; the mean of
            q_freq over 10^6 regular q within 0.1 % of the mean; the uniforms correlated as the matrix (within
            0.01 on 200,000 years); numpy draws reproducible from the seed; the normals given filled column by
            column as R's matrix().
        """
        if rscript() is None:
            self.skipTest("Rscript of R 3.5.2 not found (set TC_RSCRIPT)")
        rng = np.random.default_rng(SEED)
        in_dir, out_dir = self.root / "in", self.root / "out"
        in_dir.mkdir()
        log = IssueLog()

        severities = {case: read_severity(path, log) for case, path in self.severity_files().items()}
        self.check_equal("severity files read", [case for case, s in severities.items() if s is None], [])
        sev_x = {case: severity_points(s, rng) for case, s in severities.items()}
        sev_q = {case: probability_points(s, rng) for case, s in severities.items()}
        pl.DataFrame({"case": list(severities), "file": [str(s.file) for s in severities.values()]}).write_csv(
            in_dir / "severities.csv")
        for name, points, column in (("sev_x.csv", sev_x, "x"), ("sev_q.csv", sev_q, "q")):
            pl.DataFrame({"case": [c for c, v in points.items() for _ in v],
                          column: [h for v in points.values() for h in _hex(v)]}).write_csv(in_dir / name)

        frequencies = {case: read_frequency(path, log) for case, path in self.frequency_files().items()}
        freq_points = {case: frequency_points(f, rng) for case, f in frequencies.items()}
        pl.DataFrame({"case": list(frequencies), "file": [str(f.file) for f in frequencies.values()]}).write_csv(
            in_dir / "frequencies.csv")
        all_q = {case: np.concatenate(points) for case, points in freq_points.items()}
        pl.DataFrame({"case": [c for c, v in all_q.items() for _ in v],
                      "q": [h for v in all_q.values() for h in _hex(v)]}).write_csv(in_dir / "freq_q.csv")

        normals = {}
        rows = []
        for case, (matrix, names, years) in CORRELATIONS.items():
            path = self.root / "correlations" / f"{case}.csv"
            path.parent.mkdir(exist_ok=True)
            lines = ["," + ",".join(names)] + [name + "," + ",".join(repr(float(v)) for v in row)
                                               for name, row in zip(names, matrix)]
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            # countries drawn by R: those not fully correlated with an earlier one (independent of the tool)
            drawn = sum(1 for j in range(len(names)) if not any(matrix[i, j] == 1 for i in range(j)))
            normals[case] = rng.standard_normal(years * drawn)
            rows.append((case, str(path), str(years), "negbin_terror" if case != "identity" else "poisson_gas"))
        pl.DataFrame(rows, schema=["case", "file", "years", "frequency"], orient="row").write_csv(
            in_dir / "correlations.csv")
        pl.DataFrame({"case": [c for c, v in normals.items() for _ in v],
                      "value": [h for v in normals.values() for h in _hex(v)]}).write_csv(in_dir / "normals.csv")

        process = subprocess.run([str(part) for part in (rscript(), PARITY_DIR / "dump_r_laws.R", R_TOOL_DIR, in_dir,
                                                         out_dir)], capture_output=True, text=True,
                                 env=r_environment())
        self.assertEqual(process.returncode, 0, process.stderr[-3000:])

        # TNT charge
        for law, function, points in (("p_sev", p_sev, sev_x), ("q_sev", q_sev, sev_q)):
            r_frame = read_r_frame(out_dir / f"{law}.csv")
            compared = 0
            for case, severity in severities.items():
                wanted = r_numbers(r_frame.filter(pl.col("case") == case)["value"])
                actual = function(points[case], severity)
                self.check_equal(f"{law} {case}: values", len(actual), len(wanted))
                gap = _relative_gap(actual, wanted)
                self.check_true(f"{law} {case}: largest relative gap to R (NaN where R's are)",
                                gap <= LAW_TOLERANCE, f"{gap:.1e} on {len(actual):,} values, "
                                f"{int(np.isnan(wanted).sum())} NaN in R")
                compared += len(actual)
            self.check_true(f"{law}: values compared", compared >= 50_000, f"{compared:,}")

        # Number of events
        r_frame = read_r_frame(out_dir / "q_freq.csv")
        moved_total = compared = 0
        for case, frequency in frequencies.items():
            wanted = r_numbers(r_frame.filter(pl.col("case") == case)["value"])
            q = np.concatenate(freq_points[case])
            actual = q_freq(q, frequency)
            n = len(freq_points[case][0])
            self.check_equal(f"q_freq {case}: random q, numbers of events different from R (q, tool, R)",
                             [(float(q[i]).hex(), float(actual[i]), float(wanted[i]))
                              for i in np.flatnonzero(actual[:n] != wanted[:n])], [])
            # q on or next to a value of the distribution function: R (qpois, qnbinom) takes the quantile of
            # q * (1 - 64 epsilon) (up to 2 events lower near 1, where the steps of the distribution function are
            # below 64 epsilons), and R's and scipy's distribution functions differ in the last digits (1e-14
            # relative: one event apart where q is within 1e-12 of the distribution function)
            differ = n + np.flatnonzero(actual[n:] != wanted[n:])
            r_rule = q_freq(q[differ] * (1 - 64 * np.finfo(float).eps), frequency)
            explained = [i for i, r_count in zip(differ, r_rule) if wanted[i] == r_count
                         or (abs(wanted[i] - actual[i]) == 1
                             and abs(cdf(min(wanted[i], actual[i]), frequency) - q[i]) <= 1e-12 * q[i])]
            self.check_equal(f"q_freq {case}: q next to the distribution function, numbers of events different "
                             f"from R and not explained (q, tool, R)",
                             [(float(q[i]).hex(), float(actual[i]), float(wanted[i])) for i in differ
                              if i not in explained], [])
            moved_total += len(explained)
            compared += len(q)
        self.check_true("q_freq: q next to the distribution function, one event apart from R (information)", True,
                        f"{moved_total} of {compared:,} q")

        # Correlation of the macro zones
        r_errors = read_r_frame(out_dir / "correlation_errors.csv")
        r_uniforms = read_r_frame(out_dir / "uniforms.csv")
        r_counts = read_r_frame(out_dir / "counts.csv")
        r_simulated = read_r_frame(out_dir / "simulated_correlation.csv")
        for case, (matrix, names, years) in CORRELATIONS.items():
            tool, errors = frequency_correlation(matrix, names)
            r_error = r_errors.filter(pl.col("case") == case)["message"].to_list()
            self.check_equal(f"correlation {case}: refused by the tool, by R (R's message)",
                             (bool(errors), r_error[0][:300] if r_error else None),
                             (bool(r_error), r_error[0][:300] if r_error else None))
            if errors:
                self.check_true(f"correlation {case}: messages (information)", True,
                                f"tool: {'; '.join(errors)} | R: {r_error[0][:200] if r_error else ''}")
                continue
            given = GivenDraws(normals=normals[case])
            uniforms = tool.uniforms(given.normal((years, len(tool.drawn))))
            frequency = frequencies["negbin_terror" if case != "identity" else "poisson_gas"]
            for index, country in enumerate(names):
                selected = r_uniforms.filter((pl.col("case") == case) & (pl.col("country") == country))
                gap = _relative_gap(uniforms[:, index], r_numbers(selected["value"]))
                self.check_true(f"correlation {case} {country}: uniforms, largest relative gap to R",
                                gap <= LAW_TOLERANCE, f"{gap:.1e} on {years} years")
                selected = r_counts.filter((pl.col("case") == case) & (pl.col("country") == country))
                self.check_equal(f"correlation {case} {country}: numbers of events different from R",
                                 int((q_freq(uniforms[:, index], frequency) != r_numbers(selected["value"])).sum()), 0)
            selected = r_simulated.filter(pl.col("case") == case)
            wanted = np.array(r_numbers(selected["value"])).reshape(len(names), len(names), order="F")
            self.check_equal(f"correlation {case}: simulated correlation (3 decimals)",
                             simulated_correlation(uniforms).tolist(), wanted.tolist())

        # Independent of R
        for case, severity in severities.items():
            if not (np.isfinite(severity.xi) and severity.xi > 0):
                continue
            x = np.concatenate([np.linspace(severity.uniform_min, min(severity.uniform_max, severity.mu), 500)[1:-1],
                                np.logspace(np.log10(severity.mu) + 1e-6, np.log10(severity.cap) - 1e-6, 500)])
            x = x[(x > severity.uniform_min) & ((x > severity.mu) | (severity.uniform_weight > 0))]
            if severity.uniform_max != severity.mu:
                x = x[x > severity.mu]
            back = q_sev(p_sev(x, severity), severity)
            gap = float(np.max(np.abs(back / x - 1)))
            self.check_true(f"{case}: q_sev(p_sev(x)) = x on the continuous parts", gap < 1e-9, f"{gap:.1e}")
            grid = np.sort(severity_points(severity, rng))
            p = p_sev(grid, severity)
            p = p[~np.isnan(p)]
            self.check_true(f"{case}: p_sev not decreasing, 1 at the cap", bool(np.all(np.diff(p) >= 0))
                            and float(p_sev(np.array([severity.cap]), severity)[0]) == 1.0)
        regular = (np.arange(1_000_000) + 0.5) / 1_000_000
        for case, frequency in frequencies.items():
            mean = float(np.mean(q_freq(regular, frequency)))
            self.check_close(f"{case}: mean of q_freq over 10^6 regular q", mean, frequency.mean, rel_tol=1e-3)
        draws = NumpyDraws(seed=0)
        for case in ("correlated", "one_pair_merged", "three_merged"):
            matrix, names, _ = CORRELATIONS[case]
            tool, _ = frequency_correlation(matrix, names)
            uniforms = tool.uniforms(draws.normal((200_000, len(tool.drawn))))
            from scipy import stats
            empirical = np.corrcoef(stats.norm.ppf(uniforms), rowvar=False)
            gap = float(np.max(np.abs(empirical - matrix)))
            self.check_true(f"{case}: uniforms correlated as the matrix (largest gap, 200,000 years)", gap < 0.01,
                            f"{gap:.4f}")
        first, second = NumpyDraws(seed=7), NumpyDraws(seed=7)
        self.check_equal("numpy draws: the same seed gives the same draws",
                         (first.uniform(5, 0.2, 1).tolist(), first.normal((2, 3)).tolist()),
                         (second.uniform(5, 0.2, 1).tolist(), second.normal((2, 3)).tolist()))
        self.check_equal("given normals: filled column by column as R's matrix()",
                         GivenDraws(normals=[1, 2, 3, 4, 5, 6]).normal((3, 2)).tolist(), [[1, 4], [2, 5], [3, 6]])
