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
| Area files and allocation read without any check (`read.csv`, rows of the allocation taken by position) | `tc/inputs/areas.py`: every problem of a file listed with its line (`CHK-AREA-*`, `CHK-ALLOC-*`), checked when the run starts; same values as R to the bit (ARE-001) | R stops late or gives a wrong result without message (ARE-002 to ARE-004) |
| Area file with a fifth column, or without the point number column: read as a box (2 first rows), wrong grid without message | `CHK-AREA-COLUMNS` | silent wrong area |
| Allocation: the weights of a macro zone summing to less than 1 lose the remaining events (`cut` gives NA), above 1 starve the last areas; R test inputs YLT-14, YLT-17, YLT-44 lose events this way | `CHK-ALLOC-SUM`: the weights of each macro zone sum to 1 in every RunID (tolerance 1e-6) | request of 2026-12-27; the R parity runs of these cases need corrected allocations |
| Terrorism: macro zone not in the frequency correlation, area not a city of CITIES with the predefined weights, allocated area without file, `SevXX` not renamed: R stops after the set-up (YELT-18, 19, 22) | `CHK-ALLOC-ZONE`, `CHK-AREA-CITY`, `CHK-ALLOC-MAP`, `CHK-ALLOC-SEVXX` before anything runs | no obscure crash |
| Same point twice in a map with another weight or profile: the ELT join keeps both rows, the point is drawn twice | `CHK-AREA-DUPLICATE` error (identical rows: warning, counted once) | silent double weight |
| Target code unknown to the weight referential, or unknown profile: ignored without message | `CHK-AREA-TARGET` / `CHK-AREA-PROFILE` warnings | visible |
| Single-point box (Terrorism, gas leak) and industrial box reduced to its centre: silent | `CHK-AREA-POINT` warning; the ELT (phase 4) widens the point with the industrial site size and grid (200 m, 40 m by default) even when these settings are not shown (not industrial) | same result, made visible |
| Allocation: CSV with comma separator and dot decimal only | regional formats detected (`;`, `,` decimal); columns empty from top to bottom ignored; labels MACRO_zone / Area / Sev_type checked (any case) | files saved by Excel in French or German |
| Area name read from the 6th part of the ELT file name split on `_` (`MM_<entity>_<peril>_ELT_<currency>_<area>.csv`): an entity, a currency or an area with `_` (e.g. AXA_GIE) breaks the YELT | the chaining of the runs does not cut file names (phase 1, chaining; phase 4) | R bug, not reproduced |
| Hazard: frequency read by position (`freq[1]`, `freq[2]`), severity by column name and row position, no check | `tc/inputs/hazard.py`: both read by column name, every value checked (`CHK-FREQ-*`, `CHK-SEV-*`); same values as R to the bit (HAZ-001) | a frequency file with var before mean would be swapped silently in R |
| Frequency 0 stops the YELT late (YELT-16); var below the mean silently replaced by a Poisson; var 0: a fixed number of events, even a fractional one | `CHK-FREQ-VALUE` error (mean 0, fractional fixed number); `CHK-FREQ-LAW` warnings (Poisson, fixed number) | no obscure crash, no silent replacement |
| Severity weights not summing to 1, cap below mu, beta <= 0: wrong or missing charges without message | `CHK-SEV-VALUE` errors; uniform not ending at mu: `CHK-SEV-JOIN` warning | silent wrong law |
| Macro zone without frequency file, severity type without severity file, floor above the cap: R stops late (YELT-17, YELT-18) | `CHK-HAZARD-ZONE`, `CHK-HAZARD-SEVTYPE`, `CHK-SEV-FLOOR` before anything runs; the floor equal to the largest charge (every event at this charge) is refused too | no obscure crash; with the Terrorism floor of 250 kg, a severity type whose largest charge is 250 kg or less is unusable |
| Two hazard files giving the same macro zone or severity type: R takes the first | `CHK-HAZARD-NAME` error | ambiguous input |
| Files selected by "Frequency" / "Severity" anywhere in the full path (folder included), case sensitive | in the file name only, any case | a folder named "...Frequency..." would select every file in R |
| Clymene STEC LoB mapping: last column `Harp_Clymene_Lob` only, read without check | `Clymene_LoB` or `Harp_Clymene_Lob`; columns, empty cells checked (`CHK-MAP-COLUMNS`, `CHK-MAP-EMPTY`); same catfile LoBs and same Clymene LoBs added into each as R (MAP-001) | decision of 2026-12-27 |
| A Clymene LoB on two rows: its loss is counted twice, R only prints "LoB mapping is not valid" | `CHK-MAP-TWICE` error | silent double count (MAP-001 shows it in R) |
| A Clymene LoB of the mapping missing from the ELTs: R stops after the simulation (YELT-01); a LoB of the ELTs not mapped: its losses are left out of the catfiles, R goes on (YELT-25) | `CHK-MAP-UNKNOWN`, `CHK-MAP-MISSING` errors before the run, the LoBs of the supplementation counted as known; hint when a space stands for the dot written by the import (IMP-05) | no obscure crash, no silent loss; applied once the chaining reads the ELT run |
| O-files: columns and types read from `www/CLYMENE_OFILE_REFERENCE.xlsx` (column Include) at each import | `OFILE_TABLES` in `tc/inputs/ofiles.py`, equal to the workbook (OFL-001); the workbook is no longer needed | one file less to maintain |
| O-file missing or found twice (two extracts in the folder): fread gets 0 or 2 paths and stops with an obscure message; a column missing: fread skips it with a warning, a later step fails | `CHK-OFILE-MISSING`, `CHK-OFILE-TWICE`, `CHK-OFILE-COLUMNS` before anything is read | no obscure crash |
| A text in a number column (e.g. a decimal comma): fread reads the whole column as text, without error | `CHK-OFILE-TYPE` error on the rows kept by the import | silent wrong type |
| fread is not always rounded to the nearest double: 1 value of the R test o-files one bit away (SITE Longitude 7.444855); on the CHE o-files (2.3 GB, 426 million values), 1,512 latitudes and longitudes one bit away, every other value equal to the bit | every number is the nearest double of its text (OFL-001) | 1e-16 relative, no effect |
| O-files read whole in memory, then filtered | read in a stream (polars streaming engine), the filters of the import applied while reading; CHE o-files read whole without filter: 3.6 s and 5.4 GB peak against 10.4 s and 5.2 GB for R (2026-12-27, same machine); CHE o-files read and filtered for the run (icd/1 lines 86-185, Terrorism and Conflagration): the same 100 million values as R, 7.2 s against 29.9 s, peak memory footprint 2.2 GB against 3.1 GB (BEN-001, 2026-12-28); site attributes and split (icd/1 lines 191-257): the same 57 million values as R, 0.4 s against 4.8 s, peak memory footprint 2.9 GB against 3.5 GB (BEN-002, 2026-12-28) | the o-files of some entities are much heavier than CHE (2.4 GB) |
| A site given as Value or BcValue whose contract has a LoB outside the coded list (LobTypeId 8 to 14) or no LoB is split with Alpha = Beta = -1, without message: one coverage negative, another one too high | same split (as R), `CHK-SITE-SPLIT` warning with the number of sites and their value (IMP-004) | silent wrong split by coverage (R tool KNOWN_ISSUES IMP-24) |
| Notus cube (dplyr 1.0, production): a site without one of the coverages B, C, I, or with "b" in lower case, is dropped without message; a site with a coverage twice is kept twice (exposure counted twice); another coverage is added to the TIV and NIV (IMP-15, IMP-17) | `CHK-NOTUS-COVERAGE` error (missing, twice, other); coverages read in any case; `CHK-NOTUS-VALUE` on empty, non-number or negative values; `CHK-NOTUS-NET` warning when the net is above the gross | no silent loss or double count (NOT-002 shows each case in R) |
| Notus cube: path of the CSV | its folder, the CSV found by its name (`Notus_cube`); columns found in any case, separator `;` or `,` | files saved by Excel |
| Supplementation: format English / French / German chosen in the parameters; a wrong choice gives a read.table error or wrong numbers | format detected per file (separator, decimal mark); mixed decimal marks refused (`CHK-SUPP-READ`) | no format to choose |
| Law of the fitted LoBs in a separate file (`supplementation_distributions`, columns LoBName, Dist) | `Distributions_LoB.csv` in the supplementation folder, as in the multiline tool; columns Dist, Distribution or Law; names of the multiline tool, of the R tool and the Shiny labels accepted (SUP-003) | one folder for the supplementation; columns LoB, Law accepted (R stops, SUP-22) |
| A LoB missing from a file, or a name read.table changes in the first line (e.g. "Supp A" read "Supp.A"): R prints "the inputs are not coherent" and the supplementation does not run | `CHK-SUPP-LOB-SETS` naming the LoBs; names kept as written (SUP-004) | LoB names with spaces or signs usable |
| Correlation matrix with the property (property correlation of the parameters with every LoB) checked just before the simulation: R stops "not positive semi definite" (SUP-09) | `CHK-SUPP-CORR-PROPERTY` when the run starts, exactly where R stops (SUP-002); the mixed folder of the R tests stopped from a property correlation of 0.75 on (the value of the tests; never reached in R: YELT-06): its matrix was corrected on 2026-12-27 | no crash after the simulation |
| Correlation matrix symmetric to the bit (R), diagonal and range not checked | symmetric to 1e-9, diagonal 1, values in [-1, 1], positive semi-definite (`CHK-SUPP-CORR`); miss factor in [0, 1), scenario values, custom table checked (`CHK-SUPP-MISS-FACTOR`, `CHK-SUPP-SCENARIO`, `CHK-SUPP-CUSTOM`) | wrong values refused before the fit |
| Two custom LoBs or more (YELT-24) and fitted and custom LoBs mixed (YELT-06): R stops | read as any folder (SUP-001); simulated in phase 7 | R bugs, not reproduced |
| Chaining: the ELT reads the RData of the import, the YELT the ELT files of a folder; nothing says which run they come from; the entity, peril, currency and area are cut out of the ELT file name on `_` (YELT-26) | every run writes `run_info.json` (type, entity, peril, currency, status, outputs) and `inputs_snapshot/` (parameters.xlsx and its small inputs); the next run checks the run it is given (`CHK-CHAIN-RUN`, `CHK-CHAIN-STATUS`, `CHK-CHAIN-MATCH`, `CHK-CHAIN-VERSION`); only the run folders of this tool are read (decision of 2026-12-27) | an ELT of another peril, entity or currency, or a stopped run, is refused |
| YELT area folder required | empty: the allocation and the areas of the copy kept by the ELT run (`CHK-CHAIN-AREAS` when there is none) | no copy of the area folder to keep in step |
| Allocated area without ELT (YELT-18), severity cap above the largest TNT of the ELT (YELT-17): R stops in the simulation | `CHK-CHAIN-AREA`, `CHK-CHAIN-TNT` when the YELT starts, exactly the R cases YLT-19 and YLT-10 (CHN-003); a cap equal to the largest TNT runs, as in R (YLT-01) | no crash after the set-up |
| Mapping checked against the ELT LoBs only after the simulation (YELT-01, YELT-25) | `CHK-MAP-UNKNOWN`, `CHK-MAP-MISSING` with the LoBs recorded by the ELT run and the supplementation LoBs, when the YELT starts; a supplementation LoB with the name of an ELT LoB: `CHK-CHAIN-LOB` | no silent loss of LoB |
| Simulated years not a multiple of 50,000: R simulates, then stops at the downsizing ("invalid 'times' value", YELT-21) | `CHK-PARAM-RANGE` "must be a multiple of 50,000" when the run starts; the same rule is checked in parameters.xlsx (SET-002, PAR-001) | no crash after the simulation |
