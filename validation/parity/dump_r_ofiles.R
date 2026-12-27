# The o-files and the Notus cube as the R tool reads them, for the parity of tc/inputs/ofiles.py
# (tests OFL-001 and NOT-001).
#
# Usage (R 3.5.2, R_LIBS with the packages of the R tool):
#   Rscript dump_r_ofiles.R <R tool folder> <output folder> <o-file folder> <Notus cube> [<Notus cube> ...]
#
# Runs the code of the R tool itself, taken from icd/1 - load_exposure_data_1.R:
#   - lines 59-72: the columns and types of www/CLYMENE_OFILE_REFERENCE.xlsx (Clymene_table_labels);
#   - lines 74-84: the o-files found by the end of their name;
#   - each call fread(O_FILE_..., na.strings = "NULL", select = ...) of the file, as written in the file,
#     without the filters that follow it (the filters belong to the import, phase 2);
#   - lines 278-283: the Notus cube read and aggregated per site.
# Writes: labels.csv (table, column, type); ofile_<TABLE>.csv (doubles in hexadecimal, missing as <NA>);
# notus_<i>.csv (SiteId, BValue, CValue, IValue, TIV, NIV in hexadecimal) or notus_<i>.txt (R error).

suppressMessages({
  library(data.table)
  library(dplyr)
  library(openxlsx)
})

args <- commandArgs(trailingOnly = TRUE)
if (length(args) < 3) stop("usage: Rscript dump_r_ofiles.R <R tool folder> <output folder> <o-file folder> [cube ...]")
app_dir <- args[1]
out_dir <- args[2]
expo_data_path <- args[3]
cubes <- args[-(1:3)]
dir.create(out_dir, showWarnings = FALSE, recursive = TRUE)
source(file.path(app_dir, "icd", "1- functions_load_gross_clymene_exposure.R"))

code <- readLines(file.path(app_dir, "icd", "1 - load_exposure_data_1.R"), warn = FALSE)
expect <- function(line, text) {
  if (!grepl(text, code[line], fixed = TRUE)) stop(sprintf("line %d is not '%s': update the line numbers", line, text))
}
expect(59, "Clymene_table_labels<-read_all_sheets")
expect(74, "O_FILE_LAYER_COVERED_PERIL")
expect(84, "O_FILE_LAYER_SITE_EXCLUSION")
expect(279, "cube_NIV_notus_bis <- cube_NIV_notus")
eval(parse(text = code[59:72]))
eval(parse(text = code[74:84]))

hex <- function(x) {
  out <- sprintf("%a", as.numeric(x))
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

labels <- rbindlist(lapply(names(Clymene_table_labels), function(table) {
  data.table(table = table, column = names(Clymene_table_labels[[table]]), type = unname(Clymene_table_labels[[table]]))
}))
fwrite(labels, file.path(out_dir, "labels.csv"))

# each "PTF$<TABLE> <- fread(...)" of the file, its fread call evaluated as written
calls <- regmatches(code, regexpr("PTF\\$[A-Z_]+ <- fread\\(O_FILE_[A-Z_]+,[^%]*\\)", code))
if (length(calls) != 11) stop(sprintf("%d fread calls found instead of 11", length(calls)))
for (call in calls) {
  table <- sub("^PTF\\$([A-Z_]+) <- .*$", "\\1", call)
  dt <- eval(parse(text = sub("^PTF\\$[A-Z_]+ <- ", "", call)))
  write_table(as.data.table(dt), file.path(out_dir, sprintf("ofile_%s.csv", table)))
}

for (index in seq_along(cubes)) {
  cube_NIV_notus <- fread(cubes[index])
  result <- tryCatch({
    eval(parse(text = code[279:282]))
    NULL
  }, error = function(e) conditionMessage(e))
  if (is.null(result)) {
    write_table(cube_NIV_notus_bis, file.path(out_dir, sprintf("notus_%d.csv", index)))
  } else {
    writeLines(result, file.path(out_dir, sprintf("notus_%d.txt", index)))
  }
}
