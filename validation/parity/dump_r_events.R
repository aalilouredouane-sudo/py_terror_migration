# The net losses of given events as the R tool computes them, for the parity of the loss engine of the ELT
# (tc/elt/losses.py event_losses, ELT-003).
#
# Usage (R 3.5.2, R_LIBS with the packages of the R tool):
#   Rscript dump_r_events.R <R tool folder> <output folder> <o-file folder> <peril_type TE|CF> <peril iso2> <events.csv>
#
# events.csv: EVENT (1, 2, ...), Id (site id), DR (damage ratio), doubles in hexadecimal: the sites damaged by each
# event and their damage ratio.
# Runs the code of the R tool itself:
#   - the import as dump_r_niv.R (icd/1 - load_exposure_data_1.R lines 43, 18-37, 59-72, 74-84, 86-185, 191-257 and
#     266-294): PTF with the TIV and NIV of the sites;
#   - elt/2 - vulnerability_property.R lines 1176-1187 with PTF2$SITE = every site (the exposure of an area: restricted
#     tables, coverage rows B / C / I sorted by ContractId, SiteId, Coverage, get_NL1);
#   - for each event, the coverage rows of its sites (in the order of PTF2$SITE) with their DR, as stochLossCalculation
#     gives them to computeLoss (start/0 - functions_vulnerability.R lines 1146-1168: restrict_exposure, then
#     get_net_loss_by_LOB, get_net_loss_by_SITE, get_NL2), on a Loss_trial_TNT of the loss columns of lines 959-961.
# Writes losses.csv: EVENT, then one column per SEGMENT_STEC_LOB (doubles in hexadecimal).

suppressMessages({
  library(data.table)
  library(dplyr)
  library(openxlsx)
  library(rlist)
})

args <- commandArgs(trailingOnly = TRUE)
if (length(args) != 6) stop("usage: Rscript dump_r_events.R <R tool> <output> <o-files> <TE|CF> <peril> <events.csv>")
app_dir <- args[1]
out_dir <- args[2]
expo_data_path <- args[3]
peril_type <- args[4]
peril <- args[5]
events_file <- args[6]
Notus_Cube <- NULL
dir.create(out_dir, showWarnings = FALSE, recursive = TRUE)
source(file.path(app_dir, "start", "0 - functions_load_gross_clymene_exposure.R"))
invisible(capture.output(source(file.path(app_dir, "start", "0 - functions_vulnerability.R"))))
Clymene_referential <- file.path(app_dir, "www", "CLYMENE_REFERENCE_TABLES.xlsx")

code <- readLines(file.path(app_dir, "icd", "1 - load_exposure_data_1.R"), warn = FALSE)
elt <- readLines(file.path(app_dir, "elt", "2 - vulnerability_property.R"), warn = FALSE)
functions <- readLines(file.path(app_dir, "start", "0 - functions_vulnerability.R"), warn = FALSE)
expect <- function(lines, line, text) {
  if (!grepl(text, lines[line], fixed = TRUE)) stop(sprintf("line %d is not '%s': update the line numbers", line, text))
}
expect(code, 18, 'if (peril==""){')
expect(code, 37, "PERIL_ID<<-unique(")
expect(code, 43, "Clymene_referential<-read_all_sheets(Clymene_referential")
expect(code, 59, "Clymene_table_labels<-read_all_sheets")
expect(code, 74, "O_FILE_LAYER_COVERED_PERIL")
expect(code, 84, "O_FILE_LAYER_SITE_EXCLUSION")
expect(code, 86, "# LOAD O_FILEs")
expect(code, 185, "PTF$LAYER_SITE_EXCLUSION <- NULL")
expect(code, 191, 'print("Prepare manual STEC_LoB & Sites mapping files...")')
expect(code, 257, "rm(tmp_layer_originalId)")
expect(code, 266, 'print("Assessing portfolio TIV and NIV...")')
expect(code, 294, "PTF$SITE[,RESOLUTION:=1]")
expect(elt, 959, "tmp_loss_data <- expand.grid(unique(PTF$SITE[,SEGMENT]),unique(PTF$SITE[,STEC_LOB]))")
expect(elt, 961, 'tmp_loss_data = list.append(c("LAT","LON","TNT"), tmp_loss_data)')
expect(elt, 1176, "PTF2<-restrict_exposure(PTF,PTF2,with_Id = TRUE)")
expect(elt, 1187, "PTF2<-get_NL1(PTF2)")
expect(functions, 1146, "computeLoss <- function(sim_data, Loss_trial_TNT) {")

eval(parse(text = code[43]))
eval(parse(text = code[18:37]))
eval(parse(text = code[59:72]))
eval(parse(text = code[74:84]))
invisible(capture.output(eval(parse(text = code[86:185]))))
invisible(capture.output(eval(parse(text = code[191:257]))))
invisible(capture.output(eval(parse(text = code[266:294]))))

eval(parse(text = elt[959:961]))
PTF2 <- list(SITE = PTF$SITE)
invisible(capture.output(eval(parse(text = elt[1176:1187]))))

events <- fread(events_file, colClasses = "character")
events[, c("EVENT", "Id", "DR") := list(as.integer(EVENT), sapply(Id, function(x) as.numeric(x)),
                                        sapply(DR, function(x) as.numeric(x)))]
n_events <- max(events$EVENT)
sim_data <- lapply(seq_len(n_events), function(event) {
  mine <- events[EVENT == event]
  x <- PTF2$SITE[SiteId %in% mine$Id]
  x[, DR := mine$DR[match(SiteId, mine$Id)]]
  x
})
Loss_trial <- data.table(matrix(0, nrow = 1, ncol = length(tmp_loss_data)))
setnames(Loss_trial, unlist(tmp_loss_data))
Loss_trial_TNT <- data.table(matrix(0, nrow = n_events, ncol = ncol(Loss_trial)))
setnames(Loss_trial_TNT, colnames(Loss_trial))
invisible(capture.output(suppressMessages(computeLoss(sim_data, Loss_trial_TNT))))
losses <- Loss_trial_TNT[, -(1:3)]
for (column in names(losses)) set(losses, j = column, value = sprintf("%a", losses[[column]]))
fwrite(cbind(data.table(EVENT = seq_len(n_events)), losses), file.path(out_dir, "losses.csv"))
