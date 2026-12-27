"""Terrorism & Conflagration (TC) man-made CAT model - entry point.

Entities never edit this file: every setting is read from parameters.xlsx, in the input folder
(one sheet per run type). The only option of the command line is mapping=yes (see below).

Usage (command prompt in the tool folder; "py" instead of "python" on Windows if python is not found):
    python main.py <inputs> <outputs> import
        step 1: Clymene exposure (o-files), financial conditions, LoB / segment mapping
    python main.py <inputs> <outputs> import mapping=yes
        step 1, second pass of the custom mapping: run it after editing the mapping files
        written by the first pass (parameters.xlsx is not changed between the two passes)
    python main.py <inputs> <outputs> elt
        step 2: loss of every exposed site for each attack point and each TNT charge
    python main.py <inputs> <outputs> yelt
        step 3: yearly simulation, catfiles, supplementation of the non-property LoBs
    python main.py <inputs> <outputs> decision-helper
        which severity law for each supplemented LoB (no simulation)

<inputs>  : input folder, holding parameters.xlsx
<outputs> : output folder; each run writes a new dated folder in it

Packages (see requirements.txt): installed at the first run when missing, from the "packages"
folder next to this file when there is one (no internet needed), from the internet otherwise.
"""

import argparse
import importlib.util
import subprocess
import sys
from pathlib import Path

MINIMUM_PYTHON = (3, 11)
PROJECT_DIR = Path(__file__).resolve().parent
OFFLINE_PACKAGES_DIR = PROJECT_DIR / "packages"    # wheels of tc_packages_py3XX.zip

# pip package name -> import name
REQUIRED_PACKAGES = {
    "numpy": "numpy",
    "scipy": "scipy",
    "pandas": "pandas",
    "openpyxl": "openpyxl",
    "polars": "polars",
}

# Run types; tc.run.orchestration.RUN_TYPES holds the same list (not imported before the packages are checked)
RUN_TYPES = ("import", "elt", "yelt", "decision-helper")
MAPPING_OPTION = "mapping=yes"     # second pass of the custom mapping (import only)


def check_python_version():
    """Stop with a clear message on a Python older than MINIMUM_PYTHON."""
    if sys.version_info < MINIMUM_PYTHON:
        sys.exit(f"Python {'.'.join(map(str, MINIMUM_PYTHON))} or later is needed (this is Python "
                 f"{sys.version.split()[0]}): install a recent Python from python.org and run again.")


def python_tag(version_info=None):
    """Tag of the Python version in the wheel names: cp312 for Python 3.12."""
    version_info = version_info or sys.version_info
    return f"cp{version_info[0]}{version_info[1]}"


def offline_wheels(folder=None):
    """Wheels of the packages folder (default OFFLINE_PACKAGES_DIR; empty when there is none)."""
    folder = Path(folder or OFFLINE_PACKAGES_DIR)
    return sorted(folder.glob("*.whl")) if folder.is_dir() else []


def install_command(wheels):
    """pip command: from the packages folder (no internet) when it holds wheels, else from the internet."""
    command = [sys.executable, "-m", "pip", "install"]
    if wheels:
        command += ["--no-index", "--find-links", str(OFFLINE_PACKAGES_DIR)]
    return command + ["-r", str(PROJECT_DIR / "requirements.txt")]


def missing_packages():
    """pip names of the required packages that cannot be imported."""
    return [pip_name for pip_name, module in REQUIRED_PACKAGES.items() if importlib.util.find_spec(module) is None]


def ensure_dependencies():
    """Install the missing third-party packages listed in requirements.txt."""
    missing = missing_packages()
    if not missing:
        return
    wheels = offline_wheels()
    version = f"{sys.version_info[0]}.{sys.version_info[1]}"
    package_zip = f"tc_packages_{python_tag().replace('cp', 'py')}.zip"
    if wheels and not any(f"-{python_tag()}-" in wheel.name for wheel in wheels):
        sys.exit(f"The packages folder ({OFFLINE_PACKAGES_DIR}) is not for this Python (Python {version}): "
                 f"replace it by the one of {package_zip}, or use the portable Python, then run again.")
    source = "the packages folder, no internet needed" if wheels else "the internet"
    print(f"Installing missing packages from {source}: {', '.join(missing)}")
    command = install_command(wheels)
    try:
        subprocess.check_call(command)
    except (OSError, subprocess.CalledProcessError):
        if wheels:
            sys.exit("The packages could not be installed from the packages folder (see the messages above).\n"
                     f"Command: {' '.join(command)}\n"
                     "Check that the folder is the one of your Python version, or use the portable Python.")
        sys.exit("The missing packages could not be installed (no internet access, proxy or rights?).\n"
                 f"Install them once by hand, then run again:\n    {' '.join(command)}\n"
                 f"Without internet: unzip {package_zip} in the tool folder (it creates the packages folder) "
                 "and run again, or use the portable Python.\n"
                 "If your company uses a proxy, ask your IT support for the pip proxy settings.")


def parse_arguments(arguments):
    """Read the command line: <inputs> <outputs> <type> [mapping=yes].

    The option mapping=yes is only accepted with the run type import: it starts the second pass
    of the custom mapping. Any other extra word is refused with the list of what is accepted.
    """
    parser = argparse.ArgumentParser(
        prog="python main.py", description="Terrorism & Conflagration man-made CAT model.",
        epilog=r"example: python main.py D:\TC\inputs_2027 D:\TC\outputs import")
    parser.add_argument("inputs", help="input folder (holds parameters.xlsx)")
    parser.add_argument("outputs", help="output folder: each run writes a new dated folder in it")
    parser.add_argument("type", choices=RUN_TYPES,
                        help="import: exposure; elt: event loss tables; yelt: simulation and catfiles; "
                             "decision-helper: which severity law for each supplemented LoB")
    parser.add_argument("option", nargs="?", default=None,
                        help=f"{MAPPING_OPTION}: second pass of the custom mapping (with import only)")
    options = parser.parse_args(arguments)
    if options.option is not None:
        if options.option.strip().lower().replace(" ", "") != MAPPING_OPTION:
            parser.error(f"unknown option {options.option!r}: the only option is {MAPPING_OPTION}")
        if options.type != "import":
            parser.error(f"{MAPPING_OPTION} goes with the run type import only (second pass of the custom mapping)")
    options.mapping_done = options.option is not None
    options.inputs = Path(options.inputs).expanduser().resolve()
    options.outputs = Path(options.outputs).expanduser().resolve()
    return options


if __name__ == "__main__":
    check_python_version()
    options = parse_arguments(sys.argv[1:])     # a wrong command fails before any installation
    ensure_dependencies()

    if str(PROJECT_DIR) not in sys.path:     # portable Python: its python3XX._pth decides the search path
        sys.path.insert(0, str(PROJECT_DIR))
    from tc.run.orchestration import run

    sys.exit(run(options.inputs, options.outputs, options.type, mapping_done=options.mapping_done))
