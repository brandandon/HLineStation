"""Patch 08 real Qt lifecycle + scripted receiver reads; never access USB."""
import copy
import os
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6", reason="Mandatory Qt CI job")
from PySide6.QtWidgets import QApplication, QMessageBox
from hline import astro, config, background_capture as bg
from hline.app import MainWindow
from hline.observations import ObservationStore
from hline.sdr import RtlSdrThread
from hline.processing import Integrator


CENTER = 1420.40575
RATE = 2400000.
NFFT = 8
BLOCK = 32


class ScriptedRadio:
    def __init__(self, worker, failure=None):
        self.worker = worker
        self.failure = failure
        self.tunes = []
        self.target = None
        self.reads = 0

    def set_center_freq(self, hz):
        self.target = round(hz)
        self.tunes.append(self.target)
        self.reads = 0
        if self.failure == "restore" and self.target == round(CENTER*1e6):
            raise OSError("restore failed")

    def verify_tuning(self, hz, rate):
        return dict(driver_center_hz=round(hz), requested_center_hz=round(hz),
                    driver_sample_rate_hz=int(rate), requested_sample_rate_hz=int(rate),
                    sample_rate_readback_matches=True, direct_sampling_mode=0)

    def reset_buffer(self):
        pass

    def read_samples(self, count):
        self.reads += 1
        on_second = self.target == round((CENTER-2.5)*1e6)
        on_first = self.target == round((CENTER+2.5)*1e6)
        if self.failure == "second_short" and on_second and self.reads == 2:
            return np.ones(count-2, dtype=np.complex64)
        if self.failure == "first_short" and on_first and self.reads == 2:
            return np.ones(count-2, dtype=np.complex64)
        if self.failure == "second_settle" and on_second and self.reads == 1:
            return np.ones(count-2, dtype=np.complex64)
        if self.failure == "cancel" and on_first and self.reads == 2:
            self.worker.stop()
        if self.failure == "restore_short" and not (on_first or on_second):
            return np.ones(count-2, dtype=np.complex64)
        return np.full(count, 3 if on_second else 1, dtype=np.complex64)


def worker_capture(failure=None, offset=2.5):
    w = RtlSdrThread({})
    w._running = True
    r = ScriptedRadio(w, failure)
    # Deliberate known PSD per tuning, isolate capture arithmetic from FFT.
    def psd(x, nfft, window):
        return np.full(nfft, x[0].real if failure != "bad_power" else float("nan"))
    w._psd = psd
    req = (offset, 0.00001, 150.)
    result = w._capture_background(r, CENTER*1e6, RATE, BLOCK, NFFT, np.ones(NFFT), req)
    return r, result


def test_balanced_two_offset_capture_returns_to_center():
    r, p = worker_capture()
    assert p["capture"]["complete"] and p["capture"]["center_restored"]
    assert [s["valid_blocks"] for s in p["capture"]["sides"]] == [2, 2]
    np.testing.assert_array_equal(p["psd"], np.full(NFFT, 2.))
    assert r.tunes == [1422905750, 1417905750, 1420405750]
    key = ("rtlsdr", 0, CENTER, NFFT, RATE, "36.4", 0, False)
    assert bg.validate_success(p, key) == p["capture"]


@pytest.mark.parametrize("failure", ["first_short", "second_short", "second_settle", "cancel", "bad_power"])
def test_failed_capture_restores_center_and_returns_no_calibration(failure):
    r, p = worker_capture(failure)
    assert p["psd"] is None and not p["capture"]["complete"]
    assert p["capture"]["center_restored"] and r.tunes[-1] == 1420405750
    if failure == "cancel":
        assert r.tunes == [1422905750, 1420405750]


@pytest.mark.parametrize("failure", ["restore", "restore_short"])
def test_failed_center_restore_is_fatal(failure):
    with pytest.raises(OSError, match="restore|restoration"):
        worker_capture(failure)


def test_overlapping_offset_never_retunes():
    r, p = worker_capture(offset=1.)
    assert r.tunes == [] and p["psd"] is None


