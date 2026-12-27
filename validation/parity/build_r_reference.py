"""R reference of the migration: the R outputs the Python tool is compared with, frozen once.

The R reference is the R tool without interface (tag headless-v1.0-evidence, R 3.5.2). Its 145 test
cases were run and proven identical to the Shiny tool (test campaigns of 2026-12-26). This script
freezes what the parity of each phase needs, in ../o_py_terror_migration/r_reference/:

    cases/<ID>/                 R outputs of each test case, copied from the test campaign that proved it
                                (run folder, parameter file, console); cases/index.csv: one row per case
    exposure/<source>/          the exposure saved by the R import (object PTF of the RData), one CSV per
                                table, doubles in hexadecimal (dump_r_exposure.R); <source> is a case ID of
                                the import or frozen_<name> for the frozen exposures of the test inputs
    full_yelt/<ID>/             base YELT cases run again with save_full_yelt = TRUE: the full-size YELT
                                before downsizing (phases 5 and 6), same parameters otherwise
    manifest.csv                every file of the reference with its size and SHA-256
    reference.txt               R version, R tool commit, tag, date, campaigns used

Usage:
    python3 validation/parity/build_r_reference.py all          everything (about 5 minutes)
    python3 validation/parity/build_r_reference.py cases        copy the case outputs
    python3 validation/parity/build_r_reference.py exposure     export the exposure RData files
    python3 validation/parity/build_r_reference.py full-yelt    run the full-size YELT cases
    python3 validation/parity/build_r_reference.py manifest     write manifest.csv and reference.txt
    python3 validation/parity/build_r_reference.py check        compare the files with manifest.csv

Nothing is deleted outside the folder of the reference; a part is rebuilt only when its folder does
not exist yet (remove it by hand to rebuild it).
"""

import csv
import hashlib
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paths import (PARITY_DIR, R_REFERENCE_CAMPAIGNS, R_REFERENCE_DIR, R_REFERENCE_TAG, R_TEST_CAMPAIGNS,  # noqa: E402
                   R_TEST_INPUTS, R_TOOL_DIR, R_VERSION_REQUIRED, r_binary, r_environment)

CASES_DIR = R_REFERENCE_DIR / "cases"
EXPOSURE_DIR = R_REFERENCE_DIR / "exposure"
FULL_YELT_DIR = R_REFERENCE_DIR / "full_yelt"
MANIFEST = R_REFERENCE_DIR / "manifest.csv"
REFERENCE_INFO = R_REFERENCE_DIR / "reference.txt"
CASE_FILES = ("params_headless.csv", "headless_console.txt")      # besides the run folder headless/
# Base YELT cases run again with the full-size YELT saved: terrorism (weighting 1 and 0), gas leak,
# industrial, and the supplementation on each peril
FULL_YELT_CASES = ("YLT-01", "YLT-02", "YLT-41", "YLT-45", "SUP-01", "SUP-24", "SUP-25")


def catalogue():
    """The 145 cases of the R test catalogue (tests/catalogue.csv of the tag), in order."""
    text = subprocess.run(["git", "-C", str(R_TOOL_DIR), "show", f"{R_REFERENCE_TAG}:tests/catalogue.csv"],
                          capture_output=True, text=True, check=True).stdout
    return list(csv.DictReader(text.splitlines()))


