"""Timed observation lifecycle: isolated Qt, no USB access."""
import os
from unittest.mock import patch

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication, QMessageBox
from hline import config, timed_observation as timed
from hline.app import MainWindow
from hline.observations import ObservationStore
from hline.settings_dialog import SettingsDialog


@pytest.fixture
def window(tmp_path, monkeypatch):
    qt = QApplication.instance() or QApplication([])
    monkeypatch.setenv("APPDATA", str(tmp_path / "private"))
    config.save(dict(config.DEFAULTS, source="simulator", autostart=False,
                     auto_reconnect=False, observation_dir=str(tmp_path / "obs"),
                     integration_s=0, nfft=256))
    for name in ("warning", "critical", "information"):
        monkeypatch.setattr(QMessageBox, name, lambda *args: QMessageBox.StandardButton.Ok)
    clock = [100.]
    monkeypatch.setattr(timed, "monotonic", lambda: clock[0])
    w = MainWindow()
    for timer in (w.clock, w.redraw, w.recovery_timer, w.facts, w._reconnect_timer):
        timer.stop()
    yield w, clock
    w.close()
    w.deleteLater()
    qt.processEvents()


def feed(w, value=1.):
    w.on_spectrum(np.full(w.cfg["nfft"], value), .1)


def files(w):
    return sorted(w.observations.root.glob("observation_*.npz"))


def test_default_disabled_and_settings_round_trip(window):
    w, clock = window
    assert w.cfg["auto_observation_minutes"] == 0
    feed(w)
    clock[0] += 3600
    feed(w)
    assert not files(w) and w.integ.n == 2
    dlg = SettingsDialog(w.cfg)
    dlg.w["auto_observation_minutes"].setValue(10)
    assert dlg.values()["auto_observation_minutes"] == 10
    dlg.close()


def test_save_and_reset_without_restart_with_calibration(window):
    w, clock = window
    w.cfg["auto_observation_minutes"] = 1
    w.integ.set_background(np.full(256, 2.), w._bg_key())
    cid = w.integ.background_calibration_id
    feed(w, 2.)
    clock[0] += 59
    feed(w, 4.)
    assert not files(w)
    w._checkpoint()
    assert w.observations.checkpoint.exists()
    clock[0] += 1
    feed(w, 6.)
    power, meta = ObservationStore.read(files(w)[0])
    np.testing.assert_allclose(power, 4.)
    assert meta["reason"] == "timed_observation"
    assert meta["spectrum_count"] == 3
    assert meta["timed_observation"]["interval_seconds"] == 60
    assert meta["timed_observation"]["scheduled_boundary"]
    assert meta["processing_provenance"]["background_calibration"]["calibration_id"] == cid
    assert (w.observations.root / "calibrations" / f"{cid}.npz").exists()
    assert not w.observations.checkpoint.exists()
    assert w.integ.avg is None and w.integ.background_calibration_id == cid
    clock[0] += 600  # no blocks: no empty observations or catch-up files
    feed(w, 8.)
    assert len(files(w)) == 1
    clock[0] += 61
    feed(w, 10.)
    power, meta = ObservationStore.read(files(w)[1])
    np.testing.assert_allclose(power, 9.)
    assert meta["spectrum_count"] == 2


def test_failed_save_retains_average_retries_nonmodally(window, monkeypatch):
    w, clock = window
    w.cfg["auto_observation_minutes"] = 1
    feed(w, 2.)
    real_save = w.observations.save
    clock[0] += 60
    with patch.object(w.observations, "save", side_effect=OSError("disk full")) as save:
        with patch.object(QMessageBox, "critical", side_effect=AssertionError("modal failure")):
            feed(w, 4.)
            assert w.integ.n == 2 and not files(w) and w.last_save_error == "disk full"
            feed(w, 6.)
            assert save.call_count == 1 and w.integ.n == 3
    clock[0] += 60
    feed(w, 8.)
    power, meta = ObservationStore.read(files(w)[0])
    np.testing.assert_allclose(power, 5.)
    assert meta["spectrum_count"] == 4 and w.last_save_error is None
    assert w.integ.avg is None


def test_calibration_pause_manual_reset_and_stop(window):
    w, clock = window
    w.cfg["auto_observation_minutes"] = 1
    feed(w)
    w.bg_progress = .5
    clock[0] += 70
    feed(w)
    assert not files(w)
    w.bg_progress = None
    feed(w)
    assert len(files(w)) == 1
    feed(w)
    clock[0] += 30
    w.reset_average()
    assert ObservationStore.read(files(w)[1])[1]["reason"] == "manual_average_reset"
    feed(w)
    clock[0] += 31
    feed(w)
    assert len(files(w)) == 2
    assert w.stop_rx()
    assert ObservationStore.read(files(w)[2])[1]["reason"] == "receiver_stop"


def test_interval_change_saves_old_segment(window):
    w, clock = window
    feed(w)
    class Dialog:
        def __init__(self, cfg, parent):
            self.cfg = dict(cfg, auto_observation_minutes=10)
        def exec(self):
            return 1
        def values(self):
            return self.cfg
    with patch("hline.app.SettingsDialog", Dialog):
        w.open_settings()
    assert len(files(w)) == 1
    _, meta = ObservationStore.read(files(w)[0])
    assert meta["timed_observation"]["interval_seconds"] == 0
    assert w.integ.avg is None and w.cfg["auto_observation_minutes"] == 10


def test_actual_simulator_worker_keeps_running_across_boundaries(window):
    import time
    w, clock = window
    w.cfg["auto_observation_minutes"] = 1
    assert w.start_rx()
    qt = QApplication.instance()
    def until(condition):
        deadline = time.monotonic() + 8
        while not condition() and time.monotonic() < deadline:
            qt.processEvents()
            time.sleep(.02)
        assert condition()
    worker = w.rx
    until(lambda: w.integ.n > 1)
    clock[0] += 61
    until(lambda: len(files(w)) == 1)
    assert w.rx is worker and worker.isRunning()
    until(lambda: w.integ.n > 1)
    clock[0] += 61
    until(lambda: len(files(w)) == 2)
    assert w.rx is worker and worker.isRunning()
    assert w.stop_rx()


@pytest.mark.parametrize("bad",[None,True,-1,0.5,1441,float("nan"),"not a number"])
def test_invalid_intervals_fail_closed(bad):
    assert timed.interval_seconds({"auto_observation_minutes":bad}) == 0
