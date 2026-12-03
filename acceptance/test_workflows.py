"""Real MainWindow + simulator workflows. No physical receiver access."""
import os
import sys
import time
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication, QMessageBox, QComboBox, QLineEdit
from hline import config
from hline.app import MainWindow
from hline.settings_dialog import SettingsDialog
from hline.observations import ObservationStore
from hline.paths import user_dir

@pytest.fixture(scope='session')
def qt():
    return QApplication.instance() or QApplication([])

@pytest.fixture
def station(qt, tmp_path, monkeypatch):
    # Redirect every application data lookup before constructing any window.
    private = tmp_path / 'private'
    monkeypatch.setenv('APPDATA', str(private))
    assert Path(user_dir()).resolve().is_relative_to(private.resolve())
    cfg = dict(config.DEFAULTS, source='simulator', autostart=False,
               auto_reconnect=False, bias_tee=False, observation_dir=str(tmp_path/'obs'),
               integration_s=2.0, auto_bg_seconds=10.0, gain=36.4)
    config.save(cfg)
    assert config.load()['source'] == 'simulator'
    def forbidden(*args, **kwargs):
        raise AssertionError('Unexpected physical receiver access')
    monkeypatch.setattr('hline.app.RtlSdrThread', forbidden)
    messages = []
    def record(*args, **kwargs):
        messages.append(str(args[2]) if len(args)>2 else repr(args))
        return QMessageBox.StandardButton.Ok
    for name in ('warning','critical','information'):
        monkeypatch.setattr(QMessageBox, name, record)
    errors = []
    monkeypatch.setattr(sys, 'excepthook', lambda t,v,tb: errors.append(f'{t.__name__}: {v}'))
    windows = []
    def create():
        w = MainWindow()
        windows.append(w)
        w.show()
        qt.processEvents()
        assert w.cfg['source'] == 'simulator'
        assert w.rx is None
        return w
    yield create, messages, tmp_path
    for w in reversed(windows):
        if w.rx is not None:
            w.stop_rx()
        w.close()
        for timer in (w.clock,w.redraw,w.recovery_timer,w.facts,w._reconnect_timer):
            timer.stop()
        w.deleteLater()
    qt.processEvents()
    assert not errors, errors


def wait_for(predicate, timeout=12):
    deadline = time.monotonic()+timeout
    while time.monotonic()<deadline:
        QApplication.processEvents()
        if predicate():
            return
        time.sleep(.015)
    pytest.fail('Timed out waiting for simulator or Qt state')


def acquire(w, blocks=12):
    wait_for(lambda: w.integ.n >= blocks)
    assert w.rx is not None and w.rx.isRunning()
    w.tick()
    w.refresh_spectrum()


def start(w):
    assert w.rx is None
    w.act_rx.trigger()
    acquire(w)


def stop(w):
    w.act_rx.trigger()
    wait_for(lambda: w.rx is None)
    assert w.integ.n == 0
    # Pump delayed events to expose stale queued blocks.
    until = time.monotonic()+.35
    while time.monotonic()<until:
        QApplication.processEvents()
        time.sleep(.015)
    assert w.integ.n == 0
    assert not w.observations.checkpoint.exists()
    w.tick()
    assert w.last_save is not None
    assert 'Last saved:' in w.info.text()


def rows(root):
    result=[]
    for path in sorted(Path(root).glob('observation_*.npz')):
        p,m=ObservationStore.read(path)
        assert len(p)==m['settings']['nfft']
        assert np.all(np.isfinite(p)) and np.all(p>=0)
        assert m['spectrum_count']>1
        assert m['settings']['source']=='simulator'
        result.append(m)
    return result


def settings(w, **changes):
    # Exercise the real dialog widgets and production application handler;
    # automate only the modal acceptance action, not the values() method.
    class AutomatedDialog(SettingsDialog):
        def exec(self):
            for k,v in changes.items():
                widget=self.w[k]
                if isinstance(widget,QComboBox):
                    i=widget.findData(v)
                    assert i>=0,(k,v)
                    widget.setCurrentIndex(i)
                elif isinstance(widget,QLineEdit):
                    widget.setText(str(v))
                else:
                    widget.setValue(v)
            self.accept()
            return 1
    with patch('hline.app.SettingsDialog', AutomatedDialog):
        w.open_settings()
    for k,v in changes.items():
        assert w.cfg[k]==v,(k,w.cfg[k],v)


def test_start_stop_three_times(station):
    create,msg,root=station
    w=create()
    for i in range(3):
        start(w); stop(w)
        assert len(rows(root/'obs'))==i+1
        assert w.save_indicator.text().startswith('Last saved:')
        assert w.save_indicator.toolTip().endswith('.npz')
    assert w.close()
    assert len(rows(root/'obs'))==3
    assert not msg,msg


@pytest.mark.parametrize('key,value',[('gain',40.2),('nfft',4096),('sample_rate',2048000.0),('center_mhz',1420.5)])
def test_live_settings(station,key,value):
    create,msg,root=station
    w=create(); old=w.cfg[key]; start(w)
    settings(w,**{key:value})
    saved=rows(root/'obs')
    assert len(saved)==1 and saved[0]['settings'][key]==old
    assert saved[0]['reason']=='settings_change'
    acquire(w); stop(w)
    saved=rows(root/'obs')
    assert len(saved)==2 and saved[1]['settings'][key]==value
    assert not msg,msg


