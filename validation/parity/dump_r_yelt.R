# The YELT simulated by the R tool, with every draw R made, for the parity of tc/yelt/simulation.py (YLT-005).
#
# Usage (R 3.5.2):
#   Rscript dump_r_yelt.R <R tool folder> <cases.csv> <output folder> [plain]
#
# cases.csv: case, peril_type (TE or CF), weighting (0 or 1), elt_folder, area_folder, hazard_folder,
# weights_file (empty: www/WEIGHTS_DISTRIBUTION.xlsx), years, severity_floor, dqr_factor, materiality,
# start_event_id. For each case, evaluates the lines of the R tool itself, checked by their first words:
#   - yelt/3 - retreatement_yelt_first.R lines 6-15 (Clymene referential, frequency correlation), 17-45 (ELTs) and
#     145-157 (area files);
#   - yelt/3 -load_hazard_generators.R lines 70-106 (frequency and severity files);
#   - yelt/3 - yelt_generation.R lines 4-58 (allocation, weights, area_program) and 131-219 (weighting 0 and 1);
#   - yelt/3 - yelt_functions.R (sourced) and the laws of start/0 - inialization_variable.R lines 78-116 and
#     178-189, yelt/3 - random_loss_generatorF.R lines 132-205;
# then get_YELT(area_program, years, Stoch_loss_tables, DQR_factor, Mode = "YELT", seed = 0) as yelt_generation.R
# line 296, with id_run "Central" and linear interpolation. runif and rnorm are wrapped to record each draw R makes
# (runif(n, min, max) = min + (max - min) * u, as R computes it), get_sim_QT to record each macro zone.
# Writes in <output folder>/<case>/ (doubles in hexadecimal, missing <NA>):
#   uniforms.csv, normals.csv     value: every u of runif and every normal of rnorm, in the order R drew them
#   run_<k>.csv                    the YELT of the k-th RunID (Macro_Zones_simu_results), names in runs.csv
#   zone_<k>.csv, kpi.csv          the table of the k-th macro zone given to get_sim_QT and its KPI (k, mean,
#                                  var, tvar, scenario year), in the order R simulates them
#   methods.csv, error.txt         weight method of each area; the error R stops with
#   seconds.csv                    seconds from the reading of the ELTs to the end of get_YELT
# and the files R writes itself in YELT_full_size (KPI, scenario detail, simulated correlation).
# With "plain" (benchmarks BEN-008, BEN-009): the draws are not recorded and only seconds.csv and R's own files are
# written.
#
# Downsizing (phase 6), when cases.csv has the optional columns mapping_file, entity, currency and full_yelt (TRUE:
# the full-size YELT written, R save_YELT_full_size), mapping_file not empty: after get_YELT, the lines 1-964 of
# yelt/3 - report_downsizing.R (yelt/3 - report_downsizing_functions.R sourced), without supplementation, with
# catfile_target_size 50000 and the return periods of yelt_generation.R line 104: R's files in YELT_full_size
# (Complete KPI and scenario) and YELT_downsized_final/<RunID> (catfiles, convergence); downsizing_seconds.csv:
# seconds of these lines; downsizing_error.txt: R's message if they stop (the simulation is recorded all the same).
#
# Supplementation (phase 7), when cases.csv has the optional columns supplementation_folder, supplementation_format,
# supplementation_correlation, mf_correlation and distributions_file, supplementation_folder not empty: after get_YELT
# and before the downsizing (then with Run_supplementation TRUE and R's yearly_complete), run_supplementation below:
# the files of the R tool (supplementation/3 - *.R) in the sequence of run_yelt.R lines 248-436, with the driver
# corrected (YELT-06, 07, 24: every RunID, every fitted then every custom LoB). Writes normals_supplementation.csv
# (the normals R drew after set.seed(0), in their order; normals.csv keeps those of the YELT), supp_runs.csv,
# supp_run_<k>.csv, supp_fits.csv, supp_frequency.csv, supp_empirical_<k>.csv, supp_empirical_mf_<k>.csv,
# supplementation_seconds.csv, R's own files (Outputs/) and supplementation_error.txt if R stops (no downsizing then).

