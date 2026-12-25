"""Strict two-offset capture helpers. A complete calibration is all-or-nothing."""
from __future__ import annotations

import math
from datetime import datetime, timezone

import numpy as np

from .astro import HI_FREQ_MHZ, C_KMS


def stamp():
    return datetime.now(timezone.utc).isoformat()


def plan(center_mhz, rate, block, offset, seconds, line_window_kms):
    values = (center_mhz, rate, block, offset, seconds, line_window_kms)
    if not all(math.isfinite(float(v)) and float(v) > 0 for v in values):
        raise ValueError("Invalid background capture parameters")
    targets = [center_mhz + offset, center_mhz - offset]
    half_band = rate / 2e6
    guard = HI_FREQ_MHZ * line_window_kms / C_KMS
    if targets[0] - half_band <= HI_FREQ_MHZ + guard or targets[1] + half_band >= HI_FREQ_MHZ - guard:
        raise ValueError("Background offsets must put the entire sampled band outside the protected hydrogen window; increase offset")
    return targets, max(2, math.ceil(seconds * rate / (2 * block)))


def result(capture, psd=None, reason=None):
    capture.update(completed_utc=stamp(), complete=reason is None, reason=reason)
    return {"psd": psd if reason is None else None, "capture": capture}


def capture_evidence(center, rate, block, offset, seconds, window, source, nfft):
    return dict(method="automatic_two_offset", source=source, started_utc=stamp(),
                center_mhz=float(center), sample_rate_hz=float(rate), fft_size=int(nfft),
                requested_offset_mhz=float(offset), requested_seconds=float(seconds),
                protected_line_window_kms=float(window), samples_per_block=int(block),
                sides=[], center_restored=False, center_readback=None,
                verification_note="Driver readbacks are not independent RF measurements")


def side_evidence(target, rate, block, count):
    return dict(target_mhz=float(target), expected_blocks=int(count), valid_blocks=0,
                valid_samples=0, exposure_s=0.0, readback=None, sample_rate_hz=float(rate),
                samples_per_block=int(block))


def add_block(side):
    side["valid_blocks"] += 1
    side["valid_samples"] += side["samples_per_block"]
    side["exposure_s"] = side["valid_samples"] / side["sample_rate_hz"]


def valid_psd(p, nfft):
    p = np.asarray(p)
    return p.shape == (nfft,) and np.isrealobj(p) and np.all(np.isfinite(p)) and np.all(p > 0)


def validate_success(payload, key):
    """Reject incomplete/malformed worker results at the persistence boundary."""
    if not isinstance(payload, dict) or not isinstance(payload.get("capture"), dict):
        raise ValueError("Missing automatic capture evidence")
    e = payload["capture"]
    if e.get("method") != "automatic_two_offset":
        raise ValueError("Unknown automatic capture method")
    if e.get("complete") is not True or e.get("center_restored") is not True or e.get("reason") is not None:
        raise ValueError(e.get("reason") or "Incomplete automatic capture")
    if e.get("source") != key[0] or e.get("center_mhz") != key[2] or e.get("fft_size") != key[3] or e.get("sample_rate_hz") != key[4]:
        raise ValueError("Calibration receiver configuration changed")
    targets, count = plan(e["center_mhz"], e["sample_rate_hz"], e["samples_per_block"],
                          e["requested_offset_mhz"], e["requested_seconds"], e["protected_line_window_kms"])
    if e["samples_per_block"] < key[3] or e["samples_per_block"] % key[3]:
        raise ValueError("Invalid FFT block exposure")
    sides = e["sides"]
    if len(sides) != 2:
        raise ValueError("Both offsets are required")
    for target, side in zip(targets, sides):
        samples = count * e["samples_per_block"]
        if (side["target_mhz"] != target or side["expected_blocks"] != count or
                side["valid_blocks"] != count or side["valid_samples"] != samples or
                side["sample_rate_hz"] != key[4] or side["samples_per_block"] != e["samples_per_block"] or
                not math.isclose(side["exposure_s"], samples / key[4])):
            raise ValueError("Incomplete or unbalanced background exposure")
        if key[0] == "rtlsdr":
            verify_readback(side["readback"], target, key[4])
    if key[0] == "rtlsdr":
        verify_readback(e["center_readback"], key[2], key[4])
    if not valid_psd(payload.get("psd"), key[3]):
        raise ValueError("Invalid automatic background PSD")
    return e


def verify_readback(diag, target_mhz, rate):
    # Older DLLs may omit optional sample-rate/direct-mode getters; record
    # unknown rather than fabricate proof. Frequency readback is required.
    if (not isinstance(diag, dict) or diag.get("driver_center_hz") != round(target_mhz * 1e6)
            or diag.get("sample_rate_readback_matches") is False
            or diag.get("driver_sample_rate_hz") not in (None, rate)
            or diag.get("direct_sampling_mode") in (1, 2)):
        raise ValueError("Background tuning readback failed")
