# The reports of the R import, for the parity of tc/exposure/reports.py (IMP-014) and its benchmark on real o-files
# (BEN-006).
#
# Usage (R 3.5.2, R_LIBS with the packages of the R tool):
#   Rscript dump_r_reports.R <R tool folder> <output folder> <o-file folder> <peril TE or CF>
#
# Runs the code of the R tool itself, with its options (start/0 - inialization_variable.R line 6, server.R line 9):
#   - icd/1 - load_exposure_data_1.R as dump_r_import.R until line 185 (portfolio of the peril), then line 187: the
#     non-empty fields of each o-file table (data_import of the report Clymene_ofiles_import_Non_empty_fields_report);
#   - lines 191-294 (sites, NIV, RESOLUTION), then the summary of assess_exposure (start/0 - functions_vulnerability.R,
#     called at line 296): lines 576-663, the twelve tables of the report _premapping_exposure_summary.xlsx, the city
#     of each site included (exposure_reporting_city, lines 836-911, which also writes the two city maps).
# Writes: non_empty_fields.csv (table, column, count); one CSV per table of the summary (Exposure_by_*.csv, doubles in
# hexadecimal, or 17 digits with TC_DECIMAL17=1, missing as <NA>); cities.csv (city of each located site, in the
# order of PTF$SITE); city_names.csv (the names R gives to the cities, lines 839-856); timing.csv (seconds of line 187 and of lines 576-663). With TC_TIMING_ONLY=1, only timing.csv.

suppressMessages({
  library(data.table)
  library(dplyr)
  library(openxlsx)
  library(maps)
  library(SearchTrees)
  library(leaflet)
  library(RColorBrewer)
  library(htmlwidgets)
})
options(datatable.integer64 = "character", scipen = 20)

args <- commandArgs(trailingOnly = TRUE)
if (length(args) != 4) stop("usage: Rscript dump_r_reports.R <R tool> <output folder> <o-files> <peril TE or CF>")
app_dir <- args[1]
out_dir <- args[2]
expo_data_path <- args[3]
peril_type <- args[4]
peril <- args[4]
entity_name <- "ENTITY"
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
expect(code, 187, "data_import<-lapply(PTF")
expect(code, 191, 'print("Prepare manual STEC_LoB & Sites mapping files...")')
expect(code, 266, 'print("Assessing portfolio TIV and NIV...")')
expect(code, 294, "PTF$SITE[,RESOLUTION:=1]")
expect(code, 296, "assess_exposure(PTF")
expect(functions, 576, "Exposure_by_Structure<-PTF$SITE[,] %>%")
expect(functions, 629, "Exposure_reporting_city <- exposure_reporting_city(PTF)")
expect(functions, 663, "arrange(desc(NIV))")
expect(functions, 665, 'write.xlsx(list("Exposure_by_City"=Exposure_by_City,')
expect(functions, 839, "data(world.cities)")
expect(functions, 856, "}")
run <- function(lines) invisible(capture.output(eval(parse(text = lines), envir = globalenv())))
run(code[43])
run(code[18:37])
run(code[59:72])
run(code[74:84])
run(code[86:185])
fields <- system.time(run(code[187]))[["elapsed"]]
run(code[191:294])
summary <- system.time(run(functions[576:663]))[["elapsed"]]
fwrite(data.table(step = c("line 187", "lines 576-663"), seconds = c(fields, summary)), file.path(out_dir, "timing.csv"))
if (Sys.getenv("TC_TIMING_ONLY") == "1") quit(save = "no", status = 0)

fwrite(rbindlist(lapply(names(data_import), function(table) {
  data.table(table = table, column = rownames(data_import[[table]]), count = data_import[[table]][[1]])
})), file.path(out_dir, "non_empty_fields.csv"))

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
for (name in c("Exposure_by_City", "Exposure_by_City_LoB_SEGMENT", "Exposure_by_Country", "Exposure_by_Entity_Net_BU",
               "Exposure_by_STEC_LoB", "Exposure_by_STEC_LoBxSEGMENT", "Exposure_by_SEGMENT", "Exposure_by_Structure",
               "Exposure_by_Geocode", "Exposure_by_Client_name", "Exposure_by_MULTISITE",
               "Exposure_by_Entity_Net_BU_LoB")) {
  dump(get(name), name)
}
fwrite(data.table(Id = Exposure_reporting_city$Id, city = Exposure_reporting_city$city), file.path(out_dir, "cities.csv"))
run(functions[839:856])
fwrite(data.table(name = cities$name), file.path(out_dir, "city_names.csv"))
