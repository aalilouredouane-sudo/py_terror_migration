# The sites of an import with their attributes and split values as the R tool builds them, for the parity of
# tc/exposure/sites.py (IMP-003) and its benchmark on real o-files (BEN-002).
#
# Usage (R 3.5.2, R_LIBS with the packages of the R tool):
#   Rscript dump_r_sites.R <R tool folder> <output folder> <o-file folder> <peril_type TE|CF> [<peril iso2>]
#
# Runs the code of the R tool itself:
#   - start/0 - functions_load_gross_clymene_exposure.R: the peril functions and read_all_sheets;
#   - icd/1 - load_exposure_data_1.R line 43 (Clymene referentials of www/CLYMENE_REFERENCE_TABLES.xlsx), lines
#     18-37, 59-72, 74-84, 86-185 (portfolio, as dump_r_portfolio.R), then 191-257 (attributes of the sites, split
#     of the values, STEC_LOB, LayerOriginalId).
# Writes: SITE.csv (doubles in hexadecimal, or 17 digits with TC_DECIMAL17=1; missing as <NA>); timing.csv
# (seconds of lines 191-257). With TC_TIMING_ONLY=1, only timing.csv.

suppressMessages({
  library(data.table)
  library(dplyr)
  library(openxlsx)
})

args <- commandArgs(trailingOnly = TRUE)
if (length(args) < 4) stop("usage: Rscript dump_r_sites.R <R tool> <output folder> <o-file folder> <TE|CF> [peril]")
app_dir <- args[1]
out_dir <- args[2]
expo_data_path <- args[3]
peril_type <- args[4]
peril <- if (length(args) >= 5) args[5] else ""
dir.create(out_dir, showWarnings = FALSE, recursive = TRUE)
source(file.path(app_dir, "start", "0 - functions_load_gross_clymene_exposure.R"))
Clymene_referential <- file.path(app_dir, "www", "CLYMENE_REFERENCE_TABLES.xlsx")

code <- readLines(file.path(app_dir, "icd", "1 - load_exposure_data_1.R"), warn = FALSE)
expect <- function(line, text) {
  if (!grepl(text, code[line], fixed = TRUE)) stop(sprintf("line %d is not '%s': update the line numbers", line, text))
}
expect(18, 'if (peril==""){')
expect(37, "PERIL_ID<<-unique(")
expect(43, "Clymene_referential<-read_all_sheets(Clymene_referential")
expect(59, "Clymene_table_labels<-read_all_sheets")
expect(74, "O_FILE_LAYER_COVERED_PERIL")
expect(84, "O_FILE_LAYER_SITE_EXCLUSION")
expect(86, "# LOAD O_FILEs")
expect(185, "PTF$LAYER_SITE_EXCLUSION <- NULL")
expect(191, 'print("Prepare manual STEC_LoB & Sites mapping files...")')
expect(257, "rm(tmp_layer_originalId)")
eval(parse(text = code[43]))
eval(parse(text = code[18:37]))
eval(parse(text = code[59:72]))
eval(parse(text = code[74:84]))
invisible(capture.output(eval(parse(text = code[86:185]))))
seconds <- system.time(invisible(capture.output(eval(parse(text = code[191:257])))))[["elapsed"]]
fwrite(data.table(step = "lines 191-257", seconds = seconds), file.path(out_dir, "timing.csv"))
if (Sys.getenv("TC_TIMING_ONLY") == "1") quit(save = "no", status = 0)

hex <- function(x) {
  out <- sprintf(if (Sys.getenv("TC_DECIMAL17") == "1") "%.17g" else "%a", as.numeric(x))
  out[is.na(x)] <- "<NA>"
  out
}
site <- copy(PTF$SITE)
for (column in names(site)) {
  if (is.numeric(site[[column]])) set(site, j = column, value = hex(site[[column]]))
}
fwrite(site, file.path(out_dir, "SITE.csv"), na = "<NA>")
