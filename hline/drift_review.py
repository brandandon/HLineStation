"""Read-only review of completed observations. No receiver or settings access."""
from __future__ import annotations

import csv
import json
from pathlib import Path

import numpy as np

from .observations import ObservationStore
from .quality import assess, load_archived_background, VELOCITY_LIMIT

MAX_FILES = 300


def groups(root):
    """Bound IO and group comparable scans; never mix different calibrations or sessions."""
    result, errors = {}, []
    paths = sorted(Path(root).glob("observation_*.npz"))[-MAX_FILES:]
    for path in paths:
        try:
            power, m = ObservationStore.read(path)
            s = m["settings"]
            pp = m.get("processing_provenance", {})
            bg = pp.get("background_calibration") or {}
            # Keep unlike acquisition/processing settings separate. Deliberately
            # omit display mode, which the screening pipeline does not use.
            k = json.dumps([m["session_id"], m.get("synthetic"), bg.get("calibration_id"),
                            [s.get(name) for name in ("source","device_index","center_mhz","sample_rate",
                            "gain","ppm","bias_tee","nfft","integration_s","dish_az","dish_el","lat","lon","beam_deg")],
                            pp.get("processing_settings")], sort_keys=True)
            result.setdefault(k, []).append((path, power, m))
        except Exception as exc:
            errors.append(f"{path.name}: {exc}")
    # newest group first
    return sorted(result.values(), key=lambda rows: rows[-1][0].name, reverse=True), errors


def review_group(root, records):
    out = []
    grid = np.linspace(-VELOCITY_LIMIT, VELOCITY_LIMIT, 241)
    for path, power, m in records:
        q, profile = assess(power, m, load_archived_background(root, m))
        values = np.full(len(grid), np.nan)
        if profile is not None:
            v, y = profile
            values = np.interp(grid, v, y, left=np.nan, right=np.nan)
        out.append(dict(file=path.name, started_utc=m["started_utc"], saved_utc=m["saved_utc"],
                        exposure_s=m["elapsed_integration_s"], blocks=m["spectrum_count"],
                        reason=m["reason"], synthetic=m["synthetic"], quality=q, values=values))
    return grid, out


def include(row, good_only):
    return not good_only or row["quality"]["classification"] == "good"


def export_csv(path, rows, good_only):
    columns = ["file","started_utc","saved_utc","exposure_s","blocks","reason","synthetic",
               "classification","included_in_plot","flags","narrow_features","spikes_per_1000_bins",
               "uncleaned_noise_pct","cleaned_noise_pct","cleaned_off_rms_pct","peak_relative_pct",
               "peak_topocentric_kms","peak_to_noise_estimate","integrated_relative_pct_kms",
               "velocity_frame","method"]
    with open(path, "w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        for row in rows:
            q = row["quality"]
            record = {k:row.get(k,q.get(k)) for k in columns}
            record.update(included_in_plot=include(row,good_only),flags="; ".join(q["flags"]))
            writer.writerow(record)
