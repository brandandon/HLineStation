"""Patch 10: advisory quality metrics from immutable averaged raw PSDs.

Thresholds are provisional screening rules, not a scientific RFI detector
validation. An observation is never rejected/deleted by these flags.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from . import astro
from .processing import process, calibration_key, Integrator

METHOD = "patch10_screen_v1"
LIMITS = {
    "suspect_spikes_per_1000_bins": 5.0,
    "contaminated_spikes_per_1000_bins": 15.0,
    "suspect_uncleaned_noise_pct": 0.6,
    "contaminated_uncleaned_noise_pct": 2.0,
    "suspect_cleaned_noise_pct": 0.4,
    "contaminated_cleaned_noise_pct": 0.7,
    "suspect_cleaned_off_rms_pct": 0.6,
    "contaminated_cleaned_off_rms_pct": 1.0,
}
VELOCITY_LIMIT = 120.0


def unavailable(reason):
    return dict(method=METHOD, classification="unassessed", flags=[str(reason)],
                note="No scientific quality conclusion; original raw PSD retained.")


def assess(power, metadata, background):
    """Return (JSON-safe quality, corrected profile or None). Never mutate inputs."""
    try:
        quality, profile = _assess(power, metadata, background)
        json.dumps(quality, allow_nan=False)  # never poison otherwise-valid observation metadata
        return quality, profile
    except Exception as exc:
        return unavailable(f"Assessment unavailable: {type(exc).__name__}: {exc}"), None


def _assess(power, metadata, background):
    if background is None:
        return unavailable("No verified compatible archived calibration"), None
    pp = metadata.get("processing_provenance", {})
    cfg = dict(metadata["settings"], **pp["processing_settings"])
    power = np.asarray(power, dtype=float)
    bg = np.asarray(background, dtype=float)
    if (power.ndim != 1 or power.size != cfg["nfft"] or bg.shape != power.shape
            or not np.all(np.isfinite(power)) or not np.all(np.isfinite(bg))
            or np.any(power <= 0) or np.any(bg <= 0)):
        return unavailable("Invalid power or calibration array"), None
    f = cfg["center_mhz"] + (np.arange(len(power))-len(power)/2)*cfg["sample_rate"]/len(power)/1e6
    topo = astro.freq_to_vtopo(f)
    # Fixed topocentric frame: no artificial LSR shift at segment boundaries.
    # Preserve configured fit/smoothing; screening does not depend on display mode
    # or the operator's show-peaks or spike-removal toggle.
    cfg.update(mode="background+baseline", dc_notch=True, remove_spikes=True, show_peaks=False)
    integ = SimpleNamespace(avg=power, background=bg)
    cleaned = process(cfg, integ, f, topo, True, 0.0)
    uncleaned = process(dict(cfg, remove_spikes=False), integ, f, topo, True, 0.0)
    if any(r["fallback"] or r["mode"] != "background+baseline" or
           not r.get("peak_noise_supported") for r in (cleaned, uncleaned)):
        return unavailable("Correction failed or insufficient two-sided baseline support"), None
    v, y = cleaned["v"], cleaned["y"]
    off = np.abs(v) > float(cfg["line_window_kms"])
    if not np.all(np.isfinite(y)) or not np.all(np.isfinite(uncleaned["y"])):
        return unavailable("Nonfinite corrected spectrum"), None
    count = len(cleaned["spikes"])
    density = 1000.0 * count / len(v)
    nc = float(cleaned["noise"])
    nu = float(uncleaned["noise"])
    rms = float(np.sqrt(np.mean(y[off]**2)))
    measurements = [
        ("narrow_feature_density", density, "spikes_per_1000_bins"),
        ("uncleaned_baseline_noise", nu, "uncleaned_noise_pct"),
        ("cleaned_baseline_noise", nc, "cleaned_noise_pct"),
        ("cleaned_baseline_rms", rms, "cleaned_off_rms_pct"),
    ]
    severity = 0
    flags = []
    for name, value, key in measurements:
        if not np.isfinite(value):
            return unavailable("Nonfinite quality metric"), None
        if value >= LIMITS["contaminated_" + key]:
            severity = 2
            flags.append(name + ": high")
        elif value >= LIMITS["suspect_" + key]:
            severity = max(severity, 1)
            flags.append(name + ": elevated")
    # Short snapshots do not establish a clean interval even if metrics are low.
    if float(metadata.get("elapsed_integration_s", 0)) < 30:
        severity = max(severity, 1)
        flags.append("short_acquisition")
    if metadata.get("pointing", {}).get("mixed_pointing"):
        severity = max(severity, 1)
        flags.append("mixed_pointing")
    window = (v >= -VELOCITY_LIMIT) & (v <= VELOCITY_LIMIT)
    peak = freq = area = ratio = None
    if v[0] <= -VELOCITY_LIMIT and v[-1] >= VELOCITY_LIMIT and window.sum() > 2:
        vv, yy = v[window], y[window]
        # Include precise endpoints so integrations across different FFT grids
        # cover exactly the same velocity window.
        grid = np.r_[-VELOCITY_LIMIT, vv[(vv > -VELOCITY_LIMIT) & (vv < VELOCITY_LIMIT)], VELOCITY_LIMIT]
        vals = np.interp(grid, v, y)
        j = int(np.argmax(vals))
        peak, freq = float(vals[j]), float(grid[j])
        area = float(np.sum(np.diff(grid)*(vals[:-1]+vals[1:])/2))
        if nc > 0:
            ratio = float(peak/nc)
    quality = dict(method=METHOD, classification=("good", "suspect", "contaminated")[severity],
                   flags=flags, thresholds=dict(LIMITS), narrow_features=int(count),
                   spikes_per_1000_bins=float(density), cleaned_noise_pct=nc,
                   uncleaned_noise_pct=nu, cleaned_off_rms_pct=rms,
                   raw_median_power=float(np.median(power)),
                   peak_relative_pct=peak, peak_topocentric_kms=freq,
                   peak_to_noise_estimate=ratio, integrated_relative_pct_kms=area,
                   velocity_window_kms=[-VELOCITY_LIMIT, VELOCITY_LIMIT],
                   velocity_frame="topocentric", synthetic=bool(metadata.get("synthetic")),
                   note="Advisory screening of averaged PSD; not proof of RFI or hydrogen. Relative power, not Kelvin. Event timing is segment interval only.")
    return quality, (v, y)


def load_archived_background(root, metadata):
    """Verify archive ID, raw spectral hash and exact receiver identity; no live calibration."""
    try:
        b = metadata["processing_provenance"]["background_calibration"]
        cid = b["calibration_id"]
        if not b.get("compatible_at_save") or not isinstance(cid, str) or not re.fullmatch("[0-9a-f]{64}", cid):
            return None
        path = Path(root) / "calibrations" / (cid + ".npz")
        with np.load(path, allow_pickle=False) as a:
            bg = a["bg"].copy()
            key = tuple(json.loads(str(a["key_json"].item())))
        if key != calibration_key(metadata["settings"], metadata.get("receiver_diagnostics")):
            return None
        if key != tuple(b["identity"]):
            return None
        if Integrator._calibration_id(bg, key) != cid:
            return None
        if hashlib.sha256(np.asarray(bg, dtype="<f8").tobytes()).hexdigest() != b["spectrum_sha256"]:
            return None
        return bg
    except Exception:
        # A corrupt or missing archive is an unassessed observation, not a crash.
        return None
