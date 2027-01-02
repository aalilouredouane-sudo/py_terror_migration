// ---------------------------------------------------------------- decision helper page (after common.js)
// Copy of the multiline tool (multiline/reporting/assets/decision_helper.js), one section per RunID instead of one
// per peril. R: content of tc.decision.outputs.build_content. One card per RunID and LoB: OEP of every fitted law
// against the scenarios and the PML, what each law implies, flags.
const KEY = R.key_rp, TAIL = R.tail_rp;
const FLAG_TEXT = {
  "DH-LAW-MATTERS": "choice matters", "DH-GPD-HEAVY": "infinite mean (GPD)", "DH-GPD-BOUNDED": "bounded below PML (GPD)",
  "DH-PML-REACHED": "PML reached early", "DH-NO-PROPOSAL": "no proposal"};
const rpIndex = rp => R.return_periods.indexOf(rp);
const lobId = (i, j) => `lob-${i}-${j}`;
const runName = run => (/^runid/i.test(run.run_id) ? "" : "RunID ") + run.run_id;

function flagChips(flags) {
  return el("span", {}, flags.map(f => el("span", {class: "chip", text: FLAG_TEXT[f] || f})));
}
function lawCell(name) { return name || "-"; }
function spread(v) { return v == null ? "-" : (100 * v).toFixed(1) + "%"; }
function pmlRp(v) { return v == null ? "-" : v === "inf" ? "never" : v > 1e6 ? "> 1,000,000" : num(v, 0); }
function share(v) { return v == null ? "-" : v === 0 ? "0" : v < 1e-4 ? Number(v).toExponential(1) : (100 * v).toFixed(2) + "%"; }

function method() {
  const card = el("section", {class: "card", id: "method"}, el("h2", {text: "How to choose the severity law"}));
  card.append(el("div", {class: "callout info"}, el("div", {},
    el("b", {text: "Default choice rule (when you do not know how to choose)"}),
    el("ol", {}, R.default_rule.map(t => el("li", {text: t}))))));
  card.append(el("h3", {text: "Why"}));
  card.append(el("ul", {}, R.method.map(t => el("li", {text: t}))));
  card.append(el("h3", {text: "How to use this page"}), el("ol", {}, R.how_to.map(t => el("li", {text: t}))));
  if (R.run_issues.length) card.append(el("div", {class: "callout"}, issueList(R.run_issues)));
  return card;
}

function summary() {
  const card = el("section", {class: "card", id: "summary"}, el("h2", {text: "Summary of the fitted LoBs"}));
  const rows = [];
  R.runs.forEach((run, i) => (run.lobs || []).forEach((lob, j) => {
    if (!lob.custom) rows.push({run, lob, i, j});
  }));
  const names = new Set(rows.map(r => r.lob.name));
  const flagged = rows.filter(r => r.lob.flags.length).length, changes = new Set(rows.filter(r => r.lob.changes).map(r => r.lob.name)).size;
  card.append(el("div", {class: "tiles"},
    tile("Fitted LoBs", amount(names.size), "in " + R.runs.filter(r => r.lobs).length + " RunID(s)"),
    tile("Flagged", amount(flagged), "RunID x LoB to look at"),
    tile("Law proposed", R.default_law, "by default"),
    tile("Change of law", amount(changes), "LoBs (current law: " + R.distributions_file + ")")));
  const only = el("input", {type: "checkbox", id: "only-flagged"});
  const holder = el("div");
  function draw() {
    const shown = only.checked ? rows.filter(r => r.lob.flags.length) : rows;
    holder.replaceChildren(table(["RunID", "LoB", "Current law", "Proposed law", `Spread RP ${KEY}`, `Spread RP ${TAIL}`, "Flags"],
      shown.map(r => [r.run.run_id, el("a", {href: "#" + lobId(r.i, r.j), text: r.lob.name}), lawCell(r.lob.current),
                      lawCell(r.lob.proposed), spread(r.lob.spread_key), spread(r.lob.spread_tail), flagChips(r.lob.flags)]),
      [false, false, false, false, true, true, false], (_, n) => shown[n].lob.flags.length ? "hl" : ""));
  }
  only.addEventListener("change", draw);
  card.append(el("div", {class: "filters"}, el("label", {}, only, " Only the flagged LoBs")), holder,
    el("div", {class: "note", text: `Spread: (largest - smallest) / smallest OEP loss of the ${["Lognormal", "Weibull",
      "Generalized Pareto"].join(", ")} that reproduce the scenarios. Above ${(100 * R.spread_limit).toFixed(0)}% at ` +
      `RP ${KEY}, the choice of law changes the result. The spread is 0 at the return period of a scenario (every law ` +
      `goes through it) and where every law is capped at the PML. One law per LoB for all the RunIDs ` +
      `(${R.distributions_file} of the supplementation folder).`}));
  draw();
  return card;
}

