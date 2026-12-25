"""Pure scientific-integrity gates; no Qt or receiver hardware required."""
import copy

import numpy as np
import pytest

from hline import background_capture as bg
from hline.processing import Integrator

CENTER = 1420.40575
RATE = 2400000.
BLOCK = 245760
NFFT = 2048
KEY = ("simulator", 0, CENTER, NFFT, RATE, "36.4", 0, False)


def complete_payload():
    e = bg.capture_evidence(CENTER, RATE, BLOCK, 2.5, .3, 150., "simulator", NFFT)
    targets, count = bg.plan(CENTER, RATE, BLOCK, 2.5, .3, 150.)
    for target in targets:
        side = bg.side_evidence(target, RATE, BLOCK, count)
        for _ in range(count):
            bg.add_block(side)
        e["sides"].append(side)
    e["center_restored"] = True
    return bg.result(e, np.full(NFFT, 2.))


def test_plan_rounds_up_and_excludes_protected_line():
    targets, count = bg.plan(CENTER, RATE, BLOCK, 2.5, 1.03, 150.)
    assert targets == [CENTER + 2.5, CENTER - 2.5]
    assert 2 * count * BLOCK / RATE >= 1.03
    with pytest.raises(ValueError, match="protected hydrogen"):
        bg.plan(CENTER, RATE, BLOCK, 1., 10., 150.)
    with pytest.raises(ValueError):
        bg.plan(CENTER, RATE, BLOCK, 2.5, float("nan"), 150.)


@pytest.mark.parametrize("mutate", [
    lambda p: p["capture"].update(complete=False),
    lambda p: p["capture"].update(center_restored=False),
    lambda p: p["capture"]["sides"].pop(),
    lambda p: p["capture"]["sides"][0].update(valid_blocks=1),
    lambda p: p["capture"]["sides"][1].update(valid_samples=1),
    lambda p: p["capture"]["sides"][1].update(exposure_s=.01),
    lambda p: p["capture"]["sides"][1].update(target_mhz=CENTER),
    lambda p: p["capture"].update(source="rtlsdr"),
    lambda p: p["psd"].fill(float("nan")),
])
def test_reject_false_success(mutate):
    p = complete_payload()
    mutate(p)
    with pytest.raises(ValueError):
        bg.validate_success(p, KEY)


def test_valid_capture_evidence_persisted_without_overwriting_previous_on_failure(tmp_path, monkeypatch):
    monkeypatch.setattr("hline.processing.user_dir", lambda: str(tmp_path))
    i = Integrator()
    p = complete_payload()
    e = bg.validate_success(p, KEY)
    i.set_background(p["psd"], KEY, capture=e)
    assert Integrator().background_capture == e
    before = (tmp_path / "background.npz").read_bytes()
    cid = i.background_calibration_id
    with monkeypatch.context() as m:
        def fail(*args):
            raise OSError("disk full")
        m.setattr("hline.processing.os.replace", fail)
        with pytest.raises(OSError):
            i.set_background(p["psd"] * 2, KEY, capture=e)
    assert (tmp_path / "background.npz").read_bytes() == before
    assert i.background_calibration_id == cid and i.background_capture == e


def test_hardware_readback_requires_center_and_rejects_known_bad_rate_and_mode():
    d = dict(driver_center_hz=1422905750, sample_rate_readback_matches=True, direct_sampling_mode=0)
    bg.verify_readback(d, CENTER+2.5, RATE)
    for bad in (dict(d, driver_center_hz=1), dict(d, sample_rate_readback_matches=False),
                dict(d, direct_sampling_mode=2)):
        with pytest.raises(ValueError):
            bg.verify_readback(bad, CENTER+2.5, RATE)
