# The supplementation files as the R tool reads them, for the parity of tc/inputs/supplementation.py (SUP-001).
#
# Usage (R 3.5.2, R_LIBS with the packages of the R tool):
#   Rscript dump_r_supplementation.R <R tool folder> <output folder> <case> [<case> ...]
#   case: <supplementation folder>|<format English, French or German>|<property correlation>
#
# Runs the code of the R tool itself:
#   - supplementation/3 - datatreatment.R lines 4 and 13-103 (line 8 copies the files, left out): files read with read.table in the format of the run
#     (sep and dec as run_yelt.R lines 382-385), LoBs ordered as the correlation matrix, coherence checks;
#   - supplementation/3 - random_loss_generator.R lines 84-89: matrix of the LoBs and the property, then
#     reduce_correlation_matrix (supplementation/3 - random_loss_generatorF.R), as before the simulation.
# Writes for case i: lobs_<i>.csv (list, position, LoB), values_<i>.csv (table, LoB, column, value in
# hexadecimal), r_<i>.txt (canrun, messages printed, verdict of reduce_correlation_matrix); when R stops the
# supplementation (canrun FALSE), r_<i>.txt only.

suppressMessages({
  library(data.table)
  library(matrixcalc)
})

args <- commandArgs(trailingOnly = TRUE)
if (length(args) < 3) stop("usage: Rscript dump_r_supplementation.R <R tool folder> <output folder> <case> ...")
app_dir <- args[1]
out_dir <- args[2]
cases <- args[-(1:2)]
dir.create(out_dir, showWarnings = FALSE, recursive = TRUE)

treatment <- readLines(file.path(app_dir, "supplementation", "3 - datatreatment.R"), warn = FALSE)
generator <- readLines(file.path(app_dir, "supplementation", "3 - random_loss_generator.R"), warn = FALSE)
expect <- function(code, line, text) {
  if (!grepl(text, code[line], fixed = TRUE)) stop(sprintf("line %d is not '%s': update the line numbers", line, text))
}
expect(treatment, 4, "canrun <- list(scenario = TRUE)")
expect(treatment, 13, "list.files_data <- list.files(I.Main$Folder)")
expect(treatment, 105, "param_supplement$I.Main=I.Main")
expect(generator, 84, "correl_matrix_tot=correl_matrix")
expect(generator, 89, "rownames(correl_matrix_tot)=colnames(correl_matrix_tot)")
source(file.path(app_dir, "supplementation", "3 - random_loss_generatorF.R"))

hex <- function(x) ifelse(is.na(x), "<NA>", sprintf("%a", as.numeric(x)))

for (index in seq_along(cases)) {
  parts <- strsplit(cases[index], "|", fixed = TRUE)[[1]]
  Input.format <- parts[2]
  corr_prop_oth <- as.double(parts[3])
  I.Main <- list(Folder = parts[1])
  GP <- list(input = switch(Input.format,
                            "English" = list(sep = ",", dec = "."),
                            "French"  = list(sep = ";", dec = ","),
                            "German"  = list(sep = ";", dec = ".")))
  printed <- capture.output(eval(parse(text = treatment[c(4, 13:103)])))

  found <- function(name) if (exists(name, envir = globalenv())) get(name, envir = globalenv()) else character(0)
  lists <- list(miss_factors = found("lob_names1"), correlation = found("lob_names2"), severity = found("lob_names3"),
                fitted = found("lob_names_fit"), custom = found("lob_names_custom"))
  fwrite(rbindlist(lapply(names(lists), function(name) {
    if (length(lists[[name]]) == 0) return(NULL)
    data.table(list = name, position = seq_along(lists[[name]]), lob = lists[[name]])
  })), file.path(out_dir, sprintf("lobs_%d.csv", index)))

  ml <- I.Main$MLScenarios
  if (!canrun$scenario) {          # R stops the supplementation: only its verdict is written
    writeLines(c("canrun FALSE", printed), file.path(out_dir, sprintf("r_%d.txt", index)))
    rm(list = intersect(ls(), c("lob_names1", "lob_names2", "lob_names3", "lob_names_fit", "lob_names_custom")))
    next
  }
  values <- list(data.table(table = "miss_factor", lob = ml$Miss_factors[, 1], column = "MissFactor",
                            value = hex(ml$Miss_factors[, 2])),
                 data.table(table = "limit", lob = ml$PML$LoBName, column = "Limit", value = hex(ml$PML$Limit)))
  correlation <- as.matrix(ml$Severity_correlation)
  for (j in seq_len(ncol(correlation))) {
    values[[length(values) + 1]] <- data.table(table = "correlation", lob = rownames(correlation),
                                               column = colnames(correlation)[j], value = hex(correlation[, j]))
  }
  scenarios <- ml[["Scenarios", exact = TRUE]]          # ml$Scenarios would match Scenarios_custom
  if (!is.null(scenarios)) {
    for (column in colnames(scenarios)[-1]) {
      values[[length(values) + 1]] <- data.table(table = "scenario", lob = scenarios[, 1], column = column,
                                                 value = hex(scenarios[[column]]))
    }
  }
  custom <- ml[["Scenarios_custom", exact = TRUE]]
  if (!is.null(custom)) {
    for (column in colnames(custom)[-1]) {
      values[[length(values) + 1]] <- data.table(table = "custom", lob = column, column = hex(custom[, 1]),
                                                 value = hex(custom[[column]]))
    }
  }
  fwrite(rbindlist(values), file.path(out_dir, sprintf("values_%d.csv", index)))

  correl_matrix <- ml$Severity_correlation
  verdict <- tryCatch({
    eval(parse(text = generator[84:89]))
    reduce_correlation_matrix(as.matrix(correl_matrix_tot))
    "reduce_correlation_matrix: ok"
  }, error = function(e) paste("reduce_correlation_matrix: error", conditionMessage(e)))
  writeLines(c(paste("canrun", canrun$scenario), printed, verdict), file.path(out_dir, sprintf("r_%d.txt", index)))
  rm(list = intersect(ls(), c("lob_names1", "lob_names2", "lob_names3", "lob_names_fit", "lob_names_custom")))
}
