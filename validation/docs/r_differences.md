# Differences between the R tool and the Python tool

Every difference between the R reference (tag `headless-v1.0-evidence`, R 3.5.2) and the Python
tool, with its reason. Each entry of `KNOWN_ISSUES.md` of the R tool gets a line here when the phase
that handles it is done. Treatment of the R bugs (decision of 2026-12-26):

| Category | Treatment during the migration |
|---|---|
| R stops (crash) | clear check (`CHK-xxx`), no figure changes |
| R incomplete or stops in the supplementation | works in Python (multiline code), documented difference |
| R gives a wrong result without saying so | reproduced with a warning, fixed right after the migration |
| Unused R code (AoC, weighting 2, spline and x_log_linear interpolations, convergence seeds) | not migrated, see `r_inventory.md` |

## Differences by phase

### Phase 0 - Foundation

| R | Python | Reason |
|---|---|---|
| One parameter CSV per step, run with `Rscript run_<step>.R <file>` | `python main.py <inputs> <outputs> <type>`, settings in `parameters.xlsx` (phase 1) | one workbook for every run type (decision of 2026-12-26) |
| Custom mapping: two runs with two parameter files (`mapping_mode` pass 1 / pass 2) | `import`, then `import mapping=yes`, `parameters.xlsx` filled once | decision of 2026-12-26 |
| Output folder named by date `dd-mm-yy_HH-MM-SS` | `<type>_<YYYYmmdd_HHMMSS>`, suffix `_2` when two runs start in the same second | sortable names, never overwrite a run |
| A stop inside a model script ends the run with the R error only | exit code 2 and the traceback in `logs/run.log`; input problems listed together in `logs/input_checks.csv` (exit code 1) | no obscure crash |
| CSV read with a fixed separator | separator, decimal mark and encoding detected | Excel files saved in another regional format (R test cases IMP-20, IMP-21) |
