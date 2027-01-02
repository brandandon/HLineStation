"""Disposable RTL-SDR process. Only this process calls the physical runtime DLL."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import threading
import traceback
import base64

import numpy as np
from PySide6.QtCore import Qt
from .sdr import RtlSdrThread

PREFIX = b"HLS11 "
MAX_MESSAGE = 2 * 1024 * 1024


def encode_array(value):
    a = np.asarray(value, dtype="<f8")
    return base64.b64encode(a.tobytes()).decode("ascii")


def main():
    # Keep wire messages distinct from diagnostic/native driver output.
    wire = os.fdopen(os.dup(sys.stdout.fileno()), "wb")
    # Redirect native stdout as well as Python stdout when supported by the CRT.
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
    sys.stdout = sys.stderr

    def emit(kind, *args):
        payload = PREFIX + json.dumps([kind, *args], allow_nan=False,
                                      separators=(",", ":")).encode("utf-8") + b"\n"
        if len(payload) > MAX_MESSAGE:
            raise ValueError("Receiver IPC message exceeds limit")
        wire.write(payload)
        wire.flush()

    finished = threading.Event()
    try:
        cfg = json.loads(sys.stdin.buffer.readline(MAX_MESSAGE))
        # Physical bench harness explicitly transfers its safety guard into the child.
        guard = cfg.pop("_bench_driver", None)
        if guard is not None:
            from . import rtlsdr_lite
            if sys.platform != "win32" or os.environ.get("CI") or os.environ.get("GITHUB_ACTIONS"):
                raise RuntimeError("Physical bench receiver forbidden outside local Windows")
            if cfg.get("bias_tee") or int(cfg.get("device_index", -1)) != 0:
                raise RuntimeError("Physical bench requires bias tee OFF and device index zero")
            dll = Path(guard).resolve(strict=True)
            rtlsdr_lite.app_dir = lambda: str(dll.parent.parent)
            handle = os.add_dll_directory(str(dll.parent))
            loaded = rtlsdr_lite._load()
            if Path(loaded._name).resolve() != dll:
                raise RuntimeError("Selected physical bench DLL differs; fallback refused")
            original = rtlsdr_lite.RtlSdr
            def guarded_open(index=0):
                if index != 0 or rtlsdr_lite.device_count() != 1:
                    raise RuntimeError("Physical bench requires exactly one RTL-SDR")
                return original(index)
            rtlsdr_lite.RtlSdr = guarded_open
        worker = RtlSdrThread(cfg)
        direct = Qt.ConnectionType.DirectConnection
        worker.spectrum.connect(lambda p, dt: emit("spectrum", encode_array(p), dt), direct)
        worker.status.connect(lambda msg, error: emit("status", msg, error), direct)
        worker.opened.connect(lambda name: emit("opened", name), direct)
        worker.diagnostics.connect(lambda d: emit("diagnostics", d), direct)
        worker.bgProgress.connect(lambda p: emit("bgProgress", p), direct)
        def background(result):
            value = dict(result)
            value["psd"] = None if result["psd"] is None else encode_array(result["psd"])
            emit("bgDone", value)
        worker.bgDone.connect(background, direct)
        worker.acquisitionEnded.connect(lambda reason, unexpected: emit("ended", reason, unexpected), direct)
        def controls():
            try:
                while True:
                    line = sys.stdin.buffer.readline(MAX_MESSAGE)
                    if not line:
                        # Parent disappeared: request graceful cleanup, then force
                        # exit if native driver is blocked. Bias tee state is unknown.
                        worker.stop()
                        if not finished.wait(1.0):
                            os._exit(3)
                        return
                    cmd = json.loads(line)
                    if cmd[0] == "stop":
                        worker.stop()
                    elif cmd[0] == "background":
                        worker.request_background(*cmd[1:])
                    else:
                        raise ValueError("Invalid receiver command")
            except Exception:
                worker.stop()
                if not finished.wait(1.0):
                    os._exit(3)
        threading.Thread(target=controls, daemon=True).start()
        worker.run()
        return 0
    except Exception as exc:
        traceback.print_exc()
        try:
            emit("status", "RTL-SDR child: " + str(exc), True)
            emit("ended", str(exc), True)
        except Exception:
            pass
        return 1
    finally:
        finished.set()


if __name__ == "__main__":
    # The driver has already closed and each protocol message is flushed.
    # Avoid interpreter shutdown waiting on the daemon's blocked stdin read.
    os._exit(main())
