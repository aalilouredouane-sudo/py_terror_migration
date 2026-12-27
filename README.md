# py_terror_migration

Python version of the **PS6 CAT Man-Made Terrorism & Conflagration (TC)** tool (AXA GRM).
It covers three perils: terrorism, gas leak and industrial site failure (both conflagration).

The tool has three steps, each run on its own:

| Step | What it does |
|---|---|
| `import` | reads the Clymene exposure (o-files), applies the financial conditions and the LoB / segment mapping |
| `elt` | computes the loss of every exposed site for each attack point of each area and each TNT charge |
| `yelt` | simulates the events per year, downsizes to 50 000 years, writes the ReMetrica catfiles, adds the non-property LoBs (supplementation) |

```
python main.py <inputs> <outputs> <type>
```

## Status

Migration in progress, phase by phase. Done: phase 0 (foundation: command line, run folder, logs,
test framework, inventory of the R tool, R reference). The phases, the parity strategy with R and
the decisions taken are in [validation/migration_plan.md](validation/migration_plan.md).

- Using the tool: [tool/README.md](tool/README.md)
- Validation (tests, inventory of the R tool, R reference, evidence): [validation/README.md](validation/README.md)

The R reference is the R tool without the Shiny interface, tag `headless-v1.0-evidence` of the
repository `r_terror_shiny_cancellation`, run under R 3.5.2.

## Layout (target)

| Folder | Content | For |
|---|---|---|
| `tool/` | `main.py`, the `tc` package, its documentation and non-regression test | the entities |
| `templates/` | `parameters.xlsx`, example inputs | the entities |
| `validation/` | tests, parity with R, evidence per phase; archived in a tag and removed at the end of the migration | the model owner |
