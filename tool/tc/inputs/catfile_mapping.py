"""Clymene STEC LoB mapping of a YELT run: which Clymene LoB goes to which catfile LoB.

The file (CSV, one row per Clymene LoB) is read as R reads it (yelt/3 - report_downsizing.R lines 35-36:
fread, column names in lower case):

    LobSTEC, Segment     catfile LoB <Segment>_<LobSTEC> (e.g. Property_GS): the LoBs of the catfiles
    Clymene_LoB          Clymene LoB: a LoB column of the ELTs, <SEGMENT>_<STEC_LOB> written by the import
                         (e.g. Property_AXA_VERSICHERUNGEN_AG#PROPERTY_COM#GS_89000#AGENT), or a LoB of the
                         supplementation (LoBName of its files, e.g. Supp_Health). R names this column
                         Harp_Clymene_Lob: both names are accepted.
    Entity, Network,     written as they are in the pool catfile, with the loss of each Clymene LoB
    BusinessUnit, LoBName (yelt/3 - report_downsizing_functions.R from_ManMade_to_pool_catfile)

Several Clymene LoBs may go to one catfile LoB: their losses are added (from_clymene_to_lob_catfile).

Checks (every problem is added to the IssueLog):

    CHK-MAP-READ          the mapping cannot be read
    CHK-MAP-COLUMNS       LobSTEC, Segment or Clymene_LoB (Harp_Clymene_Lob) missing, or both names given;
                          a column of the pool catfile missing (warning: the pool catfile goes without it)
    CHK-MAP-EMPTY         LobSTEC, Segment or Clymene_LoB empty on a row
    CHK-MAP-TWICE         a Clymene LoB given on two rows: its loss would be counted twice (R only prints
                          "LoB mapping is not valid")
    CHK-MAP-UNKNOWN       a Clymene LoB of the mapping is neither a LoB of the ELTs nor of the supplementation
                          (R stops: "Some items of .SDcols are not column names", YELT-01, test YLT-25)
    CHK-MAP-MISSING       a LoB of the ELTs (or of the supplementation) is not in the mapping: its losses would
                          be left out of the catfiles (R goes on after a printed message: YELT-25, test YLT-26)
"""

from dataclasses import dataclass
from pathlib import Path

from tc.common.csv_format import CsvFormatError, read_csv_table

KEY_COLUMNS = ("lobstec", "segment")
CLYMENE_LOB_COLUMNS = ("clymene_lob", "harp_clymene_lob")      # name of the tool, name of R
POOL_COLUMNS = ("entity", "network", "businessunit", "lobname")
QUOTED = 5


@dataclass
class CatfileMapping:
    """Rows of the mapping: dicts with segment, lobstec, clymene_lob and the pool columns (lower-case names)."""
    file: Path
    rows: list
    pool_columns: list

    def catfile_lobs(self):
        """Catfile LoBs <segment>_<lobstec> in the order of their first row (as R)."""
        return list(dict.fromkeys(f"{row['segment']}_{row['lobstec']}" for row in self.rows))

    def clymene_lobs(self, catfile_lob=None):
        """Clymene LoBs of the mapping, or of one catfile LoB, in the order of the file."""
        return [row["clymene_lob"] for row in self.rows
                if catfile_lob is None or f"{row['segment']}_{row['lobstec']}" == catfile_lob]


def _shown(names):
    names = list(names)
    more = f" and {len(names) - QUOTED} more" if len(names) > QUOTED else ""
    return ", ".join(names[:QUOTED]) + more


