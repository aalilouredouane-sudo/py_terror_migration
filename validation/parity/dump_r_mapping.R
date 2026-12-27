# The catfile LoBs that the R tool builds from a Clymene STEC LoB mapping, for the parity of
# tc/inputs/catfile_mapping.py (test MAP-001).
#
# Usage (R 3.5.2, R_LIBS with the packages of the R tool):
#   Rscript dump_r_mapping.R <R tool folder> <output folder> <mapping file> [<mapping file> ...]
#
# Runs the lines of the R tool itself (not a copy), checked against their expected first line:
#   - yelt/3 - report_downsizing.R lines 35-36: the mapping read (fread, column names in lower case);
#   - yelt/3 - report_downsizing_functions.R lines 171-196: from_clymene_to_lob_catfile, applied to a
#     catfile of one event in which the k-th Clymene LoB of the mapping (in the order of the file) has
#     the loss 2^(k-1): the loss of each catfile LoB tells which Clymene LoBs R added into it.
# Writes for each mapping file <i> (order of the arguments):
#   catfile_lobs_<i>.csv   position, catfile_lob, loss (in the order of the columns R builds)
#   message_<i>.txt        what R prints (the "LoB mapping is not valid" check is wrapped in try)

suppressMessages(library(data.table))

args <- commandArgs(trailingOnly = TRUE)
if (length(args) < 3) stop("usage: Rscript dump_r_mapping.R <R tool folder> <output folder> <mapping file> ...")
app_dir <- args[1]
out_dir <- args[2]
files <- args[-(1:2)]
dir.create(out_dir, showWarnings = FALSE, recursive = TRUE)

r_lines <- function(file, first, last, expected) {
  code <- readLines(file.path(app_dir, file), warn = FALSE)
  if (!grepl(expected, code[first], fixed = TRUE)) {
    stop(sprintf("%s line %d is not '%s': the R tool changed, update the line numbers", file, first, expected))
  }
  parse(text = code[first:last])
}
read_mapping_code <- r_lines("yelt/3 - report_downsizing.R", 35, 36, "mapping_clymene_catfile <- fread")
eval(r_lines("yelt/3 - report_downsizing_functions.R", 171, 196, "from_clymene_to_lob_catfile <- function"))

for (index in seq_along(files)) {
  mapping_clymene_catfile <- files[index]
  eval(read_mapping_code)
  lobs <- unique(mapping_clymene_catfile$harp_clymene_lob)
  catfile <- data.table(EVENTID = 1, YEAR = 1, AREA = "A", LAT = 0, LON = 0, TNT = 1)
  for (k in seq_along(lobs)) set(catfile, j = lobs[k], value = 2^(k - 1))
  catfile[, TOTAL_LOSS := sum(2^(seq_along(lobs) - 1))]
  message <- capture.output(result <- from_clymene_to_lob_catfile(catfile, mapping_clymene_catfile), type = "message")
  columns <- setdiff(colnames(result), c("EVENTID", "YEAR", "AREA", "LAT", "LON", "TNT", "TOTAL_LOSS"))
  fwrite(data.table(position = seq_along(columns), catfile_lob = columns,
                    loss = vapply(columns, function(column) result[[column]][1], 0)),
         file.path(out_dir, sprintf("catfile_lobs_%d.csv", index)))
  writeLines(message, file.path(out_dir, sprintf("message_%d.txt", index)))
}