def test_storage_switch_while_receiving(station):
    create,msg,root=station
    w=create(); start(w)
    dest=root/'second'
    settings(w,observation_dir=str(dest))
    assert w.observations.root.resolve()==dest.resolve()
    assert len(rows(root/'obs'))==1
    assert rows(root/'obs')[0]['reason']=='storage_change'
    assert not rows(dest)
    acquire(w); stop(w)
    assert len(rows(root/'obs'))==1 and len(rows(dest))==1
    assert Path(config.load()['observation_dir']).resolve()==dest.resolve()
    assert not msg,msg


def test_background_capture_reject_restore_restart(station):
    create,msg,root=station
    w=create(); start(w)
    w.capture_background()
    assert w.integ.background_valid(w._bg_key())
    cid=w.integ.background_calibration_id
    assert cid
    settings(w,gain=40.2); acquire(w)
    assert not w.integ.background_valid(w._bg_key())
    settings(w,gain=36.4); acquire(w)
    rejected=rows(root/'obs')[-1]['processing_provenance']['background_calibration']
    assert rejected['available'] and not rejected['compatible_at_save']
    assert rejected['applied_in_recomputed_save_view'] is False
    assert 'gain' in rejected['mismatched_identity_fields']
    assert w.integ.background_valid(w._bg_key())
    assert w.integ.background_calibration_id==cid
    stop(w); assert w.close()
    for timer in (w.clock,w.redraw,w.recovery_timer,w.facts): timer.stop()
    w2=create()
    assert w2.last_save and w2.save_indicator.toolTip().endswith('.npz')
    assert w2.integ.background_valid(w2._bg_key())
    assert w2.integ.background_calibration_id==cid
    start(w2); w2.clear_background(); w2.auto_background()
    wait_for(lambda: w2.bg_progress is None and w2.integ.background_valid(w2._bg_key()), timeout=30)
    assert w2.mode_combo.currentData()=='background+baseline'
    assert (Path(user_dir())/'calibrations'/f'{cid}.npz').is_file()
    acquire(w2); stop(w2)
    assert not msg,msg


def test_save_failure_retains_average(station):
    create,msg,root=station
    w=create(); start(w)
    w._checkpoint()
    before=w.observations.checkpoint.read_bytes()
    with patch.object(w.observations,'save',side_effect=OSError('injected test write failure')):
        assert not w.stop_rx()
    assert w.integ.avg is not None and w.integ.n>1
    assert w.observations.checkpoint.read_bytes()==before
    assert not rows(root/'obs')
    assert any('injected test write failure' in m for m in msg)
    assert w.stop_rx()
    assert len(rows(root/'obs'))==1
    assert not w.observations.checkpoint.exists()


def test_checkpoint_recovery_on_startup(station):
    # Seed the real checkpoint writer, then model an unexpected exit by
    # stopping only the worker (not invoking normal final-save shutdown).
    create,msg,root=station
    w=create(); start(w); w._checkpoint()
    original=w.observations.checkpoint.read_bytes()
    w.rx.stop()
    assert w.rx.wait(3000)
    w._rx_generation+=1
    w.rx=None
    w.integ.reset()
    assert w.close()
    for timer in (w.clock,w.redraw,w.recovery_timer,w.facts): timer.stop()
    assert (root/'obs'/'recovery_checkpoint.npz').read_bytes()==original
    w2=create()
    recovered=list((root/'obs').glob('recovered_*.npz'))
    assert len(recovered)==1
    assert recovered[0].read_bytes()==original
    assert recovered[0].with_suffix('.recovery.json').exists()
    assert not w2.observations.checkpoint.exists()
    assert not getattr(w2,'_recovery_blocked',False)
    assert any('checkpoint' in m.lower() for m in msg)


def test_actual_process_crash(station):
    import subprocess
    create,msg,root=station
    (root/'.hls-crash-sandbox').write_text('disposable simulator test', encoding='utf-8')
    worker=Path(__file__).with_name('crash_worker.py')
    result=subprocess.run([sys.executable,str(worker),str(root)],
                          capture_output=True,text=True,timeout=35)
    assert result.returncode==73,(result.stdout,result.stderr)
    checkpoint=root/'obs'/'recovery_checkpoint.npz'
    original=checkpoint.read_bytes()
    _,meta=ObservationStore.read(checkpoint)
    assert meta['spectrum_count']>=12
    assert not list((root/'obs').glob('observation_*.npz'))
    w=create()
    recovered=list((root/'obs').glob('recovered_*.npz'))
    assert len(recovered)==1 and recovered[0].read_bytes()==original
    assert recovered[0].with_suffix('.recovery.json').is_file()
    assert not checkpoint.exists()
    assert not getattr(w,'_recovery_blocked',False)
    assert any('checkpoint' in m.lower() for m in msg)
    start(w); stop(w)
    assert len(rows(root/'obs'))==1
    assert recovered[0].read_bytes()==original