suppressMessages({
  library(data.table)
  library(openxlsx)
  library(stringr)
  library(evir)
  library(matrixcalc)
})

options(scipen = 20)          # as every run of the R tool (headless/common.R line 44, server.R line 9)
args <- commandArgs(trailingOnly = TRUE)
if (!length(args) %in% c(3, 4)) stop("usage: Rscript dump_r_yelt.R <R tool> <cases.csv> <output folder> [plain]")
plain <- length(args) == 4 && args[4] == "plain"
app_dir <- args[1]
cases <- fread(args[2], colClasses = "character")
out_dir <- args[3]

expect <- function(lines, line, text) {
  if (!grepl(text, lines[line], fixed = TRUE)) stop(sprintf("line %d is not '%s': update the line numbers", line, text))
}
first <- readLines(file.path(app_dir, "yelt", "3 - retreatement_yelt_first.R"), warn = FALSE)
expect(first, 6, "Clymene_referential <- read_all_sheets(tmp_clymene_referential")
expect(first, 15, "rm(header_tmp,keep_tmp)")
expect(first, 17, 'elt_list<-list.files(path=expo_data_path,pattern="_ELT_",full.names=TRUE)')
expect(first, 45, "})")
expect(first, 145, 'tmp_csv <- list.files(geog_area,pattern=".csv",full.names=TRUE)')
expect(first, 157, 'names(AREA) <- gsub(".csv","",basename(tmp_csv))')
hazard_code <- readLines(file.path(app_dir, "yelt", "3 -load_hazard_generators.R"), warn = FALSE)
expect(hazard_code, 70, "tmp_csv<-list.files(hazard_gen")
expect(hazard_code, 106, "}")
generation <- readLines(file.path(app_dir, "yelt", "3 - yelt_generation.R"), warn = FALSE)
expect(generation, 4, 'area_allocation<-list.files(path=geog_area,pattern="YELT_areas_allocation.csv",full.names=TRUE)')
expect(generation, 58, 'names(area_program)<-paste("RunID",rownames(area_allocation),sep="_")')
expect(generation, 131, "if (enable_weights==0){")
expect(generation, 219, "  }")
expect(generation, 221, "}else if (enable_weights==2){")
expect(generation, 296, "Zones_simu_results<-get_YELT(area_program,YELT_trial_full_size,Stoch_loss_tables,DQR_factor,Mode=\"YELT\",seed=0)")
init <- readLines(file.path(app_dir, "start", "0 - inialization_variable.R"), warn = FALSE)
expect(init, 78, "p_sev<<-function(x,sev){")
expect(init, 116, "}")
expect(init, 178, "q_freq <<- function(q, freq) {")
expect(init, 189, "}")
generator <- readLines(file.path(app_dir, "yelt", "3 - random_loss_generatorF.R"), warn = FALSE)
expect(generator, 132, "reduce_correlation_matrix <- function(correlation_matrix_raw) {")
expect(generator, 205, "}")
downsizing_code <- readLines(file.path(app_dir, "yelt", "3 - report_downsizing.R"), warn = FALSE)
expect(downsizing_code, 6, "n_trial<-YELT_trial_full_size")
expect(downsizing_code, 292, "for (z in names(Macro_Zones_simu_results)){")
expect(downsizing_code, 963, "gc()")
expect(generation, 104, "RP<-c(2,5,10,20,25,50,100,200,500,1000)")

eval_lines <- function(lines) invisible(capture.output(eval(parse(text = lines), envir = globalenv())))
source(file.path(app_dir, "start", "0 - functions_load_gross_clymene_exposure.R"))
invisible(capture.output(source(file.path(app_dir, "yelt", "3 - yelt_functions.R"))))
invisible(capture.output(source(file.path(app_dir, "yelt", "3 - report_downsizing_functions.R"))))
eval_lines(init[78:116])
eval_lines(init[178:189])
eval_lines(generator[132:205])
tool_get_sim_QT <- get_sim_QT
metric_names <- c("NIV_AXA", "NIV_200", "NIV_1000")
metric_names_old <- c("TIV", "NIV", "NIV_100", "RISKS", "RADIUS")
tmp_clymene_referential <- file.path(app_dir, "www", "CLYMENE_REFERENCE_TABLES.xlsx")
eval_lines(first[6:15])

