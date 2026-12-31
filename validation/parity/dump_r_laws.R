# The laws of the hazard of the R tool on given inputs, for the parity of tc/yelt/laws.py (YLT-001).
#
# Usage (R 3.5.2):
#   Rscript dump_r_laws.R <R tool folder> <input folder> <output folder>
#
# Evaluates the lines of the R tool itself, checked by their first words:
#   - start/0 - inialization_variable.R lines 78-116 (p_sev, q_sev) and 178-189 (q_freq), evir 1.7.4;
#   - yelt/3 - random_loss_generatorF.R lines 132-205 (reduce_correlation_matrix), matrixcalc 1.0.3;
#   - yelt/3 - yelt_functions.R lines 47-84 (get_correlated_frequency, get_correlated_freq_sample), with rnorm
#     replaced by the normals given (the matrix of the normals is filled column by column, as R's).
#
# Inputs (doubles in hexadecimal):
#   severities.csv     case, file: severity files, read as yelt/3 -load_hazard_generators.R line 94 reads them
#   sev_x.csv          case, x: writes p_sev.csv (case, x, value) with the severity of the case
#   sev_q.csv          case, q: writes q_sev.csv (case, q, value)
#   frequencies.csv    case, file: frequency files, read as line 80-81 (read.csv, as.matrix)
#   freq_q.csv         case, q: writes q_freq.csv (case, q, value)
#   correlations.csv   case, file, years, frequency: a correlation matrix (CSV, names in the first column and
#                      the first line), the number of years and the frequency case of every country; with
#   normals.csv        case, value: the normals of the case, in the order rnorm gives them;
#                      writes uniforms.csv (case, country, year, value: the uniforms of every country, q_freq
#                      replaced by the identity), counts.csv (case, country, year, value: get_correlated_frequency
#                      as the YELT calls it), simulated_correlation.csv (case, row, column, value: the
#                      MM_Frequency_simulated_correlation.csv of the last country) and correlation_errors.csv
#                      (case, message: the error R stops with, the case written in no other file)

suppressMessages(library(data.table))
suppressMessages(library(evir))
suppressMessages(library(matrixcalc))

args <- commandArgs(trailingOnly = TRUE)
if (length(args) != 3) stop("usage: Rscript dump_r_laws.R <R tool> <input folder> <output folder>")
app_dir <- args[1]
in_dir <- args[2]
out_dir <- args[3]
dir.create(out_dir, showWarnings = FALSE, recursive = TRUE)

expect <- function(lines, line, text) {
  if (!grepl(text, lines[line], fixed = TRUE)) stop(sprintf("line %d is not '%s': update the line numbers", line, text))
}
init <- readLines(file.path(app_dir, "start", "0 - inialization_variable.R"), warn = FALSE)
expect(init, 78, "p_sev<<-function(x,sev){")
expect(init, 101, "}")
expect(init, 104, "q_sev<<-function(q,sev){")
expect(init, 116, "}")
expect(init, 178, "q_freq <<- function(q, freq) {")
expect(init, 189, "}")
generator <- readLines(file.path(app_dir, "yelt", "3 - random_loss_generatorF.R"), warn = FALSE)
expect(generator, 132, "reduce_correlation_matrix <- function(correlation_matrix_raw) {")
expect(generator, 205, "}")
yelt <- readLines(file.path(app_dir, "yelt", "3 - yelt_functions.R"), warn = FALSE)
expect(yelt, 47, "get_correlated_frequency <- function(country,nb_simu,correl_matrix,freq,runID,Macro_Zone){")
expect(yelt, 77, "}")
expect(yelt, 79, "get_correlated_freq_sample<-function(Freq_corr_cholesky, lob_loss){")
expect(yelt, 84, "}")

run <- function(lines) invisible(capture.output(eval(parse(text = lines), envir = globalenv())))
run(init[78:116])
run(init[178:189])
run(generator[132:205])
run(yelt[47:84])
tool_q_freq <- q_freq

hex <- function(x) {
  out <- sprintf("%a", as.numeric(x))
  out[is.na(x)] <- "<NA>"
  out
}
read_input <- function(name) {
  path <- file.path(in_dir, name)
  if (!file.exists(path)) return(NULL)
  fread(path, colClasses = "character", na.strings = "<NA>")
}

