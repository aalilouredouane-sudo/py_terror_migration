"""The YELT of a RunID in catfile LoBs, as R (yelt/3 - report_downsizing.R lines 76-230,
yelt/3 - report_downsizing_functions.R from_clymene_to_lob_catfile):

    catfile LoB    <Segment>_<LobSTEC> of the Clymene mapping, in the order of its first row; its losses are the
                   sum of the losses of its Clymene LoBs
    TOTAL_LOSS     the sum of the catfile LoBs (after the mapping: R recomputes it)
    segments       the first part of the catfile LoB, before its first "_" (R strsplit(..., "_")[1]): a segment
                   with a "_" in its name is cut there, as R does, with a warning (CHK-CATFILE-SEGMENT)
    STEC LoB       the LobSTEC of the mapping: its catfile LoBs are those of its rows, every segment
    KPI            mean, 99.5 % VaR and TVaR of the yearly losses of the RunID (R get_sim_QT on the YELT in catfile
                   LoBs: YELT_full_size/RunID_<run>_YELT_Complete_full_size_simulated_KPI.csv and the 99.5 %
                   scenario)

The losses of a Clymene LoB missing from the mapping cannot reach this step (CHK-MAP-MISSING, R YELT-25).
"""

import numpy as np
import pandas as pd

from tc.yelt.simulation import ID_COLUMNS, TOTAL_COLUMN

BASE_COLUMNS = ID_COLUMNS + [TOTAL_COLUMN]          # EVENTID, YEAR, AREA, LAT, LON, TNT, TOTAL_LOSS


def catfile_lob_yelt(table, mapping):
    """The YELT of a RunID (Clymene LoB columns) in catfile LoBs: BASE_COLUMNS then the catfile LoBs."""
    lobs = mapping.catfile_lobs()
    frame = table[ID_COLUMNS].copy()
    sums = np.column_stack([table[mapping.clymene_lobs(lob)].to_numpy(dtype=float).sum(axis=1) for lob in lobs])
    frame[TOTAL_COLUMN] = sums.sum(axis=1)
    return pd.concat([frame, pd.DataFrame(sums, columns=lobs, index=frame.index)], axis=1)


def catfile_lobs_of(table):
    """The catfile LoB columns of a YELT in catfile LoBs."""
    return [column for column in table.columns if column not in BASE_COLUMNS]


def segments_of(lobs):
    """{segment: [catfile LoBs]} as R cuts them: the text before the first "_", in the order of the LoBs."""
    segments = {}
    for lob in lobs:
        segments.setdefault(lob.split("_")[0], []).append(lob)
    return segments


def stec_lob_groups(mapping):
    """{LobSTEC: [catfile LoBs]}: the catfile LoBs of each LobSTEC, every segment, from the rows of the mapping
    (R finds them by a text search on the second part of the names, YELT-37: corrected)."""
    groups = {}
    for row in mapping.rows:
        lob = f"{row['segment']}_{row['lobstec']}"
        if lob not in groups.setdefault(row["lobstec"], []):
            groups[row["lobstec"]].append(lob)
    return groups


def check_segments(mapping, log):
    """A segment of the mapping with a "_": R cuts it at its first "_" (CHK-CATFILE-SEGMENT, warning)."""
    cut = sorted({row["segment"] for row in mapping.rows if "_" in row["segment"]})
    if cut:
        log.warning("CHK-CATFILE-SEGMENT", f"segment(s) {', '.join(cut)} contain a \"_\": as R, the segment of a "
                    "catfile is the text before the first \"_\" (" + ", ".join(
                        f"{name} -> {name.split('_')[0]}" for name in cut) + "): their LoBs go to that catfile",
                    mapping.file.name, hint="name the segments without \"_\"")
