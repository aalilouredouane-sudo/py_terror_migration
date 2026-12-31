# How data.table fwrite writes doubles and how read.csv then fwrite write a column of an area file, for the parity of
# tc/common/csv_format.py fwrite_number and tc/elt/table.py r_column (ELT-004).
#
# Usage (R 3.5.2, R_LIBS with the packages of the R tool):
#   Rscript dump_r_fwrite.R <numbers.csv> <area.csv> <output folder>
#
# numbers.csv: one column x of doubles in hexadecimal: writes numbers_fwrite.csv, x as fwrite writes it (as the ELT of
# R writes its numbers, elt/2 - vulnerability_property.R line 1301, with the scipen of the R tool: 20).
# area.csv: an area file (V1, lon, lat, PROFILE, WEIGHT) read as elt/2 - retreatement_elt_first.R lines 267-269 read
# it (read.csv(row.names = 1), names in upper case): writes area_fwrite.csv, its WEIGHT and PROFILE as fwrite writes
# them.

suppressMessages(library(data.table))
options(scipen = 20)          # as every run of the R tool (headless/common.R line 44, server.R line 9)
args <- commandArgs(trailingOnly = TRUE)
if (length(args) != 3) stop("usage: Rscript dump_r_fwrite.R <numbers.csv> <area.csv> <output folder>")
dir.create(args[3], showWarnings = FALSE, recursive = TRUE)
numbers <- fread(args[1], colClasses = "character")
fwrite(data.table(x = as.numeric(numbers$x)), file.path(args[3], "numbers_fwrite.csv"))
tmp <- read.csv(args[2], header = TRUE, row.names = 1, stringsAsFactors = FALSE)
colnames(tmp) <- toupper(colnames(tmp))
tmp <- data.table(tmp)
fwrite(tmp[, .(WEIGHT, PROFILE)], file.path(args[3], "area_fwrite.csv"))