hex <- function(x) {
  out <- sprintf("%a", as.numeric(x))
  out[is.na(x)] <- "<NA>"
  out
}
write_hex <- function(table, path) {
  exact <- copy(as.data.table(table))
  for (column in names(exact)) {
    if (is.numeric(exact[[column]])) set(exact, j = column, value = hex(exact[[column]]))
  }
  fwrite(exact, path, na = "<NA>")
}

# draws recorded in the order R makes them
recorded_u <- list()
recorded_n <- list()
recorded_zones <- list()
if (!plain) {
  runif <- function(n, min = 0, max = 1) {
    u <- stats::runif(n)
    recorded_u[[length(recorded_u) + 1]] <<- u
    min + (max - min) * u
  }
  rnorm <- function(n, mean = 0, sd = 1) {
    z <- stats::rnorm(n)
    recorded_n[[length(recorded_n) + 1]] <<- z
    mean + sd * z
  }
  get_sim_QT <- function(CF, percentile = 0.995) {
    result <- tool_get_sim_QT(CF, percentile)
    recorded_zones[[length(recorded_zones) + 1]] <<- list(table = copy(CF), kpi = result)
    result
  }
}

# ------------------------------------------------------------------ supplementation (phase 7)
supp_code <- function(name) file.path(app_dir, "supplementation", name)
hl_dist_labels <- c("1/ NB - Lognormale", "2/ NB - Weibull", "3/ NB - Generalized Pareto",
                    "4/ NB - Pareto Right Truncated")
hl_dist_short <- c("Lognormale", "Weibull", "Generalized Pareto", "Pareto Right Truncated")
quiet_source <- function(path) invisible(capture.output(source(path)))
fit_rows <- list()
freq_rows <- list()
# as headless/common.R: dplyr (get_AEP_OEP) and the DistributionS4 package, or its recoded fallback
load_supplementation_packages <- function() {
  if (!"package:dplyr" %in% search()) suppressPackageStartupMessages(library(dplyr))
  if ("DistributionS4" %in% rownames(installed.packages())) {
    suppressPackageStartupMessages(library(DistributionS4))
  } else if (!"DistributionS4_fallback" %in% search()) {
    env <- new.env(parent = globalenv())
    sys.source(file.path(app_dir, "headless", "DistributionS4_fallback.R"), envir = env)
    attach(env, name = "DistributionS4_fallback", warn.conflicts = FALSE)
  }
}

