"""Stage 1: durable, lossless averaged-spectrum records and crash checkpoints.

All files are local NPZ containers with JSON metadata and unprocessed linear PSD.
Synthetic data is explicitly labelled; no background/RFI processing is applied here.
"""
from __future__ import annotations

import json
import hashlib
import os
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from .paths import observation_dir, user_dir
from .config import beam_width
from .processing import calibration_key
from .timed_observation import interval_seconds
from .quality import assess, unavailable

SCHEMA_VERSION = 1


def utc_stamp():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class ObservationStore:
    def __init__(self, root=None):
        self.root = Path(root) if root is not None else Path(observation_dir())
        self.root.mkdir(parents=True, exist_ok=True)
        self.checkpoint = self.root / "recovery_checkpoint.npz"
        self.session_id = uuid.uuid4().hex
        self.sequence = 0

    @staticmethod
    def prepare_directory_change(current_store, destination, *, active_segment=False):
        """Construct a new store only if the transition is unambiguous.

        Existing files are NOT moved. Any pending checkpoint in either folder
        requires explicit operator recovery before switching destinations.
        """
        dest = Path(destination).expanduser().resolve()
        old = current_store.root.expanduser().resolve()
        if dest == old:
            return current_store
        if current_store.checkpoint.exists() and not active_segment:
            raise RuntimeError('The current folder has a recovery checkpoint; recover it before switching folders')
        # Do not reuse or overwrite an existing checkpoint in the new folder.
        if (dest / 'recovery_checkpoint.npz').exists():
            raise RuntimeError('The destination has an existing recovery checkpoint; recover it first')
        # No active session is carried across folders. A fresh session avoids
        # filename and sequence-number collisions with existing observations.
        return ObservationStore(root=dest)

    @staticmethod
    def _atomic_npz(destination, spectrum, metadata):
        """Write, sync, then replace. Never delete an older good file on failure."""
        destination = Path(destination)
        fd, tmp = tempfile.mkstemp(prefix=".hline-", suffix=".npz", dir=destination.parent)
        try:
            with os.fdopen(fd, "wb") as f:
                np.savez_compressed(f, power=np.asarray(spectrum, dtype=np.float64),
                                    metadata=np.array(json.dumps(metadata, allow_nan=False)))
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, destination)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    @staticmethod
    def _validate(power, metadata):
        """Validate persisted observations without altering legacy v1 contents."""
        if not isinstance(metadata, dict):
            raise ValueError("Observation metadata must be a JSON object")
        if metadata.get("schema_version") != SCHEMA_VERSION:
            raise ValueError("Unsupported observation schema")
        power = np.asarray(power)
        if power.ndim != 1 or power.size == 0 or not np.issubdtype(power.dtype, np.number):
            raise ValueError("Invalid observation power spectrum dimensions or type")
        if not np.all(np.isfinite(power)) or np.any(power < 0):
            raise ValueError("Observation spectrum contains nonfinite or negative power")
        required = ("session_id", "reason", "synthetic", "settings", "pointing",
                    "saved_utc", "started_utc", "spectrum_count",
                    "elapsed_integration_s", "effective_integration_s")
        missing = [key for key in required if key not in metadata]
        if missing:
            raise ValueError("Missing observation metadata: " + ", ".join(missing))
        settings = metadata["settings"]
        if not isinstance(settings, dict):
            raise ValueError("Observation settings must be a JSON object")
        for key in ("source", "center_mhz", "sample_rate", "nfft", "gain"):
            if key not in settings or settings[key] is None:
                raise ValueError(f"Missing receiver setting: {key}")
        nfft = settings["nfft"]
        if isinstance(nfft, bool) or not isinstance(nfft, int) or nfft <= 0:
            raise ValueError("Invalid FFT size in observation metadata")
        if power.size != nfft:
            raise ValueError(f"FFT mismatch: {power.size} spectrum bins, metadata nfft={nfft}")
        for key in ("center_mhz", "sample_rate"):
            value = settings[key]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not np.isfinite(value) or value <= 0:
                raise ValueError(f"Invalid receiver setting: {key}")
        if not isinstance(metadata["pointing"], dict):
            raise ValueError("Invalid observation pointing metadata")
        if not isinstance(metadata["synthetic"], bool):
            raise ValueError("Invalid synthetic-data indicator")
        count = metadata["spectrum_count"]
        if isinstance(count, bool) or not isinstance(count, int) or count <= 0:
            raise ValueError("Invalid observation spectrum count")
        for key in ("elapsed_integration_s", "effective_integration_s"):
            value = metadata[key]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not np.isfinite(value) or value < 0:
                raise ValueError(f"Invalid observation timing: {key}")
        for key in ("started_utc", "saved_utc"):
            try:
                stamp = datetime.fromisoformat(metadata[key])
                if stamp.tzinfo is None or stamp.utcoffset() is None:
                    raise ValueError("missing timezone")
            except (TypeError, ValueError) as exc:
                raise ValueError(f"Invalid UTC timestamp: {key}") from exc
        return power, metadata

    @staticmethod
    def read(path):
        with np.load(path, allow_pickle=False) as archive:
            power = archive["power"].copy()
            metadata = json.loads(str(archive["metadata"].item()))
        return ObservationStore._validate(power, metadata)

    @staticmethod
    def _background_provenance(integ, cfg=None):
        """Describe the calibration available at save time; do not claim it was applied."""
        bg = getattr(integ, "background", None)
        key = getattr(integ, "background_key", None)
        if bg is None or key is None:
            return {"available": False, "compatible_at_save": False, "applied_to_saved_raw_psd": False, "applied_in_recomputed_save_view": False}
        arr = np.asarray(bg, dtype="<f8")
        if arr.ndim != 1 or not np.all(np.isfinite(arr)) or np.any(arr <= 0):
            return {"available": False, "compatible_at_save": False, "applied_to_saved_raw_psd": False, "warning": "invalid background array"}
        current = None if cfg is None else calibration_key(cfg, getattr(integ, "receiver_diagnostics", None))
        mismatch_names = ("source", "device_index", "center_mhz", "nfft", "sample_rate", "gain", "ppm", "bias_tee", "usb_serial")
        from itertools import zip_longest
        view = getattr(integ, "save_view", None) or {}
        compatible = integ.background_valid(current) if current is not None and hasattr(integ, "background_valid") else None
        mismatch = [name for name, (a, b) in zip(mismatch_names, zip_longest(key, current or key))
                    if a != b] if compatible is False else []
        return {
            "available": True,
            "compatible_at_save": compatible,
            "applied_to_saved_raw_psd": False,
            "display_application_verified": False,
            "applied_in_recomputed_save_view": view.get("background_applied"),
            "mismatched_identity_fields": mismatch,
            "identity": list(key),
            "capture": getattr(integ, "background_capture", None),
            "spectrum_sha256": hashlib.sha256(arr.tobytes()).hexdigest(),
            "spectrum_bins": int(arr.size),
            "calibration_id": getattr(integ, "background_calibration_id", None),
            "archived_relative_path": ("calibrations/" + str(integ.background_calibration_id) + ".npz") if getattr(integ, "background_calibration_id", None) else None,
            "note": "Immutable calibration archived when available; display application to this segment is not asserted",
        }

    def _metadata(self, cfg, integ, pointing, reason, started_utc):
        keys = ("source", "device_index", "center_mhz", "sample_rate", "gain", "ppm",
                "bias_tee", "nfft", "ffts_per_block", "integration_s", "mode", "auto_observation_minutes",
                "site_name", "lat", "lon", "elev_m", "dish_az", "dish_el",
                "dish_diameter_m", "beam_deg")
        return {
            "schema_version": SCHEMA_VERSION, "session_id": self.session_id,
            "saved_utc": utc_stamp(), "started_utc": started_utc,
            "reason": reason, "synthetic": cfg.get("source") == "simulator",
            "settings": {k: cfg.get(k) for k in keys},
            "receiver_diagnostics": dict(getattr(integ, "receiver_diagnostics", {}) or {}),
            "pointing": dict(pointing), "spectrum_count": int(integ.n),
            "pointing_settings_note": "Settings describe save-time pointing; use pointing reference and changes for segment history",
            "elapsed_integration_s": float(integ.t_total),
            "effective_integration_s": float(integ.effective_time(float(cfg["integration_s"]))),
            "power_units": "linear relative power spectral density (uncalibrated)",
            "processing": "unprocessed averaged PSD; no background, baseline, RFI replacement or smoothing",
            "frequency_axis": "center_mhz + (bin - nfft/2) * sample_rate_hz / nfft / 1e6",
            "acquisition_timing": {
                "acquired_sample_duration_s": float(integ.t_total),
                "wall_clock_reference": "From segment start; new UI observations use first accepted spectrum receipt (approximate)",
                "wall_clock_duration_s": max(0.0, (datetime.now(timezone.utc) - datetime.fromisoformat(started_utc)).total_seconds()),
                "averaging_time_constant_s": float(cfg.get("integration_s", 0)),
                "effective_integration_is_estimate": True,
                "effective_independent_blocks_estimate": float(integ.effective_independent_blocks()) if hasattr(integ, 'effective_independent_blocks') else None,
                "effective_duration_not_true_radiometer_exposure": True,
            },
            "timed_observation": {
                "interval_seconds": interval_seconds(cfg),
                "scheduled_boundary": reason == "timed_observation",
                "basis": "monotonic elapsed time from first accepted block; save at next accepted block; calibration defers boundary",
            },
            "beam_metadata": {
                "beam_width_deg": beam_width(cfg),
                "beam_width_method": "configured" if float(cfg.get("beam_deg") or 0) > 0 else "approx_70_lambda_over_D",
                "beam_width_configured_deg": float(cfg.get("beam_deg") or 0),
            },
            "pointing_reference_utc": pointing.get("reference_utc", started_utc),
            "pointing_reference_frame": "ICRS/J2000 approximate; az/el input",
            "pointing_reference_note": ("Mixed operator-entered pointings; no single sky direction applies"
                                        if pointing.get("mixed_pointing") else
                                        "Approximate snapshot at first accepted spectrum, not time-averaged beam track"
                                        if pointing.get("reference_utc") else "Snapshot at segment start, not time-averaged beam track"),
            "pointing_measurement_method": "operator-entered azimuth/elevation; no pointing encoder verification",
            "coordinate_calculation_note": "Derived sky coordinates are approximate; full time-series sky drift/Doppler provenance not recorded",
            "processing_provenance": {
                "raw_saved_spectrum": "unprocessed averaged linear PSD",
                "view_mode_at_save": cfg.get("mode"),
                "recomputed_view_at_save": getattr(integ, "save_view", None),
                "processing_settings": {k: cfg.get(k) for k in (
                    "baseline_order", "line_window_kms", "band_use_fraction",
                    "dc_notch", "smooth_kms", "remove_spikes", "spike_max_kms",
                    "peak_sigma", "show_peaks", "auto_bg_offset_mhz",
                    "auto_bg_seconds")},
                "background_calibration": self._background_provenance(integ, cfg),
            },
            "velocity_reference_frame": "receiver topocentric (processing may apply optional LSR correction)",
        }

    def _preserve_calibration(self, integ):
        """Keep referenced immutable calibration alongside exported observations.

        Never modify a calibration archive and never invent an archive reference
        for synthetic/injected test backgrounds that were not durably captured.
        """
        cid = getattr(integ, 'background_calibration_id', None)
        if not cid:
            return
        origin = Path(user_dir()) / 'calibrations' / f'{cid}.npz'
        if not origin.is_file():
            raise FileNotFoundError(f'Referenced background calibration not found: {cid}')
        import shutil
        target_dir = self.root / 'calibrations'
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / origin.name
        src_hash = hashlib.sha256(origin.read_bytes()).digest()
        if target.exists():
            if hashlib.sha256(target.read_bytes()).digest() != src_hash:
                raise ValueError(f'Conflicting calibration archive: {target}')
            return
        fd, temp = tempfile.mkstemp(prefix='.hline-cal-', suffix='.tmp', dir=target_dir)
        try:
            with os.fdopen(fd, 'wb') as output, open(origin, 'rb') as inp:
                shutil.copyfileobj(inp, output)
                output.flush()
                os.fsync(output.fileno())
            if hashlib.sha256(Path(temp).read_bytes()).digest() != src_hash:
                raise OSError('Calibration reference copy did not verify')
            os.link(temp, target)  # create only; never overwrite another archive
        finally:
            if os.path.exists(temp):
                os.unlink(temp)

    def save(self, cfg, integ, pointing, reason, started_utc, *, checkpoint=False):
        if integ.avg is None or integ.n <= 0:
            return None
        metadata = self._metadata(cfg, integ, pointing, reason, started_utc)
        self._validate(integ.avg, metadata)
        # Screening is advisory: an assessment error cannot block raw saving.
        try:
            provenance = metadata["processing_provenance"]["background_calibration"]
            bg = integ.background if provenance.get("compatible_at_save") and provenance.get("calibration_id") else None
            metadata["quality_assessment"], _profile = assess(integ.avg, metadata, bg)
        except Exception as exc:
            metadata["quality_assessment"] = unavailable(str(exc))
        self._preserve_calibration(integ)
        if checkpoint:
            target = self.checkpoint
        else:
            self.sequence += 1
            timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
            target = self.root / f"observation_{timestamp}_{self.session_id[:8]}_{self.sequence:04d}.npz"
        self._atomic_npz(target, integ.avg, metadata)
        return target

    def clear_checkpoint(self):
        self.checkpoint.unlink(missing_ok=True)
