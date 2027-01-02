# Migration plan: Terrorism & Conflagration, R → Python

This plan is the reference for the migration. It records the principles, the target usage,
the parity strategy with R, the phases and the decisions taken before starting
(2026-12-26). Each phase is developed on its own branch and closed with its evidence.

## 1. Principles

| Topic | Rule |
|---|---|
| R reference | The R tool without the Shiny interface, tag `headless-v1.0-evidence` of `r_terror_shiny_cancellation`, run under **R 3.5.2** (a later R version gives different results). |
| Usage | No interface. One command: `python main.py <inputs> <outputs> <type>`. |
| Settings | Every setting is read from `parameters.xlsx` in the input folder. The only command-line option is `mapping=yes` (section 2.3). |
| Language | Code, logs, documentation and messages in English. |
| Clean-up | Only what is used is migrated. Dead code is left out, badly named functions are renamed, functions are grouped by the step that uses them (only those used everywhere go to `common/`). Every R file and function is listed in `docs/r_inventory.md` with its Python target or the reason it is not migrated. |
| Comments and console | Every function has a docstring: purpose, inputs with units, R equivalent. The console says at each step what is read, how many rows, what is dropped and why: entities often make input mistakes, and this is the first help for debugging. The full detail goes to `run.log`. |
| Checks | Every input problem is collected and reported together, each with a `CHK-xxx` ID and a message that says what to fix. No obscure crash. |
| Speed | Every phase measures time and memory, R against Python, on the same inputs. Speed is a closing criterion of each phase, not only of the ELT. |
| CSV | Separator, decimal mark and encoding detected on input. Outputs always `,` and `.`; catfiles in CRLF. |
| Tests | Every test has an ID, a purpose, a source (R file and line, KNOWN_ISSUES entry), an expected result with its tolerance, and a stored measured value. |
| Evidence | One evidence package per phase (Excel + docx), rebuilt at each phase. |

## 2. Target usage

### 2.1 Commands

```
python main.py <inputs> <outputs> import
python main.py <inputs> <outputs> import mapping=yes     (2nd pass of the custom mapping)
python main.py <inputs> <outputs> elt
python main.py <inputs> <outputs> yelt
python main.py <inputs> <outputs> decision-helper        (supplementation: choice of the laws)
```

Every run is **standalone**: one entity, one peril. Several runs in a row are launched one
after the other (a `.bat` file or a loop). No multi-entity run is planned.

### 2.2 Inputs

- `<inputs>` is the folder that holds `parameters.xlsx`, with **one sheet per run type**
  (Import, ELT, YELT, Supplementation) and a "Read me" sheet. Each setting has a Check column,
  grey examples and its unit, as in the multiline tool.
- The input files can be anywhere: `parameters.xlsx` gives their paths, absolute or relative to
  the workbook.
- The referentials (today the `www/` folder of the R tool) ship with the tool as defaults; a
  cell lets the user point to other ones.
- Chaining: the ELT reads the output folder of an import run, the YELT the output folder of an
  ELT run. Each run checks that the upstream run is complete and of the same peril.

### 2.3 Custom mapping in two passes

The user fills `parameters.xlsx` **once**.

1. `import`: if the custom mapping is selected, the run writes the exposure (Parquet) and the
   mapping files to edit, then stops. The console says which files to edit, where, and the
   exact command to run next.
2. The user edits the mapping files.
3. `import mapping=yes`: the run reads the exposure saved by pass 1 (fast), checks that the
   edited files match it (same sites, columns intact, R bugs IMP-01, IMP-03, IMP-04 and IMP-19
   turned into checks) and finishes the import.

Nothing stays in memory between the two passes: the PC can be closed in between.

### 2.4 Outputs of a run

- `report.html` and `summary.xlsx`;
- `logs/run.log` and `logs/input_checks.csv`;
- `inputs_snapshot/`;
- per run type: `exposure/` (Parquet), `elt/`, `catfiles/` (flat), `details/` (CSV).

## 3. Data and performance choices

### 3.1 Exposure between import and ELT

The R tool saves the whole portfolio in an RData file (`PTF`), loaded entirely by the ELT
(6.2 million sites for the largest entity). In Python:

- The import writes **one Parquet file per table**, and only the tables used after the import:
  `SITE`, `CONTRACT`, `LAYER`, `LAYER_FAC`, `LAYER_CONSTRAINT`, `LAYER_SITE_CONSTRAINT`,
  `SITE_CONSTRAINT`, `SITE_FAC`, `CONTRACT_SITE_CONSTRAINT`. `LAYER_COVERED_PERIL` only
  filters the layers during the import and is not saved.
