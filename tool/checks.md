# Input checks

Before any calculation, each run checks its inputs and reports **every** problem at once in
`logs/input_checks.csv` of its run folder. A line in that file has the level, the check code, the
file and the place (sheet, row, column, LoB...), what is wrong and how to fix it.

- **Error**: the run stops before any calculation (exit code 1). Fix every error, then run again.
- **Warning**: the run goes on. Read it: the result may not be what you expect.

This page lists every check code, by input. The message of the run always says which value is
wrong; this page says what the check is for.

| Inputs | Read by |
|---|---|
| [Run start](#run-start) | every run |
| [parameters.xlsx](#parametersxlsx) | every run (the sheets of the run type) |
| [O-files](#o-files) and [Notus cube](#notus-cube) | import |
| [Financial conditions (NIV)](#financial-conditions-niv) | import without Notus cube |
| [Mapping of the sites](#mapping-of-the-sites) | import (second pass of the custom mapping for the mapping files) |
| [Industrial site failure](#industrial-site-failure) | import, Conflagration with the industrial site failure |
| [Area files](#area-files) | ELT; YELT with the predefined weights (Terrorism) |
| [Terrorism damage curves](#terrorism-damage-curves) | ELT, Terrorism |
| [ELT calculation](#elt-calculation) | ELT |
| [Area allocation](#area-allocation) | YELT, decision helper |
| [Hazard files](#hazard-files) | YELT, decision helper |
| [Clymene STEC LoB mapping](#clymene-stec-lob-mapping) | YELT |
| [Supplementation](#supplementation) | YELT with supplementation, decision helper |
| [Decision helper](#decision-helper) | decision helper |
| [Previous run](#previous-run) | ELT (import run), YELT and decision helper (ELT run) |

## Run start

| Code | Level | Meaning | What to do |
|---|---|---|---|
| CHK-INPUT-FOLDER | error | The input folder given on the command line does not exist. | Give the folder that holds `parameters.xlsx`. |
| CHK-PARAMETERS-FILE | error | `parameters.xlsx` is not in the input folder. | Copy the template `parameters.xlsx` of the tool into the input folder and fill it in. |
| CHK-PARAMETERS-READ | error | `parameters.xlsx` cannot be opened, or a sheet of the run type is missing. | Use the template of the tool; close the file in Excel if it is locked. |
| CHK-REFERENTIALS | error | `referentials.xlsx`, next to `main.py`, cannot be read. | Put back the `referentials.xlsx` delivered with the tool. |
| CHK-MAPPING-MODE | error | `import mapping=yes` is asked but the mapping of the sites is not Custom. | Choose Custom, or run `import` without `mapping=yes`. |
| CHK-SNAPSHOT | warning | An input could not be copied to `inputs_snapshot/` of the run folder. | The run is complete, but the next runs cannot use the copy of this input (e.g. the YELT with an empty area folder). |

## parameters.xlsx

The workbook shows most of these checks itself (✖ next to the setting): the tool refuses exactly
what the workbook refuses.

| Code | Level | Meaning | What to do |
|---|---|---|---|
| CHK-PARAM-REQUIRED | error | A required setting is empty. | Fill it in (the cell comment gives an example). |
| CHK-PARAM-CHOICE | error | The value is not in the list of the setting. | Choose a value of the drop-down list. |
| CHK-PARAM-ONLY-VALUE | error | The value is in the list but not allowed with this peril or choice (e.g. a TNT charge list other than the default for Terrorism). | Choose the value the message gives. |
| CHK-PARAM-NUMBER | error | The value is not a number, or not a whole number. | Type a number, without unit. |
| CHK-PARAM-RANGE | error | The number is out of its range, or not a multiple of its step (the simulated years must be a multiple of 50,000). | Give a number in the range the message gives. |
| CHK-PATH-MISSING | error | A folder or a file given in the workbook does not exist. | Give an existing path, absolute or relative to the folder of `parameters.xlsx`. |
| CHK-PERIL-CODE | error | The Clymene peril code is unknown: no layer would be kept. | Empty the cell (default of the peril) or give one of the codes the message lists. |
| CHK-PERIL-CODE | warning | The peril code shares its Clymene id with another peril (DROUGHT and WILDFIRE): the layers of both are kept. | Known issue of the R tool, kept until it is fixed. |
| CHK-NOTUS-FILE | error | The Notus folder holds no CSV, or more than one, whose name holds `Notus_cube`. | Keep only the Notus cube of the run in the folder, or empty the cell. |

## O-files

| Code | Level | Meaning | What to do |
|---|---|---|---|
| CHK-OFILE-MISSING | error | One of the 11 o-files of the Clymene extract is not in the o-file folder. | Put the 11 o-files of the extract in the folder. |
| CHK-OFILE-TWICE | error | Two files end with the same o-file name (two extracts in one folder). | Keep the o-files of one extract only. |
| CHK-OFILE-COLUMNS | error | A column used by the tool is missing from an o-file. | The o-files must come from the Clymene extract the tool was built for. |
| CHK-OFILE-READ | error | An o-file cannot be read. | Give the o-files as exported by Clymene (UTF-8, separator `;`). |
| CHK-OFILE-TYPE | error | Text in a number column (e.g. a decimal comma), on the rows kept by the import. | Export again: numbers with a dot and no thousands separator. |
| CHK-SITE-SPLIT | warning | Sites given as one value (Value) or as Building + Contents (BcValue) belong to contracts whose LoB has no split coefficient (LobTypeId outside 8 to 14, or none). As the R tool, they are split with -1: one coverage becomes negative and another one too high, the total stays. | Check the LoB of these contracts in Clymene. The split will be fixed after the migration. |

## Notus cube

| Code | Level | Meaning | What to do |
|---|---|---|---|
| CHK-NOTUS-READ | error | The Notus cube cannot be read. | Save it as CSV in UTF-8. |
| CHK-NOTUS-COLUMNS | error | A column is missing (SiteId, Coverage, GulExposure, NetExposure). | Keep the columns of the cube, any case. |
| CHK-NOTUS-VALUE | error | An exposure is empty, not a number or negative. | Numbers with a dot, exposures >= 0. |
| CHK-NOTUS-COVERAGE | error | A site misses one of the coverages B, C, I or has one twice, or a row has another coverage. The R tool dropped such a site, or counted it twice, without message. | One row per site and coverage B, C, I (0 when the site has no value). |
| CHK-NOTUS-NET | warning | The net exposure of a row is above its gross exposure. | Check the cube. |
| CHK-NOTUS-SITES | warning | Sites of the exposure missing from the cube (left out of the exposure, as the R tool did without message), or sites of the cube missing from the exposure (ignored). The message gives both counts and the TIV left out. | Use a cube and o-files of the same extract. |

## Financial conditions (NIV)

Without Notus cube, the NIV of each site is computed from the Clymene conditions exactly as the
R tool does. Where the R tool reads a condition differently from the Clymene methodology, the
tool does the same during the migration and says so with one of these warnings. They do not stop
the run: they tell you which of your conditions the NIV does not apply as Clymene would.

| Code | Level | Meaning | What to do |
|---|---|---|---|
| CHK-NIV-PCT-DEDUCT | warning | Deductibles between -1 and 0 (a percentage of the loss in Clymene) or below -1, per table and column. They are read as amounts, so the percentage is not applied and the NIV is overstated. | Nothing for now; the NIV will apply the percentage after the migration. |
| CHK-NIV-MINMAX | warning | Minimum or maximum layer deductibles are given; they are not used. | Nothing for now; fixed after the migration. |
| CHK-NIV-GROUPS | warning | Constraints on groups of sites (contract or layer site constraints) are given; their deductibles and limits are not used. | Nothing for now; fixed after the migration. |
| CHK-NIV-LAYER-LIMIT | warning | Layer limits BLimit or BcLimit are given: BLimit is applied to Building and Contents together, BcLimit to Building alone. | Nothing for now; fixed after the migration. |
| CHK-NIV-SITE-DEDUCT | warning | Site deductibles (Deduct) on sites without a site limit; they are not used. | Nothing for now; fixed after the migration. |
| CHK-NIV-LAYERS | warning | Contracts with several layers: only the first layer of each contract (order of the o-file) is used. | Nothing for now; fixed after the migration. |
| CHK-NIV-TWICE | warning | A site, a site constraint, a layer or a layer constraint written more than once: its loss is counted once per row. | Check the extract; the ids should be unique. |
| CHK-NIV-RANGE | warning | Sites with a NIV above their TIV, or negative. | Usually explained by the warnings above (percentage deductibles, facultatives). |

## Mapping of the sites

After the NIV, each site gets its SEGMENT, STEC_LOB and MULTISITE (default values, or the mapping files edited between
the two passes of the custom mapping), its structure and its geocoding. The R tool took the edited files as they were;
what it did without a word is kept and reported.

| Code | Level | What is wrong | What to do |
|---|---|---|---|
| CHK-MAPPING-FIRST-PASS | error | `import mapping=yes`: no first pass of the custom mapping of the same entity, peril and currency in the output folder. | Run `import` first (custom mapping), edit its `custom_mapping` files, then run `import mapping=yes` with the same output folder. |
| CHK-SITEMAP-FILES | error | No mapping file in the `custom_mapping` folder of the first pass. | Run the first pass again. |
| CHK-SITEMAP-READ | error | A mapping file cannot be read (encoding, separator). | Save it again as CSV from Excel. |
| CHK-SITEMAP-COLUMNS | error | A mapping file has lost one of the columns Id, SEGMENT, STEC_LOB, MULTISITE. | Keep the header line written by the first pass. |
| CHK-SITEMAP-ID | error | An Id that is not a number. | Do not edit the Id column. |
| CHK-SITEMAP-EMPTY | error | SEGMENT, STEC_LOB or MULTISITE empty (or NA) on some rows: the message names the file and the rows. The R tool stopped with "Mapping uncomplete" without saying where. | Fill the column on every row. |
| CHK-SITEMAP-MULTISITE | warning | MULTISITE neither TRUE nor FALSE (e.g. VRAI / FAUX written by a French Excel): as the R tool, these sites are not multisites. | Write TRUE or FALSE. |
| CHK-SITEMAP-CLEANED | warning | SEGMENT with "_" or spaces (removed), STEC_LOB with spaces (replaced by "."), as the R tool. | Use the cleaned names in the Clymene STEC LoB mapping of the YELT. |
| CHK-SITEMAP-MISSING | warning | Sites of the exposure missing from the mapping files: left out of the exposure, as the R tool. The message gives their NIV. | Put back the deleted rows. |
| CHK-SITEMAP-TWICE | warning | A site written more than once in the mapping files: each row is a copy of the site, its exposure counted again, as the R tool. | Keep one row per site. |
| CHK-SITEMAP-UNKNOWN | warning | Rows of the mapping files whose Id is not in the exposure: ignored. | Use the files of the first pass of this import. |
| CHK-GEOCODE-LEVEL | warning | Sites whose geocoding level is not in the sheet GEOCODE_RESOLUTION of the referentials (no level 13 or 15), or missing: left out of the exposure, as the R tool. The message gives their TIV and NIV. The ELT checks it again (referentials changed after the import). | Check GeocodeLevelTypeId in Clymene; for the ELT, run the import again with the current referentials. |

## Industrial site failure

The sites that can fail are those whose occupancy has the industrial type 2 (column GRM_TE_CF_INDUSTRIAL of the sheet OCCUPANCY of the referentials). Each one whose NIV reaches the industrial site threshold of the sheet Import becomes an area.

| Code | Level | What it means | What to do |
|---|---|---|---|
| CHK-INDUSTRIAL-COORD | warning | Rows of industrial sites that can fail have no latitude or longitude: they are left out of the industrial sites and areas, as the R tool. The message gives their number and NIV. | Check the coordinates of these sites in Clymene. |
| CHK-INDUSTRIAL-NONE | warning | No industrial site that can fail reaches the industrial site threshold: no area is written (the R tool stops). | Lower the industrial site threshold of the sheet Import, or check the occupancies of the industrial sites. |

## Area files

One CSV per area: a box (rows min and max, columns LAT, LON) or grid points (point number, lon,
lat, PROFILE, WEIGHT).

| Code | Level | Meaning | What to do |
|---|---|---|---|
| CHK-AREA-FOLDER | error | The area folder holds no area file. | Put one CSV per area in the folder. |
| CHK-AREA-READ | error | An area file or the allocation cannot be read. | Save it as CSV (UTF-8 or Windows-1252). |
| CHK-AREA-COLUMNS | error | The columns are neither those of a box nor those of a point map. | Use the columns of the template. |
| CHK-AREA-COORD | error | A coordinate is missing or out of range, a box does not have two rows, or its min is above its max. | Coordinates in decimal degrees (WGS84); row 1 min, row 2 max. |
| CHK-AREA-POINT | warning | Industrial site failure: the box is a point, or is reduced to its centre, then widened to a square of the site surface, as the R tool does. | Give the site as one point (min = max) to make it explicit. |
| CHK-AREA-WEIGHT | error | A WEIGHT cannot be read, or numbers and target tags are mixed in one file. | Leave WEIGHT empty, or give numbers >= 0, or target tags (e.g. `_EDU_0.00625_TRA_0.006`), not both. |
| CHK-AREA-TARGET | warning | A target tag is not in WEIGHT_TARGETS of `referentials.xlsx`: it is ignored. | Use the targets the message lists. |
| CHK-AREA-DUPLICATE | error | The same point is given twice in a map (equal to 5 decimals), with the same values or not, for every peril. The R tool draws such a point twice as often, or stops on a map of fewer than 12 points. | Keep one row per point (equal to 5 decimals). |
| CHK-AREA-PROFILE | warning | A PROFILE is not in AREA_PROFILES: the point is treated as Neutral. | Use the profiles the message lists. |
| CHK-AREA-CITY | error | Predefined weights: the area is not a city of CITIES, or its region has no weights in WEIGHTS. | Name the area file after its city, complete WEIGHTS, or choose the equiprobable weighting. |
| CHK-AREA-NO-WEIGHT | error | Predefined weights: an allocated area has neither target tags nor a weight > 0, or its tags name no target of the weights (R stops). | Give target tags of Target_mapping or weights, or choose the equiprobable weighting. |
| CHK-AREA-CLASS-WEIGHT | error | Predefined weights: the charges of an area reach a weight class in which no point of its map has a weight (no target of the map has a weight in this class in its region; R stops "invalid number of intervals"). | Tag points of the targets with a weight in this class (listed in the message), or choose the equiprobable weighting. |
| CHK-WEIGHTS-FILE | error | Predefined weights: the weights file of the parameters cannot be read, misses Target_mapping, CLASSES_mapping or a region sheet, a column of a class, a target of Target_mapping (R gives its points NaN weights), or a weight is not a number >= 0. | Use the layout of the weights of the tool: one sheet per region, Target_mapping, CLASSES_mapping. |
| CHK-WEIGHTS-RANGE | error | Predefined weights: the TNT charges of a severity type allocated to a weighted map go beyond the weight classes of CLASSES_mapping (R: no class, stops "column(s) not found: NA"). | Extend the classes to the cap of the severity, or lower the cap. |
| CHK-YELT-MAP-POINT | error | Predefined weights (Terrorism): a row of the ELT of an area is at a point that is not in the map of the YELT area folder (R writes it without coordinates). | Give the YELT the area folder the ELT run used (empty: the copy kept by the ELT run). |
| CHK-YELT-WEIGHT | error | Predefined weights (Terrorism): the map of an area has 2 points or fewer and target tags as WEIGHT; the weights of the targets are not computed for such a map, and R takes the tags as weights and stops in the simulation. | Give the points numbers as weights, add points to the map, or choose the equiprobable weighting. |

## Terrorism damage curves

The damage ratio of a site by charge, structure type and distance comes from the sheet DAMAGE_CURVES_TE of
`referentials.xlsx` (the curves of the R tool). It holds the 11 charges above 0 of the resolution 12.

| Code | Level | Meaning | What to do |
|---|---|---|---|
| CHK-CURVES-TE | error | A charge of the run has no curve, a structure type (RC, RM, UM, UB, TU, MS, Metal, Wood) has no curve for a charge, its DISTANCE_INDEX are not 1, 2, 3... without gap or repeat, or a DAMAGE_RATIO is missing or out of 0 to 1. | Put back the sheet DAMAGE_CURVES_TE of the `referentials.xlsx` delivered with the tool, or complete the curves the message names. |

## ELT calculation

Found while the ELT is computed, area by area: the run goes on, as the R tool does.

| Code | Level | Meaning | What to do |
|---|---|---|---|
| CHK-ELT-GRID | warning | A box area (two rows min / max) is gridded as the R tool grids it: its sides are measured with the latitude and the longitude swapped, so the number of grid points differs from the one its true sides give. The message gives both. | Give the area as a map of points (V1, lon, lat, PROFILE, WEIGHT) to choose its grid points. |
| CHK-ELT-NO-SITE | warning | No site of the exposure is near the area: its ELT has only zero losses. | Check the coordinates of the area (latitude and longitude in decimal degrees) and that the import run is the one of the entity. |
| CHK-ELT-REACH | warning | Sites outside the area widened by the impact radius are within reach of the largest charge from a grid point: as the R tool, they are left out of the ELT of the area. The message gives their number, NIV and first ids. | Report it to the model owner: the area is widened as the R tool widens it. |

## Area allocation

`YELT_areas_allocation.csv` in the area folder: rows MACRO_zone, Area, Sev_type, then one row of
weights per RunID; one column per area.

| Code | Level | Meaning | What to do |
|---|---|---|---|
| CHK-ALLOC-FILE | error | The allocation is not in the area folder. | Put `YELT_areas_allocation.csv` in the area folder of the YELT. |
| CHK-ALLOC-LAYOUT | error | A row label is missing, an area is given twice, a cell of MACRO_zone / Area / Sev_type is empty, or a RunID is empty or given twice. | Follow the layout of the template. |
| CHK-ALLOC-WEIGHT | error | A weight is not a number >= 0. | Give a weight to every area (0 leaves it out of the RunID). |
| CHK-ALLOC-SUM | error | The weights of the areas of a macro zone do not sum to 1 in a RunID. | Correct the weights (tolerance 1e-6). |
| CHK-ALLOC-ZONE | error | Terrorism: a macro zone is not in the frequency correlation of `referentials.xlsx`. | Use the macro zones the message lists. |
| CHK-ALLOC-SEVXX | error | A severity type is still `SevXX`, as written by the import. | Replace it by the severity type of the site (name of its severity file). |
| CHK-ALLOC-MAP | error | Predefined weights: an allocated area has no area file. | Add the area file, or choose the equiprobable weighting. |

## Hazard files

`*_Frequency_<macro zone>.csv` and `*_Severity_<severity type>.csv` in the hazard folder.

| Code | Level | Meaning | What to do |
|---|---|---|---|
| CHK-HAZARD-FOLDER | error | No frequency file, or no severity file, in the hazard folder. | Name the files `*_Frequency_<zone>.csv` and `*_Severity_<type>.csv`. |
| CHK-HAZARD-READ | error | A hazard file cannot be read. | Save it as CSV. |
| CHK-HAZARD-NAME | error | Two files give the same macro zone or severity type. | Keep one file each. |
| CHK-HAZARD-ZONE | error | A macro zone of the allocation has no frequency file. | Add the file; the zone is the end of the file name. |
| CHK-HAZARD-SEVTYPE | error | A severity type of the allocation has no severity file. | Add the file; the type is the end of the file name, exactly as in the allocation. |
| CHK-HAZARD-UNUSED | warning | A hazard file is not used by the allocation. | Check the macro zones and severity types of the allocation. |
| CHK-FREQ-LAYOUT | error | A frequency file is not one row with the columns mean and var. | First line `"",mean,var`, second line `1,<mean>,<variance>`. |
| CHK-FREQ-VALUE | error | mean or var is not a number >= 0, the mean is 0, or var is 0 with a mean that is not a whole number. | Give the mean and variance of the number of events per year. |
| CHK-FREQ-LAW | warning | var 0: the same number of events every year; or var below the mean: a Poisson law of that mean is used, the variance is not. | Check the variance. |
| CHK-SEV-LAYOUT | error | A severity file is not two rows (uniform, then GPD) with the expected columns. | Use the layout of the template. |
| CHK-SEV-VALUE | error | A parameter is not a number, the weights are not >= 0 summing to 1, the uniform min is above its max, beta <= 0, xi = 0 (R gives NaN charges), or the cap is not above mu. | Correct the parameters of the law. |
| CHK-SEV-JOIN | warning | The uniform part does not end at mu, where the GPD starts. | End the uniform part at mu. |
| CHK-SEV-FLOOR | error | The severity floor (sheet YELT) is at or above the largest TNT charge of a severity type: the cap, or the bound mu + beta / \|xi\| of the GPD when xi < 0 and lower. | Lower the floor, or raise the cap (or the bound of the GPD). |

## Clymene STEC LoB mapping

| Code | Level | Meaning | What to do |
|---|---|---|---|
| CHK-MAP-READ | error | The mapping cannot be read. | Save it as CSV. |
| CHK-MAP-COLUMNS | error | A required column is missing (LobSTEC, Segment, Clymene_LoB). | Use the columns of the template. |
| CHK-MAP-COLUMNS | warning | Entity, Network, BusinessUnit or LoBName is missing: the pool catfile goes without it. | Add the columns of the template. |
| CHK-MAP-EMPTY | error | A cell of a required column is empty. | Fill it in, or delete the row. |
| CHK-MAP-TWICE | error | A Clymene LoB is on two rows: its loss would be counted twice. | Give each Clymene LoB once. |
| CHK-MAP-UNKNOWN | error | A Clymene LoB of the mapping is neither in the ELTs nor in the supplementation. | Correct the name (the import writes a dot where Clymene has a space). |
| CHK-MAP-MISSING | error | A LoB of the ELTs or of the supplementation is not in the mapping: its losses would be left out of the catfiles. | Add a row for it. |
| CHK-CATFILE-SEGMENT | warning | A segment of the mapping has a `_` in its name: as R, the segment of a catfile is the text before the first `_` (Non_Life -> Non), its LoBs go to that catfile. | Name the segments without `_`. |

## Supplementation

Files of the supplementation folder: miss factors, correlation matrix, scenarios and
`Distributions_LoB.csv` (fitted LoBs), custom table (custom LoBs). The decimal mark and the
separator are found in each file.

| Code | Level | Meaning | What to do |
|---|---|---|---|
| CHK-SUPP-FILE | error | A file is missing: miss factors, correlation, laws of the fitted LoBs, or both severity files. | Put the files in the supplementation folder. |
| CHK-SUPP-READ | error | A file cannot be read, or mixes decimal marks. | One separator and one decimal mark per file. |
| CHK-SUPP-COLUMNS | error | A column is missing. | Use the columns the message lists. |
| CHK-SUPP-NUMBER | error | A value is not a number. | Correct the value. |
| CHK-SUPP-LOB | error | A LoB name is empty or given twice. | One row (or column) per LoB. |
| CHK-SUPP-LOB-SETS | error | The files do not give the same LoBs, or a fitted LoB has no law. | Every LoB in every file, any order. |
| CHK-SUPP-LOB-SETS | warning | A law is given for a LoB that is not fitted: it is ignored. | Remove the row, or add the LoB to the scenarios. |
| CHK-SUPP-LOB-BOTH | error | A LoB is both fitted (scenarios) and custom. | Keep it in one file. |
| CHK-SUPP-MISS-FACTOR | error | A miss factor is outside [0, 1). | 0: every event hits the LoB; 0.2: 20 % of the events miss it. |
| CHK-SUPP-CORR | error | The correlation matrix is not square with the same LoBs, not symmetric, its diagonal is not 1, a value is outside [-1, 1], or it is not positive semi-definite. | Correct the correlations (e.g. A~B and A~C high but B~C low cannot hold together). |
| CHK-SUPP-CORR-PROPERTY | error | With the property correlation of the sheet Supplementation, the matrix of the LoBs and the property is not positive semi-definite. | Lower the property correlation. |
| CHK-SUPP-SCENARIO | error | A scenario is not consistent: Threshold < 0, RP1 <= 1, RP2 <= RP1, losses not increasing, Limit below Loss_RP2. | Correct the scenario of the LoB. |
| CHK-SUPP-SCENARIO | warning | Limit equals Loss_RP2: every loss beyond RP2 is capped. | Check the limit. |
| CHK-SUPP-LAW | error | Unknown severity law. | Lognormal, Weibull, Generalized Pareto or Pareto Right Truncated. |
| CHK-SUPP-LAW | warning | Pareto Right Truncated has one free parameter and generally cannot match both scenarios. | Prefer Generalized Pareto. |
| CHK-SUPP-CUSTOM | error | The custom table has fewer than two percentiles, percentiles not increasing from 0 to 1, negative losses or losses that decrease. | Percentile 0: threshold of the LoB, percentile 1: its PML. |

Calibration of each RunID of a supplemented YELT run, after the simulation and before the
downsizing (an error stops the run before any catfile). The decision helper gives
CHK-SUPP-FREQUENCY and CHK-SUPP-RP too.

| Code | Level | Meaning | What to do |
|---|---|---|---|
| CHK-SUPP-FREQUENCY | error | The YELT of a RunID has no event with a loss: the frequency of the supplemented LoBs (that of the events with a property loss) cannot be calibrated. | Check the ELTs and the allocation of the RunID. |
| CHK-SUPP-FIT | error | The law chosen for a LoB cannot be fitted on its scenarios. | Choose another law: the message lists those fitted and their errors. |
| CHK-SUPP-RP | warning | The return period of the first scenario is below the smallest one the frequency of the LoB allows (1 / frequency after the miss factor): the fit is degenerate, as in R. | Give scenarios of return periods above 1 / frequency of the LoB. |
| CHK-SUPP-SCENARIO-GAP | warning | The fitted law misses a scenario loss by more than 1 %. | Check the law: the message lists those reproducing both scenarios. |
| CHK-SUPP-BOUNDED-LAW | warning | The fitted law cannot exceed a loss below the PML (Generalized Pareto with a negative shape). | If larger losses are possible, choose another law or review the scenarios. |

## Decision helper

`python main.py <inputs> <outputs> decision-helper` reads the inputs of the YELT (without the Clymene
mapping) and the supplementation folder, where `Distributions_LoB.csv` is optional: it only gives the
current law of each fitted LoB. The flags are warnings, given for each RunID (the message starts with
it): they are also on the card of the LoB in `decision_helper.html` and in the sheet LoBs of
`decision_helper.xlsx`.

| Code | Level | Meaning | What to do |
|---|---|---|---|
| DH-CURRENT-LAW | warning | `Distributions_LoB.csv` has an unknown law or misses a fitted LoB: no current law is shown for it (the YELT run would stop with CHK-SUPP-LAW or CHK-SUPP-LOB-SETS). | Nothing for the decision helper; copy its proposed `Distributions_LoB.csv` before the YELT run. |
| DH-NO-PROPOSAL | warning | The Lognormal does not reproduce the scenarios of the LoB in every RunID: no law proposed (the proposed file keeps the current law, or leaves it empty). | Choose among the laws that reproduce the scenarios in every RunID, or review the scenarios. |
| DH-LAW-MATTERS | warning | The Lognormal, Weibull and Generalized Pareto differ by more than 10 % at RP 200: the choice of law changes the result. | Look at the curves of the LoB and justify the law chosen. |
| DH-GPD-HEAVY | warning | The Generalized Pareto through the scenarios has a shape of 1 or more (infinite mean): the scenarios imply an extremely heavy tail. | Check Loss2 against Loss1 (Loss2 may be too large, or RP2 too short). |
| DH-GPD-BOUNDED | warning | The Generalized Pareto through the scenarios has a negative shape and stops below the PML. | Check the PML and the scenarios (Loss2 may be too close to Loss1). |
| DH-PML-REACHED | warning | The proposed or the current law reaches the PML at or before RP 200: losses are capped at the PML in the STEC. | Check the PML against the scenarios: is it really reached that often? |

## Previous run

The ELT is given the folder of an import run, the YELT the folder of an ELT run, both written by
this tool (`run_info.json`).

| Code | Level | Meaning | What to do |
|---|---|---|---|
| CHK-CHAIN-RUN | error | The folder is not a run of this tool, its `run_info.json` cannot be read, or it is a run of another type. | Give the folder `<type>_<date>` of the run. |
| CHK-CHAIN-STATUS | error | The run did not complete, or the import waits for the second pass of the custom mapping. | See the logs of that run, run it again (or `import mapping=yes`) and give its new folder. |
| CHK-CHAIN-MATCH | error | The run was made with another entity, peril, conflagration type or currency. | Give a run of the same entity, peril and currency, or correct the sheet General. |
| CHK-CHAIN-VERSION | warning | The run was made by another version of the tool. | Run that step again if its method changed. |
| CHK-CHAIN-AREAS | error | The area folder of the YELT is empty and the ELT run has no copy of its area folder. | Give the area folder of the YELT. |
| CHK-CHAIN-AREA | error | An allocated area has no ELT in the ELT run. | Run the ELT with this area, or give it a weight of 0. |
| CHK-CHAIN-FILE | error | The ELT file of an allocated area, recorded by the ELT run, is no longer in the ELT run folder. | Keep the ELT files in the ELT run folder as the run wrote them, or run the ELT again. |
| CHK-CHAIN-LOBS | error | The ELTs of the allocated areas of a YELT do not have the same LoB columns (R stops: YELT-20). | The ELTs of a YELT come from one ELT run of the tool: run the ELT again with every area. |
| CHK-CHAIN-TNT | error | The largest charge of a severity type is above the largest TNT charge of the ELT of an area. | Lower the cap of the severity file, or run the ELT with larger charges. |
| CHK-CHAIN-LOB | error | A supplemented LoB has the name of a LoB of the ELTs. | Rename the supplemented LoB (e.g. `Supp_<name>`). |
