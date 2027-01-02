# Patch 10 — Scientific data quality and drift review

This patch follows Patch 09's accepted timed observations. It does not change
receiver acquisition, calibration algorithms, observing cadence, or saved raw
spectral values. No automatic rejection or deletion of observations.

## Recording and classification

Each new completed observation (and recovery checkpoint) includes
`quality_assessment` in the existing NPZ JSON metadata. Assessment is independent
of display mode and uses only its compatible, archived calibration. It recomputes
background + baseline in the receiver (topocentric) frame with DC notch and
compares narrow-feature removal on/off. It records narrow-feature density per
1000 usable bins, robust off-line residual noise before/after spike removal,
cleaned off-line RMS, raw median power, peak and integrated relative excess in
a fixed ±120 km/s receiver-frame window, and advisory flags. No Kelvin or
astronomical source claim. The candidate peak is the maximum within the window,
not a confirmed detection. Thresholds are recorded in the metadata and are
provisional: they were tuned with one setup/data set, not field-validated across
receivers and environments. Good means no threshold was exceeded, not RFI-free.
Suspect includes short (<30 s) or mixed pointing observations. Contaminated is
a high screening alert, not proof of a terrestrial source. Unassessed means
missing/incompatible calibration, failed correction, or invalid metrics. A
quality error must not block saving raw data. Segment start/end UTC bounds the
event; no exact within-segment onset or per-block transient detection.

## Drift scan button

The read-only viewer searches the most recent 300 completed NPZ files; separates
sessions, calibration identities, pointing settings and processing configuration.
It verifies archive content IDs and checksums before reconstructing profiles.
The heatmap and history plots use receiver-frame velocity (no invented
single time-averaged LSR correction) and relative power. Rows are observation
order (UTC save-time labels), not a uniformly sampled time axis. Peak, velocity
and signed integrated relative excess history, assessment table, and CSV
summary export are provided. Toggle Good-only plots to leave gaps for flagged
or unassessed rows; all rows remain in the table and export, with inclusion flag.
Existing Patch 08/09 files can be re-assessed on demand without changing them.
Missing/corrupt files appear as unreadable count or unassessed. Manual Refresh,
not a live streaming waterfall. Close the review window during unattended
capture to avoid unnecessary reprocessing.

## Overnight test

Stop and close application, use the Patch 10 updater for the dedicated PC.
It requires the exact Patch 09 installation manifest and existing venv.
Launch normally, verify RTL-SDR at 1420.50575 MHz, 2.4 MS/s, 36.4 dB, 4096 FFT,
bias tee as already verified for the connected feed, background + baseline,
averaging 0 (forever until reset), 10 minute automatic interval. Leave the
dish stationary and the existing compatible calibration intact. Keep the PC
awake, verify first timed file/quality indicator, then run until morning.
Stop normally and ZIP observations + calibrations privately. Avoid changing
tuning or calibration during the controlled scan. No automatic shutdown.

## Development verification

139 regression tests and 7 subtests passed in Linux Qt; all 10 isolated
simulator acceptance cases passed, including process-crash recovery. Private
replay of 13 complete real timed observations classified 9 Good, 1 Suspect,
3 Contaminated (the manually identified elevated-interference period). These
are same-dataset checks, not independent generalization evidence. No private
observation files or observing coordinates are included in the patch.
Windows CI, physical overnight operation and astronomical reference
validation remain pending.
