# TC tool

Python version of the PS6 CAT Man-Made **Terrorism & Conflagration** tool: terrorism, gas leak
and industrial site failure.

**Migration in progress**: the command line and the run folder are in place; the steps come phase
by phase (see `../validation/migration_plan.md`). A run type that is not there yet stops with
exit code 3 and says which phase brings it.

## Command

From a command prompt in this folder ("py" instead of "python" on Windows if python is not found):

```
python main.py <inputs> <outputs> import                 step 1: exposure
python main.py <inputs> <outputs> import mapping=yes     step 1, second pass of the custom mapping
python main.py <inputs> <outputs> elt                    step 2: event loss tables
python main.py <inputs> <outputs> yelt                   step 3: simulation, catfiles, supplementation
python main.py <inputs> <outputs> decision-helper        severity law of each supplemented LoB
```

- `<inputs>`: the folder that holds `parameters.xlsx`. The input files can be anywhere:
  `parameters.xlsx` gives their paths.
- `<outputs>`: each run writes a new folder `<type>_<date>` in it, with `logs/run.log` (every
  message of the run) and `logs/input_checks.csv` (every problem found in the inputs).

| Exit code | Meaning |
|---|---|
| 0 | the run is complete |
| 1 | the inputs have errors: nothing was calculated, see `logs/input_checks.csv` |
| 2 | the run stopped on an unexpected error, see the end of `logs/run.log` |
| 3 | the run type is not available yet in this version |

## Choosing the severity laws of the supplementation

`decision-helper` reads the same `parameters.xlsx` as `yelt` (sheets YELT and Supplementation) and
the supplementation folder, where `Distributions_LoB.csv` is optional. It simulates the property
YELT of every RunID as `yelt` does (the frequency of a supplemented LoB is the one of the YELT of
its RunID), fits every law on the scenarios of every LoB and writes:

- `decision_helper.html`: how to choose, a summary of the LoBs, and a card per RunID and LoB (OEP
  of every law against the scenarios and the PML, what each law implies, flags);
- `decision_helper.xlsx` and `details/decision_helper_*.csv`: the same figures in tables;
- `proposed_inputs/Distributions_LoB.csv`: the Lognormal for every LoB it reproduces in every
  RunID; copy it into the supplementation folder (change a law where you have a reason to), then
  run `yelt` with Supplementation = Yes.

Every check code of `logs/input_checks.csv` is explained in [checks.md](checks.md): what it means
and what to do.

Python 3.11 or later. The packages (`requirements.txt`) are installed at the first run when they
are missing.
