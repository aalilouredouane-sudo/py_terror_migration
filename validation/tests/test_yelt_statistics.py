"""Tests of phase 5: the laws of the YELT the tool simulates with its own draws (numpy), R's generator not reproduced.

With R's draws the YELT is R's event by event (YLT-005); these tests check what is left: the draws of numpy give
the laws of the hazard, the allocation and the weights, and the mean yearly loss the tool and R simulate is the one
the inputs give, computed without draws (tests/yelt_cases.py expected_yearly_loss).
"""

import dataclasses
import tempfile
from pathlib import Path

import numpy as np
from scipy import stats

from paths import R_REFERENCE_DIR, TOOL_DIR
from tc.common.issues import ERROR, IssueLog
from tc.inputs.referentials import default_referentials_path, read_referentials
from tc.yelt.draws import NumpyDraws
from tc.yelt.laws import frequency_correlation, p_sev, q_sev
from tc.yelt.simulation import NO_ATTACKS, simulate
from tests.evidence import TraceableTestCase
from tests.test_yelt_run import r_kpi
from tests.yelt_cases import area_tables, dump_case, expected_yearly_loss, simulation_inputs, two_zones_rows

Z_LIMIT = 4.5           # |z| of a proportion or a mean (two-sided probability 7e-6 for a normal z)
P_MIN = 1e-4            # p-value of a chi-square test
YEARS = 500_000         # production size
CORRELATED = {("CHE", "FRA"): 0.6, ("DEU", "FRA"): 0.3}       # correlation of the numbers of events given to YLT-008
# Cases of the R campaign with distinct simulation inputs (YLT-21, 22, 23, 32 simulate as YLT-01; YLT-34 and 35 too,
# over other numbers of years); left out as in YLT-005: refused inputs, spline (YLT-43), R stops.
LAW_CASES = ("YLT-01", "YLT-02", "YLT-05", "YLT-06", "YLT-08", "YLT-09", "YLT-11", "YLT-13", "YLT-15", "YLT-16",
             "YLT-28", "YLT-29", "YLT-30", "YLT-41", "YLT-42", "YLT-45")
TOOL_SEEDS = range(1, 11)      # 10 YELT of 500,000 years: the mean of the tool
R_SEEDS = range(101, 121)      # 20 YELT of the years of the R case: the spread of one mean, to judge R's


def count_law(frequency):
    """scipy law of the number of events of a year (R q_freq: negative binomial when the variance is above the
    mean, Poisson otherwise)."""
    mean, var = frequency.mean, frequency.var
    if var > mean:
        return stats.nbinom(mean ** 2 / (var - mean), mean / var)
    return stats.poisson(mean)


def chi_square(observed, expected):
    """p-value of the chi-square test, the cells of expected count below 5 pooled into one."""
    observed, expected = np.asarray(observed, dtype=float), np.asarray(expected, dtype=float)
    small = expected < 5
    if small.any():
        observed = np.append(observed[~small], observed[small].sum())
        expected = np.append(expected[~small], expected[small].sum())
    if len(expected) < 2:
        return 1.0
    expected = expected * observed.sum() / expected.sum()
    return float(stats.chisquare(observed, expected).pvalue)


def proportion_z(hits, total, probability):
    if probability in (0.0, 1.0):
        return 0.0 if hits == probability * total else np.inf
    return (hits / total - probability) / np.sqrt(probability * (1 - probability) / total)


