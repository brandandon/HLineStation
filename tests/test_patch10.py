"""Non-destructive quality tests using generated data only."""
import copy
import json
from types import SimpleNamespace

import numpy as np
import pytest

from hline import config, quality, drift_review, astro
from hline.observations import ObservationStore
from hline.processing import Integrator


def observation(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path/"private"))
    cfg=dict(config.DEFAULTS,source="simulator",nfft=4096,center_mhz=1420.50575,
             integration_s=0,mode="raw", auto_observation_minutes=10)
    n=cfg["nfft"]
    f=cfg["center_mhz"]+(np.arange(n)-n/2)*cfg["sample_rate"]/n/1e6
    v=astro.freq_to_vtopo(f)
    bg=2+0.15*np.cos(np.arange(n)*2*np.pi/n)
    raw=bg*(1+0.15*np.exp(-0.5*(v/14)**2))
    integ=Integrator()
    integ.set_background(bg,quality.calibration_key(cfg))
    integ.add(raw,120,0)
    store=ObservationStore(tmp_path/"obs")
    return store,cfg,integ,raw,bg


def test_save_quality_in_raw_mode_and_archive_replay(tmp_path,monkeypatch):
    store,cfg,integ,raw,bg=observation(tmp_path,monkeypatch)
    path=store.save(cfg,integ,{}, "timed_observation",astro.utc_now().isoformat())
    saved,m=ObservationStore.read(path)
    np.testing.assert_array_equal(saved,raw)
    np.testing.assert_array_equal(integ.avg,raw)
    q=m["quality_assessment"]
    assert q["classification"]=="good" and q["peak_relative_pct"]>10
    assert q["velocity_frame"]=="topocentric" and q["synthetic"]
    before=path.read_bytes()
    verified=quality.load_archived_background(store.root,m)
    assert verified is not None
    q2,profile=quality.assess(saved,m,verified)
    assert q2==q and profile is not None
    assert path.read_bytes()==before
    groups,errors=drift_review.groups(store.root)
    assert len(groups)==1 and not errors
    grid,rows=drift_review.review_group(store.root,groups[0])
    assert len(grid)==241 and rows[0]["quality"]==q
    out=tmp_path/"out.csv"
    drift_review.export_csv(out,rows,True)
    assert "topocentric" in out.read_text()


def test_missing_and_mismatched_calibration_unassessed(tmp_path,monkeypatch):
    store,cfg,integ,raw,bg=observation(tmp_path,monkeypatch)
    path=store.save(cfg,integ,{},"manual_average_reset",astro.utc_now().isoformat())
    saved,m=ObservationStore.read(path)
    changed=copy.deepcopy(m)
    changed["settings"]["gain"]=0.
    assert quality.load_archived_background(store.root,changed) is None
    archive=next((store.root/"calibrations").glob("*.npz"))
    archive.unlink()
    assert quality.load_archived_background(store.root,m) is None
    q,p=quality.assess(saved,m,None)
    assert q["classification"]=="unassessed" and p is None


def test_quality_failures_are_non_destructive(tmp_path,monkeypatch):
    store,cfg,integ,raw,bg=observation(tmp_path,monkeypatch)
    monkeypatch.setattr("hline.observations.assess",lambda *args: (_ for _ in ()).throw(ValueError("test failure")))
    path=store.save(cfg,integ,{},"receiver_stop",astro.utc_now().isoformat())
    saved,m=ObservationStore.read(path)
    assert m["quality_assessment"]["classification"]=="unassessed"
    np.testing.assert_array_equal(saved,raw)


def test_thresholds_and_short_sample_flags(tmp_path,monkeypatch):
    store,cfg,integ,raw,bg=observation(tmp_path,monkeypatch)
    path=store.save(cfg,integ,{},"timed_observation",astro.utc_now().isoformat())
    saved,m=ObservationStore.read(path)
    m["elapsed_integration_s"]=5
    q,_=quality.assess(saved,m,bg)
    assert q["classification"]=="suspect" and "short_acquisition" in q["flags"]
    # deterministic broad interference outside line guard raises the off-line diagnostics.
    rng=np.random.default_rng(42)
    dirty=raw*(1+0.24*rng.uniform(-1,1,len(raw)))
    q,_=quality.assess(dirty,m,bg)
    assert q["classification"] in ("contaminated","unassessed")
    assert not np.array_equal(dirty,raw)
