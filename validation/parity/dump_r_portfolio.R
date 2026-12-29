# The portfolio of an import as the R tool builds it, for the parity of tc/exposure/portfolio.py (IMP-001,
# IMP-002) and the benchmark of the import reading (BEN-001).
#
# Usage (R 3.5.2, R_LIBS with the packages of the R tool):
#   Rscript dump_r_portfolio.R <R tool folder> <output folder> <o-file folder> <peril_type TE|CF> [<peril iso2>]
#
# Runs the code of the R tool itself:
#   - start/0 - functions_load_gross_clymene_exposure.R: the peril functions (sourced as the runners do);
#   - icd/1 - load_exposure_data_1.R lines 18-37 (PERIL_ID), 59-72 (columns and types of the o-files),
#     74-84 (o-files found by name), 86-185 (the 11 o-files read with fread and filtered on the peril).
# Writes: peril_ids.csv; <TABLE>.csv for each table of PTF (doubles in hexadecimal, missing as <NA>);
# timing.csv (seconds of lines 86-185). With TC_TIMING_ONLY=1, only timing.csv (benchmark of memory).

suppressMessages({
  library(data.table)
  library(dplyr)
  library(openxlsx)
})

args <- commandArgs(trailingOnly = TRUE)
if (length(args) < 4) stop("usage: Rscript dump_r_portfolio.R <R tool> <output folder> <o-file folder> <TE|CF> [peril]")
app_dir <- args[1]
out_dir <- args[2]
expo_data_path <- args[3]
peril_type <- args[4]
peril <- if (length(args) >= 5) args[5] else ""
dir.create(out_dir, showWarnings = FALSE, recursive = TRUE)
source(file.path(app_dir, "start", "0 - functions_load_gross_clymene_exposure.R"))

code <- readLines(file.path(app_dir, "icd", "1 - load_exposure_data_1.R"), warn = FALSE)
expect <- function(line, text) {
  if (!grepl(text, code[line], fixed = TRUE)) stop(sprintf("line %d is not '%s': update the line numbers", line, text))
}
expect(18, 'if (peril==""){')
expect(37, "PERIL_ID<<-unique(")
expect(59, "Clymene_table_labels<-read_all_sheets")
expect(74, "O_FILE_LAYER_COVERED_PERIL")
expect(84, "O_FILE_LAYER_SITE_EXCLUSION")
expect(86, "# LOAD O_FILEs")
expect(185, "PTF$LAYER_SITE_EXCLUSION <- NULL")
eval(parse(text = code[18:37]))
eval(parse(text = code[59:72]))
eval(parse(text = code[74:84]))
seconds <- system.time(invisible(capture.output(eval(parse(text = code[86:185])))))[["elapsed"]]
if (Sys.getenv("TC_TIMING_ONLY") == "1") {          # benchmark: time and memory of the R lines only
  fwrite(data.table(step = "lines 86-185", seconds = seconds), file.path(out_dir, "timing.csv"))
  quit(save = "no", status = 0)
}

# doubles in hexadecimal; with TC_DECIMAL17=1 in decimal with 17 significant digits (also exact, read faster by the
# comparison of the large o-files of BEN-001)
hex <- function(x) {
  out <- sprintf(if (Sys.getenv("TC_DECIMAL17") == "1") "%.17g" else "%a", as.numeric(x))
  out[is.na(x)] <- "<NA>"
  out
}
write_table <- function(dt, path) {
  dt <- copy(dt)
  for (column in names(dt)) {
    if (is.numeric(dt[[column]])) set(dt, j = column, value = hex(dt[[column]]))
  }
  fwrite(dt, path, na = "<NA>")
}

fwrite(data.table(peril_id = PERIL_ID), file.path(out_dir, "peril_ids.csv"))
for (table in names(PTF)) write_table(as.data.table(PTF[[table]]), file.path(out_dir, sprintf("%s.csv", table)))
fwrite(data.table(step = "lines 86-185", seconds = seconds), file.path(out_dir, "timing.csv"))
