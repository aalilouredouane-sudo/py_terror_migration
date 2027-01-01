"""The catfiles of a RunID, on the downsized years (R yelt/3 - report_downsizing.R lines 550-942,
yelt/3 - report_downsizing_functions.R catfile_segment and from_ManMade_to_pool_catfile).

Every catfile is written twice, as R: f1_<name>.csv (separator ";", decimal comma) and f2_<name>.csv (separator
",", decimal point), no quotes; <name> = MM_<entity>_<entity>_<TE|CF>_<TE|CF>_000000_<currency>_<suffix>:

    <segment>        YEAR, EVENTID, the catfile LoBs of the segment with a loss; the events with a loss; no file
                     for a segment without loss
    no_segment       EVENTID, YEAR, TNT, AREA, one column per STEC LoB (the sum of its catfile LoBs of every
                     segment); the events with a loss
    pool_property    EVENTID, YEAR, Loss and the other columns of the mapping (upper case: ENTITY, NETWORK,
                     BUSINESSUNIT, LOBNAME; "NA" written empty, as R reads it missing), one row per event and
                     Clymene LoB with a loss

In the three: YEAR numbered 1 to 50,000 in the order of the downsized years; EVENTID numbered from the first event ID
over every row of the downsized YELT (years without event included), so that an event has the same ID in the three.

Differences with R (decisions of 2026-12-31, validation/docs/r_differences.md):
    - R numbers the events of the segment and pool_property catfiles from the first event ID - 1 (0 by default),
      those of no_segment from the first event ID: here every catfile from the first event ID (R tool
      KNOWN_ISSUES YELT-36);
    - R chooses the catfile LoBs of a STEC LoB of no_segment by a text search (grep: "S" also takes GS, US...) and
      names them by the second part of their name: here exactly the catfile LoBs of the STEC LoB, named by it
      (YELT-37);
    - R writes an empty pool_property catfile when no loss of its long table is 0 (x[-which(Loss == 0)] with an
      empty which): here the rows with a loss (YELT-38).
"""

import numpy as np
import pandas as pd

from tc.common.csv_format import fwrite_number
from tc.downsizing.lobs import stec_lob_groups
from tc.yelt.simulation import ID_COLUMNS

PERIL_CODES = {"Terrorism": "TE", "Conflagration": "CF"}
NO_SEGMENT, POOL = "no_segment", "pool_property"
FORMATS = (("f1", ";", ","), ("f2", ",", "."))         # prefix, separator, decimal mark
POOL_LEFT_OUT = ("AREA", "LAT", "LON", "TNT", "TOTAL_LOSS")


def catfile_name(entity, peril, currency, suffix):
    code = PERIL_CODES[peril]
    return f"MM_{entity}_{entity}_{code}_{code}_000000_{currency}_{suffix}"


def downsized_rows(table, kept, first_event_id):
    """The rows of the kept years, EVENTID numbered from the first event ID and YEAR 1 to len(kept)."""
    rows = table[np.isin(table["YEAR"].to_numpy(), kept)].reset_index(drop=True)
    rows["EVENTID"] = np.arange(first_event_id, first_event_id + len(rows))
    rows["YEAR"] = np.searchsorted(kept, rows["YEAR"].to_numpy()) + 1
    return rows


def segment_catfiles(rows, segments):
    """{segment: table} of the segments with a loss: YEAR, EVENTID, LoBs with a loss, events with a loss."""
    files = {}
    for segment, lobs in segments.items():
        losses = rows[lobs].to_numpy(dtype=float)
        with_loss = [lob for lob, total in zip(lobs, losses.sum(axis=0)) if total > 0]
        if not with_loss:
            continue
        events = losses.sum(axis=1) > 0
        files[segment] = rows.loc[events, ["YEAR", "EVENTID"] + with_loss].reset_index(drop=True)
    return files


def no_segment_catfile(rows, mapping):
    """EVENTID, YEAR, TNT, AREA and one column per STEC LoB (sum of its catfile LoBs), events with a loss."""
    stec_lobs = stec_lob_groups(mapping)
    frame = rows[["EVENTID", "YEAR", "TNT", "AREA"]].copy()
    for name, lobs in stec_lobs.items():
        frame[name] = rows[lobs].to_numpy(dtype=float).sum(axis=1)
    events = frame[list(stec_lobs)].to_numpy().sum(axis=1) > 0
    return frame[events].reset_index(drop=True)


def pool_catfile(clymene_rows, mapping):
    """EVENTID, YEAR, Loss and the other columns of the mapping, one row per event and Clymene LoB with a loss, by
    event then in the order of the LoB columns (R melt then order(EVENTID))."""
    lobs = [column for column in clymene_rows.columns if column not in ID_COLUMNS + list(POOL_LEFT_OUT)]
    losses = clymene_rows[lobs].to_numpy(dtype=float)
    event, lob = np.nonzero(losses != 0)                 # by event, then LoB: R's order
    by_lob = {row["clymene_lob"]: row for row in mapping.rows}
    frame = pd.DataFrame({"EVENTID": clymene_rows["EVENTID"].to_numpy()[event],
                          "YEAR": clymene_rows["YEAR"].to_numpy()[event], "Loss": losses[event, lob]})
    for column in mapping.pool_columns:
        frame[column.upper()] = [_r_text(by_lob[lobs[index]][column]) for index in lob]
    return frame


def _r_text(value):
    """A text of the mapping as R writes it back: "NA" is read as missing by fread and written empty."""
    return "" if value == "NA" else value


def catfile_text(frame, separator, decimal):
    """fwrite(..., sep, dec, quote = FALSE) of a catfile: numbers with 15 significant digits."""
    columns = []
    for column in frame.columns:
        values = frame[column]
        if pd.api.types.is_integer_dtype(values):
            columns.append([str(value) for value in values])
        elif pd.api.types.is_float_dtype(values):
            texts = [fwrite_number(float(value)) for value in values]
            columns.append([text.replace(".", decimal) for text in texts] if decimal != "." else texts)
        else:
            columns.append([str(value) for value in values])
    lines = [separator.join(frame.columns)] + [separator.join(row) for row in zip(*columns)]
    return "\n".join(lines) + "\n"


def write_catfile(frame, folder, name):
    """Both formats of a catfile in folder; returns their paths."""
    paths = []
    for prefix, separator, decimal in FORMATS:
        path = folder / f"{prefix}_{name}.csv"
        path.write_text(catfile_text(frame, separator, decimal), encoding="utf-8")
        paths.append(path)
    return paths


def write_catfiles(stec_table, clymene_table, kept, mapping, folder, *, entity, peril, currency, first_event_id,
                   segments):
    """The catfiles of a RunID in folder; returns {suffix: number of events (rows of pool_property)}."""
    folder.mkdir(parents=True, exist_ok=True)
    rows = downsized_rows(stec_table, kept, first_event_id)
    written = {}
    no_segment = no_segment_catfile(rows, mapping)
    write_catfile(no_segment, folder, catfile_name(entity, peril, currency, NO_SEGMENT))
    written[NO_SEGMENT] = len(no_segment)
    for segment, frame in segment_catfiles(rows, segments).items():
        write_catfile(frame, folder, catfile_name(entity, peril, currency, segment))
        written[segment] = len(frame)
    clymene_rows = downsized_rows(clymene_table, kept, first_event_id)
    pool = pool_catfile(clymene_rows, mapping)
    write_catfile(pool, folder, catfile_name(entity, peril, currency, POOL))
    written[POOL] = len(pool)
    return written

