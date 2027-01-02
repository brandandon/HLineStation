"""Real spawned-process fault injection; all tests use only scripted samples."""
import importlib.util
import json
import os
from pathlib import Path
import sys
import time

import numpy as np
import pytest
pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QMessageBox
from hline import config
from hline.app import MainWindow
from hline.observations import ObservationStore
from hline.receiver_process import RtlSdrProcess

ROOT = Path(__file__).resolve().parents[1]


class Scripted(RtlSdrProcess):
    STARTUP_TIMEOUT = 6.0
    DATA_TIMEOUT = 1.0
    STOP_GRACE = .65
    ERROR_GRACE = .45
    KILL_WAIT_MS = 500
    mode = "normal"

    def _command(self):
        # Use module import via -c, not a real hardware process.
        script = str(ROOT / "tests" / "patch11_fake_receiver.py")
        return sys.executable, ["-u", "-c",
            "import runpy,sys; sys.argv=[sys.argv[1],sys.argv[2]]; runpy.run_path(sys.argv[0],run_name='__main__')",
            script, self.mode]


@pytest.fixture
def qt():
    return QApplication.instance() or QApplication([])


def until(qt, pred, seconds=12):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        qt.processEvents()
        if pred():
            return
        time.sleep(.01)
    pytest.fail("timed out waiting for process test")


def worker(tmp_path, mode):
    c = dict(config.DEFAULTS, center_mhz=1420.50575, nfft=2048, sample_rate=2400000,
             bias_tee=(mode=="close_bias"), _event_log=str(tmp_path/"events.jsonl"))
    w = Scripted(c)
    w.mode = mode
    rows, endings, diags = [], [], []
    w.spectrum.connect(lambda p, dt: rows.append((p, dt)))
    w.acquisitionEnded.connect(lambda *v: endings.append(v))
    w.diagnostics.connect(diags.append)
    return w, rows, endings, diags


@pytest.mark.parametrize("mode,part", [
    ("startup", "startup stalled"), ("read", "sample acquisition stalled"),
    ("error_close", "error -9"), ("crash", "exited unexpectedly"),
])
def test_hung_or_crashed_driver_exits(qt, tmp_path, mode, part):
    w, rows, endings, diags = worker(tmp_path, mode)
    w.start()
    try:
        until(qt, lambda: bool(endings))
        assert w.wait(1000)
        assert endings[0][1] is True and part in endings[0][0]
        assert len(endings)==1
        if mode != "startup":
            assert len(rows)>0 and diags[0]["receiver_transport"]=="isolated_process"
        assert w.forced_exit == (mode != "crash")
        records = [json.loads(x) for x in (tmp_path/"events.jsonl").read_text().splitlines()]
        assert records[-1]["event"] == "process_exited"
        if mode!="crash":
            assert any(r["event"]=="process_kill" for r in records)
    finally:
        w.stop()
        assert w.wait(3000)


@pytest.mark.parametrize("mode", ["normal", "read", "close", "close_bias"])
def test_operator_stop_has_deadline(qt, tmp_path, mode):
    w, rows, endings, _ = worker(tmp_path, mode)
    w.start()
    try:
        until(qt, lambda: len(rows)>=5)
        time.sleep(.15)
        t=time.monotonic()
        w.stop()
        assert w.wait(2500)
        assert time.monotonic()-t < 2.5
        qt.processEvents()
        assert endings == [("operator_stop", False)]
        assert w.forced_exit == (mode!="normal")
    finally:
        w.stop()
        assert w.wait(3000)


def test_background_stall_never_emits_success(qt, tmp_path):
    w, rows, endings, _ = worker(tmp_path, "background")
    completed=[]
    w.bgDone.connect(completed.append)
    w.start()
    try:
        until(qt, lambda: len(rows)>=3)
        w.request_background(2.5, .2)
        until(qt, lambda: bool(endings))
        assert "calibration stalled" in endings[0][0]
        assert not completed and w.forced_exit
    finally:
        w.stop()
        assert w.wait(3000)


def test_successful_background_preserves_protocol(qt, tmp_path):
    w, rows, endings, _ = worker(tmp_path, "normal")
    completed=[]
    w.bgDone.connect(completed.append)
    w.start()
    try:
        until(qt, lambda: len(rows)>=3)
        w.request_background(2.5, .2)
        until(qt, lambda: bool(completed))
        assert completed[0]["capture"]["complete"]
        assert completed[0]["capture"]["center_restored"]
        assert completed[0]["psd"].shape==(2048,)
    finally:
        w.stop()
        assert w.wait(3000)


