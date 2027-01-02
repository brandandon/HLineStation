"""Bounded RTL-SDR process supervisor; no driver calls in the application."""
from __future__ import annotations

import base64
import json
from pathlib import Path
import sys
import threading
import time

import numpy as np
from PySide6.QtCore import QProcess
from .paths import app_dir
from .receiver_log import record
from .sdr import ReceiverThread

PREFIX = b"HLS11 "
MAX_MESSAGE = 2 * 1024 * 1024


class RtlSdrProcess(ReceiverThread):
    """One child per acquisition. Retire it before signaling completion.

    Qt's QProcess reads available bytes only; a half-written IPC message or a
    blocked synchronous native call cannot block the supervisor indefinitely.
    """
    STARTUP_TIMEOUT = 30.0
    DATA_TIMEOUT = 15.0
    STOP_GRACE = 1.25
    ERROR_GRACE = 2.0
    KILL_WAIT_MS = 700
    # Keep native Qt waits short and allow other Python threads (including
    # GUI callbacks) to run between polls, even when the pipe stays busy.
    IPC_WAIT_MS = 10
    IPC_YIELD_SECONDS = 0.005

    def __init__(self, cfg, parent=None):
        super().__init__(cfg, parent)
        self._stop_event = threading.Event()
        self._command_lock = threading.Lock()
        self._commands = []
        self.log_path = self.cfg.pop("_event_log", None)
        self.child_pid = None
        self.forced_exit = False

    def stop(self):
        self._stop_event.set()

    def request_background(self, offset_mhz, seconds, line_window_kms=150.0):
        with self._command_lock:
            self._commands.append(["background", float(offset_mhz), float(seconds),
                                   float(line_window_kms)])

    def _command(self):
        if getattr(sys, "frozen", False):
            return sys.executable, ["--receiver-child"]
        exe = Path(sys.executable)
        if exe.name.lower() == "pythonw.exe":
            exe = exe.with_name("python.exe")
        return str(exe), ["-u", "-m", "hline.receiver_child"]

    def _log(self, event, **values):
        record(self.log_path, event, child_pid=self.child_pid, **values)

    def _array(self, encoded):
        a = np.frombuffer(base64.b64decode(encoded, validate=True), dtype="<f8").copy()
        if a.shape != (int(self.cfg["nfft"]),) or not np.all(np.isfinite(a)) or np.any(a < 0):
            raise ValueError("Invalid receiver PSD")
        return a

    def run(self):
        proc = QProcess()
        self._running = True
        failure = None
        ended = None
        stopping = None
        fault_at = None
        last_progress = None
        first_data = False
        background_active = False
        last_heartbeat = 0.0
        buf = b""
        stderr_tail = b""
        def state_running():
            return proc.state() != QProcess.ProcessState.NotRunning
        def send(value):
            if proc.write(json.dumps(value, allow_nan=False).encode() + b"\n") < 0:
                raise IOError("Receiver command pipe closed")
        def drain_diagnostics():
            nonlocal stderr_tail
            chunk = bytes(proc.readAllStandardError())
            if chunk:
                stderr_tail = (stderr_tail + chunk)[-8192:]
                self._log("driver_output", text=chunk[-4096:].decode("utf-8", errors="replace"))
        def take_messages():
            nonlocal buf
            buf += bytes(proc.readAllStandardOutput())
            if len(buf) > MAX_MESSAGE * 2:
                raise IOError("Receiver protocol buffer exceeded limit")
            lines = buf.split(b"\n")
            buf = lines.pop()
            if len(buf) > MAX_MESSAGE:
                raise IOError("Receiver protocol message exceeded limit")
            for line in lines:
                if not line.startswith(PREFIX):
                    if line:
                        self._log("driver_output", text=line[-2048:].decode(errors="replace"))
                    continue
                yield json.loads(line[len(PREFIX):])
        try:
            if self._stop_event.is_set():
                return
            program, args = self._command()
            proc.setProgram(program)
            proc.setArguments(args)
            proc.setWorkingDirectory(app_dir())
            proc.start()
            if not proc.waitForStarted(1000):
                raise IOError("Could not start RTL-SDR process: " + proc.errorString())
            self.child_pid = int(proc.processId())
            self._log("process_started")
            send(self.cfg)
            startup = time.monotonic()
            while True:
                now = time.monotonic()
                if self._stop_event.is_set() and stopping is None:
                    stopping = now
                    self._log("stop_requested")
                    if state_running():
                        send(["stop"])
                        proc.closeWriteChannel()
                if stopping is not None and now - stopping >= self.STOP_GRACE:
                    if state_running():
                        self._log("stop_watchdog_expired")
                    break
                if fault_at is not None and now - fault_at >= self.ERROR_GRACE:
                    failure = failure or "Receiver cleanup stalled after error"
                    break
                if stopping is None and fault_at is None:
                    timeout = self.STARTUP_TIMEOUT if last_progress is None else self.DATA_TIMEOUT
                    reference = startup if last_progress is None else last_progress
                    if now - reference >= timeout:
                        failure = ("RTL-SDR startup stalled" if last_progress is None else
                                   "RTL-SDR calibration stalled" if background_active else
                                   "RTL-SDR sample acquisition stalled")
                        self._log("watchdog_expired", reason=failure, seconds=round(now-reference, 3))
                        break
                    with self._command_lock:
                        commands, self._commands = self._commands, []
                    for cmd in commands:
                        send(cmd)
                        if cmd[0] == "background":
                            background_active = True
                            last_progress = now
                            self._log("background_requested")
                if state_running():
                    proc.waitForReadyRead(self.IPC_WAIT_MS)
                    # Never spin through consecutive native waits without
                    # yielding Python execution. Buffered bytes remain in Qt;
                    # the existing parser still delivers every complete PSD.
                    time.sleep(self.IPC_YIELD_SECONDS)
                drain_diagnostics()
                for kind, *args in take_messages():
                    now = time.monotonic()
                    if kind == "ended":
                        ended = (str(args[0]), bool(args[1]))
                        if ended[1]:
                            failure = failure or ended[0]
                        # Even a declared clean end must actually exit promptly.
                        fault_at = fault_at or now
                    elif kind == "status":
                        msg, err = str(args[0]), bool(args[1])
                        self._log("driver_status", message=msg, error=err)
                        if err and "Could not switch on the bias-tee" not in msg:
                            failure = failure or msg
                            fault_at = fault_at or now
                            # UI reports errors after process cleanup, not while
                            # a blocking modal could interfere with recovery.
                        elif err:
                            self.status.emit(msg, True)
                    elif stopping is not None or fault_at is not None:
                        continue
                    elif kind == "opened":
                        self.opened.emit(str(args[0]))
                    elif kind == "diagnostics":
                        diag = dict(args[0], receiver_process_pid=self.child_pid,
                                    receiver_transport="isolated_process")
                        self.diagnostics.emit(diag)
                    elif kind == "spectrum":
                        p, dt = self._array(args[0]), float(args[1])
                        if not np.isfinite(dt) or dt <= 0:
                            raise ValueError("Invalid receiver sample duration")
                        last_progress = now
                        if not first_data:
                            first_data = True
                            self._log("first_spectrum")
                            self.status.emit("Receiving", False)
                        if now - last_heartbeat >= 60:
                            last_heartbeat = now
                            self._log("acquisition_heartbeat")
                        self.spectrum.emit(p, dt)
                    elif kind == "bgProgress":
                        frac = float(args[0])
                        if not 0 <= frac <= 1:
                            raise ValueError("Invalid calibration progress")
                        if background_active:
                            last_progress = now
                            self.bgProgress.emit(frac)
                    elif kind == "bgDone":
                        payload = dict(args[0])
                        if payload.get("psd") is not None:
                            payload["psd"] = self._array(payload["psd"])
                        if background_active:
                            background_active = False
                            last_progress = now
                            self._log("background_finished", complete=bool(payload.get("capture", {}).get("complete")))
                            self.bgDone.emit(payload)
                    else:
                        raise ValueError("Unknown receiver IPC message")
                if not state_running():
                    break
        except Exception as exc:
            failure = failure or str(exc)
            self._log("supervisor_error", reason=failure)
        finally:
            if state_running():
                self.forced_exit = True
                self._log("process_kill", reason=failure or "operator stop deadline",
                          bias_tee_state="unknown after forced termination")
                proc.kill()
                # Never permit a replacement until OS confirms the prior process
                # has exited. If this exceptional case persists, keep thread active
                # and operator Stop will report failure, rather than overlap USB.
                while state_running():
                    proc.waitForFinished(self.KILL_WAIT_MS)
                    if state_running():
                        proc.kill()
                        self._log("termination_pending")
            drain_diagnostics()
            stopped = self._stop_event.is_set()
            if not stopped and failure is None:
                failure = (ended[0] if ended and ended[1] else
                           f"RTL-SDR process exited unexpectedly (code {proc.exitCode()})")
            self._log("process_exited", forced=self.forced_exit, exit_code=proc.exitCode(),
                      reason=failure or "operator_stop")
            self._running = False
            if not stopped:
                if failure:
                    self.status.emit(failure, True)
                self.acquisitionEnded.emit(failure or "receiver_ended", True)
            else:
                self.acquisitionEnded.emit("operator_stop", False)