class YeltStatisticsTest(TraceableTestCase):

    def setUp(self):
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.referentials = read_referentials(default_referentials_path(TOOL_DIR))

    def tearDown(self):
        self._tmp.cleanup()
        super().tearDown()

    def inputs(self, row):
        log = IssueLog()
        inputs = simulation_inputs(row, self.referentials, log)
        self.assertEqual(log.codes(ERROR), set(), row["case"])
        self.assertIsNotNone(inputs[3], row["case"])
        return inputs

    def check_counts(self, label, counts, frequency):
        """Law of the numbers of events of the years, and years independent."""
        law = count_law(frequency)
        top = int(counts.max())
        expected = np.append(law.pmf(np.arange(top)), law.sf(top - 1)) * len(counts)
        self.check_true(f"{label}: numbers of events per year, chi-square against {law.dist.name} "
                        f"(mean {frequency.mean:g}, variance {frequency.var:g})",
                        chi_square(np.bincount(counts, minlength=top + 1), expected) >= P_MIN,
                        f"p {chi_square(np.bincount(counts, minlength=top + 1), expected):.3g}, mean "
                        f"{counts.mean():.5f}, variance {counts.var(ddof=1):.5f}")
        lag = np.corrcoef(counts[:-1], counts[1:])[0, 1]
        self.check_true(f"{label}: numbers of events of two following years independent (correlation x sqrt(n))",
                        abs(lag) * np.sqrt(len(counts)) <= Z_LIMIT, f"{lag:+.5f}")

    def check_charges(self, label, charges, severity, floor):
        """Law of the TNT charges above the severity floor: its deciles and the mass at the cap."""
        base = p_sev(np.array([float(floor)]), severity)[0]
        levels = np.arange(1, 20) / 20
        points = q_sev(base + levels * (1 - base), severity)
        worst = max(abs(proportion_z(int((charges <= x).sum()), len(charges), level))
                    for x, level in zip(points, levels))
        self.check_true(f"{label}: TNT charges, share below the 5 % to 95 % quantiles of the law above the floor "
                        f"{floor:g} kg (largest |z|)", worst <= Z_LIMIT, f"{worst:.2f} on {len(charges):,} charges")
        if severity.gpd_weight > 0 and np.isfinite(severity.cap):
            at_cap = (1 - p_sev(np.array([np.nextafter(severity.cap, 0)]), severity)[0]) / (1 - base)
            z = proportion_z(int((charges >= severity.cap).sum()), len(charges), at_cap)
            self.check_true(f"{label}: TNT charges at the cap {severity.cap:g} kg", abs(z) <= Z_LIMIT,
                            f"{(charges >= severity.cap).mean():.6f} for {at_cap:.6f}, z {z:+.2f}")

    def check_epicentres(self, label, table, events, weights):
        """Epicentres of each weight class against the weights of the points of the class."""
        point_of = {(lat, lon): row for row, lat, lon in
                    zip(table.first_rows, table.lat[table.first_rows], table.lon[table.first_rows])}
        rows = np.array([point_of[(lat, lon)] for lat, lon in zip(events["LAT"], events["LON"])])
        classes = table.class_of(events["TNT"].to_numpy(dtype=float), weights.class_columns if weights else [],
                                 weights.bounds if weights else [])
        for name in sorted(set(classes)):
            chosen = rows[classes == name]
            weight = table.weights[name][table.first_rows]
            with np.errstate(invalid="ignore"):
                points = table.first_rows[weight > 0]
            probability = table.weights[name][points] / table.weights[name][points].sum()
            observed = np.array([(chosen == point).sum() for point in points])
            self.check_equal(f"{label} class {name}: epicentres at a point of weight 0", len(chosen) - observed.sum(),
                             0)
            p = chi_square(observed, probability * len(chosen))
            self.check_true(f"{label} class {name}: epicentres against the weights of the {len(points)} points, "
                            "chi-square", p >= P_MIN, f"p {p:.3g} on {len(chosen):,} events")

    def test_laws_of_the_draws(self):
        """[YLT-008] With its own draws, the tool simulates the laws of the hazard, the allocation and the weights

        Purpose: R's generator is not reproduced (decision of 2026-12-25): the YELT of the tool equals R's only in
            law. YLT-005 shows that with R's draws the computation is R's; this test shows that the draws of the
            tool give every law the inputs define, at the production size.
        Source: two synthetic YELT of two macro zones (CHE: Bern and Zurich, FRA: Geneva) and two RunIDs from the
            R test inputs (tests/yelt_cases.py two_zones_rows): Terrorism, predefined weights, negative binomial
            frequencies (0.09 / 0.1027 and 0.2 / 0.25), severity floor 100 kg, the countries correlated as
            CORRELATED (CHE-FRA 0.6, DEU-FRA 0.3, others 0); gas leak, equiprobable, Poisson frequencies (4 and 1),
            severity floor 0, countries independent; 500,000 years, numpy draws from the seed 0; the laws from
            scipy.stats, p_sev and q_sev (tc.yelt.laws, checked against R by YLT-001).
        Expected: for every macro zone: the numbers of events per year follow the law of the frequency file
            (chi-square p >= 1e-4) and two following years are independent; the correlation of the countries
            written by the tool (normals behind the uniforms) is the given one (within 4.5 standard errors plus
            the rounding to 3 decimals) and the share of years without event in both CHE and FRA is the one of
            the Gaussian copula; RunID2 has the numbers of events of RunID1 (R: the same normals for every
            RunID); the share of the events of each area is its allocated weight; the TNT charges of each area
            follow the severity law above the floor (deciles and mass at the cap, |z| <= 4.5); the epicentres of
            each weight class follow the weights of its points (chi-square p >= 1e-4, no event at a point of
            weight 0).
        """
        te, cf = two_zones_rows(self.root, years=str(YEARS))
        te["severity_floor"] = "100"
        for row in (te, cf):
            allocation, elts, hazard, correlation, settings, weights, terrorism = self.inputs(row)
            matrix = np.eye(len(correlation.names))
            if terrorism:
                for (a, b), rho in CORRELATED.items():
                    i, j = correlation.names.index(a), correlation.names.index(b)
                    matrix[i, j] = matrix[j, i] = rho
                correlation, errors = frequency_correlation(matrix, correlation.names)
                self.assertEqual(errors, [])
            result = simulate(allocation, elts, hazard=hazard, correlation=correlation, settings=settings,
                              weights=weights, draws=NumpyDraws(0), terrorism=terrorism)
            tables = area_tables(elts, weights)
            counts = {}
            for run_id, run in result.items():
                for zone, entries in allocation.zones(run_id).items():
                    table = run.macro_zones[zone].table
                    events = table[table["AREA"] != NO_ATTACKS]
                    counts[(run_id, zone)] = np.bincount(events["YEAR"].to_numpy(), minlength=YEARS + 1)[1:]
                    label = f"{row['case']} {run_id} {zone}"
                    if run_id == allocation.run_ids[0]:
                        self.check_counts(label, counts[(run_id, zone)], hazard.frequencies[zone])
                    previous = 0.0
                    for area, severity_type, cumulated in entries:
                        mine = events[events["AREA"] == area]
                        z = proportion_z(len(mine), len(events), cumulated - previous)
                        self.check_true(f"{label} {area}: share of the events, allocated {cumulated - previous:g}",
                                        abs(z) <= Z_LIMIT, f"{len(mine) / len(events):.5f}, z {z:+.2f}")
                        previous = cumulated
                        if run_id == allocation.run_ids[0]:
                            self.check_charges(f"{label} {area}", mine["TNT"].to_numpy(dtype=float),
                                               hazard.severities[severity_type], settings.severity_floor)
                            self.check_epicentres(f"{label} {area}", tables[area], mine, weights)
            first, second = allocation.run_ids
            for zone in allocation.zones(first):
                self.check_true(f"{row['case']} {zone}: numbers of events of {second} those of {first}",
                                np.array_equal(counts[(first, zone)], counts[(second, zone)]), "")
            names = list(correlation.names)
            simulated = result[first].macro_zones["CHE"].frequency_correlation
            given = matrix if terrorism else np.eye(len(names))
            bound = Z_LIMIT * (1 - given ** 2) / np.sqrt(YEARS) + 0.0005
            worst = np.max(np.abs(simulated - given) - bound)
            self.check_true(f"{row['case']}: correlation of the {len(names)} countries written by the tool, "
                            "within 4.5 standard errors of the given one", worst <= 0,
                            f"largest gap {np.max(np.abs(simulated - given)):.4f}")
            rho = given[names.index("CHE"), names.index("FRA")]
            zero = [count_law(hazard.frequencies[zone]).pmf(0) for zone in ("CHE", "FRA")]
            both = float(stats.multivariate_normal(cov=[[1, rho], [rho, 1]]).cdf(stats.norm.ppf(zero)))
            hits = int(((counts[(first, "CHE")] == 0) & (counts[(first, "FRA")] == 0)).sum())
            z = proportion_z(hits, YEARS, both)
            self.check_true(f"{row['case']}: years without event in CHE and in FRA (correlation {rho:g})",
                            abs(z) <= Z_LIMIT, f"{hits / YEARS:.5f} for {both:.5f}, z {z:+.2f}")

    def test_mean_yearly_loss(self):
        """[YLT-009] The tool and R simulate the mean yearly loss the inputs give, computed without draws

        Purpose: the mean yearly loss of each macro zone (the first KPI of the YELT) must be the one of the hazard,
            the allocation, the weights and the ELTs, for the tool and for R, whose generators differ. The
            expectation is computed without draws, so it judges both; the spread of the simulated means is taken
            from the tool itself, because R's seeds (kept: R tool KNOWN_ISSUES YELT-28) give the charges of the
            areas of a macro zone the same uniforms, which makes a simulated mean less precise than its number
            of years says.
        Source: the cases LAW_CASES of the R campaign (R 3.5.2, tag headless-v1.0-evidence: parameters, KPI files
            of the macro zones); the expectation: tests/yelt_cases.py expected_yearly_loss (E[N] E[g], g the loss
            of one event, from 4,000 charges at the midpoints of their probability above the severity floor,
            every point of the weight class with its weight, the ELT interpolated as the simulation does, factor,
            materiality); the tool: tc.yelt.simulation.simulate with numpy draws.
        Expected: for each RunID and macro zone: the mean of 10 YELT of 500,000 years of the tool (seeds 1 to 10)
            within 4.5 standard errors of the expectation (standard error from the spread of the 10 means); R's
            mean within 4.5 times the spread of 20 means of the tool over the years of the R case (seeds 101 to
            120); the case of zero losses (YLT-30): the expectation, the tool and R all 0. Information: the
            spread of a mean of the tool against the one independent years would give (effect of YELT-28).
        """
        if not (R_REFERENCE_DIR / "cases" / "YLT-01").is_dir():
            self.skipTest("R reference not built")
        compared = 0
        for case in LAW_CASES:
            allocation, elts, hazard, correlation, settings, weights, terrorism = self.inputs(dump_case(case))
            expected = expected_yearly_loss(allocation, elts, hazard, settings, weights)
            r_means = r_kpi(case)

            def means(seeds, years):
                runs = [simulate(allocation, elts, hazard=hazard, correlation=correlation,
                                 settings=dataclasses.replace(settings, years=years), weights=weights,
                                 draws=NumpyDraws(seed), terrorism=terrorism) for seed in seeds]
                return {key: np.array([run[key[0]].macro_zones[key[1]].mean for run in runs]) for key in expected}

            tool, spread = means(TOOL_SEEDS, YEARS), means(R_SEEDS, settings.years)
            for key, (mean, sd) in expected.items():
                label = f"{case} {key[0]} {key[1]}"
                if mean == 0:
                    self.check_equal(f"{label}: expectation, tool and R without loss",
                                     (mean, float(np.max(tool[key])), r_means[key]), (0.0, 0.0, 0.0))
                    continue
                error = tool[key].std(ddof=1) / np.sqrt(len(TOOL_SEEDS))
                t = (tool[key].mean() - mean) / error
                self.check_true(f"{label}: mean yearly loss of the tool (10 x 500,000 years) against the expectation",
                                abs(t) <= Z_LIMIT, f"tool {tool[key].mean():,.2f}, expected {mean:,.2f}, t {t:+.2f}")
                one = spread[key].std(ddof=1)
                z = (r_means[key] - mean) / one
                self.check_true(f"{label}: R's mean yearly loss ({settings.years:,} years) against the expectation, "
                                "in spreads of one mean of the tool", abs(z) <= Z_LIMIT,
                                f"R {r_means[key]:,.2f}, expected {mean:,.2f}, z {z:+.2f}")
                self.check_true(f"{label}: spread of one mean against independent years (information)", True,
                                f"{one / (sd / np.sqrt(settings.years)):.2f}")
                compared += 1
        self.check_true("macro zones compared", compared >= 15, f"{compared}")
