# Export of the hazard files as the R tool reads them, for the parity of tc/inputs/hazard.py (test HAZ-001).
#
# Usage (R 3.5.2, R_LIBS with the packages of the R tool):
#   Rscript dump_r_hazard.R <R tool folder> <output folder> <hazard folder> [<hazard folder> ...]
#
# Runs the lines of the R tool itself (not a copy), checked against their expected first line:
#   yelt/3 -load_hazard_generators.R lines 70-106 (run without AoC): freq and sev, named after the last
#   part of the file name. Their test prints (mean of 100,000 draws) are caught by tryCatch in the R code;
#   r_freq / r_sev are not defined here, so they only print the R message.
# Writes for each hazard folder <i> (order of the arguments), doubles in hexadecimal, NA kept:
#   frequency_<i>.csv   zone, mean (freq[1]), var (freq[2]): the two values R uses, by position
#   severity_<i>.csv    type, row, sev_param1, sev_param2, sev_param3, size, b1 (columns read by name in R)

suppressMessages(library(data.table))

args <- commandArgs(trailingOnly = TRUE)
if (length(args) < 3) stop("usage: Rscript dump_r_hazard.R <R tool folder> <output folder> <hazard folder> ...")
app_dir <- args[1]
out_dir <- args[2]
folders <- args[-(1:2)]
dir.create(out_dir, showWarnings = FALSE, recursive = TRUE)

code <- readLines(file.path(app_dir, "yelt", "3 -load_hazard_generators.R"), warn = FALSE)
if (!grepl("tmp_csv<-list.files(hazard_gen", code[70], fixed = TRUE)) {
  stop("yelt/3 -load_hazard_generators.R line 70 changed: update the line numbers")
}
read_hazard_code <- parse(text = code[70:106])

hex <- function(x) {
  out <- sprintf("%a", as.numeric(x))
  out[is.na(x)] <- "NA"
  out
}

for (index in seq_along(folders)) {
  hazard_gen <- folders[index]
  invisible(capture.output(eval(read_hazard_code)))
  fwrite(data.table(zone = names(freq),
                    mean = vapply(freq, function(f) hex(f[1]), ""),
                    var = vapply(freq, function(f) hex(f[2]), "")),
         file.path(out_dir, sprintf("frequency_%d.csv", index)))
  rows <- list()
  for (name in names(sev)) {
    for (row in 1:2) {
      rows[[length(rows) + 1]] <- data.table(type = name, row = row,
                                             sev_param1 = hex(sev[[name]][row, "sev_param1"]),
                                             sev_param2 = hex(sev[[name]][row, "sev_param2"]),
                                             sev_param3 = hex(sev[[name]][row, "sev_param3"]),
                                             size = hex(sev[[name]][row, "size"]),
                                             b1 = hex(sev[[name]][row, "b1"]))
    }
  }
  fwrite(rbindlist(rows), file.path(out_dir, sprintf("severity_%d.csv", index)))
}
