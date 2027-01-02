# Patch 11 — Long-duration receiver reliability (development)

## Evidence and scope

Patch 10 saved both real interrupted segments at 2026-12-31 21:15:50 CST and
2027-01-01 02:42:59 CST. The UI remained active, but the driver did not
resume samples and manual stop failed. The console reported read error -9.
The Windows System log did not establish the physical cause. The direct USB
connection experiment remains independent: do not change RF settings or
calibration to troubleshoot this symptom.

## Changes

- Each physical RTL-SDR acquisition runs in a disposable child process.
  The existing source/tuner initialization, IQ/FFT and background capture
  routines execute there; simulator stays in the existing in-process thread.
  No new DLL, driver, Python dependency, receiver settings or scientific
  processing algorithm.
- QProcess receives bounded framed PSD and lifecycle messages, checks shape,
  finite/nonnegative power, duration; calibration messages carry the original
  evidence. No driver function executes in the main GUI process. Stale
  generations remain rejected; a replacement cannot start until the old
  process exits and any accumulated observation is saved.
- Startup deadline 30 seconds (after launching); data/progress deadline 15
  seconds (including auto-background capture); error cleanup grace 2 seconds;
  manual stop grace 1.25 seconds before force-killing a blocked child.
  The monitor keeps ownership until OS confirms exit. If OS itself cannot
  terminate a process, it refuses to start another; the normal stop timeout
  warning can still occur. A child detects parent control-pipe EOF and exits
  even if its native driver is blocked.
- Reuses existing bounded automatic reconnect policy, expected device serial
  check and 30 seconds acquired-data criterion for resetting retries. Stop
  cancels reconnect. Errors or interrupted calibration never replace the
  previous calibration. A successful recovery creates a new observation
  segment, rather than mixing interrupted and recovered data.
- Timestamped receiver_events_<session>.jsonl beside the observation files.
  Lifecycle events, driver outputs, watchdog, forced termination, one-minute
  acquisition heartbeats, last accepted UTC, retry attempts, recovery gap
  estimate and completed observation save events. Logs are best effort;
  logging failure must not prevent acquisition or raw data preservation.
  Gap estimate is between accepted blocks (or recognition of startup failure
  and first valid block), not precise physical USB fault time.
- Status shows starting/waiting before first validated data, calibration,
  reconnect pending or error rather than declaring reception at open.
- Hardware Test Manager's explicit trusted DLL path and one-device/bias-off
  bench guard are transferred into the process; still local Windows only.
  Do not run the physical bench tests with powered Discovery Dish/LNA attached.
- Frozen-build entry dispatch supports the receiver child. Development
  Build-EXE.bat switches to a console executable to retain redirected stdio;
  the standalone build itself is not yet validated. Use existing Python
  launcher for the observing PC.

## Verification

Linux Qt regression: 153 tests and 7 subtests passed; 14 new process tests
use the actual subprocess supervisor and a scripted fake driver, with no USB
access: startup/read/cleanup/calibration stalls, child crash, manual stop,
successful calibration, reconnect segmentation, retry cancellation/exhaustion,
and parent pipe EOF. Existing simulator workflow checks also passed.
No Windows DLL or physical hardware is used by the fault-injection tests.
Windows CI and dedicated-PC physical soak test are release gates.

## Use on observing PC

Finish/stop current direct USB Patch 10 experiment if already underway.
Back up observations; close H-Line Station and Test Manager.
Extract updater to a NEW folder, run Update-Patch11.bat, confirm existing
Patch 10 installation. The flat payload includes file checksums, backup
and rollback; it runs a simulator GUI smoke check and a scripted receiver-
process startup/stop smoke test without hardware before confirming success.
Original data/settings/calibrations/driver/venv untouched by the updater.

Launch via existing Run-HLineStation.bat. Keep the same compatible calibration,
1420.50575 MHz, 2.4 MS/s, gain 36.4, 4096 FFT, bias tee only as already
verified for the connected feed, original dish position, ten-minute automatic
observations, averaging forever and auto reconnect enabled if desired.
Confirm the first save and receiver_events_*.jsonl file; run 6–8 hours,
then stop and privately send observations, calibration archives and JSONL logs.

Process termination is not a power-cycle or proof the USB device is recovered.
A forced kill cannot guarantee the bias tee was turned OFF; fully shut down
and de-energize before changing powered RF connections. Keep the existing
bounded reconnect limit, do not repeatedly restart an unrecoverable receiver.
