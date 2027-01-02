"""Opt-in Windows RTL-SDR acceptance worker. Never run in hosted CI."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import time
import traceback
from unittest.mock import patch

from hardware_common import GROUPS, hardware_allowed, validate_groups, validate_run, write_json
from run_acceptance import fingerprint, ROOT


class Canceled(Exception):
    pass


def emit(kind, **fields):
    print('HLS_EVENT ' + json.dumps(dict(kind=kind, **fields)), flush=True)


def run(root, driver_root, groups):
    # Set isolation before importing the application or any data path helper.
    os.environ['APPDATA'] = str(root / 'private')
    os.environ['QT_QPA_PLATFORM'] = 'offscreen'
    sys.path.insert(0, str(ROOT))
    import numpy as np
    from PySide6.QtWidgets import QApplication, QMessageBox, QComboBox, QLineEdit
    from hline import config, rtlsdr_lite
    from hline.paths import user_dir
    from hline.app import MainWindow
    from hline.settings_dialog import SettingsDialog
    from hline.observations import ObservationStore

    obs = root / 'observations'
    obs.mkdir()
    assert Path(user_dir()).resolve().is_relative_to((root / 'private').resolve())
    cfg = dict(config.DEFAULTS, source='rtlsdr', device_index=0, autostart=False,
               bias_tee=False, auto_reconnect=False, reconnect_max_attempts=3,
               observation_dir=str(obs), site_name='Hardware bench test (not sky data)',
               lat=0.0, lon=0.0, elev_m=0.0, integration_s=10.0, gain=36.4,
               center_mhz=1420.40575, sample_rate=2400000.0, nfft=2048)
    config.save(cfg)
    assert config.load()['observation_dir'] == str(obs)
    assert not config.load()['bias_tee']
    # Use only the operator-selected existing driver location; do not distribute DLLs.
    dll = driver_root / 'drivers' / 'rtlsdr.dll'
    if not dll.is_file(): raise FileNotFoundError(f'Trusted RTL-SDR DLL not found: {dll}')
    rtlsdr_lite.app_dir = lambda: str(driver_root)
    dll_handle = os.add_dll_directory(str(dll.parent))
    loaded = rtlsdr_lite._load()
    if Path(loaded._name).resolve() != dll.resolve():
        raise RuntimeError("Selected driver could not be loaded; fallback refused")
    original_open = rtlsdr_lite.RtlSdr
    # Refuse ambiguous device indices on every open, including retries.
    def guarded_open(index=0):
        if int(index) != 0 or rtlsdr_lite.device_count() != 1:
            raise RuntimeError('Exactly one RTL-SDR must be connected for this test')
        return original_open(index)
    rtlsdr_lite.RtlSdr = guarded_open
    qt = QApplication.instance() or QApplication([])
    messages, errors = [], []
    def record(*args, **kwargs):
        msg = str(args[2]) if len(args)>2 else repr(args)
        messages.append(msg); emit('log', text=msg)
        return QMessageBox.StandardButton.Ok
    for name in ('warning','critical','information'):
        setattr(QMessageBox, name, record)
    sys.excepthook = lambda t,v,tb: errors.append(f'{t.__name__}: {v}')
    results = []
    before = fingerprint()
    w = None
    code = 1
    def check_cancel():
        if (root/'cancel').exists(): raise Canceled('Operator canceled')
        if errors: raise RuntimeError('; '.join(errors))
    def wait(pred, seconds=25, label='receiver state'):
        deadline=time.monotonic()+seconds
        while time.monotonic()<deadline:
            check_cancel(); qt.processEvents()
            if pred(): return
            time.sleep(.02)
        raise TimeoutError(label)
    def pause(seconds):
        end=time.monotonic()+seconds
        wait(lambda: time.monotonic()>=end, seconds+2, 'timed wait')
    def prompt(key,text):
        emit('prompt', key=key, text=text, acknowledge=True)
        wait(lambda: (root/f'ack_{key}').exists(), 90, 'operator confirmation timed out')
    def rows():
        out=[]
        for p in sorted(obs.glob('observation_*.npz')):
            power,m=ObservationStore.read(p)
            assert len(power)==m['settings']['nfft'] and np.all(np.isfinite(power)) and np.all(power>=0)
            assert m['settings']['source']=='rtlsdr' and not m['settings']['bias_tee']
            assert m['spectrum_count']>1
            out.append(m)
        return out
    def acquire(blocks=20):
        wait(lambda: w.rx is not None and w.rx.isRunning() and w.integ.n>=blocks,
             label='no valid RTL-SDR data; '+str(w.rx_error))
        w.tick(); w.refresh_spectrum()
        assert w.cfg['source']=='rtlsdr' and not w.cfg['bias_tee']
        assert w.device_desc and not w.rx_error
    def start():
        assert w.rx is None
        assert w.start_rx(); acquire()
    def stop():
        assert w.stop_rx(); pause(.4)
        assert w.rx is None and w.integ.n==0 and not w.observations.checkpoint.exists()
    def settings(**changes):
        assert 'bias_tee' not in changes and 'source' not in changes and 'device_index' not in changes
        class Dialog(SettingsDialog):
            def exec(self):
                for key,value in changes.items():
                    widget=self.w[key]
                    if isinstance(widget,QComboBox):
                        idx=widget.findData(value); assert idx>=0,(key,value); widget.setCurrentIndex(idx)
                    elif isinstance(widget,QLineEdit): widget.setText(str(value))
                    elif hasattr(widget,'setChecked') and isinstance(value,bool): widget.setChecked(value)
                    else: widget.setValue(value)
                self.accept(); return 1
        with patch('hline.app.SettingsDialog',Dialog): w.open_settings()
        assert all(w.cfg[k]==v for k,v in changes.items())
        assert not w.cfg['bias_tee']
    def acquisition():
        assert rtlsdr_lite.device_count()==1
        n=len(rows()); wall=time.monotonic(); start(); pause(20)
        acquired=w.integ.t_total; elapsed=time.monotonic()-wall
        description=w.device_desc
        diagnostics=dict(w.integ.receiver_diagnostics)
        assert diagnostics.get('driver_center_hz')==diagnostics.get('requested_center_hz')==1420405750
        assert diagnostics.get('initialization_sequence')=='center_rate_center'
        assert diagnostics.get('driver_sample_rate_hz')==diagnostics.get('requested_sample_rate_hz')==2400000
        assert diagnostics.get('sample_rate_readback_matches') is True
        assert all(diagnostics.get(key)==0 for key in (
            'direct_sampling_after_initial_center','direct_sampling_after_sample_rate','direct_sampling_mode'))
        stop(); assert len(rows())==n+1
        for _ in range(2): start(); stop()
        saved = rows()[n:]
        assert len(saved)==3
        cycle_diagnostics = [m['receiver_diagnostics'] for m in saved]
        for d in cycle_diagnostics:
            assert d.get('initialization_sequence')=='center_rate_center'
            assert d.get('driver_center_hz')==d.get('requested_center_hz')==1420405750
            assert d.get('driver_sample_rate_hz')==d.get('requested_sample_rate_hz')==2400000
            assert d.get('sample_rate_readback_matches') is True
            assert all(d.get(key)==0 for key in (
                'direct_sampling_after_initial_center','direct_sampling_after_sample_rate','direct_sampling_mode'))
        return dict(device=description,receiver_diagnostics=diagnostics,cycle_diagnostics=cycle_diagnostics,
                    wall_seconds=elapsed,acquired_seconds=acquired,acquired_to_wall_ratio=acquired/elapsed,
                    saved_segments=3)
    def live_settings():
        n=len(rows()); start()
        changes=[('gain',40.2),('nfft',4096),('sample_rate',2048000.0),('center_mhz',1420.5)]
        evidence=[]
        for key,value in changes:
            old=w.cfg[key]; settings(**{key:value}); acquire()
            saved=rows(); assert len(saved)==n+1 and saved[-1]['settings'][key]==old
            assert saved[-1]['reason']=='settings_change'
            evidence.append(dict(setting=key,before=old,after=value,receiver_description=w.device_desc)); n+=1
        stop(); saved=rows(); assert len(saved)==n+1
        assert all(saved[-1]['settings'][k]==v for k,v in changes)
        return evidence
    def calibration():
        settings(gain=36.4,nfft=4096,sample_rate=2048000.0,center_mhz=1420.40575)
        start(); pause(10); w.capture_background()
        assert w.integ.background_valid(w._bg_key()); cid=w.integ.background_calibration_id
        assert cid; settings(gain=40.2); acquire(); assert not w.integ.background_valid(w._bg_key())
        settings(gain=36.4); acquire(); assert w.integ.background_valid(w._bg_key())
        rejected=rows()[-1]['processing_provenance']['background_calibration']
        assert rejected['available'] and not rejected['compatible_at_save']
        assert rejected['applied_in_recomputed_save_view'] is False
        assert 'gain' in rejected['mismatched_identity_fields']
        assert w.integ.background_calibration_id==cid
        archived=Path(user_dir())/'calibrations'/f'{cid}.npz'
        with np.load(archived,allow_pickle=False) as saved:
            assert w.integ._calibration_id(saved['bg'],json.loads(str(saved['key_json'].item())))==cid
        w.mode_combo.setCurrentIndex(w.mode_combo.findData('baseline'))
        settings(center_mhz=1420.5); acquire(); res=w.last_res
        assert res is not None and np.all(np.isfinite(res['y']))
        if res['baseline_failed']: assert not res['peaks'] and res['mode']=='raw'
        else: assert float(np.max(np.abs(res['y'])))<1e5
        stop(); return dict(calibration_id=cid,baseline_failed=bool(res['baseline_failed']),
                            mode=res['mode'],max_abs_display=float(np.max(np.abs(res['y']))),
                            note='Numerical safety only; not scientific accuracy')
    def auto_background():
        # Bench-only calibration: no astronomical claims, no bias-tee change.
        settings(gain=36.4, nfft=2048, sample_rate=2400000.0, center_mhz=1420.40575,
                 auto_bg_seconds=10.0, auto_bg_offset_mhz=2.5, line_window_kms=150.0,
                 reset_on_repoint=True)
        start()
        w.capture_background()
        old_id=w.integ.background_calibration_id
        before_count=len(rows())
        w.auto_background()
        wait(lambda: w.bg_progress is None, 45, 'automatic background did not finish')
        evidence=w.last_bg_result
        assert evidence and evidence['complete'], evidence
        assert evidence['center_restored']
        assert len(evidence['sides'])==2
        assert all(side['valid_blocks']==side['expected_blocks'] for side in evidence['sides'])
        assert evidence['sides'][0]['valid_samples']==evidence['sides'][1]['valid_samples']
        for d, center in [(evidence['sides'][0]['readback'],1422905750),
                          (evidence['sides'][1]['readback'],1417905750),
                          (evidence['center_readback'],1420405750)]:
            assert d['driver_center_hz']==center
            assert d['driver_sample_rate_hz']==2400000 and d['direct_sampling_mode']==0
        assert w.integ.background_valid(w._bg_key())
        cid=w.integ.background_calibration_id
        assert cid and w.integ.background_capture==evidence
        acquire(w.integ.n+10)
        active_file=Path(user_dir())/'background.npz'
        active_bytes=active_file.read_bytes()
        # Cancellation partway through a fresh capture must leave previous bytes intact.
        w.auto_background()
        wait(lambda: w.bg_progress is not None and .05 <= w.bg_progress < .5, 15, 'capture did not begin')
        stop()
        assert w.last_bg_result and not w.last_bg_result['complete']
        assert active_file.read_bytes()==active_bytes and w.integ.background_calibration_id==cid
        first=rows()[-1]
        assert first['processing_provenance']['background_calibration']['capture']==evidence
        assert len(rows())==before_count+1
        # Software pointing metadata only; bench has no dish attached.
        start()
        original=dict(w.segment_pointing)
        generation=w._rx_generation
        new_az=(w.cfg['dish_az']+10)%360
        w.aim_dish(w.cfg['dish_el'],new_az)
        assert w._rx_generation>generation
        acquire()
        assert w.segment_pointing['dish_az_deg']==new_az
        assert w.segment_pointing['reference_utc']==w.segment_started_utc
        prior=rows()[-1]
        assert prior['reason']=='new_pointing' and prior['pointing']==original
        stop()
        assert rows()[-1]['pointing']['dish_az_deg']==new_az
        return dict(previous_manual_id=old_id, automatic_id=cid, capture=evidence,
                    cancellation_preserved_active_bytes=True, pointing_boundary_verified=True,
                    note='Bench-only; no astronomical calibration or pointing accuracy asserted')

    def interruption(cancel_retry=False):
        # Enable real retry policy only for this guided case; do not speed up production timers.
        settings(auto_reconnect=True); start(); n=len(rows())
        # Prompt without blocking the Qt event loop. Production retry timers run normally.
        emit('prompt', key='unplug_cancel' if cancel_retry else 'unplug_reconnect',
             text='Unplug the ONLY RTL-SDR now. Keep it unplugged until the next instruction.')
        wait(lambda: w.rx is None and w._reconnect_timer.isActive(), 45, 'interruption not detected / retry not scheduled')
        assert len(rows())==n+1 and rows()[-1]['reason']=='receiver_interrupted'
        assert not w.observations.checkpoint.exists()
        if cancel_retry:
            w.toggle_rx(); assert not w._reconnect_timer.isActive() and not w._retry_active
            prompt('replug_cancel','Reconnect the same RTL-SDR. Click Continue when Windows has detected it.')
            pause(7); assert w.rx is None and not w._reconnect_timer.isActive() and len(rows())==n+1
            start(); stop(); assert len(rows())==n+2
        else:
            # Continue with the real timer, bounded retry count. The user may reconnect
            # during retries; no manual Start is performed.
            emit('prompt', key='replug_reconnect', text='Reconnect the SAME RTL-SDR now. Automatic retries are running.')
            wait(lambda: w.rx is not None and w.rx.isRunning() and w.integ.n>=20, 65, 'automatic reconnect did not acquire data')
            assert w._rx_generation>0; stop(); assert len(rows())==n+2
        settings(auto_reconnect=False)
        return dict(interruption_saved=True,automatic_reconnect=not cancel_retry, retry_canceled=cancel_retry)
    handlers={'acquisition':acquisition,'settings':live_settings,'calibration':calibration,'auto_background':auto_background,
              'reconnect':lambda:interruption(False),'cancel_retry':lambda:interruption(True)}
    try:
        if rtlsdr_lite.device_count()!=1: raise RuntimeError('Connect exactly one RTL-SDR; close all other SDR programs')
        # Bind the loaded DLL hash into the report; not the DLL itself.
        w=MainWindow(); w._hardware_test_driver = str(dll.resolve()); w.show(); qt.processEvents()
        assert w.rx is None and w.observations.root.resolve()==obs.resolve()
        for key in groups:
            check_cancel(); emit('case', key=key,status='running'); t=time.monotonic()
            try:
                evidence=handlers[key](); check_cancel()
                result=dict(case=key,status='passed',evidence=evidence)
            except Canceled:
                results.append(dict(case=key,status='canceled')); emit('case',key=key,status='canceled'); raise
            except Exception as exc:
                result=dict(case=key,status='failed',error=str(exc)); traceback.print_exc()
            result['seconds']=round(time.monotonic()-t,3); results.append(result)
            emit('case',key=key,status=result['status'])
            if result['status']=='failed': break  # never continue on unknown hardware state
        code=0 if len(results)==len(groups) and all(r['status']=='passed' for r in results) else 1
    except Canceled:
        code=130
    except Exception:
        traceback.print_exc()
    finally:
        cleanup_ok=True
        if w is not None:
            try:
                final_count=len(list(obs.glob("observation_*.npz")))
                cleanup_ok=bool(w.stop_rx())
                if cleanup_ok:
                    cleanup_ok=bool(w.close()) and not w.observations.checkpoint.exists()
                    if code==0:
                        cleanup_ok=cleanup_ok and len(rows())==final_count
            except Exception: cleanup_ok=False; traceback.print_exc()
        after=fingerprint()
        unchanged=before['normalized_sha256']==after['normalized_sha256'] and before['git']['commit']==after['git']['commit']
        if not cleanup_ok or errors or not unchanged: code=1
        for k in groups:
            if not any(r['case']==k for r in results): results.append(dict(case=k,status='canceled' if code==130 else 'not_run'))
        write_json(root/'summary.json',dict(mode='physical-rtl-sdr-bench',exit_code=code,results=results,
                   cleanup_ok=cleanup_ok,qt_errors=errors,dialog_messages=messages,source_unchanged_during_run=unchanged,
                   driver_sha256=hashlib.sha256(dll.read_bytes()).hexdigest(), **before))
        emit('finished',code=code)
        # If driver stop failed, avoid destroying a still-running QThread.
        # Parent owns this disposable process and records failure separately.
        if not cleanup_ok: os._exit(1)
    return code


def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--root',required=True,type=Path)
    ap.add_argument('--driver-root',required=True,type=Path); ap.add_argument('--case',action='append',required=True)
    ap.add_argument('--operator-approved',action='store_true'); args=ap.parse_args()
    if not hardware_allowed(sys.platform,os.environ,args.operator_approved):
        print('Hardware access refused: Windows local operator approval required; CI prohibited.',flush=True); return 2
    return run(validate_run(args.root),args.driver_root.resolve(),validate_groups(args.case))

if __name__=='__main__': sys.exit(main())
