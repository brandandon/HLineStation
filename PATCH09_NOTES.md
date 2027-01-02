# Patch 09 — Automatic timed observations

Development update based on accepted Patch 08 (df76e17250072dd6608014aae75a1a80631eec6d).
No scientific-processing, receiver-driver, or calibration algorithm changes.

## Operation
* Settings > Storage > Automatic observation interval: Off (0) by default, 1–1440 minutes when enabled.
* The countdown starts at the first accepted spectrum. At or after the interval, the next accepted spectrum completes the current segment. The existing durable raw NPZ save/reset path is used, without closing or retuning the receiver; every new segment gets its own first-receipt UTC pointing reference. No empty or synthetic catch-up files are generated. Periodic crash checkpoints remain separate.
* Uses monotonic elapsed time, not wall-clock UTC changes; wall UTC and received sample exposure remain distinct. Actual time may exceed the interval if samples are delayed or auto background is running. For a controlled drift scan, do not recalibrate or change settings mid-scan. A stop, setting change, manual reset or interruption still saves a partial segment and resets the countdown.
* Automatic save failures retain the current average and retry no sooner than 60 seconds, without opening a blocking dialog. Check the persistent save indicator. A retry may create a longer segment. Manual save failures still use the established warning.
* New optional timing metadata identifies the configured interval and timed save reason. Existing observation schema remains readable and unchanged in version.
* Choose Processing > Averaging time = 0 (forever until reset) for the mean of all acquired blocks in each timed segment. Otherwise the existing rolling average is saved and reset, not a full interval mean. No new absolute calibration or time-resolved pointing accuracy is implied.
* Continuous operation until operator presses Stop; no automatic session stop. No recovery checkpoint overwritten by the update procedure.

## Initial scientific field test
Stop/close Patch 08 before updating. In Patch 09 set interval = 10 minutes, averaging = 0, retain the verified 1420.50575 MHz calibration/receiver configuration, leave dish fixed, then Start. Check the next-save countdown and the first automatic file after ~10 minutes of wall time. Continue for two hours if desired, then Stop. Ensure Windows does not sleep during the scan. Export completed observation NPZ files plus calibrations privately. Do not publish site data. Real hardware timing/continuous drift scan acceptance is pending.

## Development verification
134 pytest cases and 7 subtests passed on Linux with Qt, including real simulator worker boundaries (accelerated clock), storage and recovery tests, nonmodal disk-error retry, immutable calibration, and settings changes. All 10 existing isolated simulator acceptance workflows also passed. The new Qt tests are mandatory in CI. Windows and physical RTL-SDR acceptance remain pending.

