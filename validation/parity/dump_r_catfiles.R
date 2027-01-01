# The catfile functions of the R tool on a given YELT, for the decisions of phase 6 (DWN-002).
#
# Usage (R 3.5.2):
#   Rscript dump_r_catfiles.R <R tool folder> <input folder> <output folder>
#
# Inputs: yelt.csv (the YELT of a RunID in Clymene LoBs: EVENTID, YEAR, AREA, LAT, LON, TNT, the Clymene LoBs,
# TOTAL_LOSS; every year of the YELT kept), mapping.csv (the Clymene mapping), settings.csv (start_event_id).
# Evaluates yelt/3 - report_downsizing_functions.R (sourced, catfile_target_size = the number of years of yelt.csv)
# as yelt/3 - report_downsizing.R lines 35-36, 86, 97, 564-578 and 867-911 call it:
#   stec.csv        from_clymene_to_lob_catfile (the YELT in catfile LoBs)
#   no_segment.csv  catfile_segment on the STEC LoBs taken as R takes them (second part of the name)
#   pool.csv        from_ManMade_to_pool_catfile on the YELT, EVENTID from start_event_id - 1 as line 878
# Doubles in hexadecimal.

suppressMessages(library(data.table))
args <- commandArgs(trailingOnly = TRUE)
if (length(args) != 3) stop("usage: Rscript dump_r_catfiles.R <R tool> <input folder> <output folder>")
app_dir <- args[1]
in_dir <- args[2]
out_dir <- args[3]
dir.create(out_dir, showWarnings = FALSE, recursive = TRUE)
invisible(capture.output(source(file.path(app_dir, "yelt", "3 - report_downsizing_functions.R"))))

hex_table <- function(table) {
  table <- copy(as.data.table(table))
  for (column in names(table)) if (is.double(table[[column]])) set(table, j = column, value = sprintf("%a", table[[column]]))
  table
}

yelt <- fread(file.path(in_dir, "yelt.csv"))
mapping_clymene_catfile <- fread(file.path(in_dir, "mapping.csv"))
colnames(mapping_clymene_catfile) <- tolower(colnames(mapping_clymene_catfile))
start_event_id <- as.integer(fread(file.path(in_dir, "settings.csv"))$start_event_id)
catfile_target_size <<- length(unique(yelt$YEAR))

stec <- as.data.table(from_clymene_to_lob_catfile(yelt, mapping_clymene_catfile))
fwrite(hex_table(stec), file.path(out_dir, "stec.csv"))

lob_columns <- setdiff(colnames(stec), c("EVENTID", "YEAR", "TOTAL_LOSS", "LON", "LAT", "TNT", "AREA"))
lob_names <- unique(unlist(lapply(strsplit(lob_columns, split = "_"), function(l) { l[2] })))
no_segment <- catfile_segment(catfile = stec, unique_lobs_name = lob_names, start_ev = start_event_id)
fwrite(hex_table(no_segment), file.path(out_dir, "no_segment.csv"))

clymene <- copy(yelt)[, c("AREA", "TNT", "TOTAL_LOSS", "LAT", "LON") := NULL]
clymene$EVENTID <- start_event_id:(nrow(clymene) + start_event_id - 1) - 1
clymene$YEAR <- rep.int(x = 1:catfile_target_size, times = as.numeric(table(clymene$YEAR)))
pool <- from_ManMade_to_pool_catfile(mapping_clymene_catfile, clymene)
fwrite(hex_table(pool), file.path(out_dir, "pool.csv"))