- The ELT reads only the columns it needs.

### 3.2 Sites read by the ELT

R already keeps, for each area, only the sites inside the area rectangle widened by
`Epicenter_impact` (7 000, 5 000 or 15 000 m depending on the peril, `sitesExposition` in
`elt/2 - vulnerability_property.R`), and the damage curve is cut at the same distance. A site
outside this rectangle has a zero loss in R.

- Python applies **the same filter as R**, when reading.
- **Control at every run, on all sites**: exact distance of each site to the nearest grid point
  (spatial index). Any site within reach but left out is written to the log with its Id and
  NIV. This proves that no site is missed, and measures a possible R edge effect: R widens the
  longitude at the **minimum** latitude of the area, so sites near the northern corners could be
  left out.
- The totals over the whole portfolio (`sum(NIV)` of the AoC steps, exposure summary) are still
  computed on all rows, reading only the needed columns.
- Phase 4 test: the ELT computed with the filter and the ELT computed on all sites are identical.

### 3.3 Libraries

| Library | Use |
|---|---|
| polars | import and ELT preparation: o-files, joins, filters, aggregations, lazy Parquet reading |
| numpy, scipy | calculations: vulnerability, spatial index, simulation, downsizing |
| pandas, openpyxl | Excel reading and writing only |
| folium (+ branca) | maps in the reports, as in `py_osm_maps`: OpenStreetMap background, layers, quantile colours, tooltips, heat map. Without internet the points and legends still show, without the background. |

Parallel sums can change the last bit of a result: tolerance 1e-12 relative, and ordered sums
where exact parity matters.

## 4. Parity strategy with R

| Step | Random? | Target | How |
|---|---|---|---|
| Import | no | exact, cell by cell | R script exports `PTF` from the reference RData (doubles in hexadecimal), compared by Python |
| Vulnerability functions | no | exact (≤ 1e-12 relative) | wide grid of inputs (distance, TNT, structure) through the R and Python functions, exact arbiter if needed |
| ELT | no | exact | ELT of the frozen inputs and of the 20 ELT cases, row by row; completeness control points × TNT (R bug ELT-01) |
| YELT | yes | gaps due to randomness only | see below |
| Downsizing and catfiles | no, once the YELT is given | exact to the text | Python applied to the full R YELT gives the same catfiles |
| Supplementation | yes | as the YELT | fitting: port already proven in the multiline tool |
| End to end | — | the 145 cases of the R catalogue | replayed in Python against the R tool; where R stops, Python stops with a clear CHK |

**Random generator (YELT and supplementation)**: R's generator is not reproduced at first.

1. Run without reproduction and measure the gaps to R.
2. Check that the gaps come only from randomness: where possible, Python is fed with the R
   draws (uniforms) and must then give the same result.
3. Only then decide whether reproducing R's generator is worth its complexity.

## 5. R bugs and differences

Each `KNOWN_ISSUES.md` entry gets a line in `docs/r_differences.md` with its decision.

| Category | Examples | Treatment |
|---|---|---|
| R stops | YELT-16 to 23, ELT-04, IMP-01, IMP-11, VIS-01, YELT-01, YELT-05 | clear CHK, no figure changes |
| R incomplete or stops in supplementation | YELT-06, YELT-07, YELT-24 | works in Python (multiline code), documented difference |
| R gives a wrong result without saying so | IMP-03, IMP-04, IMP-15, IMP-16, IMP-19, YELT-25, ELT-01 | **option (a)**: reproduced with a warning during the migration, fixed **right after** the migration |
| Unused functions | weighting 2, spline and x_log_linear interpolations, convergence seeds, AoC | not migrated |
| Model limits | MOD-01 (Notus), IMP-13, YELT-14 | reproduced, documented in `limitations.md` |
| Post-migration | high-risk floor, ELT method, YoY | out of scope |

## 6. Phases

Each phase: code, unit tests, parity tool with its Excel in
`../o_py_terror_migration/parity/<phase>_<timestamp>/`, R-vs-Python benchmark, new R differences
in `r_differences.md`, evidence package, commit message. A phase starts once the previous one is
proven.