# TNT charge
severities <- read_input("severities.csv")
if (!is.null(severities)) {
  sev_of <- lapply(severities$file, function(f) read.csv(f, header = TRUE, row.names = 1))
  names(sev_of) <- severities$case
  for (law in c("p_sev", "q_sev")) {
    points <- read_input(if (law == "p_sev") "sev_x.csv" else "sev_q.csv")
    column <- if (law == "p_sev") "x" else "q"
    result <- points[, .(value = hex(get(law)(as.numeric(get(column)), sev_of[[.BY$case]])),
                         input = get(column)), by = case]
    setnames(result, "input", column)
    fwrite(result[, c("case", column, "value"), with = FALSE], file.path(out_dir, paste0(law, ".csv")))
  }
}

# Number of events
frequencies <- read_input("frequencies.csv")
if (!is.null(frequencies)) {
  freq_of <- lapply(frequencies$file, function(f) as.matrix(read.csv(f, header = TRUE, row.names = 1)))
  names(freq_of) <- frequencies$case
  points <- read_input("freq_q.csv")
  result <- points[, .(q = q, value = hex(q_freq(as.numeric(q), freq_of[[.BY$case]]))), by = case]
  fwrite(result, file.path(out_dir, "q_freq.csv"))
}

# Correlation of the macro zones
correlations <- read_input("correlations.csv")
if (!is.null(correlations)) {
  normals <- read_input("normals.csv")
  id_run <- "Central"
  uniforms <- list(); counts <- list(); simulated <- list(); errors <- list()
  for (k in seq_len(nrow(correlations))) {
    case <- correlations$case[k]
    years <- as.integer(correlations$years[k])
    matrix_csv <- read.csv(correlations$file[k], header = TRUE, row.names = 1, check.names = FALSE)
    given <- as.numeric(normals$value[normals$case == case])     # not normals[...]: case is also a column
    rnorm <- function(n, mean = 0, sd = 1) {
      if (n != length(given)) stop(sprintf("%d normals asked, %d given", n, length(given)))
      given
    }
    assign("rnorm", rnorm, envir = globalenv())
    path_full_YELT <- file.path(out_dir, "tmp", case)
    dir.create(file.path(path_full_YELT, "Macro_Zones"), showWarnings = FALSE, recursive = TRUE)
    freq <- freq_of[[correlations$frequency[k]]]
    outcome <- tryCatch({
      for (country in colnames(matrix_csv)) {
        q_freq <- function(q, freq) q
        u <- get_correlated_frequency(country, years, matrix_csv, freq, case, country)
        q_freq <- tool_q_freq
        n <- get_correlated_frequency(country, years, matrix_csv, freq, case, country)
        uniforms[[length(uniforms) + 1]] <- data.table(case = case, country = country, year = seq_len(years),
                                                       value = hex(u))
        counts[[length(counts) + 1]] <- data.table(case = case, country = country, year = seq_len(years),
                                                   value = hex(n))
      }
      written <- as.matrix(read.csv(file.path(path_full_YELT, "Macro_Zones",
                                              paste(case, country, "MM_Frequency_simulated_correlation.csv",
                                                    sep = " - ")), row.names = 1, check.names = FALSE))
      simulated[[length(simulated) + 1]] <- data.table(case = case, row = rep(rownames(written), ncol(written)),
                                                       column = rep(colnames(written), each = nrow(written)),
                                                       value = hex(as.vector(written)))
      NULL
    }, error = function(e) conditionMessage(e))
    if (!is.null(outcome)) errors[[length(errors) + 1]] <- data.table(case = case, message = outcome)
  }
  empty <- data.table(case = character(0), country = character(0), year = integer(0), value = character(0))
  fwrite(if (length(uniforms)) rbindlist(uniforms) else empty, file.path(out_dir, "uniforms.csv"))
  fwrite(if (length(counts)) rbindlist(counts) else empty, file.path(out_dir, "counts.csv"))
  fwrite(if (length(simulated)) rbindlist(simulated) else data.table(case = character(0), row = character(0),
         column = character(0), value = character(0)), file.path(out_dir, "simulated_correlation.csv"))
  fwrite(if (length(errors)) rbindlist(errors) else data.table(case = character(0), message = character(0)),
         file.path(out_dir, "correlation_errors.csv"))
}