function lobCard(run, lob, i, j) {
  const cur = R.currency;
  const card = el("div", {class: "lob", id: lobId(i, j)});
  const head = el("div", {class: "lhead"}, el("b", {text: lob.name}));
  if (lob.custom) {
    head.append(el("span", {class: "chip", text: "custom table"}));
    card.append(head, el("div", {class: "note", text: "Custom percentile table: no law to choose."}));
    return card;
  }
  head.append(el("span", {class: "chip", text: "proposed: " + lawCell(lob.proposed)}),
              el("span", {class: "chip", text: "current: " + lawCell(lob.current)}));
  const rps = lob.chart.return_periods;
  const series = Object.entries(lob.chart.laws).map(([law, values]) => ({
    name: law + (law === lob.proposed ? " (proposed)" : "") + (law === lob.current ? " (current)" : ""),
    color: LAW_COLOR[law] || "--s6", width: law === lob.proposed ? 3 : 1.6,
    opacity: law === lob.proposed || law === lob.current ? 1 : 0.6, points: rps.map((rp, n) => [rp, values[n]])}));
  series.push({name: "scenarios", marker: true, points: lob.scenarios});
  const chart = lineChart({title: "OEP of the LoB (largest event loss of the year)", yLabel: cur,
                           series, hlines: [{y: lob.pml, label: "PML " + short(lob.pml)}], marks: [KEY]});
  const right = el("div");
  const [n1, n2] = lob.events_per_exceedance;
  right.append(el("div", {class: "note", text: `In ${runName(run)} the LoB has ${num(lob.frequency_mean, 3)} event(s) a year: ` +
    `1 event in ${num(n1, 1)} exceeds Loss1 (${short(lob.scenarios[0][1])}, RP ${num(lob.scenarios[0][0])}), 1 in ${num(n2, 1)} ` +
    `exceeds Loss2 (${short(lob.scenarios[1][1])}, RP ${num(lob.scenarios[1][0])}). The frequency sets these shares, hence the ` +
    `shape of the severity: a change of the YELT or of the miss factor can change the best law.`}));
  if (lob.minimum_return_period > KEY) right.append(el("div", {class: "note", text: `The LoB has an event less than once ` +
    `in ${num(lob.minimum_return_period, 0)} years: it has no loss at RP ${KEY} on its own (OEP "-" below that return ` +
    `period), its laws differ in the tail only (RP ${TAIL} and beyond).`}));
  const flags = run.issues.filter(x => x.location === lob.name && (x.code.startsWith("DH-") || x.code === "CHK-SUPP-RP"));
  if (flags.length) right.append(el("div", {class: "callout"}, issueList(flags)));
  else right.append(el("div", {class: "callout info", text: "No flag: the laws give close results; the proposed law can be kept."}));
  const cols = [50, 100, KEY, 500, TAIL, 2000].filter(rp => rpIndex(rp) >= 0);
  const below = el("div", {style: "grid-column: 1 / -1"});
  below.append(el("h4", {text: `What each law implies (millions ${cur})`}),
    table(["Law", "Scenarios", "Fitting error (R)", "Mean annual loss", ...cols.map(rp => "OEP " + rp), "PML reached at RP",
           "Events above PML", "GPD shape"],
      lob.laws.map(l => [l.law + (l.compared ? "" : " *"), !l.ok ? "fit failed" : l.reproduces ? "\u2714 both" : "\u2716 missed",
                         l.fitting_error == null ? "-" : num(l.fitting_error, 2),
                         l.mean_annual_loss == null ? "-" : num(l.mean_annual_loss / 1e6, 2),
                         ...cols.map(rp => millions(l.oep[rpIndex(rp)])), pmlRp(l.pml_return_period), share(l.share_above_pml),
                         l.shape == null ? "" : num(l.shape, 2)]),
      [false, false, true, true, ...cols.map(() => true), true, true, true], (_, n) => lob.laws[n].proposed ? "hl" : ""));
  below.append(el("div", {class: "note", text: `OEP capped at the PML (${amount(lob.pml)} ${cur}); every amount in the ` +
    `table below. Threshold ${amount(lob.threshold)} \u00b7 miss factor ${num(lob.miss_factor)} \u00b7 LoB frequency ` +
    `${num(lob.frequency_mean, 5)} a year. Fitting error: the one the R tool shows (sum of the squared return period gaps, ` +
    `0 when the law goes through both scenarios). * Pareto Right Truncated: one free parameter, kept for compatibility only.`}));
  const failed = lob.laws.filter(l => !l.ok);
  if (failed.length) below.append(el("div", {class: "note", text: failed.map(l => l.law + ": " + l.message).join(" \u00b7 ")}));
  below.append(el("details", {}, el("summary", {text: "OEP at every return period"}),
    table(["RP", ...lob.laws.filter(l => l.ok).map(l => l.law)],
          R.return_periods.map((rp, n) => [rp, ...lob.laws.filter(l => l.ok).map(l => amount(l.oep[n]))]))));
  card.append(head, chart, right, below);
  return card;
}

