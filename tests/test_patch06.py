"""Patch 06 scientific safety, receiver diagnostics and calibration provenance."""
from unittest.mock import Mock
import ctypes
import numpy as np
import pytest
from hline.processing import Integrator, process, find_peaks, calibration_key
from hline.observations import ObservationStore
from hline.rtlsdr_lite import RtlSdr


def cfg(**kwargs):
    c = dict(source='rtlsdr', device_index=0, gain=36.4, ppm=0, bias_tee=False,
             nfft=4096, center_mhz=1420.40575, sample_rate=2048000., integration_s=60.,
             mode='background+baseline', line_window_kms=150., band_use_fraction=.76,
             dc_notch=True, remove_spikes=True, smooth_kms=4., baseline_order=2, show_peaks=True)
    return dict(c, **kwargs)


def test_failed_corrected_view_returns_exact_full_raw_psd(tmp_path, monkeypatch):
    monkeypatch.setattr('hline.processing.user_dir', lambda: str(tmp_path))
    i=Integrator(); v=np.linspace(-100.,300.,4096); p=np.linspace(.08,.3,4096); p[2048]=1.
    i.avg=p.copy(); i.background=np.linspace(.5,1.5,4096)
    r=process(cfg(),i,np.linspace(1420,1421,4096),v,True)
    assert r['baseline_failed'] and r['mode']=='raw' and not r['background_applied']
    assert not r['peaks'] and not r['spikes']
    np.testing.assert_allclose(r['y'],10*np.log10(p))
    np.testing.assert_array_equal(i.avg,p)


def test_no_line_free_region_does_not_invent_fit(tmp_path, monkeypatch):
    monkeypatch.setattr('hline.processing.user_dir',lambda: str(tmp_path))
    i=Integrator(); i.avg=np.ones(4096); v=np.linspace(-100,100,4096)
    r=process(cfg(mode='baseline'),i,v,v,False)
    assert r['baseline_failed'] and r['baseline_diagnostics']['reason']=='insufficient_two_sided_coverage'


def test_background_zero_normalization_falls_back(tmp_path, monkeypatch):
    monkeypatch.setattr('hline.processing.user_dir',lambda: str(tmp_path))
    i=Integrator(); i.avg=np.zeros(4096); i.background=np.ones(4096); v=np.linspace(-600,600,4096)
    r=process(cfg(mode='background',dc_notch=False,remove_spikes=False),i,v,v,True)
    assert r['mode']=='raw' and np.isfinite(r['y']).all() and not r['peaks']


def test_prominence_rejects_shallow_bump_on_high_continuum():
    v=np.linspace(-200,200,4001); y=10+0.1*np.exp(-.5*(v/15)**2)
    assert find_peaks(v,y,.1,cfg())==[]


def test_prominence_retains_distinct_broad_line():
    v=np.linspace(-200,200,4001); y=4*np.exp(-.5*((v-30)/18)**2)
    p=find_peaks(v,y,.1,cfg()); assert len(p)==1 and abs(p[0][1]-30)<1


def test_serial_keys_preserve_simulator_and_distinguish_receivers(tmp_path, monkeypatch):
    monkeypatch.setattr('hline.processing.user_dir',lambda: str(tmp_path))
    i=Integrator(); c=cfg(); a=calibration_key(c,{'usb_serial':'A'}); b=calibration_key(c,{'usb_serial':'B'})
    i.background=np.ones(4096); i.background_key=a
    assert i.background_valid(a) and not i.background_valid(b) and not i.background_valid(calibration_key(c))
    assert len(calibration_key(cfg(source='simulator'),{'usb_serial':'A'}))==8


def test_metadata_distinguishes_retained_incompatible_calibration(tmp_path, monkeypatch):
    monkeypatch.setattr('hline.processing.user_dir',lambda: str(tmp_path))
    i=Integrator(); i.background=np.ones(4096); i.background_key=calibration_key(cfg(),{'usb_serial':'A'})
    i.receiver_diagnostics={'usb_serial':'A'}; i.save_view={'background_applied':False,'effective_mode':'baseline'}
    p=ObservationStore._background_provenance(i,cfg(gain=40.2))
    assert p['available'] and not p['compatible_at_save'] and not p['applied_in_recomputed_save_view']
    assert p['mismatched_identity_fields']==['gain']
    assert not p['applied_to_saved_raw_psd']


def receiver(serial=b'ABC',direct=0,freq=1420405750):
    r=RtlSdr.__new__(RtlSdr); r.dev=ctypes.c_void_p(1); r.tuner='R820T'; r.L=Mock()
    def strings(dev,mfg,product,buf): buf.value=serial; return 0
    r.L.rtlsdr_get_usb_strings.side_effect=strings
    r.L.rtlsdr_get_center_freq.return_value=freq
    r.L.rtlsdr_get_direct_sampling.return_value=direct
    return r


def test_receiver_reports_serial_and_driver_readback_not_rf_proof():
    r=receiver(); d=r.verify_tuning(1420405750)
    assert d['usb_serial']=='ABC' and d['direct_sampling_mode']==0
    assert not d['rf_frequency_verified'] and not d['pll_lock_verified']


@pytest.mark.parametrize('direct,freq',[(2,1420405750),(0,1420405749)])
def test_receiver_rejects_wrong_driver_reported_tuning(direct,freq):
    with pytest.raises(IOError): receiver(direct=direct,freq=freq).verify_tuning(1420405750)


def test_missing_optional_driver_exports_report_unknown():
    r=receiver(); del r.L.rtlsdr_get_usb_strings; del r.L.rtlsdr_get_direct_sampling
    d=r.verify_tuning(1420405750); assert d['usb_serial'] is None and d['direct_sampling_mode'] is None


def test_band_entirely_outside_line_region_is_not_scientifically_fitted(tmp_path, monkeypatch):
    monkeypatch.setattr('hline.processing.user_dir',lambda: str(tmp_path))
    i=Integrator(); i.avg=np.ones(4096); v=np.linspace(200,600,4096)
    r=process(cfg(mode='baseline'),i,v,v,False)
    assert r['mode']=='raw' and r['baseline_failed'] and not r['peaks']