def campaign_results():
    """{case id: (campaign, result row)} from the first reference campaign that proved the case (PASS)."""
    found = {}
    for campaign in R_REFERENCE_CAMPAIGNS:
        results = R_TEST_CAMPAIGNS / campaign / "results.csv"
        with open(results, newline="", encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                if row["verdict"] == "PASS" and row["id"] not in found:
                    found[row["id"]] = (campaign, row)
    return found


def _inside_reference(path):
    """Guard: every path written or removed by this script is inside the reference folder."""
    path = Path(path).resolve()
    if R_REFERENCE_DIR.resolve() not in path.parents and path != R_REFERENCE_DIR.resolve():
        raise RuntimeError(f"refused: {path} is outside {R_REFERENCE_DIR}")
    return path


def copy_cases():
    """cases/<ID>/ for every case of the catalogue, and cases/index.csv."""
    if CASES_DIR.exists():
        print(f"cases: already there ({CASES_DIR}), not rebuilt")
        return
    rows, results = [], campaign_results()
    missing = [case["id"] for case in catalogue() if case["id"] not in results]
    if missing:
        sys.exit(f"cases not proven by the reference campaigns {R_REFERENCE_CAMPAIGNS}: {missing}")
    for case in catalogue():
        campaign, result = results[case["id"]]
        source = R_TEST_CAMPAIGNS / campaign / case["id"]
        target = _inside_reference(CASES_DIR / case["id"])
        target.mkdir(parents=True)
        if (source / "headless").is_dir():
            shutil.copytree(source / "headless", target / "headless")
        for name in CASE_FILES:
            if (source / name).is_file():
                shutil.copy2(source / name, target / name)
        files = [path for path in target.rglob("*") if path.is_file()]
        rows.append({**{key: case[key] for key in ("id", "group", "step", "peril", "title", "mode", "expected")},
                     "campaign": campaign, "verdict": result["verdict"], "r_exit": result["hl_exit"],
                     "r_error": result["hl_error"], "r_seconds": result["hl_seconds"], "n_files": len(files),
                     "bytes": sum(path.stat().st_size for path in files)})
        print(f"  {case['id']}: {len(files)} files from {campaign}")
    write_csv(CASES_DIR / "index.csv", rows)
    print(f"cases: {len(rows)} cases copied into {CASES_DIR}")


def run_r(arguments, console, cwd):
    """Run R 3.5.2 as the R test runner did (R --vanilla --slave -f <script> --args ...)."""
    command = [str(r_binary()), "--vanilla", "--slave", "-f", *arguments]
    start = time.perf_counter()
    with open(console, "w", encoding="utf-8") as handle:
        process = subprocess.run(command, stdout=handle, stderr=subprocess.STDOUT, cwd=cwd, env=r_environment())
    return process.returncode, time.perf_counter() - start


def check_r_version():
    version = subprocess.run([str(r_binary()), "--version"], capture_output=True, text=True).stdout.splitlines()[0]
    if f"R version {R_VERSION_REQUIRED}." not in version:
        sys.exit(f"R {R_VERSION_REQUIRED} is needed for the R reference, found: {version} ({r_binary()})")
    return version


def export_exposure():
    """exposure/<source>/ for every exposure RData of the import cases and of the frozen inputs."""
    if EXPOSURE_DIR.exists():
        print(f"exposure: already there ({EXPOSURE_DIR}), not rebuilt")
        return
    check_r_version()
    sources = [(f"frozen_{folder.name}", rdata) for folder in sorted((R_TEST_INPUTS / "frozen").glob("exposure_*"))
               for rdata in folder.glob("*Model_inputs_ready.RData")]
    sources += [(case.name, rdata) for case in sorted(CASES_DIR.iterdir()) if case.is_dir()
                for rdata in sorted(case.glob("headless/*/Inputs/Exposures/*Model_inputs_ready.RData"))]
    rows = []
    for name, rdata in sources:
        target = _inside_reference(EXPOSURE_DIR / name)
        target.mkdir(parents=True)
        code, seconds = run_r([str(PARITY_DIR / "dump_r_exposure.R"), "--args", str(rdata), str(target)],
                              target / "console.txt", cwd=str(target))
        rows.append({"source": name, "rdata": rdata.name, "exit": code, "seconds": round(seconds, 1)})
        print(f"  {name}: exit {code}")
        if code != 0:
            sys.exit(f"export failed for {rdata}: see {target / 'console.txt'}")
    write_csv(EXPOSURE_DIR / "index.csv", rows)
    print(f"exposure: {len(rows)} RData files exported into {EXPOSURE_DIR}")


def run_full_yelt():
    """full_yelt/<ID>/: the base YELT cases run again with save_full_yelt = TRUE."""
    if FULL_YELT_DIR.exists():
        print(f"full-yelt: already there ({FULL_YELT_DIR}), not rebuilt")
        return
    check_r_version()
    rows = []
    for case_id in FULL_YELT_CASES:
        target = _inside_reference(FULL_YELT_DIR / case_id)
        (target / "headless").mkdir(parents=True)
        parameters = read_parameters(CASES_DIR / case_id / "params_headless.csv")
        parameters["output_folder"] = str(target / "headless")
        parameters["save_full_yelt"] = "TRUE"
        write_csv(target / "params_headless.csv", [{"PARAMETER": key, "VALUE": value} for key, value in parameters.items()])
        code, seconds = run_r([str(R_TOOL_DIR / "run_yelt.R"), "--args", str(target / "params_headless.csv")],
                              target / "headless_console.txt", cwd=str(target))
        rows.append({"id": case_id, "exit": code, "seconds": round(seconds, 1)})
        print(f"  {case_id}: exit {code} in {seconds:.0f} s")
        if code != 0:
            sys.exit(f"full-size YELT failed for {case_id}: see {target / 'headless_console.txt'}")
    write_csv(FULL_YELT_DIR / "index.csv", rows)
    print(f"full-yelt: {len(rows)} runs into {FULL_YELT_DIR}")


def read_parameters(path):
    """PARAMETER,VALUE file of the R runners as an ordered dict (comment lines kept out)."""
    with open(path, newline="", encoding="utf-8") as handle:
        return {row["PARAMETER"]: row["VALUE"] for row in csv.DictReader(handle)
                if row["PARAMETER"] and not row["PARAMETER"].startswith("#")}


def write_csv(path, rows):
    path = _inside_reference(path)
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def reference_files():
    return sorted(path for path in R_REFERENCE_DIR.rglob("*")
                  if path.is_file() and path not in (MANIFEST, REFERENCE_INFO))


def write_manifest():
    """manifest.csv (every file, size, SHA-256) and reference.txt (how the reference was made)."""
    rows = [{"path": path.relative_to(R_REFERENCE_DIR).as_posix(), "bytes": path.stat().st_size, "sha256": sha256(path)}
            for path in reference_files()]
    write_csv(MANIFEST, rows)
    commit = subprocess.run(["git", "-C", str(R_TOOL_DIR), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    model_diff = subprocess.run(["git", "-C", str(R_TOOL_DIR), "diff", "--stat", R_REFERENCE_TAG, "HEAD", "--",
                                 "start", "icd", "elt", "yelt", "supplementation", "data_visualisation", "headless",
                                 "run_import.R", "run_elt.R", "run_yelt.R", "run_visualisation.R"],
                                capture_output=True, text=True).stdout.strip()
    info = [f"date: {datetime.now():%Y-%m-%d %H:%M:%S}",
            f"R: {check_r_version()}",
            f"R tool: {R_TOOL_DIR.name}, commit {commit}, tag {R_REFERENCE_TAG}",
            f"model code changed since the tag: {'no' if not model_diff else model_diff}",
            f"test campaigns (cases): {', '.join(R_REFERENCE_CAMPAIGNS)}",
            f"full-size YELT cases: {', '.join(FULL_YELT_CASES)}",
            f"files: {len(rows)}, bytes: {sum(row['bytes'] for row in rows)}"]
    _inside_reference(REFERENCE_INFO).write_text("\n".join(info) + "\n", encoding="utf-8")
    print(f"manifest: {len(rows)} files")


def check_manifest():
    """Differences between the files of the reference and manifest.csv: (missing, changed, extra)."""
    with open(MANIFEST, newline="", encoding="utf-8") as handle:
        expected = {row["path"]: row for row in csv.DictReader(handle)}
    present = {path.relative_to(R_REFERENCE_DIR).as_posix(): path for path in reference_files()}
    missing = sorted(set(expected) - set(present))
    extra = sorted(set(present) - set(expected))
    changed = sorted(name for name in set(expected) & set(present)
                     if int(expected[name]["bytes"]) != present[name].stat().st_size
                     or expected[name]["sha256"] != sha256(present[name]))
    return missing, changed, extra


def main(command):
    R_REFERENCE_DIR.mkdir(parents=True, exist_ok=True)
    if command in ("cases", "all"):
        copy_cases()
    if command in ("exposure", "all"):
        export_exposure()
    if command in ("full-yelt", "all"):
        run_full_yelt()
    if command in ("manifest", "all"):
        write_manifest()
    if command == "check":
        missing, changed, extra = check_manifest()
        print(f"missing {len(missing)}, changed {len(changed)}, extra {len(extra)}")
        return 1 if missing or changed or extra else 0
    return 0


if __name__ == "__main__":
    choices = ("all", "cases", "exposure", "full-yelt", "manifest", "check")
    if len(sys.argv) != 2 or sys.argv[1] not in choices:
        sys.exit(f"usage: python3 validation/parity/build_r_reference.py {{{'|'.join(choices)}}}")
    sys.exit(main(sys.argv[1]))