function runSection(run, i) {
  const card = el("section", {class: "card", id: "run-" + i});
  card.append(el("h2", {}, runName(run), badge(run.status)));
  if (!run.lobs) {
    card.append(el("div", {class: "note", text: "Not analysed: see the errors below."}), el("div", {class: "callout"}, issueList(run.issues)));
    return card;
  }
  const f = run.frequency;
  card.append(el("div", {class: "sub", text: [R.entity, R.peril, R.currency,
    `${amount(run.events_with_loss)} events with a loss in ${amount(run.years)} simulated years`,
    `${f.distribution} frequency: mean ${num(f.mean, 5)}, variance ${num(f.variance, 5)}`].join(" \u00b7 ")}));
  const other = run.issues.filter(x => !x.code.startsWith("DH-") && x.code !== "CHK-SUPP-RP");
  if (other.length) card.append(el("div", {class: "callout"}, issueList(other)));
  run.lobs.forEach((lob, j) => card.append(lobCard(run, lob, i, j)));
  return card;
}

function runSettings() {
  const card = el("section", {class: "card", id: "settings"}, el("h2", {text: "Run"}));
  card.append(el("div", {class: "narrow"}, table(["Setting", "Value"], [["Entity", R.entity], ["Peril", R.peril],
    ["Tool version", R.version], ["Date", R.date], ["Input folder", R.inputs_dir], ["Output folder", R.output_dir],
    ["Supplementation folder", R.supplementation_folder],
    ["Current laws", R.laws_file ? R.distributions_file : `no ${R.distributions_file}: no current law shown`],
    ["Proposed laws", `${R.proposed_dir}/${R.distributions_file} in the output folder`],
    ["Law proposed by default", R.default_law], ["Spread flag", `above ${(100 * R.spread_limit).toFixed(0)}% at RP ${KEY}`]],
    [false, false])));
  return card;
}

document.getElementById("title").textContent = R.title;
const metaBox = document.getElementById("meta");
for (const part of [R.entity + " \u00b7 " + R.peril, R.date, "tool v" + R.version, R.runs.length + " RunID(s)"]) metaBox.append(el("span", {text: part}));
const pillBox = document.getElementById("pills");
const allLobs = R.runs.flatMap(run => (run.lobs || []).filter(l => !l.custom));
const nFlagged = allLobs.filter(l => l.flags.length).length;
pillBox.append(el("span", {class: "pill"}, el("span", {class: "icon " + (nFlagged ? "WARNING" : "OK"), text: ICON[nFlagged ? "WARNING" : "OK"]}),
                  nFlagged + " of " + allLobs.length + " RunID x LoB flagged"));
const nErrors = R.runs.filter(run => run.status === "ERROR").length;
if (nErrors) pillBox.append(el("span", {class: "pill"}, el("span", {class: "icon ERROR", text: ICON.ERROR}), nErrors + " RunID(s) with errors"));
const navBox = document.getElementById("nav");
navBox.append(el("a", {href: "#method", text: "Method"}), el("a", {href: "#summary", text: "Summary"}));
navBox.append(el("div", {class: "group", text: "RunIDs"}));
R.runs.forEach((run, i) => navBox.append(el("a", {href: "#run-" + i},
  el("span", {class: "icon " + run.status, text: ICON[run.status] || ""}), runName(run))));
navBox.append(el("div", {class: "group", text: "About"}), el("a", {href: "#settings", text: "Run"}));
const mainBox = document.getElementById("main");
mainBox.append(method(), summary());
R.runs.forEach((run, i) => mainBox.append(runSection(run, i)));
mainBox.append(runSettings());
