"""Exercise the actual process transport while operator settings are open.
No hardware, production configuration, or observation folder is accessed.
"""
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QTabWidget
from hline import config
from hline.app import MainWindow
from hline.observations import ObservationStore
from hline.settings_dialog import SettingsDialog
from test_patch11_qt import Scripted, until


def test_settings_responsive_during_process_acquisition(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("APPDATA", str(tmp_path / "private"))
    config.save(dict(config.DEFAULTS, source="rtlsdr", autostart=False,
                     auto_reconnect=False, bias_tee=False,
                     observation_dir=str(tmp_path / "obs"), nfft=4096,
                     center_mhz=1420.50575, sample_rate=2400000,
                     integration_s=0.0, mode="baseline"))
    monkeypatch.setattr("hline.app.RtlSdrThread", Scripted)
    window = MainWindow()
    timer = QTimer()
    dialog = None
    ticks = []
    visited = []
    try:
        window.show()
        assert window.start_rx()
        until(app, lambda: window.integ.n >= 5)
        before = window.integ.n
        dialog = SettingsDialog(window.cfg, window)
        tabs = dialog.findChild(QTabWidget)
        assert tabs is not None and tabs.count() > 1

        def operate():
            ticks.append(time.monotonic())
            if len(ticks) % 5 == 0:
                tabs.setCurrentIndex((tabs.currentIndex() + 1) % tabs.count())
                visited.append(tabs.currentIndex())
        timer.timeout.connect(operate)
        timer.start(50)
        started = time.monotonic()
        QTimer.singleShot(5000, dialog.reject)
        dialog.exec()
        finished = time.monotonic()
        timer.stop()
        gaps = [b - a for a, b in zip([started] + ticks, ticks + [finished])]
        after = window.integ.n
        print(f"Settings responsiveness: ticks={len(ticks)}, "
              f"max_gap={max(gaps):.3f}s, blocks={after-before}, "
              f"elapsed={finished-started:.3f}s")
        # Generous headroom for CI scheduling but reject multi-second UI stalls.
        assert finished - started < 7
        assert len(ticks) >= 35
        assert max(gaps) < 1.5
        assert len(set(visited)) >= 3
        assert after - before >= 10
        assert window.stop_rx()
        rows = list(window.observations.root.glob("observation_*.npz"))
        assert len(rows) == 1
        p, metadata = ObservationStore.read(rows[0])
        assert p.size == 4096
        assert metadata["spectrum_count"] >= after
        assert metadata["reason"] == "receiver_stop"
    finally:
        timer.stop()
        if dialog is not None:
            dialog.close()
        window.stop_rx()
        window.close()
        for t in (window.clock, window.redraw, window.recovery_timer,
                  window.facts, window._reconnect_timer):
            t.stop()
        window.deleteLater()
        app.processEvents()