# The supplementation of the R tool with the driver corrected (R tool KNOWN_ISSUES YELT-06, 07, 24): for each RunID
# fit_frequency.R, fit_scenar_param.R, fit_scenar.R for each fitted LoB (the law of the distributions file, as
# run_yelt.R suppp_button), fit_custom.R once for each custom LoB, save_inputs.R; then random_loss_generator.R for
# every RunID. With one RunID and fitted LoBs only, or one custom LoB only, it is the sequence of run_yelt.R.
run_supplementation <- function(k) {
  eval(quote({
    Input_parameters <- list(PARAMETER = character(0), VALUE = character(0))
    quiet_source(file.path(app_dir, "yelt", "3 - random_loss_generatorF.R"))      # as run_yelt.R line 225
    quiet_source(supp_code("3 - generalfunctions.R"))
    set.seed(0)
    I.Main$Folder <- cases$supplementation_folder[k]
    Input.format <- cases$supplementation_format[k]
    GP <- list(input = switch(Input.format, "English" = list(sep = ",", dec = "."),
                              "French" = list(sep = ";", dec = ","), "German" = list(sep = ";", dec = ".")))
    corr_prop_oth <- as.double(cases$supplementation_correlation[k])
    mf_correlation <- as.double(cases$mf_correlation[k])
    dist_choices <- NULL
    if (!is.na(cases$distributions_file[k]) && nzchar(cases$distributions_file[k])) {
      dist_choices <- read.csv(cases$distributions_file[k], stringsAsFactors = FALSE, colClasses = "character",
                               strip.white = TRUE)
      dist_choices$Label <- ifelse(dist_choices$Dist %in% hl_dist_labels, dist_choices$Dist,
                                   hl_dist_labels[match(dist_choices$Dist, hl_dist_short)])
    }
    quiet_source(supp_code("3 - datatreatment.R"))
    fit_rows <- list()          # (evaluated in the global environment)
    freq_rows <- list()
    for (run_indice in seq_along(Zones_simu_results)) {
      LoB_step1 <- 0
      LoB_step2 <- 0
      quiet_source(supp_code("3 - fit_frequency.R"))
      quiet_source(supp_code("3 - fit_scenar_param.R"))
      quiet_source(supp_code("3 - fit_scenar_poisson.R"))
      quiet_source(supp_code("3 - fit_scenar_negbin.R"))
      quiet_source(supp_code("3 - scenar_graphicalfunctions.R"))
      run_name <- names(Zones_simu_results)[run_indice]
      base <- I.Frequency$Scenarios
      freq_rows[[length(freq_rows) + 1]] <- data.table(run = run_name, lob = "", distribution = base$Distribution,
                                                        mean = hex(base$fit$mean), var = hex(base$fit$var),
                                                        p1 = "<NA>", p2 = "<NA>")
      for (LoB_step1 in seq_along(lob_names_fit)) {
        quiet_source(supp_code("3 - fit_scenar.R"))
        choice <- dist_choices$Label[dist_choices$LoBName == lob_names_fit[LoB_step1]]
        LoB_tmp$Distribution <- choice
        LoB_tmp$Sev <- fits[[as.integer(substr(choice, 1, 1))]]$Sev
        LoB_tmp$fits <- fits
        I.Severity$Scenarios$LoBs <- c(I.Severity$Scenarios$LoBs, list(LoB_tmp))
        record_lob(run_name, LoB_tmp, fits)
      }
      LoB_step1 <- length(lob_names_fit) + 1
      LoB_step2 <- 1
      while (LoB_step2 <= length(lob_names_custom)) {
        quiet_source(supp_code("3 - fit_custom.R"))        # increments LoB_step2 itself (once: YELT-24 corrected)
        record_lob(run_name, I.Severity$Scenarios$LoBs[[length(I.Severity$Scenarios$LoBs)]], list())
      }
      quiet_source(supp_code("3 - save_inputs.R"))
    }
    quiet_source(supp_code("3 - random_loss_generator.R"))
  }), envir = globalenv())
}

record_lob <- function(run_name, lob, fits) {
  freq <- get.parameter(lob$Freq$Freq, type = "class")
  freq_rows[[length(freq_rows) + 1]] <<- data.table(run = run_name, lob = lob$LoB, distribution = lob$Freq$Distribution,
                                                    mean = hex(freq[1]), var = "<NA>", p1 = hex(freq[1]),
                                                    p2 = if (length(freq) > 1) hex(freq[2]) else "<NA>")
  if (length(fits) == 0) return(invisible())
  for (i in seq_along(fits)) {
    fit <- fits[[i]]
    ok <- !identical(fit$Sev, "Error")
    values <- if (ok) get.parameter(fit$Sev, type = "class") else numeric(0)
    fit_rows[[length(fit_rows) + 1]] <<- data.table(
      run = run_name, lob = lob$LoB, index = i, display = fit$Display, chosen = substr(lob$Distribution, 1, 1) == i,
      names = paste(names(values), collapse = "|"), values = paste(hex(values), collapse = "|"),
      error = if (ok) hex(fit$Error) else "Error",
      share = if (ok) hex(as.numeric(fit$Share_losses_above_PML)) else "Error")
  }
}

