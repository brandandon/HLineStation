"""Patch 07: no real device, DLL, or user-data access in these tests."""
from __future__ import annotations
import ctypes
import importlib.util
import unittest
from unittest.mock import patch, Mock
from hline.rtlsdr_lite import RtlSdr

CENTER = 1420405750
RATE = 2400000


class FakeDriver:
    """Model the unwanted direct-sampling transition of the tested DLL."""
    def __init__(self):
        self.calls = []
        self.center = self.rate = self.direct = 0
        self.fail = None
        self.force_direct_after_rate = False
        self.center_readback = None
        self.rate_readback = None
        self.read_count = 8
        self.gain_count = 2
        self.gain_return = 2

    def _record(self, name, *values):
        self.calls.append((name, *values))
        return -9 if self.fail == name else 0

    def rtlsdr_set_center_freq(self, dev, hz):
        rc = self._record("center", hz)
        if rc == 0:
            self.center, self.direct = hz, 0
        return rc

    def rtlsdr_set_sample_rate(self, dev, hz):
        rc = self._record("rate", hz)
        if rc == 0:
            self.rate = hz
            self.direct = 2 if self.center == 0 or self.force_direct_after_rate else 0
        return rc

    def rtlsdr_get_center_freq(self, dev):
        return self.center if self.center_readback is None else self.center_readback

    def rtlsdr_get_sample_rate(self, dev):
        return self.rate if self.rate_readback is None else self.rate_readback

    def rtlsdr_get_direct_sampling(self, dev):
        return self.direct

    def rtlsdr_get_usb_strings(self, dev, mfg, product, serial):
        serial.value = b"00000001"
        return 0

    def rtlsdr_set_freq_correction(self, dev, ppm):
        return self._record("ppm", ppm)

    def rtlsdr_set_tuner_gain_mode(self, dev, mode):
        return self._record("gain_mode", mode)

    def rtlsdr_get_tuner_gains(self, dev, arr):
        if arr is None:
            return self.gain_count
        arr[0], arr[1] = 364, 402
        return self.gain_return

    def rtlsdr_set_tuner_gain(self, dev, gain):
        return self._record("gain", gain)

    def rtlsdr_set_agc_mode(self, dev, mode):
        return self._record("agc", mode)

    def rtlsdr_reset_buffer(self, dev):
        return self._record("reset")

    def rtlsdr_read_sync(self, dev, buf, size, got):
        ctypes.cast(got, ctypes.POINTER(ctypes.c_int))[0] = self.read_count
        return self._record("read", size)

    def rtlsdr_close(self, dev):
        return self._record("close")


def radio(driver=None):
    r = RtlSdr.__new__(RtlSdr)
    r.L = driver if driver is not None else FakeDriver()
    r.dev = ctypes.c_void_p(1)
    r.tuner = "R820T"
    return r


