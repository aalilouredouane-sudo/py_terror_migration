# The exposure that the R import saves (object PTF of <entity>_<peril>_Model_inputs_ready.RData) and the site
# mapping files it writes, for the parity of the Python import (tc/exposure/mapping.py, tc/exposure/run.py: IMP-008
# to IMP-011) and its benchmark on real o-files (BEN-004).
#
# Usage (R 3.5.2, R_LIBS with the packages of the R tool):
#   Rscript dump_r_import.R <R tool folder> <output folder> <o-file folder> <peril_type TE|CF> <peril iso2>
#                           <sites per mapping file> [<edited mapping folder>] [<Notus cube>]
#
# Runs the code of the R tool itself, with its options (start/0 - inialization_variable.R line 6, server.R line 9):
#   - icd/1 - load_exposure_data_1.R as dump_r_niv.R (lines 43, 18-37, 59-72, 74-84, 86-185, 191-257, 266-294),
#     then lines 301-317: the site mapping files written in <output folder>/mapping/ (assess_exposure, line 296,
#     writes a report and does not change PTF: left out);
#   - with an edited mapping folder (custom mapping, second pass): its files replace those written;
#   - icd/1 - load_mapped_data.R lines 2-82 (mapping files read back, merged on the sites, structure, geocoding).
# Writes: mapping/ (the files R wrote, before any replacement); <TABLE>.csv for every table of PTF (doubles in
# hexadecimal, or 17 digits with TC_DECIMAL17=1; missing as <NA>); tables.csv (table, rows); timing.csv (seconds of
# lines 86-185, 191-257, 266-294, 301-317 and of load_mapped_data.R); stop.txt with the message when load_mapped_data.R stops (no table
# then). With TC_TIMING_ONLY=1, only timing.csv.

suppressMessages({
  library(data.table)
  library(dplyr)
  library(openxlsx)
})
options(datatable.integer64 = "character", scipen = 20)

args <- commandArgs(trailingOnly = TRUE)
if (length(args) < 6) stop("usage: Rscript dump_r_import.R <R tool> <out> <o-files> <TE|CF> <peril> <split> [edited] [cube]")
app_dir <- args[1]
out_dir <- args[2]
expo_data_path <- args[3]
peril_type <- args[4]
peril <- args[5]
site_file_split <- as.integer(args[6])
edited <- if (length(args) >= 7 && nzchar(args[7])) args[7] else NULL
Notus_Cube <- if (length(args) >= 8 && nzchar(args[8])) args[8] else NULL
dir.create(out_dir, showWarnings = FALSE, recursive = TRUE)
mapping_data_path <- paste0(normalizePath(out_dir, winslash = "/"), "/mapping/")
source(file.path(app_dir, "start", "0 - functions_load_gross_clymene_exposure.R"))
invisible(capture.output(source(file.path(app_dir, "start", "0 - functions_vulnerability.R"))))
Clymene_referential <- file.path(app_dir, "www", "CLYMENE_REFERENCE_TABLES.xlsx")

code <- readLines(file.path(app_dir, "icd", "1 - load_exposure_data_1.R"), warn = FALSE)
mapped <- readLines(file.path(app_dir, "icd", "1 - load_mapped_data.R"), warn = FALSE)
expect <- function(lines, line, text) {
  if (!grepl(text, lines[line], fixed = TRUE)) stop(sprintf("line %d is not '%s': update the line numbers", line, text))
}
expect(code, 18, 'if (peril==""){')
expect(code, 37, "PERIL_ID<<-unique(")
expect(code, 43, "Clymene_referential<-read_all_sheets(Clymene_referential")
expect(code, 59, "Clymene_table_labels<-read_all_sheets")
expect(code, 74, "O_FILE_LAYER_COVERED_PERIL")
expect(code, 84, "O_FILE_LAYER_SITE_EXCLUSION")
expect(code, 86, "# LOAD O_FILEs")
expect(code, 185, "PTF$LAYER_SITE_EXCLUSION <- NULL")
expect(code, 191, 'print("Prepare manual STEC_LoB & Sites mapping files...")')
expect(code, 257, "rm(tmp_layer_originalId)")
expect(code, 266, 'print("Assessing portfolio TIV and NIV...")')
expect(code, 294, "PTF$SITE[,RESOLUTION:=1]")
expect(code, 296, "assess_exposure(PTF")
expect(code, 301, "processed_exposure_path<-mapping_data_path")
expect(code, 317, "}")
expect(code, 320, "exposure_mapping_complete<<-FALSE")
expect(mapped, 2, "if(!exposure_mapping_complete){")
expect(mapped, 82, "}")
eval(parse(text = code[43]))
eval(parse(text = code[18:37]))
eval(parse(text = code[59:72]))
eval(parse(text = code[74:84]))
timed <- function(lines) system.time(invisible(capture.output(eval(parse(text = code[lines]),
                                                                    envir = globalenv()))))[["elapsed"]]
seconds <- c("lines 86-185" = timed(86:185), "lines 191-257" = timed(191:257), "lines 266-294" = timed(266:294),
             "lines 301-317" = timed(301:317))
exposure_mapping_complete <- FALSE
exposure_mapping_read <- FALSE
if (Sys.getenv("TC_TIMING_ONLY") != "1") {
  dir.create(file.path(out_dir, "written"), showWarnings = FALSE)
  file.copy(list.files(mapping_data_path, full.names = TRUE), file.path(out_dir, "written"))
}
if (!is.null(edited)) {
  unlink(list.files(mapping_data_path, full.names = TRUE))
  file.copy(list.files(edited, full.names = TRUE), mapping_data_path)
}
global_output <- file.path(out_dir, "rdata")
entity_name <- "PARITY"
failure <- NULL
reading <- system.time(tryCatch(invisible(capture.output(eval(parse(text = mapped[2:82])))),
                                error = function(e) failure <<- conditionMessage(e)))[["elapsed"]]
seconds["load_mapped_data.R"] <- reading
fwrite(data.table(step = names(seconds), seconds = seconds), file.path(out_dir, "timing.csv"))
if (Sys.getenv("TC_TIMING_ONLY") == "1") quit(save = "no", status = 0)
unlink(mapping_data_path, recursive = TRUE)
file.rename(file.path(out_dir, "written"), mapping_data_path)
unlink(global_output, recursive = TRUE)
if (!is.null(failure)) {
  writeLines(failure, file.path(out_dir, "stop.txt"))
  quit(save = "no", status = 0)
}

hex <- function(x) {
  out <- sprintf(if (Sys.getenv("TC_DECIMAL17") == "1") "%.17g" else "%a", as.numeric(x))
  out[is.na(x)] <- "<NA>"
  out
}
rows <- integer(0)
for (table in names(PTF)) {
  data <- copy(PTF[[table]])
  for (column in names(data)) {
    if (is.numeric(data[[column]])) set(data, j = column, value = hex(data[[column]]))
  }
  fwrite(data, file.path(out_dir, paste0(table, ".csv")), na = "<NA>")
  rows[table] <- nrow(data)
}
fwrite(data.table(table = names(rows), rows = rows), file.path(out_dir, "tables.csv"))
