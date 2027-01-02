# Testing and traceability

Every test of the migration is **documented, sourced and stored**, so that the migration
document can list the evidence that the Python tool works.

## Writing a test

Tests derive from `tests.evidence.TraceableTestCase` and start their docstring with:

```
[ELT-004] Losses of a grid point match R for every TNT charge

Purpose: what the test demonstrates.
Source: where the expected value comes from (R reference file, R file and line, formula,
    KNOWN_ISSUES entry of the R tool, migration decision...).
Expected: expected result and tolerance.
```

Numerical checks use `check_close`, `check_equal` or `check_true`: each check is recorded as
evidence (quantity, expected, actual, absolute and relative deviation, tolerance, pass/fail).
`TST-001` fails if a test is undocumented or if an identifier is used twice; `TST-004` fails if a
test belongs to no phase or to two phases (`tests/phases.py`).

## Identifier prefixes

| Prefix | Scope |
|---|---|
| `TST` | test framework itself |
| `APP` | entry point, run orchestration, robustness |
| `LOG` | console and run log |
| `CSV` | CSV reading (regional formats, encodings) |
| `INV` | inventory of the R tool |
| `REF` | integrity of the R reference |
| `INP` | input reading (parameters.xlsx, referentials, areas, hazard, mapping) |
| `CHK` | input checks (blocking errors and warnings) |
| `IMP` | import (exposure, NIV, mapping, Notus, industrial sites) |
| `VUL` | vulnerability (distances, blast, damage curves) |
| `ELT` | event loss tables |
| `HAZ` | hazard (frequency, severity, correlation) |
| `SIM` | YELT simulation |
| `DWN` | downsizing |
| `OUT` | output files (catfiles, CSV) |
| `SPL` | supplementation (`SUP-xx`: the cases of the R campaign) |
| `DHL` | decision helper (`DH-` is the prefix of its flags) |
| `RPT` | reports and maps |
| `WIN` | robustness on Windows PCs |
| `PAR` | parity with the R tool |
| `BEN` | benchmarks R against Python (time, memory) |
| `E2E` | end-to-end runs |

## Running the tests

```
python3 validation/run_tests.py            # full suite + catalogue + stored report
cd validation && python3 -m unittest discover tests   # plain unittest, nothing stored
```

`validation/run_tests.py` writes:

- `validation/docs/test_catalogue.md`: catalogue of every test, generated from the docstrings;
- `../o_py_terror_migration/test_reports/<timestamp>/`: `report.md`, `results.csv` (one row per
  test), `evidence.csv` (one row per recorded check), `environment.txt` (versions, git commit).

## Inventory of the R tool

`validation/docs/r_inventory.md` lists every R file, every code section outside the functions and
every function of the R tool, with its Python target and phase, or the reason it is not migrated
(dead code, decision such as the AoC, debug trace). It is generated from:

- `inventory/scan_r_tool.py`: the facts, read from the R code as text (files loaded by the
  runners, functions and their callers, live or dead);
- `inventory/r_classification.py`: the classification, written by hand.

The tests `INV-001` to `INV-005` check that nothing is forgotten (every file, every code line,
every function), that no dead code is planned for migration, and that the document is up to date.
When a phase migrates an R element, its status changes from `Planned (phase N)` to `Migrated
(phase N)` or `Replaced (phase N)`, and the phase lists the tests that prove it (`r_evidence` in
`tests/phases.py`).

## R reference

The R reference is the R tool without interface (tag `headless-v1.0-evidence` of
`r_terror_shiny_cancellation`), run under **R 3.5.2**: a later R gives different results.
`python3 validation/parity/build_r_reference.py all` freezes, in `../o_py_terror_migration/r_reference/`:

| Part | Content | Used by |
|---|---|---|
| `cases/<ID>/` | R outputs of the 145 test cases of the R catalogue, copied from the test campaign that proved them identical to the Shiny tool; `cases/index.csv` | every phase, end-to-end parity |
| `exposure/<source>/` | exposure saved by every R import (object `PTF` of the RData), one CSV per table, doubles in hexadecimal (`dump_r_exposure.R`) | phase 2 (import), phase 4 (ELT inputs) |
| `full_yelt/<ID>/` | 7 base YELT cases run again with `save_full_yelt = TRUE`: the full-size YELT before downsizing | phases 5 and 6 |
| `manifest.csv`, `reference.txt` | SHA-256 of every file; R version, R tool commit, campaigns used | `REF-002` |

The R tool used for the reference must have the model code of the tag (checked and written in
`reference.txt`). The tests `REF-001` to `REF-004` check the reference; they are skipped on a
machine without it.

## Evidence package per phase

`validation/build_evidence_package.py` runs the whole suite once and writes
`../o_py_terror_migration/evidence/<timestamp>/`:

| File | Content |
|---|---|
| `test_results_summary.docx` | Word summary: verdict of every phase, tests with their status and expected result, R elements replaced |
| `evidence_index.xlsx` | sheet Phases (verdict per phase), sheet Tests (every test with its phase) |
| `phase_<N>_<name>/phase_<N>_evidence.xlsx` | sheets Summary, Tests, Evidence (every recorded check), R evidence, R coverage (from the inventory), R reference (phase 0) |
| `phase_<N>_<name>/phase_<N>_test_results.docx` | Word summary of the phase |
| `full_test_run/` | report of the whole run and test catalogue |

A phase is **PROVEN** when all its tests pass and, for the phases compared with R, the comparison
has no unexplained difference. Requires `python-docx` (development tool only, not needed by the
entities).
