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

### Phase 1 - Inputs and checks (in progress)

| R | Python | Reason |
|---|---|---|
| Parameter CSV files (`templates/parameters_*.csv`) | `parameters.xlsx`: sheets General, Import, ELT, YELT, Supplementation, defaults written in the cells, live checks (PAR-001), the same checks repeated by the tool (SET-003). Settings not kept: `R_SETTINGS_NOT_KEPT` of `tc/inputs/parameters.py` (PAR-003) | one workbook filled once; every setting of R kept or dropped with its reason |
| `hl_check_*` stop at the first problem | every problem of `parameters.xlsx` listed in `logs/input_checks.csv`, then the run stops (exit code 1) | one run shows every problem |
| Entity: default `AXA` | required | it names the catfiles |
| `conflagration_peril` given in the import and the ELT files, written "Gaz leak" | given once (sheet General), "Gas leak" | one source |
| `notus_cube`: path of the CSV | folder of the Notus cube, the CSV found by its name (`*Notus_cube*.csv`, exactly one) | decision of 2026-12-27 |
| Unknown Clymene peril code (e.g. FI, Fire): id 0, no layer kept, empty exposure without message | `CHK-PERIL-CODE` error listing the known codes | R gives a silent wrong result |
| DROUGHT and WILDFIRE share the id 17 | reproduced, `CHK-PERIL-CODE` warning when DG or WF is given | silent R bug: reproduced with a warning (to fix after the migration) |
| Terrorism: any number of TNT charges accepted, only the 11 charges of the resolution 12 have a damage curve | 12 only for Terrorism (`CHK-PARAM-ONLY-VALUE`); "as FY20" and "Unknown" removed | decision of 2026-12-27; "Unknown" stops the R ELT (ELT-04) |
| Severity floor: default 0 | default 250 kg for Terrorism, 0 for Conflagration | decision of 2026-12-27 |
| Simulated years: no minimum | at least the 50,000 years of the catfile | the downsizing keeps 50,000 years |
| Miss factor correlation in the YELT parameters | sheet Supplementation | used by the supplementation only |
| `import mapping=yes` with the default mapping: not possible in R (two parameter files) | `CHK-MAPPING-MODE` | the second pass needs the custom mapping |
| `www/` folder: 4 Clymene workbooks (N, N-1, N-2, o-file columns), weights, cities, damage curves in an RData | one `referentials.xlsx` in the tool folder, values identical to what R reads (RFD-001) | readable, comparable from one year to the next |
| `read.xlsx` drops the spaces at the start and end of a text | same (`build_referentials.py`) | parity (two occupancy descriptions) |
| `read.xlsx` reads the text "NA" as a missing value: Namibia (ISO2 `NA`) and the continent North America (`NA`) are missing | the text `NA` is kept | true value; columns CNTRY_S and CONTINENT_S not used by the R code (RFD-001 counts the 42 cells) |
| Terror frequency correlation: array formulas that always give the identity matrix | the values of the 23 countries in scope | the identity is intended (decision of 2026-12-27) |
| LoB flag `GRM_TE_CF_LOB` read by its position (column 5) | every referential column read by its name | a column added would silently shift R (RFD-002) |