@pytest.fixture
def window(tmp_path, monkeypatch):
    qt = QApplication.instance() or QApplication([])
    monkeypatch.setenv("APPDATA", str(tmp_path / "private"))
    cfg = dict(config.DEFAULTS, source="simulator", autostart=False, auto_reconnect=False,
               observation_dir=str(tmp_path / "obs"), reset_on_repoint=True)
    config.save(cfg)
    for name in ("warning", "critical", "information"):
        monkeypatch.setattr(QMessageBox, name, lambda *args: QMessageBox.StandardButton.Ok)
    def forbidden(*a, **kw):
        raise AssertionError("Unexpected physical access")
    monkeypatch.setattr("hline.app.RtlSdrThread", forbidden)
    w = MainWindow()
    yield w
    if w.rx is not None:
        w.stop_rx()
    w.close()
    for t in (w.clock, w.redraw, w.recovery_timer, w.facts, w._reconnect_timer):
        t.stop()
    w.deleteLater()
    qt.processEvents()


def feed(w):
    w.on_spectrum(np.ones(w.cfg["nfft"]), .1)


def settings(w, **changes):
    class Dialog:
        def __init__(self, cfg, parent):
            self.cfg = dict(cfg, **changes)
        def exec(self):
            return 1
        def values(self):
            return self.cfg
    with patch("hline.app.SettingsDialog", Dialog):
        w.open_settings()


def saved(w):
    return [ObservationStore.read(f)[1] for f in sorted(w.observations.root.glob("observation_*.npz"))]


def test_first_accepted_pointing_uses_current_config_and_timestamp_not_stale_ui(window, monkeypatch):
    w = window
    t = datetime(2026, 12, 25, 0, 1, 2, tzinfo=timezone.utc)
    monkeypatch.setattr(astro, "utc_now", lambda: t)
    w.state.update(ra=-999, dec=-999, l=-999, b=-999)
    w.cfg["dish_az"] = 90.
    feed(w)
    p = w.segment_pointing
    ra, dec = astro.altaz_to_j2000(w.cfg["dish_el"], 90., astro.julian_date(t), w.cfg["lat"], w.cfg["lon"])
    assert p["reference_utc"] == w.segment_started_utc == t.isoformat()
    assert p["dish_az_deg"] == 90.
    assert p["ra_j2000_deg"] == pytest.approx(ra)
    assert p["dec_j2000_deg"] == pytest.approx(dec)
    assert not p["mixed_pointing"]
    before = copy.deepcopy(p)
    w.tick()
    feed(w)
    settings(w, smooth_kms=5.)
    assert w.segment_pointing == before and w.integ.n == 2


@pytest.mark.parametrize("via_settings", [False, True])
def test_repoint_saves_old_pointing_then_new_snapshot(window, via_settings):
    w = window
    feed(w)
    old = copy.deepcopy(w.segment_pointing)
    if via_settings:
        settings(w, dish_az=123.)
    else:
        w.aim_dish(w.cfg["dish_el"], 123.)
    assert w.integ.n == 0 and not w.segment_pointing
    assert len(saved(w)) == 1 and saved(w)[0]["pointing"] == old
    feed(w)
    assert w.segment_pointing["dish_az_deg"] == 123.
    assert w.segment_pointing["reference_utc"] == w.segment_started_utc
    assert not w.segment_pointing["mixed_pointing"]


@pytest.mark.parametrize("via_settings", [False, True])
def test_mixed_pointing_preserves_origin_and_marks_history(window, via_settings):
    w = window
    w.cfg["reset_on_repoint"] = False
    feed(w)
    before = copy.deepcopy(w.segment_pointing)
    if via_settings:
        settings(w, dish_az=111.)
    else:
        w.aim_dish(w.cfg["dish_el"], 111.)
    assert w.integ.n == 1 and not saved(w)
    p = w.segment_pointing
    assert p["dish_az_deg"] == before["dish_az_deg"]
    assert p["reference_utc"] == before["reference_utc"]
    assert p["mixed_pointing"] and p["pointing_changes"][0]["dish_az_deg"] == 111.
    assert p["pointing_changes"][0]["accepted_blocks_before_change"] == 1
    feed(w)
    w.refresh_spectrum()
    assert w.last_res["peaks"] == []
    assert w.last_res["velocity_frame"] == "topocentric"
    assert w.last_res["velocity_correction_kms"] == 0.0
    f, v = w._axes()
    np.testing.assert_allclose(v, astro.freq_to_vtopo(f))
    assert w._save_segment("test")
    meta = saved(w)[0]
    assert meta["pointing"]["mixed_pointing"] and "no single sky direction" in meta["pointing_reference_note"]
    assert meta["pointing_reference_utc"] == before["reference_utc"]


