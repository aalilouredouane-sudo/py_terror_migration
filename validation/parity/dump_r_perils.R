# Clymene peril ids of a run (PERIL_ID) for each peril code, as the R tool computes them, for IMP-002.
#
# Usage: Rscript dump_r_perils.R <R tool folder> <output csv> <code> [<code> ...]
# Runs start/0 - functions_load_gross_clymene_exposure.R (the peril functions) and icd/1 -
# load_exposure_data_1.R lines 18-37 for each code (peril_type TE; the code is given, as the Import setting
# "Clymene peril" does). Writes code,peril_ids (ids separated by "|", in the order of R).

args <- commandArgs(trailingOnly = TRUE)
app_dir <- args[1]
source(file.path(app_dir, "start", "0 - functions_load_gross_clymene_exposure.R"))
code <- readLines(file.path(app_dir, "icd", "1 - load_exposure_data_1.R"), warn = FALSE)
if (!grepl('if (peril==""){', code[18], fixed = TRUE) || !grepl("PERIL_ID<<-unique(", code[37], fixed = TRUE)) {
  stop("lines 18-37 moved: update the line numbers")
}
rows <- character(0)
for (given in args[-(1:2)]) {
  peril <- given
  peril_type <- "TE"
  eval(parse(text = code[18:37]))
  rows <- c(rows, paste0(given, ",", paste(PERIL_ID, collapse = "|")))
}
writeLines(c("code,peril_ids", rows), args[2])