def read_catfile_mapping(path, log):
    """The mapping file, checked; None when it cannot be used."""
    path = Path(path)
    try:
        table, _ = read_csv_table(path)
    except (CsvFormatError, OSError) as error:
        log.error("CHK-MAP-READ", f"the mapping cannot be read: {error}", path.name,
                  hint="save it as CSV (UTF-8 or Windows-1252)")
        return None
    table.columns = [str(column).strip().lower() for column in table.columns]
    lob_columns = [column for column in CLYMENE_LOB_COLUMNS if column in table.columns]
    missing = [column for column in KEY_COLUMNS if column not in table.columns]
    if missing or len(lob_columns) != 1:
        problem = ("both Clymene_LoB and Harp_Clymene_Lob are given" if len(lob_columns) > 1 else
                   f"column(s) missing: {', '.join(missing + ([] if lob_columns else ['Clymene_LoB']))}")
        log.error("CHK-MAP-COLUMNS", f"{problem} (columns found: {', '.join(table.columns)})", path.name, "line 1",
                  hint="columns LobSTEC, Segment, Entity, Network, BusinessUnit, LoBName, Clymene_LoB "
                       "(or Harp_Clymene_Lob, its R name)")
        return None
    table = table.rename(columns={lob_columns[0]: "clymene_lob"})
    pool_columns = [column for column in table.columns if column not in KEY_COLUMNS + ("clymene_lob",)]
    absent = [column for column in POOL_COLUMNS if column not in table.columns]
    if absent:
        log.warning("CHK-MAP-COLUMNS", f"column(s) {', '.join(absent)} missing: the pool catfile goes without them",
                    path.name, "line 1", hint="columns Entity, Network, BusinessUnit, LoBName of the template")

    rows = table.to_dict("records")
    ok = True
    for column, shown in (("lobstec", "LobSTEC"), ("segment", "Segment"), ("clymene_lob", "Clymene_LoB")):
        empty = [index + 2 for index, row in enumerate(rows) if row[column] == ""]
        if empty:
            log.error("CHK-MAP-EMPTY", f"{shown} is empty on {len(empty)} row(s)", path.name,
                      f"line(s) {_shown(map(str, empty))}", hint=f"fill in {shown} on every row, or delete the row")
            ok = False
    seen = {}
    for index, row in enumerate(rows):
        seen.setdefault(row["clymene_lob"], []).append(index + 2)
    for lob, lines in seen.items():
        if lob and len(lines) > 1:
            log.error("CHK-MAP-TWICE", f"Clymene LoB {lob} is given on {len(lines)} rows: its loss would be counted "
                      "once per row", path.name, f"lines {', '.join(map(str, lines))}",
                      hint="give each Clymene LoB once, with its catfile LoB")
            ok = False
    return CatfileMapping(path, rows, pool_columns) if ok else None


def check_mapping_lobs(mapping, elt_lobs, log, supplementation_lobs=()):
    """The Clymene LoBs of the mapping against the LoB columns of the ELTs and the LoBs of the supplementation."""
    mapped = set(mapping.clymene_lobs())
    known = list(dict.fromkeys(list(elt_lobs) + list(supplementation_lobs)))
    unknown = [lob for lob in mapping.clymene_lobs() if lob not in set(known)]
    if unknown:
        cleaned = [f"{lob} -> {lob.replace(' ', '.')}" for lob in unknown if lob.replace(" ", ".") in set(known)]
        hint = ("the import replaces the spaces of the STEC LoB by '.': " + _shown(cleaned) if cleaned else
                "use the LoB columns of the ELTs (<SEGMENT>_<STEC_LOB>) or the LoBName of the supplementation files")
        log.error("CHK-MAP-UNKNOWN", f"{len(unknown)} Clymene LoB(s) of the mapping are neither in the ELTs nor in the "
                  f"supplementation: {_shown(unknown)} (R stops: YELT-01)", mapping.file.name, hint=hint)
    missing = [lob for lob in known if lob not in mapped]
    if missing:
        log.error("CHK-MAP-MISSING", f"{len(missing)} LoB(s) of the ELTs or of the supplementation are not in the "
                  f"mapping: {_shown(missing)}; their losses would be left out of the catfiles (R goes on: YELT-25)",
                  mapping.file.name, hint="add a row for each, with its catfile LoB (Segment, LobSTEC)")
