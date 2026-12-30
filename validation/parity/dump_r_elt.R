# The exposure of the ELT and the grids of the areas as the R tool builds them, for the parity of tc/elt/exposure.py
# (ELT-001) and tc/elt/grid.py (ELT-002).
#
# Usage (R 3.5.2, R_LIBS with the packages of the R tool):
#   Rscript dump_r_elt.R <R tool folder> <parameters_elt.csv of run_elt.R> <output folder>
#
# Runs the code of the R tool itself, as run_elt.R does, without the ELT loop:
#   - headless/common.R; run_elt.R lines 31-46 (parameters), hl_load_packages, hl_start_launch (lines 62-66) with the
#     run folder <output folder>/r_run, then the body of the local block of lines 72-146 (globals of the ELT button,
#     elt/2 - retreatement_elt_first.R and elt/2 - advance_inputs.R through hl_source);
#   - elt/2 - vulnerability_property.R lines 10-47 (exposure of the ELT), then lines 956-1097 (grids of the areas,
#     widened areas, sites exposed).
# With TC_SITE_EDITS (a CSV Id, column, value), those values are set in PTF$SITE before line 10 (tests of the filters).
# Writes (doubles in hexadecimal, missing as <NA>):
#   SITE.csv, CONTRACT.csv, LAYER.csv, LAYER_CONSTRAINT.csv, LAYER_FAC.csv, SITE_CONSTRAINT.csv, SITE_FAC.csv: PTF after
#     line 47; loss_columns.csv: tmp_loss_data of line 961 (column name);
#   areas.csv: one row per area (name, layout map / box, asked = sto_location_trials, LAT1, LAT2, LON1, LON2 of
#     AREA_extend, lat_min, lat_max, lon_min, lon_max of extendgrid, sites = n_sites_exposed);
#   grid.csv: area, point (1, 2, ...), LAT, LON of grid_sp; exposed.csv: area, Id of sites_exposed (in their order).

args <- commandArgs(trailingOnly = TRUE)
if (length(args) != 3) stop("usage: Rscript dump_r_elt.R <R tool> <parameters_elt.csv> <output folder>")
hl_app_dir <- normalizePath(args[1])
out_dir <- args[3]
dir.create(out_dir, showWarnings = FALSE, recursive = TRUE)
out_dir <- normalizePath(out_dir)
source(file.path(hl_app_dir, "headless", "common.R"))

runner <- readLines(file.path(hl_app_dir, "run_elt.R"), warn = FALSE)
elt <- readLines(file.path(hl_app_dir, "elt", "2 - vulnerability_property.R"), warn = FALSE)
expect <- function(lines, line, text) {
  if (!grepl(text, lines[line], fixed = TRUE)) stop(sprintf("line %d is not '%s': update the line numbers", line, text))
}
expect(runner, 31, "hl_params <- hl_read_params(args[1])")
expect(runner, 46, "}")
expect(runner, 71, "local({")
expect(runner, 72, "Import <<- FALSE")
expect(runner, 146, 'hl_source(paste0(app_dir, "/elt/2 - advance_inputs.R"))')
expect(elt, 10, 'print("Starting ELT procedure...")')
expect(elt, 47, "catfile_segment_granularity<-unique(PTF$SITE$SEGMENT)")
expect(elt, 956, "# Build Areas")
expect(elt, 961, 'tmp_loss_data = list.append(c("LAT","LON","TNT"), tmp_loss_data)')
expect(elt, 1096, "names(grid_sp) <- names(AREA_extend)")
expect(elt, 1097, "rm(tmp_grid_sp)")

args <- args[2]                      # run_elt.R line 31 reads args[1]
eval(parse(text = runner[31:46]))
invisible(capture.output(suppressMessages(hl_load_packages(hl_app_dir))))
options(warn = -1)
global <- file.path(out_dir, "r_run")
dir.create(global, showWarnings = FALSE)
hl_start_launch(app_dir = hl_app_dir, global_output = global, entity_name = hl_common$entity_name,
                peril_choice = hl_common$peril_choice, local_currency = hl_common$local_currency,
                Import = FALSE, ELT = TRUE, YELT = FALSE, data_visu = FALSE, Notus_Cube = NULL)
body <- new.env(parent = globalenv())
invisible(capture.output(eval(parse(text = runner[72:146]), envir = body)))
# TC_SITE_EDITS: a CSV (Id, column, value) of changes to PTF$SITE before line 10, for the tests of the filters
edits_file <- Sys.getenv("TC_SITE_EDITS")
if (nzchar(edits_file)) {
  edits <- fread(edits_file, colClasses = "character")
  for (k in seq_len(nrow(edits))) {
    column <- edits$column[k]
    value <- edits$value[k]
    value <- if (value %in% c("TRUE", "FALSE")) as.logical(value) else if (is.numeric(PTF$SITE[[column]])) as.numeric(value) else value
    PTF$SITE[Id == as.numeric(edits$Id[k]), (column) := value]
  }
}
invisible(capture.output(eval(parse(text = elt[10:47]))))

hex <- function(x) {
  out <- sprintf("%a", as.numeric(x))
  out[is.na(x)] <- "<NA>"
  out
}
as_dump <- function(table) {
  table <- copy(as.data.table(table))
  for (column in names(table)) {
    if (is.numeric(table[[column]])) set(table, j = column, value = hex(table[[column]]))
  }
  table
}
for (name in c("SITE", "CONTRACT", "LAYER", "LAYER_CONSTRAINT", "LAYER_FAC", "SITE_CONSTRAINT", "SITE_FAC")) {
  fwrite(as_dump(PTF[[name]]), file.path(out_dir, paste0(name, ".csv")), na = "<NA>")
}

invisible(capture.output(eval(parse(text = elt[956:1097]))))
fwrite(data.table(column = unlist(tmp_loss_data)[-(1:3)]), file.path(out_dir, "loss_columns.csv"))
areas <- rbindlist(lapply(names(AREA_extend), function(name) {
  i <- match(name, names(AREA_extend))
  a <- AREA_extend[[name]]
  data.table(name = name, layout = if (ncol(AREA[[name]]) == 4) "map" else "box", asked = sto_location_trials[[name]],
             LAT1 = a$LAT[1], LAT2 = a$LAT[2], LON1 = a$LON[1], LON2 = a$LON[2],
             lat_min = extendgrid[[i]][1], lat_max = extendgrid[[i]][2], lon_min = extendgrid[[i]][3],
             lon_max = extendgrid[[i]][4], sites = n_sites_exposed[[name]])
}))
fwrite(as_dump(areas), file.path(out_dir, "areas.csv"), na = "<NA>")
grid <- rbindlist(lapply(names(grid_sp), function(name) {
  g <- as.data.table(grid_sp[[name]][[1]])
  setnames(g, toupper(names(g)))
  data.table(area = name, point = seq_len(nrow(g)), LAT = g$LAT, LON = g$LON)
}))
fwrite(as_dump(grid), file.path(out_dir, "grid.csv"), na = "<NA>")
exposed <- rbindlist(lapply(names(sites_exposed), function(name) {
  data.table(area = name, Id = sites_exposed[[name]]$Id)
}))
fwrite(as_dump(exposed), file.path(out_dir, "exposed.csv"), na = "<NA>")
