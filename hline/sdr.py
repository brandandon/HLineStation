"""Receiver back-ends: RTL-SDR (direct librtlsdr) and a built-in simulator.

Both run in a QThread and emit averaged power spectra (linear, fftshifted).
"""
from __future__ import annotations

import time
import traceback

import numpy as np
from PySide6.QtCore import QThread, Signal

from . import astro
from . import background_capture as bg


class ReceiverThread(QThread):
    spectrum = Signal(object, float)      # (power array, seconds of data)
    status = Signal(str, bool)            # (message, is_error)
    opened = Signal(str)                  # description of device
    diagnostics = Signal(object)          # driver-reported receiver identity and tuning
    bgProgress = Signal(float)            # 0..1 while an auto-background is running
    bgDone = Signal(object)               # structured result: PSD plus capture evidence, or failure
    acquisitionEnded = Signal(str, bool)  # reason, unexpected (device error or unrequested exit)

    def __init__(self, cfg: dict, parent=None):
        super().__init__(parent)
        self.cfg = dict(cfg)
        self._running = False
        self._bg_req = None
        self._stop_requested = False

    def stop(self):
        self._stop_requested = True
        self._running = False

    def request_background(self, offset_mhz: float, seconds: float, line_window_kms: float = 150.0):
        """Measure the receiver's own bandpass by tuning away from the hydrogen line.

        Half the time is spent at centre+offset and half at centre-offset; averaging the
        two cancels any slow slope of the feed's RF filter. The hydrogen line is outside
        the protected window at both settings. Other RF signals may still be present.
        """
        self._bg_req = (float(offset_mhz), float(seconds), float(line_window_kms))

    # ---------------------------------------------------------------- helpers
    def _psd(self, samples: np.ndarray, nfft: int, window: np.ndarray) -> np.ndarray:
        n = (len(samples) // nfft) * nfft
        x = samples[:n].reshape(-1, nfft)
        spec = np.fft.fft(x * window, axis=1)
        p = (spec.real ** 2 + spec.imag ** 2).mean(axis=0)
        return np.fft.fftshift(p)


class RtlSdrThread(ReceiverThread):
    def _capture_background(self, sdr, center_hz, rate, block, nfft, window, request):
        offset, secs, line_window = request
        evidence = bg.capture_evidence(center_hz / 1e6, rate, block, offset, secs, line_window, "rtlsdr", nfft)
        try:
            targets, count = bg.plan(center_hz / 1e6, rate, block, offset, secs, line_window)
        except ValueError as exc:
            return bg.result(evidence, reason=str(exc))
        means = []
        reason = None
        # Every planned full block is required. Short/invalid captures fail
        # rather than silently weighting the better-sampled side more heavily.
        try:
            for i, target in enumerate(targets):
                if not self._running:
                    reason = "Capture canceled"
                    break
                side = bg.side_evidence(target, rate, block, count)
                evidence["sides"].append(side)
                sdr.set_center_freq(target * 1e6)
                side["readback"] = sdr.verify_tuning(target * 1e6, rate)
                sdr.reset_buffer()
                settling = sdr.read_samples(block)
                if len(settling) != block:
                    reason = "Incomplete settling read at background offset"
                    break
                accum = np.zeros(nfft, dtype=np.float64)
                for k in range(count):
                    if not self._running:
                        reason = "Capture canceled"
                        break
                    x = sdr.read_samples(block)
                    if not self._running:
                        reason = "Capture canceled"
                        break
                    if len(x) != block:
                        reason = "Short read at background offset; complete blocks required"
                        break
                    p = self._psd(x.astype(np.complex64), nfft, window)
                    if not bg.valid_psd(p, nfft):
                        reason = "Invalid power at background offset"
                        break
                    accum += p
                    bg.add_block(side)
                    self.bgProgress.emit((i * count + k + 1) / (2 * count))
                if reason:
                    break
                means.append(accum / count)
        finally:
            # An exception restoring the center is fatal: no success event,
            # no further samples at an unverified tuning.
            sdr.set_center_freq(center_hz)
            evidence["center_readback"] = sdr.verify_tuning(center_hz, rate)
            sdr.reset_buffer()
            if self._running and len(sdr.read_samples(block)) != block:
                raise IOError("Incomplete settling read after background center restoration")
            evidence["center_restored"] = True
        if not self._running:
            reason = "Capture canceled"
        if reason or len(means) != 2:
            return bg.result(evidence, reason=reason or "Incomplete two-offset capture")
        psd = (means[0] + means[1]) / 2
        if not bg.valid_psd(psd, nfft):
            return bg.result(evidence, reason="Invalid combined background power")
        return bg.result(evidence, psd)

    def run(self):
        self._running = not self._stop_requested
        if not self._running:
            self.acquisitionEnded.emit("operator_stop", False)
            return
        failure = None
        c = self.cfg
        nfft = int(c["nfft"])
        rate = float(c["sample_rate"])
        sdr = None
        try:
            from . import rtlsdr_lite
            n = rtlsdr_lite.device_count()
            if n == 0:
                raise IOError("No RTL-SDR dongle found. Check the USB cable, and close SDR# "
                              "(only one program can use the dongle at a time).")
            idx = int(c.get("device_index", 0))
            if idx < 0 or idx >= n:
                raise IOError("Device index %d requested but only %d dongle(s) found" % (idx, n))
            sdr = rtlsdr_lite.RtlSdr(idx)
            expected_serial = c.get("expected_usb_serial")
            if expected_serial and sdr.usb_serial() != expected_serial:
                raise IOError("RTL-SDR serial does not match interrupted receiver; automatic retry refused")
            center_hz = float(c["center_mhz"]) * 1e6
            diag = sdr.initialize(center_hz, rate, int(c.get("ppm", 0)), c.get("gain", "auto"))
            g = diag["applied_gain"]
            self.diagnostics.emit(diag)
            print("RTL-SDR tuning diagnostics:", diag, flush=True)
            bias = ""
            if c.get("bias_tee", False):
                try:
                    sdr.set_bias_tee(True)
                    bias = " · bias-tee on"
                except Exception as e:
                    self.status.emit("Could not switch on the bias-tee (%s). The Discovery Dish feed "
                                     "needs power from the bias-tee or an external injector." % e, True)
            gtxt = "auto" if g == "auto" else "%.1f dB" % g
            window = np.hanning(nfft).astype(np.float32)
            # ~0.1 s of data per block whatever the FFT size (2^18 samples at 2.4 MS/s)
            block = max(nfft * max(16, int(c.get("ffts_per_block", 128))), 262144 // nfft * nfft)
            sdr.reset_buffer()
            settling = sdr.read_samples(block)  # discard settling data
            if not self._running:
                return
            if len(settling) < nfft:
                raise IOError("RTL-SDR startup returned insufficient settling samples")
            self.opened.emit("%s (%s tuner) – gain %s%s" % (sdr.name, sdr.tuner, gtxt, bias))
            self.status.emit("Receiving", False)
            while self._running:
                if self._bg_req is not None:
                    request = self._bg_req
                    self._bg_req = None
                    self.bgDone.emit(self._capture_background(sdr, center_hz, rate, block, nfft, window, request))
                    continue
                x = sdr.read_samples(block)
                if len(x) < nfft:
                    continue
                p = self._psd(x.astype(np.complex64), nfft, window)
                self.spectrum.emit(p, len(x) / rate)
        except Exception as e:
            msg = str(e) or e.__class__.__name__
            failure = msg
            if "open" in msg.lower():
                msg += (" — Is SDR# (or another SDR program) still running? Only one program can use "
                        "the RTL-SDR at a time. If the dongle has never been used on this PC, install "
                        "the WinUSB driver with Zadig (same as for SDR#).")
            self.status.emit("RTL-SDR: " + msg, True)
            traceback.print_exc()
        finally:
            if sdr is not None:
                try:
                    if c.get("bias_tee", False):
                        sdr.set_bias_tee(False)
                except Exception:
                    pass
                try:
                    sdr.close()
                except Exception as exc:
                    # Preserve the initial failure, but never silently hide a close error.
                    if failure is None:
                        failure = str(exc) or exc.__class__.__name__
                        self.status.emit("RTL-SDR: " + failure, True)
                    traceback.print_exc()
            self._running = False
            self.acquisitionEnded.emit(failure or ("operator_stop" if self._stop_requested else "receiver_ended"),
                                       failure is not None or not self._stop_requested)


class SimulatorThread(ReceiverThread):
    """Generates realistic-looking spectra for demos and testing.

    pointing_fn() -> (ra_j2000, dec_j2000, vlsr_correction)
    """

    def __init__(self, cfg, pointing_fn, parent=None):
        super().__init__(cfg, parent)
        self.pointing_fn = pointing_fn
        self.model = astro.HISimulator()

    def run(self):
        self._running = True
        self._stop_requested = False
        c = self.cfg
        nfft = int(c["nfft"])
        rate = float(c["sample_rate"])
        center = float(c["center_mhz"])
        f = center + (np.arange(nfft) - nfft / 2) * rate / nfft / 1e6
        v_topo = astro.freq_to_vtopo(f)
        x = np.linspace(-1, 1, nfft)
        # RTL-SDR-like bandpass: rolled-off edges, gentle ripple and tilt
        bandpass = (1.0 / (1.0 + (np.abs(x) / 0.94) ** 26)) * (1 + 0.05 * x + 0.006 * np.cos(9 * x))
        bandpass = np.maximum(bandpass, 0.02)
        bandpass[nfft // 2] *= 2.5  # DC spike
        navg = max(16, int(c.get("ffts_per_block", 128)), 262144 // nfft)
        dt = nfft * navg / rate
        self.opened.emit("Simulator (no hardware)")
        self.status.emit("Simulating", False)
        prof = np.zeros(nfft)
        last = 0.0
        while self._running:
            if self._bg_req is not None:
                offset, secs, line_window = self._bg_req
                self._bg_req = None
                block = nfft * navg
                evidence = bg.capture_evidence(center, rate, block, offset, secs, line_window, "simulator", nfft)
                try:
                    targets, count = bg.plan(center, rate, block, offset, secs, line_window)
                except ValueError as exc:
                    self.bgDone.emit(bg.result(evidence, reason=str(exc)))
                    continue
                means = []
                for i, target in enumerate(targets):
                    side = bg.side_evidence(target, rate, block, count)
                    evidence["sides"].append(side)
                    acc = np.zeros(nfft)
                    for k in range(count):
                        if not self._running:
                            break
                        noise = np.random.chisquare(2 * navg, nfft) / (2 * navg)
                        self.msleep(int(dt * 1000))
                        if not self._running:
                            break
                        acc += bandpass * noise * 1e4
                        bg.add_block(side)
                        self.bgProgress.emit((i * count + k + 1) / (2 * count))
                    if side["valid_blocks"] != count:
                        break
                    means.append(acc / count)
                evidence["center_restored"] = True  # virtual tuning only
                if not self._running or len(means) != 2:
                    self.bgDone.emit(bg.result(evidence, reason="Capture canceled or incomplete"))
                else:
                    self.bgDone.emit(bg.result(evidence, (means[0] + means[1]) / 2))
                continue
            now = time.time()
            if now - last > 2.0:
                try:
                    ra, dec, corr = self.pointing_fn()
                    l, b = astro.eq_to_gal(ra, dec)
                    prof = self.model.profile(float(l), float(b), v_topo + corr)
                except Exception:
                    traceback.print_exc()
                last = now
            tsys = 1.0 + 0.035 * prof
            noise = np.random.chisquare(2 * navg, nfft) / (2 * navg)
            self.spectrum.emit(bandpass * tsys * noise * 1e4, dt)
            self.msleep(int(dt * 1000))
        self._running = False
        self.acquisitionEnded.emit("operator_stop" if self._stop_requested else "simulator_ended",
                                   not self._stop_requested)