def test_application_reconnect_new_segment_after_hung_child(qt, tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path/"private"))
    config.save(dict(config.DEFAULTS, source="rtlsdr", autostart=False, bias_tee=False,
                     auto_reconnect=True, reconnect_max_attempts=3,
                     observation_dir=str(tmp_path/"obs"), nfft=2048))
    for name in ("warning","critical","information"):
        monkeypatch.setattr(QMessageBox,name,lambda *a: QMessageBox.StandardButton.Ok)
    created=[]
    def make(cfg,parent):
        p=Scripted(cfg,parent)
        p.mode = "error_close" if not created else "normal"
        created.append(p)
        return p
    monkeypatch.setattr("hline.app.RtlSdrThread", make)
    monkeypatch.setattr("hline.app.retry_delay", lambda attempt,maximum: 0 if attempt<=maximum else None)
    w=MainWindow()
    def observations():
        return sorted(w.observations.root.glob("observation_*.npz"))
    try:
        assert w.start_rx()
        until(qt, lambda: len(created)==2 and w.integ.n>=3)
        assert not created[0].isRunning()
        assert w._rx_receiving
        assert w._reconnect_attempts==1
        assert len(observations())==1
        p,m=ObservationStore.read(observations()[0])
        assert m["reason"]=="receiver_interrupted" and m["spectrum_count"]>0
        old_gen=w._rx_generation-2
        before=w.integ.n
        w._receiver_event(old_gen,w.on_spectrum,np.ones(w.cfg["nfft"]),.1)
        assert w.integ.n==before
        assert w.stop_rx()
        assert len(observations())==2
        assert ObservationStore.read(observations()[1])[1]["reason"]=="receiver_stop"
        events=[json.loads(line)["event"] for line in w._rx_log_path().read_text().splitlines()]
        assert "retry_started" in events and "acquisition_resumed" in events
    finally:
        w.stop_rx()
        w.close()
        for timer in (w.clock,w.redraw,w.recovery_timer,w.facts,w._reconnect_timer): timer.stop()
        w.deleteLater()
        qt.processEvents()


def test_parent_pipe_eof_retires_blocked_child(qt, tmp_path):
    import subprocess
    import threading
    import queue
    w, _, _, _ = worker(tmp_path, "read")
    program,args=w._command()
    p=subprocess.Popen([program,*args],cwd=ROOT,stdin=subprocess.PIPE,
                       stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
    found=threading.Event()
    def read():
        for line in p.stdout:
            if line.startswith(b'HLS11 ["spectrum"'):
                found.set()
    reader=threading.Thread(target=read,daemon=True)
    reader.start()
    try:
        p.stdin.write(json.dumps(w.cfg).encode()+b"\n")
        p.stdin.flush()
        assert found.wait(10)
        # Ensure the fake native read is stalled before simulating parent death.
        time.sleep(.6)
        assert p.poll() is None
        p.stdin.close()
        assert p.wait(timeout=4)==3
    finally:
        if p.poll() is None:
            p.kill(); p.wait(timeout=3)
        reader.join(timeout=2)
        p.stdout.close()


@pytest.mark.parametrize("cancel", [True,False])
def test_application_retry_cancellation_and_exhaustion(qt, tmp_path, monkeypatch, cancel):
    monkeypatch.setenv("APPDATA", str(tmp_path/"private"))
    config.save(dict(config.DEFAULTS, source="rtlsdr", autostart=False, bias_tee=False,
                     auto_reconnect=True, reconnect_max_attempts=1,
                     observation_dir=str(tmp_path/"obs"), nfft=2048))
    for name in ("warning","critical","information"):
        monkeypatch.setattr(QMessageBox,name,lambda *a: QMessageBox.StandardButton.Ok)
    created=[]
    def make(cfg,parent):
        p=Scripted(cfg,parent)
        p.mode="error_close"
        created.append(p)
        return p
    monkeypatch.setattr("hline.app.RtlSdrThread",make)
    monkeypatch.setattr("hline.app.retry_delay",lambda attempt,maximum: (5 if cancel else 0) if attempt<=maximum else None)
    w=MainWindow()
    try:
        assert w.start_rx()
        if cancel:
            until(qt,lambda:w._reconnect_timer.isActive() and w.rx is None)
            w.toggle_rx()
            assert not w._retry_active and not w._reconnect_timer.isActive()
            assert len(created)==1
        else:
            until(qt, lambda:len(created)==2 and w.rx is None and not w._retry_active)
            assert not w._reconnect_timer.isActive()
            assert len(list(w.observations.root.glob("observation_*.npz")))==2
    finally:
        w.stop_rx();w.close()
        for timer in (w.clock,w.redraw,w.recovery_timer,w.facts,w._reconnect_timer):timer.stop()
        w.deleteLater();qt.processEvents()
