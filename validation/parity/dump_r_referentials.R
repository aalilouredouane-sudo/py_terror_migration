# Export of the referentials as the R tool reads them from www/, for the parity of referentials.xlsx
# (test RFD-001).
#
# Usage (R 3.5.2, R_LIBS with the packages of the R tool):
#   Rscript dump_r_referentials.R <R tool folder> <output folder>
#
# Reads www/ with the code of the R tool:
#   - read_all_sheets of "start/0 - functions_load_gross_clymene_exposure.R" (openxlsx::read.xlsx);
#   - the Clymene sheets of icd/1 - load_exposure_data_1.R line 43, and its lines 46-51 for the
#     frequency correlation matrix (countries in scope);
#   - the weights as yelt/3 - yelt_generation.R lines 16-18 (classes with "." for " ");
#   - the cities with fread, as yelt/3 - yelt_generation.R line 6;
#   - the Terrorism damage curves of www/Structure Lists/list_struct_TE.RData;
#   - the cities of the package maps (world.cities) with at least 50,000 inhabitants, as exposure_reporting_city
#     (start/0 - functions_vulnerability.R lines 839-845) before it names them city-country.
# Writes one CSV per table: doubles in hexadecimal (sprintf("%a"), exact), logicals TRUE / FALSE,
# missing values NA; and tables.csv (table, column, R class).

suppressMessages({
  library(data.table)
  library(openxlsx)
  library(stringr)
  library(maps)
})

args <- commandArgs(trailingOnly = TRUE)
if (length(args) != 2) stop("usage: Rscript dump_r_referentials.R <R tool folder> <output folder>")
app_dir <- args[1]
out_dir <- args[2]
dir.create(out_dir, showWarnings = FALSE, recursive = TRUE)
source(file.path(app_dir, "start", "0 - functions_load_gross_clymene_exposure.R"))

hex <- function(x) {
  out <- sprintf("%a", x)
  out[is.na(x)] <- "NA"
  out
}
description <- list()
write_table <- function(name, dt) {
  dt <- copy(as.data.table(dt))
  classes <- vapply(dt, function(column) class(column)[1], character(1))
  for (column in names(dt)) {
    if (classes[[column]] == "numeric") set(dt, j = column, value = hex(dt[[column]]))
  }
  fwrite(dt, file.path(out_dir, paste0(name, ".csv")), na = "NA")
  description[[length(description) + 1]] <<- data.table(table = name, column = names(classes), class = classes)
}

# Clymene referential, as icd/1 - load_exposure_data_1.R (lines 43-51)
Clymene_referential <- read_all_sheets(file.path(app_dir, "www", "CLYMENE_REFERENCE_TABLES.xlsx"),
                                       sheet_names = c("ENTITY", "NETWORK", "BUSINESS_UNIT", "LOB", "OCCUPANCY",
                                                       "STRUCTURE", "GEOCODE_RESOLUTION", "COUNTRY",
                                                       "TERROR_FREQ_CORRELATION", "YELT_AREA_PROFILE"))
keep_tmp <- as.logical(Clymene_referential$TERROR_FREQ_CORRELATION[-1, TE_CF_Scope])
header_tmp <- as.character(Clymene_referential$TERROR_FREQ_CORRELATION[1, -c(1:4)])
names_tmp <- as.character(Clymene_referential$TERROR_FREQ_CORRELATION[-1, NAME])
Clymene_referential$TERROR_FREQ_CORRELATION <- Clymene_referential$TERROR_FREQ_CORRELATION[-1, -c(1:4)]
colnames(Clymene_referential$TERROR_FREQ_CORRELATION) <- header_tmp
Clymene_referential$TERROR_FREQ_CORRELATION <- Clymene_referential$TERROR_FREQ_CORRELATION[keep_tmp, ..keep_tmp]
set_colclass(Clymene_referential$TERROR_FREQ_CORRELATION, rep("numeric", ncol(Clymene_referential$TERROR_FREQ_CORRELATION)))
correlation <- cbind(data.table(NAME = names_tmp[keep_tmp]), Clymene_referential$TERROR_FREQ_CORRELATION)

for (sheet in c("ENTITY", "NETWORK", "BUSINESS_UNIT", "LOB", "OCCUPANCY", "STRUCTURE", "GEOCODE_RESOLUTION",
                "COUNTRY", "YELT_AREA_PROFILE")) {
  write_table(sheet, Clymene_referential[[sheet]])
}
write_table("TERROR_FREQ_CORRELATION", correlation)

# weights, as yelt/3 - yelt_generation.R (lines 16-18)
weight_referential <- read_all_sheets(file.path(app_dir, "www", "WEIGHTS_DISTRIBUTION.xlsx"))
weight_referential$CLASSES_mapping$class <- str_replace_all(weight_referential$CLASSES_mapping$class,
                                                           pattern = " ", replacement = ".")
for (sheet in names(weight_referential)) write_table(paste0("WEIGHTS_", sheet), weight_referential[[sheet]])

# cities, as yelt/3 - yelt_generation.R (line 6)
write_table("CITIES", fread(file.path(app_dir, "www", "Referentiel_villes_osm.csv")))

# cities of the package maps, as exposure_reporting_city (start/0 - functions_vulnerability.R lines 839-845)
data(world.cities)
write_table("WORLD_CITIES", world.cities[world.cities$pop >= 50000, c("name", "country.etc", "pop", "lat", "long")])

# Terrorism damage curves
env <- new.env()
load(file.path(app_dir, "www", "Structure Lists", "list_struct_TE.RData"), envir = env)
rows <- list()
for (tnt in names(env$list_struct)) {
  for (structure in names(env$list_struct[[tnt]])) {
    curve <- env$list_struct[[tnt]][[structure]]
    rows[[length(rows) + 1]] <- data.table(TNT = tnt, STRUCTURE = structure, INDEX = seq_along(curve),
                                           DAMAGE_RATIO = curve)
  }
}
write_table("DAMAGE_CURVES_TE", rbindlist(rows))

fwrite(rbindlist(description), file.path(out_dir, "tables.csv"))
cat("tables", length(unique(rbindlist(description)$table)), "\n")