| Phase | Branch (suggested) | Content |
|---|---|---|
| 0 | `phase-0-foundation` | `tool/`, `templates/`, `validation/`; `tc/common/` (layout, logging, checks, CSV reading); `main.py`; test runner, phase catalogue, evidence builder; frozen R references (exposure, ELT, full YELT, catfiles) from the tag under R 3.5.2; `docs/r_inventory.md` |
| 1 | `phase-1-inputs` | `parameters.xlsx` (one sheet per run type); reading of o-files, areas, allocation, hazard, mapping, Notus cube, supplementation files; referentials rebuilt as one styled `referentials.xlsx` (Read me sheet, no dead sheet, o-file column types and structure list moved into code, weight classes in order, correlation matrix without array formula), with a converter proving no value changed; every R crash found by the tests turned into a CHK; `tool/checks.md` |
| 2 | `phase-2-import` | `icd/` and the exposure part of `functions_vulnerability.R` (`restrict_exposure`, `get_NL1`, `get_NL2`, net loss): o-files join, peril filter, NIV/NL, default and custom mapping (two passes), Notus cube, Seveso industrial sites and areas; Parquet exposure; exact parity on IMP-01 to IMP-22 |
| 3 | `phase-3-vulnerability` | physical part of `functions_vulnerability.R`: distances, reduced distance and overpressure, damage curves, destruction radius, `DR_cap`, advanced inputs; wide exact parity |
| 4 | `phase-4-elt` | `elt/`: area grids, exposed sites (section 3.2), losses per point × TNT × LoB for the three perils; spatial index, vectorised numpy, deterministic parallelism; completeness control; exact parity on ELT-01 to ELT-20; ELT benchmark |
| 5 | `phase-5-yelt` | hazard and YELT simulation: frequency (Poisson / NegBin) and correlation, allocation to areas, epicentres (weighting 0 and 1), TNT draws (uniform + GPD mixture, floor, cap), linear interpolation only, PGF / PEA / DQR, materiality threshold; random generator as in section 4 |
| 6 | `phase-6-downsizing` | downsizing to 50 000 years, YEAR / EVENTID renumbering, catfiles f1 / f2 per segment, pool property and Clymene, AEP / OEP / STEC, KPI; catfiles identical to R for a given YELT |
| 7 | `phase-7-supplementation` | **copy** of the multiline supplementation modules into `tc/supplementation/` (no link between the two tools), TC specifics (property / non-property correlation, insertion by rank, several RunIDs, custom LoBs); Decision Helper as in the multiline tool (`tc/decision/`, the frequency of each RunID from its simulated YELT) |
| 8 | `phase-8-reports` | `report.html` per run (as the multiline tool, plus maps: exposure, grid points, ELT losses, weighted map), `summary.xlsx` |
| 9 | `phase-9-delivery` | end-to-end parity on the 145 cases, templates and examples, packaging (wheel zips, portable Python), documentation, non-regression test, archiving of `validation/` in a tag |

## 7. Risks

1. **Import volume**: 5.4 million contracts and 6.2 million sites for the largest entity;
   memory measured from phase 2.
2. **ELT runtime**: the main expected gain. If exact parity blocks an optimisation, tolerance
   1e-12 relative.
3. **Random generator**: see section 4.
4. **`DistributionS4`**: the real package is not available outside the AXA PC; the
   supplementation parity is to be confirmed there.
5. **Real inputs**: expected in January 2027; the phases do not wait for them.
6. **Windows**: covered by tests that reproduce its behaviours (paths, Excel FR/DE CSV files)
   and by the packaging, to be tested on an AXA PC.

## 8. Decisions taken (2026-12-26)

| # | Topic | Decision |
|---|---|---|
| 1 | Package name | `tc` |
| 2 | Silent R bugs | option (a): reproduced with a warning, fixed right after the migration |
| 3 | Random generator | no reproduction first, measure, reproduce only if needed (section 4) |
| 4 | Intermediate formats | Parquet for the exposure; CSV for ELT, catfiles and details |
| 5 | Maps | folium with OpenStreetMap background, as `py_osm_maps` |
| 6 | Supplementation | copy of the multiline modules, no shared package |
| 7 | Parameters | one `parameters.xlsx`, one sheet per run type |
| 8 | Exposure in the ELT | same filter as R + distance control on all sites at every run (section 3.2) |
| 9 | Custom mapping | `import`, then `import mapping=yes`; `parameters.xlsx` filled once |
| 10 | Libraries | polars, numpy / scipy, pandas / openpyxl |
| 11 | Referentials | one styled `referentials.xlsx`, detailed in phase 1 |