def test_location_change_splits_even_when_repoint_reset_off(window):
    w = window
    w.cfg["reset_on_repoint"] = False
    feed(w)
    old = copy.deepcopy(w.segment_pointing)
    settings(w, lat=w.cfg["lat"] + .1)
    assert saved(w)[0]["pointing"] == old and w.integ.n == 0
    feed(w)
    assert w.segment_pointing["observer_lat_deg"] == w.cfg["lat"]


def test_failed_save_refuses_repoint(window, monkeypatch):
    w = window
    feed(w)
    old = copy.deepcopy(w.segment_pointing)
    def fail(*a, **kw):
        raise OSError("test write failure")
    with monkeypatch.context() as m:
        m.setattr(w.observations, "save", fail)
        w.aim_dish(w.cfg["dish_el"], 77.)
    assert w.segment_pointing == old and w.cfg["dish_az"] == old["dish_az_deg"]
    assert w.integ.n == 1


def test_ui_rejects_failed_background_and_preserves_bytes(window):
    w = window
    feed(w)
    w.capture_background()
    old_id = w.integ.background_calibration_id
    path = Path(w.integ._bg_path())
    before = path.read_bytes()
    w._pending_bg_key = w._bg_key()
    w.bg_progress = .25
    w.on_bg_done(dict(psd=None, capture=dict(complete=False, reason="short read")))
    assert w.last_bg_result["complete"] is False and w.bg_progress is None
    assert w.integ.background_calibration_id == old_id and path.read_bytes() == before
    assert w.act_autobg.isEnabled()
    # Stray completion after an abandoned request must not mutate active file.
    w.on_bg_done(dict(psd=np.ones(w.cfg["nfft"]), capture=dict(complete=True)))
    assert path.read_bytes() == before

def pump_until(predicate, seconds=8):
    import time
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        QApplication.processEvents()
        if predicate():
            return
        time.sleep(.015)
    pytest.fail("Qt receiver event timeout")


def test_live_repoint_retires_receiver_generation_and_ignores_stale_event(window):
    w = window
    assert w.start_rx()
    pump_until(lambda: w.integ.n >= 3)
    old = copy.deepcopy(w.segment_pointing)
    generation = w._rx_generation
    w.aim_dish(w.cfg["dish_el"], 99.)
    assert w._rx_generation > generation
    assert saved(w)[0]["pointing"] == old
    before = w.integ.n
    w._receiver_event(generation, w.on_spectrum, np.ones(w.cfg["nfft"]), .1)
    assert w.integ.n == before
    pump_until(lambda: w.integ.n >= 3)
    assert w.segment_pointing["dish_az_deg"] == 99.
    assert w.stop_rx()


def test_live_simulator_background_cancel_retains_previous_calibration(window):
    w = window
    assert w.start_rx()
    pump_until(lambda: w.integ.n >= 3)
    w.capture_background()
    before = Path(w.integ._bg_path()).read_bytes()
    cid = w.integ.background_calibration_id
    w.cfg["auto_bg_seconds"] = 10.
    w.auto_background()
    pump_until(lambda: w.bg_progress is not None and 0 < w.bg_progress < .5)
    assert w.stop_rx()
    QApplication.processEvents()
    assert w.bg_progress is None and not w.last_bg_result["complete"]
    assert w.integ.background_calibration_id == cid
    assert Path(w.integ._bg_path()).read_bytes() == before