class TestInitialization(unittest.TestCase):
    def test_old_order_reproduces_transient_and_new_order_avoids_it(self):
        old = radio()
        old.set_sample_rate(RATE)
        self.assertEqual(old.L.direct, 2)
        for rate in (2048000, 2400000):
            r = radio()
            diag = r.initialize(CENTER, rate, 0, 36.4)
            self.assertEqual(r.L.calls, [
                ("center", CENTER), ("rate", rate), ("center", CENTER),
                ("gain_mode", 1), ("gain", 364), ("agc", 0)])
            self.assertEqual(diag["initialization_sequence"], "center_rate_center")
            self.assertEqual(diag["direct_sampling_after_initial_center"], 0)
            self.assertEqual(diag["direct_sampling_after_sample_rate"], 0)
            self.assertEqual(diag["direct_sampling_mode"], 0)
            self.assertEqual(diag["driver_sample_rate_hz"], rate)
            self.assertEqual(diag["driver_center_hz"], CENTER)
            self.assertTrue(diag["sample_rate_readback_matches"])
            self.assertFalse(diag["pll_lock_verified"])
            self.assertFalse(diag["rf_frequency_verified"])
            self.assertEqual(diag["usb_serial"], "00000001")

    def test_reconnect_uses_same_initialization_each_fresh_handle(self):
        for i in range(3):
            r = radio()
            r.initialize(CENTER, RATE, 2, 40.2)
            self.assertEqual(r.L.calls[:4], [("center", CENTER), ("rate", RATE),
                                              ("center", CENTER), ("ppm", 2)])
            r.close()
            self.assertEqual(r.L.calls[-1], ("close",))
            self.assertFalse(r.dev)

    def test_explicit_direct_transition_rejected_before_reapply(self):
        r = radio()
        r.L.force_direct_after_rate = True
        with self.assertRaisesRegex(OSError, "direct sampling"):
            r.initialize(CENTER, RATE, 0, 36.4)
        self.assertEqual(r.L.calls, [("center", CENTER), ("rate", RATE)])

    def test_initial_center_failure_stops_before_rate(self):
        r = radio()
        r.L.fail = "center"
        with self.assertRaisesRegex(OSError, "initial center.*-9"):
            r.initialize(CENTER, RATE, 0, 36.4)
        self.assertEqual(r.L.calls, [("center", CENTER)])

    def test_sample_rate_failure_stops_before_retune(self):
        r = radio()
        r.L.fail = "rate"
        with self.assertRaisesRegex(OSError, "sample rate.*-9"):
            r.initialize(CENTER, RATE, 0, 36.4)
        self.assertEqual(r.L.calls, [("center", CENTER), ("rate", RATE)])

    def test_wrong_rate_readback_is_not_accepted(self):
        r = radio()
        r.L.rate_readback = RATE - 1
        with self.assertRaisesRegex(OSError, "sample-rate readback"):
            r.initialize(CENTER, RATE, 0, 36.4)

    def test_wrong_center_readback_is_not_accepted(self):
        r = radio()
        r.L.center_readback = CENTER + 1
        with self.assertRaisesRegex(OSError, "center-frequency readback"):
            r.initialize(CENTER, RATE, 0, 36.4)

    def test_missing_optional_readbacks_explicitly_unknown(self):
        r = radio()
        r.L.rtlsdr_get_sample_rate = None
        r.L.rtlsdr_get_direct_sampling = None
        diag = r.initialize(CENTER, RATE, 0, "auto")
        self.assertIsNone(diag["sample_rate_readback_matches"])
        self.assertIsNone(diag["direct_sampling_mode"])
        self.assertEqual(diag["applied_gain"], "auto")

    def test_invalid_direct_readback_rejected(self):
        r = radio()
        r.L.rtlsdr_get_direct_sampling = lambda dev: -9
        with self.assertRaisesRegex(OSError, "readback invalid"):
            r.initialize(CENTER, RATE, 0, "auto")

    def test_gain_errors_are_reported(self):
        for step in ("gain_mode", "gain", "agc"):
            with self.subTest(step=step):
                r = radio()
                r.L.fail = step
                with self.assertRaisesRegex(OSError, "gain.*-9"):
                    r.initialize(CENTER, RATE, 0, 36.4)
        r = radio()
        r.L.fail = "gain_mode"
        with self.assertRaisesRegex(OSError, "automatic gain mode"):
            r.initialize(CENTER, RATE, 0, "auto")

    def test_gain_count_errors_are_reported(self):
        r = radio()
        r.L.gain_count = -9
        with self.assertRaisesRegex(OSError, "gain count.*-9"):
            r.set_gain(36.4)
        r.L.gain_count = 2
        r.L.gain_return = 1
        with self.assertRaisesRegex(OSError, "count changed"):
            r.set_gain(36.4)

    def test_buffer_error_reported(self):
        r = radio()
        r.L.fail = "reset"
        with self.assertRaisesRegex(OSError, "Reset sample buffer.*-9"):
            r.reset_buffer()

    def test_iq_byte_count_range_and_alignment(self):
        for n in (-1, 0, 1, 10):
            with self.subTest(n=n):
                r = radio()
                r.L.read_count = n
                with self.assertRaises(OSError):
                    r.read_samples(4)
        self.assertEqual(len(radio().read_samples(4)), 4)
        r = radio()
        r.L.read_count = 4
        self.assertEqual(len(r.read_samples(4)), 2)  # valid short even reads

    def test_failed_close_is_reported_without_double_close(self):
        r = radio()
        r.L.fail = "close"
        with self.assertRaisesRegex(OSError, "Close receiver.*-9"):
            r.close()
        r.close()
        self.assertEqual(r.L.calls, [("close",)])

    def test_retune_verifies_sample_rate(self):
        r = radio()
        r.initialize(CENTER, RATE, 0, 36.4)
        r.set_center_freq(CENTER+2500000)
        self.assertTrue(r.verify_tuning(CENTER+2500000, RATE)["sample_rate_readback_matches"])
        r.L.rate_readback = RATE+1
        with self.assertRaisesRegex(OSError, "sample-rate readback"):
            r.verify_tuning(CENTER+2500000, RATE)


