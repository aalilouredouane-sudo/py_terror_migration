# Validation of the TC tool

Everything that proves the Python tool: the traceable tests, the inventory of the R tool, the R
reference and the comparisons with it, the evidence package of each migration phase. Once the
tool is validated, this folder is archived (git tag and GitHub release) and leaves the main
branch, as for the multiline tool.

## Folder structure

```
validation/
├── migration_plan.md          # plan of the migration and decisions taken
├── paths.py                   # folders of the repository, of the R tool, of R 3.5.2 and of the outputs
├── run_tests.py               # runs every test, writes the catalogue and a stored test report
├── build_evidence_package.py  # evidence package per migration phase (Excel + Word)
├── tests/                     # traceable tests (rules in docs/testing.md)
│   ├── evidence.py            # documented test case recording numerical evidence
│   ├── phases.py              # migration phases: their tests and the R elements they replace
│   └── test_*.py
├── inventory/                 # inventory of the R tool
│   ├── scan_r_tool.py         # facts: files, functions, callers, live or dead
│   ├── r_classification.py    # where every R file, section and function goes, or why it does not
│   └── build_r_inventory.py   # writes docs/r_inventory.md
├── parity/                    # R reference and comparisons with R
│   ├── build_r_reference.py   # freezes the R outputs used by the parity (cases, exposure, full YELT)
│   └── dump_r_exposure.R      # exposure RData -> one CSV per table, exact doubles
└── docs/
    ├── testing.md             # test documentation rules, R reference
    ├── test_catalogue.md      # generated catalogue of every test
    ├── r_inventory.md         # generated inventory of the R tool
    └── r_differences.md       # every difference between the R tool and the Python tool
```

The outputs (test reports, R reference, parity reports, evidence packages) are written outside
the repository, in `../o_py_terror_migration/`.

## Running the tests

From the repository folder:

```
python3 validation/run_tests.py                       # full suite, catalogue and stored report
cd validation && python3 -m unittest discover tests   # plain unittest, nothing stored
python3 validation/build_evidence_package.py          # evidence package of every completed phase
python3 validation/inventory/build_r_inventory.py     # inventory of the R tool, after a classification change
python3 validation/parity/build_r_reference.py all    # R reference (once; needs R 3.5.2)
```

The tests of the inventory need the R tool next to the repository (`../r_terror_shiny_cancellation`),
the tests of the R reference need the R reference (`../o_py_terror_migration/r_reference`); both are
skipped when they are not there. See [docs/testing.md](docs/testing.md).
