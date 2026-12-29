# Export of the areas and of the allocation as the R tool reads them, for the parity of
# tc/inputs/areas.py (test ARE-001).
#
# Usage (R 3.5.2, R_LIBS with the packages of the R tool):
#   Rscript dump_r_areas.R <R tool folder> <output folder> <area folder> [<area folder> ...]
#
# Runs the lines of the R tool itself (not a copy), checked against their expected first line:
#   - elt/2 - retreatement_elt_first.R lines 261-276: the area files read into AREA (run without AoC);
#   - yelt/3 - yelt_generation.R lines 4-5 and 20-58: the allocation read and turned into area_program
#     (per RunID and macro zone: cumulated weights "zones", area names, severity types);
#   - yelt/3 - yelt_functions.R lines 3-12: MatchPersoFunction, used by the lines above.
# Writes for each area folder <i> (order of the arguments):
#   area_<i>_<area name>.csv   every column of AREA[[area]] (doubles in hexadecimal, NA kept)
#   program_<i>.csv            run, macro_zone, position, area, sev_type, zone_break (hexadecimal)
#   folders.csv                index, folder

suppressMessages(library(data.table))

args <- commandArgs(trailingOnly = TRUE)
if (length(args) < 3) stop("usage: Rscript dump_r_areas.R <R tool folder> <output folder> <area folder> ...")
app_dir <- args[1]
out_dir <- args[2]
folders <- args[-(1:2)]
dir.create(out_dir, showWarnings = FALSE, recursive = TRUE)

r_lines <- function(file, first, last, expected) {
  code <- readLines(file.path(app_dir, file), warn = FALSE)
  if (!grepl(expected, code[first], fixed = TRUE)) {
    stop(sprintf("%s line %d is not '%s': the R tool changed, update the line numbers", file, first, expected))
  }
  parse(text = code[first:last])
}
read_areas_code <- r_lines("elt/2 - retreatement_elt_first.R", 261, 276, "tmp_csv <- list.files(geog_area")
read_allocation_code <- c(r_lines("yelt/3 - yelt_generation.R", 4, 5, "area_allocation<-list.files"),
                          r_lines("yelt/3 - yelt_generation.R", 20, 58, "zone_freq<-as.character"))
eval(r_lines("yelt/3 - yelt_functions.R", 3, 12, "MatchPersoFunction <-function"))

hex <- function(x) {
  out <- sprintf("%a", x)
  out[is.na(x)] <- "NA"
  out
}

for (index in seq_along(folders)) {
  geog_area <- folders[index]
  eval(read_areas_code)
  for (name in names(AREA)) {
    dt <- copy(AREA[[name]])
    for (column in names(dt)) {
      if (is.numeric(dt[[column]])) set(dt, j = column, value = hex(dt[[column]]))
    }
    fwrite(dt, file.path(out_dir, sprintf("area_%d_%s.csv", index, name)), na = "NA")
  }
  if (length(list.files(geog_area, pattern = "YELT_areas_allocation.csv")) == 1) {
    eval(read_allocation_code)
    rows <- list()
    for (run in names(area_program)) {
      for (zone in names(area_program[[run]])) {
        entry <- area_program[[run]][[zone]]
        rows[[length(rows) + 1]] <- data.table(run = run, macro_zone = zone, position = seq_along(entry$zones_names),
                                               area = entry$zones_names, sev_type = as.character(entry$zone_sev_type),
                                               zone_break = hex(entry$zones[-1]))
      }
    }
    fwrite(rbindlist(rows), file.path(out_dir, sprintf("program_%d.csv", index)))
  }
}
fwrite(data.table(index = seq_along(folders), folder = folders), file.path(out_dir, "folders.csv"))