HAS_QT = importlib.util.find_spec("PySide6") is not None


@unittest.skipUnless(HAS_QT, "PySide6 unavailable")
class TestReceiverThread(unittest.TestCase):
    def exercise(self, failure=None, request_background=False):
        import numpy as np
        from hline import rtlsdr_lite
        from hline.sdr import RtlSdrThread

        driver = FakeDriver()
        driver.fail = failure
        r = radio(driver)
        r.name = "Fake RTL-SDR"
        rng = np.random.default_rng(12345)
        r.read_samples = Mock(side_effect=lambda n: (rng.normal(size=n) + 1j*rng.normal(size=n)).astype(np.complex64))
        worker = RtlSdrThread(dict(nfft=2048, sample_rate=RATE, center_mhz=CENTER/1e6,
                                   device_index=0, gain=36.4, ppm=0, bias_tee=False))
        opened, received, ended, status, diagnostics, backgrounds = [], [], [], [], [], []
        worker.opened.connect(opened.append)
        worker.status.connect(lambda msg, err: status.append((msg, err)))
        worker.diagnostics.connect(diagnostics.append)
        worker.acquisitionEnded.connect(lambda reason, unexpected: ended.append((reason, unexpected)))
        def spectrum(p, dt):
            received.append(p)
            if request_background and len(received)==1:
                worker.request_background(2.5, 0.01)
            else:
                worker.stop()
        worker.spectrum.connect(spectrum)
        worker.bgDone.connect(backgrounds.append)
        with patch.object(rtlsdr_lite, "device_count", return_value=1),              patch.object(rtlsdr_lite, "RtlSdr", return_value=r):
            worker.run()  # execute worker body synchronously; no native driver or USB
        return driver, opened, received, ended, status, diagnostics, backgrounds

    def test_worker_emits_only_after_successful_initialization_and_reads(self):
        d, opened, received, ended, status, diag, _ = self.exercise()
        self.assertEqual(d.calls[:3], [("center", CENTER), ("rate", RATE), ("center", CENTER)])
        self.assertEqual(d.calls[-1], ("close",))
        self.assertEqual(len(opened), 1)
        self.assertEqual(len(received), 1)
        self.assertEqual(diag[0]["initialization_sequence"], "center_rate_center")
        self.assertEqual(ended, [("operator_stop", False)])

    def test_worker_refuses_data_and_closes_on_initial_tune_failure(self):
        d, opened, received, ended, status, diag, _ = self.exercise("center")
        self.assertEqual(d.calls, [("center", CENTER), ("close",)])
        self.assertEqual((opened, received, diag), ([], [], []))
        self.assertTrue(ended[0][1])
        self.assertIn("initial center", ended[0][0])

    def test_worker_does_not_announce_receiving_on_buffer_failure(self):
        d, opened, received, ended, status, diag, _ = self.exercise("reset")
        self.assertEqual(d.calls[-1], ("close",))
        self.assertEqual((opened, received), ([], []))
        self.assertFalse(any(msg == "Receiving" for msg, err in status))
        self.assertTrue(ended[0][1])

    def test_worker_background_returns_to_center(self):
        d, opened, received, ended, status, diag, backgrounds = self.exercise(request_background=True)
        tunes = [value for step, value in (c for c in d.calls if c[0]=="center")]
        self.assertEqual(tunes, [CENTER, CENTER, CENTER+2500000, CENTER-2500000, CENTER])
        self.assertEqual(len(backgrounds), 1)
        self.assertTrue(backgrounds[0]["capture"]["complete"])
        self.assertEqual(len(received), 2)
        self.assertEqual(ended, [("operator_stop", False)])


if __name__ == "__main__":
    unittest.main()
