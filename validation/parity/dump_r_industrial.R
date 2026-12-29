# The industrial sites that the R import extracts for industrial site failure (Conflagration), for the parity of
# tc/exposure/industrial.py (IMP-012, IMP-013) and its benchmark on real o-files (BEN-005).
#
# Usage (R 3.5.2, R_LIBS with the packages of the R tool):
#   Rscript dump_r_industrial.R <R tool folder> <output folder> <o-file folder> <extraction threshold>
#
# Runs the code of the R tool itself, with its options (start/0 - inialization_variable.R line 6, server.R line 9):
#   - icd/1 - load_exposure_data_1.R as dump_r_import.R until line 294 (portfolio, sites, NIV), peril CF;
#   - the industrial block of assess_exposure (start/0 - functions_vulnerability.R, called at line 296 with
#     Conflagration_peril = 2): lines 688-727 (industrial type of each site, sites per type, threshold), then, when
#     a site reaches the threshold, lines 763-825 (area files, YELT_areas_allocation.csv, default selection). The
#     maps (lines 733-760) and the Excel report (line 829) are left out: they change nothing.
# Writes: Industrial_sites_areas/ (the files R wrote); Industrial_1.csv, Industrial_2.csv, Industrial_1_summary.csv,
# Industrial_2_summary.csv, selection.csv (site_list_df, when created; doubles in hexadecimal, or 17 digits with
# TC_DECIMAL17=1; missing as <NA>); selected.csv (selected_idx, NA included); timing.csv (seconds of lines 688-727
# and 763-825). With TC_TIMING_ONLY=1, only timing.csv.

suppressMessages({
  library(data.table)
  library(dplyr)
  library(openxlsx)
})
options(datatable.integer64 = "character", scipen = 20)

args <- commandArgs(trailingOnly = TRUE)
if (length(args) != 4) stop("usage: Rscript dump_r_industrial.R <R tool> <output folder> <o-files> <threshold>")
app_dir <- args[1]
out_dir <- args[2]
expo_data_path <- args[3]
extraction_ind_sites <- as.double(args[4])
peril_type <- "CF"
peril <- "CF"
Notus_Cube <- NULL
dir.create(out_dir, showWarnings = FALSE, recursive = TRUE)
global_output <- normalizePath(out_dir, winslash = "/")
source(file.path(app_dir, "start", "0 - functions_load_gross_clymene_exposure.R"))
invisible(capture.output(source(file.path(app_dir, "start", "0 - functions_vulnerability.R"))))
Clymene_referential <- file.path(app_dir, "www", "CLYMENE_REFERENCE_TABLES.xlsx")

code <- readLines(file.path(app_dir, "icd", "1 - load_exposure_data_1.R"), warn = FALSE)
functions <- readLines(file.path(app_dir, "start", "0 - functions_vulnerability.R"), warn = FALSE)
expect <- function(lines, line, text) {
  if (!grepl(text, lines[line], fixed = TRUE)) stop(sprintf("line %d is not '%s': update the line numbers", line, text))
}
expect(code, 18, 'if (peril==""){')
expect(code, 43, "Clymene_referential<-read_all_sheets(Clymene_referential")
expect(code, 59, "Clymene_table_labels<-read_all_sheets")
expect(code, 74, "O_FILE_LAYER_COVERED_PERIL")
expect(code, 86, "# LOAD O_FILEs")
expect(code, 185, "PTF$LAYER_SITE_EXCLUSION <- NULL")
expect(code, 191, 'print("Prepare manual STEC_LoB & Sites mapping files...")')
expect(code, 257, "rm(tmp_layer_originalId)")
expect(code, 266, 'print("Assessing portfolio TIV and NIV...")')
expect(code, 294, "PTF$SITE[,RESOLUTION:=1]")
expect(code, 296, "assess_exposure(PTF")
expect(functions, 684, 'if(peril_type=="CF" & Conflagration_peril==2 & (Import == TRUE)){')
expect(functions, 688, "mapping_Industrial_CF <- Clymene_referential$OCCUPANCY")
expect(functions, 727, "l_tmp_industrial_2<-(Industrial_2$NIV>=extraction_ind_sites)")
expect(functions, 729, "if (any(l_tmp_industrial_2)){")
expect(functions, 763, 'Industrial_area_path<-paste0(global_output,"/Industrial_sites_areas")')
expect(functions, 825, "site_list_df$name <- paste(")
run <- function(lines, text) invisible(capture.output(eval(parse(text = lines), envir = globalenv())))
run(code[43])
run(code[18:37])
run(code[59:72])
run(code[74:84])
run(code[86:185])
run(code[191:257])
run(code[266:294])
types <- system.time(run(functions[688:727]))[["elapsed"]]
areas <- 0
if (any(l_tmp_industrial_2)) areas <- system.time(run(functions[763:825]))[["elapsed"]]
fwrite(data.table(step = c("lines 688-727", "lines 763-825"), seconds = c(types, areas)),
       file.path(out_dir, "timing.csv"))
if (Sys.getenv("TC_TIMING_ONLY") == "1") quit(save = "no", status = 0)

hex <- function(x) {
  out <- sprintf(if (Sys.getenv("TC_DECIMAL17") == "1") "%.17g" else "%a", as.numeric(x))
  out[is.na(x)] <- "<NA>"
  out
}
dump <- function(table, name) {
  data <- as.data.table(copy(table))
  for (column in names(data)) {
    if (is.numeric(data[[column]])) set(data, j = column, value = hex(data[[column]]))
  }
  fwrite(data, file.path(out_dir, paste0(name, ".csv")), na = "<NA>")
}
dump(Industrial_1, "Industrial_1")
dump(Industrial_2, "Industrial_2")
dump(Industrial_1_summary, "Industrial_1_summary")
dump(Industrial_2_summary, "Industrial_2_summary")
if (exists("site_list_df")) {
  dump(site_list_df, "selection")
  fwrite(data.table(selected = selected_idx), file.path(out_dir, "selected.csv"), na = "<NA>")
}