# supp_runs.csv, supp_run_<k>.csv (the YELT with the supplemented LoBs), supp_fits.csv, supp_frequency.csv,
# supp_empirical_<k>.csv and supp_empirical_mf_<k>.csv (correlations of the simulated normals)
write_supplementation <- function() {
  fwrite(data.table(k = seq_along(yearly_complete), run = names(yearly_complete)),
         file.path(global_output, "supp_runs.csv"))
  for (i in seq_along(yearly_complete)) {
    write_hex(yearly_complete[[i]], file.path(global_output, sprintf("supp_run_%d.csv", i)))
    for (kind in c("", "_mf")) {
      m <- get(paste0("empirical_correlation_matrix", kind))[[names(yearly_complete)[i]]]
      fwrite(data.table(name = rownames(m), matrix(hex(m), nrow(m), dimnames = list(NULL, colnames(m)))),
             file.path(global_output, sprintf("supp_empirical%s_%d.csv", kind, i)))
    }
  }
  fwrite(rbindlist(fit_rows), file.path(global_output, "supp_fits.csv"))
  fwrite(rbindlist(freq_rows), file.path(global_output, "supp_frequency.csv"))
}

for (k in seq_len(nrow(cases))) {
  case <- cases$case[k]
  global_output <- file.path(out_dir, case)
  dir.create(file.path(global_output, "Inputs"), showWarnings = FALSE, recursive = TRUE)
  unlink(file.path(global_output, c("error.txt", "supplementation_error.txt", "downsizing_error.txt")))
  expo_data_path <- cases$elt_folder[k]
  geog_area <- cases$area_folder[k]
  hazard_gen <- cases$hazard_folder[k]
  peril_type <- cases$peril_type[k]
  enable_weights <- as.integer(cases$weighting[k])
  weight_referential <- cases$weights_file[k]
  YELT_trial_full_size <- as.double(cases$years[k])
  TNT_floor <- as.double(cases$severity_floor[k])
  DQR_factor <- as.double(cases$dqr_factor[k])
  loss_materiality_treshold <- as.double(cases$materiality[k])
  start_event_id <- as.integer(cases$start_event_id[k])
  YELT_interpolation <- "linear"
  id_run <- "Central"
  path_full_YELT <- file.path(global_output, "YELT_full_size")
  dir.create(file.path(path_full_YELT, "Macro_Zones"), showWarnings = FALSE, recursive = TRUE)
  recorded_u <- list()
  recorded_n <- list()
  recorded_zones <- list()
  started <- proc.time()[["elapsed"]]
  outcome <- tryCatch({
    eval_lines(first[17:45])
    eval_lines(first[145:157])
    eval_lines(hazard_code[70:106])
    freqs <- freq
    eval_lines(generation[4:58])
    eval_lines(c(generation[131:219], "}"))
    fwrite(data.table(area = names(area_weights_methods), method = unlist(area_weights_methods)),
           file.path(global_output, "methods.csv"))
    invisible(capture.output(
      result <- get_YELT(area_program, YELT_trial_full_size, Stoch_loss_tables, DQR_factor, Mode = "YELT", seed = 0)))
    NULL
  }, error = function(e) conditionMessage(e))
  fwrite(data.table(seconds = proc.time()[["elapsed"]] - started), file.path(global_output, "seconds.csv"))
  supplemented <- FALSE
  with_supplementation <- "supplementation_folder" %in% names(cases) && !is.na(cases$supplementation_folder[k]) &&
    nzchar(cases$supplementation_folder[k])
  if (is.null(outcome) && with_supplementation) {
    Zones_simu_results <- result
    entity_name <- cases$entity[k]
    local_currency <- cases$currency[k]
    load_supplementation_packages()
    normals_before <- length(recorded_n)
    supplementation_started <- proc.time()[["elapsed"]]
    supplementation_outcome <- tryCatch({
      run_supplementation(k)
      NULL
    }, error = function(e) conditionMessage(e))
    fwrite(data.table(seconds = proc.time()[["elapsed"]] - supplementation_started),
           file.path(global_output, "supplementation_seconds.csv"))
    if (!plain) {
      added <- if (length(recorded_n) > normals_before) unlist(recorded_n[(normals_before + 1):length(recorded_n)])
               else numeric(0)
      fwrite(data.table(value = hex(added)), file.path(global_output, "normals_supplementation.csv"))
      if (normals_before < length(recorded_n)) recorded_n <- recorded_n[seq_len(normals_before)]
    }
    if (is.null(supplementation_outcome)) {
      supplemented <- TRUE
      if (!plain) write_supplementation()
    } else {
      writeLines(supplementation_outcome, file.path(global_output, "supplementation_error.txt"))
    }
  }
  downsize <- is.null(outcome) && "mapping_file" %in% names(cases) && nzchar(cases$mapping_file[k]) &&
    (supplemented || !with_supplementation)
  if (downsize) {
    zones_of_simulation <- recorded_zones
    Zones_simu_results <- result
    Run_supplementation <- supplemented
    if (supplemented)
      Harp_Pure_property_LoBS <- setdiff(colnames(result[[1]]), c("EVENTID", "YEAR", "AREA", "LAT", "LON", "TNT",
                                                                  "TOTAL_LOSS"))
    save_YELT_full_size <- "full_yelt" %in% names(cases) && toupper(cases$full_yelt[k]) == "TRUE"
    catfile_target_size <- 50000
    mapping_clymene_catfile <- cases$mapping_file[k]
    entity_name <- cases$entity[k]
    local_currency <- cases$currency[k]
    if (!supplemented) eval_lines(generation[104])     # with the supplementation, RP of random_loss_generator.R line 37
    path_dwzd_YELT <- file.path(global_output, "YELT_downsized_final")
    dir.create(path_dwzd_YELT, showWarnings = FALSE, recursive = TRUE)
    downsizing_started <- proc.time()[["elapsed"]]
    downsizing_outcome <- tryCatch({
      suppressWarnings(eval_lines(downsizing_code[1:964]))
      NULL
    }, error = function(e) conditionMessage(e))
    if (!is.null(downsizing_outcome))         # the simulation is recorded all the same (R stops after it)
      writeLines(downsizing_outcome, file.path(global_output, "downsizing_error.txt"))
    fwrite(data.table(seconds = proc.time()[["elapsed"]] - downsizing_started),
           file.path(global_output, "downsizing_seconds.csv"))
    recorded_zones <- zones_of_simulation     # the downsizing calls get_sim_QT again: not a macro zone
  }
  if (plain) {
    if (!is.null(outcome)) writeLines(outcome, file.path(global_output, "error.txt"))
    next
  }
  fwrite(data.table(value = hex(unlist(recorded_u))), file.path(global_output, "uniforms.csv"))
  fwrite(data.table(value = hex(unlist(recorded_n))), file.path(global_output, "normals.csv"))
  if (!is.null(outcome)) {
    writeLines(outcome, file.path(global_output, "error.txt"))
    next
  }
  fwrite(data.table(k = seq_along(result), run = names(result)), file.path(global_output, "runs.csv"))
  for (i in seq_along(result)) write_hex(result[[i]], file.path(global_output, sprintf("run_%d.csv", i)))
  kpis <- list()
  for (i in seq_along(recorded_zones)) {
    write_hex(recorded_zones[[i]]$table, file.path(global_output, sprintf("zone_%d.csv", i)))
    kpi <- recorded_zones[[i]]$kpi
    kpis[[i]] <- data.table(k = i, mean = hex(kpi$Mean), var = hex(kpi$Scen_VaR), tvar = hex(kpi$Scen_TVaR),
                            scenario_year = if (nrow(kpi$Scen_detail)) kpi$Scen_detail$YEAR[1] else NA)
  }
  fwrite(rbindlist(kpis), file.path(global_output, "kpi.csv"))
}
