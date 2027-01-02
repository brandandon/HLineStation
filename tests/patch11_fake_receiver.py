"""Child-only scripted DLL substitute; never accesses real hardware."""
import sys
import time
import os
import numpy as np
from hline import receiver_child, rtlsdr_lite

mode = sys.argv[1]

class Fake:
    name = "Scripted RTL-SDR (no RF)"
    tuner = "R820T"
    def __init__(self, idx):
        self.n = 0
        self.center = 0
        if mode == "startup":
            time.sleep(120)
    def usb_serial(self):
        return "scripted"
    def initialize(self, center, rate, ppm, gain):
        self.center = center
        self.rate = rate
        return self.verify_tuning(center, rate) | {"applied_gain": gain}
    def verify_tuning(self, center, rate):
        return dict(usb_serial="scripted", requested_center_hz=int(center),
                    driver_center_hz=int(center), driver_sample_rate_hz=int(rate))
    def reset_buffer(self):
        pass
    def set_bias_tee(self, value):
        if not value and mode == "close_bias":
            time.sleep(120)
    def set_center_freq(self, center):
        self.center = center
    def read_samples(self, count):
        self.n += 1
        if self.n >= 7:
            if mode == "read":
                time.sleep(120)
            if mode == "error_close":
                raise IOError("Read samples failed (error -9)")
            if mode == "crash":
                os._exit(7)
        if mode == "background" and self.center != 1420505750:
            time.sleep(120)
        time.sleep(.035)
        x = np.zeros(count, dtype=np.complex64)
        x[1024::2048] = 1
        return x
    def close(self):
        if mode in ("error_close", "close"):
            time.sleep(120)

rtlsdr_lite.device_count = lambda: 1
rtlsdr_lite.RtlSdr = Fake
os._exit(receiver_child.main())
