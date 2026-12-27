# Export of the exposure saved by the R import (object PTF of <entity>_<peril>_Model_inputs_ready.RData)
# to one CSV per table, for the parity of the Python import.
#
# Usage (R 3.5.2):
#   Rscript dump_r_exposure.R <RData file> <output folder>
#
# Writes in the output folder:
#   <TABLE>.csv   every row and column of the table; doubles written in hexadecimal (sprintf("%a"):
#                 exact, Python reads them with float.fromhex), integers and text as they are,
#                 logicals TRUE / FALSE, missing values as NA
#   tables.csv    table, column, R class, number of rows: the description of what was exported
#
# Only data.table / base R: no package of the tool is changed or needed besides data.table.

suppressMessages(library(data.table))

args <- commandArgs(trailingOnly = TRUE)
if (length(args) != 2) stop("usage: Rscript dump_r_exposure.R <RData file> <output folder>")
rdata <- args[1]
out_dir <- args[2]
dir.create(out_dir, showWarnings = FALSE, recursive = TRUE)

env <- new.env()
load(rdata, envir = env)
if (!exists("PTF", envir = env)) stop("no object PTF in ", rdata)
PTF <- get("PTF", envir = env)

hex <- function(x) {
  out <- sprintf("%a", x)
  out[is.na(x)] <- "NA"
  out
}

description <- list()
for (table in names(PTF)) {
  dt <- as.data.table(PTF[[table]])
  classes <- vapply(dt, function(column) class(column)[1], character(1))
  for (column in names(dt)) {
    if (classes[[column]] == "numeric") {
      set(dt, j = column, value = hex(dt[[column]]))
    }
  }
  fwrite(dt, file.path(out_dir, paste0(table, ".csv")), na = "NA", quote = TRUE)
  description[[table]] <- data.table(table = table, column = names(classes), r_class = unname(classes),
                                     n_rows = nrow(dt))
}
fwrite(rbindlist(description), file.path(out_dir, "tables.csv"))
cat("exported", length(PTF), "tables from", rdata, "\n")
