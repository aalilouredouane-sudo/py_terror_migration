# The ELTs of a YELT run as R reads and weights them, for the parity of tc/yelt/elts.py (YLT-004).
#
# Usage (R 3.5.2):
#   Rscript dump_r_weights.R <R tool folder> <cases.csv> <output folder>
#
# cases.csv: case, peril_type (TE or CF), weighting (0 or 1), elt_folder, area_folder, weights_file (empty: the
# www/WEIGHTS_DISTRIBUTION.xlsx of the R tool). For each case, evaluates the lines of the R tool itself, checked by
# their first words:
#   - yelt/3 - retreatement_yelt_first.R lines 17-45 (ELTs read and cleaned) and 145-157 (area files read);
#   - yelt/3 - yelt_generation.R lines 6 (cities), 8-18 (weights) and 131-219 (weighting 0 and 1), with
#     Clymene_referential$YELT_AREA_PROFILE read from www/CLYMENE_REFERENCE_TABLES.xlsx as icd/1 does, id_run
#     "Central" and global_output the folder of the case.
# Writes in <output folder>/<case>/: tables/<area>.csv (each ELT after the weighting, fwrite), tables_hex/<area>.csv
# (the same, doubles in hexadecimal, missing as <NA>), methods.csv (area,
# method: entity_weights or osm_weights), the Inputs/Weighted_ELTs/Run_Central/<area>.csv R writes itself
# (Terrorism, weighting 1), and error.txt when R stops.

suppressMessages({
  library(data.table)
  library(openxlsx)
  library(stringr)
})

options(scipen = 20)          # as every run of the R tool (headless/common.R line 44, server.R line 9)
args <- commandArgs(trailingOnly = TRUE)
if (length(args) != 3) stop("usage: Rscript dump_r_weights.R <R tool> <cases.csv> <output folder>")
app_dir <- args[1]
cases <- fread(args[2], colClasses = "character")
out_dir <- args[3]

expect <- function(lines, line, text) {
  if (!grepl(text, lines[line], fixed = TRUE)) stop(sprintf("line %d is not '%s': update the line numbers", line, text))
}
first <- readLines(file.path(app_dir, "yelt", "3 - retreatement_yelt_first.R"), warn = FALSE)
expect(first, 17, 'elt_list<-list.files(path=expo_data_path,pattern="_ELT_",full.names=TRUE)')
expect(first, 45, "})")
expect(first, 145, 'tmp_csv <- list.files(geog_area,pattern=".csv",full.names=TRUE)')
expect(first, 157, 'names(AREA) <- gsub(".csv","",basename(tmp_csv))')
generation <- readLines(file.path(app_dir, "yelt", "3 - yelt_generation.R"), warn = FALSE)
expect(generation, 6, 'cities_referential <- fread(paste0(app_dir,"/www/Referentiel_villes_osm.csv"))')
expect(generation, 8, 'if(weight_referential==""){')
expect(generation, 18, "weights_classes <- weight_referential$CLASSES_mapping$class")
expect(generation, 131, "if (enable_weights==0){")
expect(generation, 219, "  }")
expect(generation, 221, "}else if (enable_weights==2){")

source(file.path(app_dir, "start", "0 - functions_load_gross_clymene_exposure.R"))
metric_names <- c("NIV_AXA", "NIV_200", "NIV_1000")
metric_names_old <- c("TIV", "NIV", "NIV_100", "RISKS", "RADIUS")
Clymene_referential <- read_all_sheets(file.path(app_dir, "www", "CLYMENE_REFERENCE_TABLES.xlsx"),
                                       sheet_names = c("YELT_AREA_PROFILE"))

run <- function(lines) invisible(capture.output(eval(parse(text = lines), envir = globalenv())))
for (k in seq_len(nrow(cases))) {
  case <- cases$case[k]
  global_output <- file.path(out_dir, case)
  dir.create(file.path(global_output, "Inputs"), showWarnings = FALSE, recursive = TRUE)
  expo_data_path <- cases$elt_folder[k]
  geog_area <- cases$area_folder[k]
  peril_type <- cases$peril_type[k]
  enable_weights <- as.integer(cases$weighting[k])
  weight_referential <- cases$weights_file[k]
  id_run <- "Central"
  outcome <- tryCatch({
    run(first[17:45])
    run(first[145:157])
    run(generation[c(6, 8:18)])
    run(c(generation[131:219], "}"))
    dir.create(file.path(global_output, "tables"), showWarnings = FALSE)
    dir.create(file.path(global_output, "tables_hex"), showWarnings = FALSE)
    for (name in names(Stoch_loss_tables)) {
      table <- Stoch_loss_tables[[name]]
      fwrite(table, file.path(global_output, "tables", paste0(name, ".csv")))
      exact <- copy(table)
      for (column in names(exact)) {
        if (is.numeric(exact[[column]])) {
          values <- sprintf("%a", as.numeric(exact[[column]]))
          values[is.na(exact[[column]])] <- "<NA>"
          set(exact, j = column, value = values)
        }
      }
      fwrite(exact, file.path(global_output, "tables_hex", paste0(name, ".csv")), na = "<NA>")
    }
    fwrite(data.table(area = names(area_weights_methods), method = unlist(area_weights_methods)),
           file.path(global_output, "methods.csv"))
    NULL
  }, error = function(e) conditionMessage(e))
  if (!is.null(outcome)) writeLines(outcome, file.path(global_output, "error.txt"))
}
