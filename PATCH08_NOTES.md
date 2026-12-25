# Patch 08 — Scientific Integrity and Calibration Reliability

## Base and scope

Apply to the Patch 07 GitHub working copy on branch `stage1-consolidated-repairs` (last verified commit `ae6c3dd3b60134f16f703c5d780aab5682e714e9`). The isolated development base was verified against all 47 normalized source fingerprints in each of the five successful Patch 07 hardware reports. No live receiver, original application, original settings, original calibration, or original observation files were modified.

This patch addresses audit findings A01 and A02. It does not declare completion of scientific acceptance or release readiness.

## A01 — Automatic background validity

- Tune on either side of the acquisition center, with the entire sampled band separated from the configured protected H I velocity window. Refuse an insufficient offset before retuning.
- Complete full-sized FFT blocks at both offsets, equal valid sample counts/exposure; the requested per-side duration rounds upward, minimum two blocks. Strict on purpose: a short settling/acquisition read or invalid PSD rejects the automatic capture, not silently averages the usable side. Normal receiver short-read policy remains unchanged.
- Verify tuning, discard settling data on each retune; restore/verify center frequency and flush/settle before resuming ordinary data. Failed center restoration or driver exception terminates the receiver normally through the existing error/reconnect pathway; it never publishes a successful calibration. If operator stop is requested, restore/verify tuning and close instead of taking extra settling data.
- Structured result, with both offset targets, valid block/sample counts and actual exposure, start/end UTC, requested timing and readbacks. Simulator evidence is explicitly synthetic, and optional hardware getters remain unknown when unavailable; no RF/PLL lock proof is implied.
- GUI verifies success evidence and receiver compatibility before committing. Failure or stop leaves previous calibration untouched (unless operator explicitly clears it later). Manual capture and clear are blocked while an automatic capture is active. Stop receiver cancels the capture.
- Active background NPZ carries optional capture JSON; saved observation processing provenance carries this evidence. Existing calibration archive identity (PSD and receiver key) is unchanged; the legacy content-addressed spectrum archive remains independently verifiable. This avoids rewriting existing immutable archives. Legacy active backgrounds load without added evidence. Automatic capture is not proof of line-free RF, temperature stability, or physical RF-chain compatibility; use appropriate fixed gain and scientific reference validation.

## A02 — Observation pointing provenance

- Freeze operator az/el, observer location, derived J2000/Galactic coordinates, reference LSR correction and UTC together on the first accepted valid spectrum. The time is host receipt, not a hardware acquisition timestamp. Saved wall duration uses this reference; physical sample exposure remains separately recorded.
- Display/processing-only settings changes do not overwrite the pointing origin or start time.
- If restart-average on repoint is enabled, save the old segment before the change, then restart the receiver when running to retire its generation and reject queued pre-repoint data. New segment begins at first valid new block. Site/beam geometry changes also create a boundary. This intentionally restarts acquisition rather than attempting to timestamp untagged queued blocks.
- With restart-average off, preserve original pointing and record subsequent operator pointings and accepted block count at each change; tag mixed pointing. Operator change times and queued spectra are not hardware synchronized. A mixed average is displayed in topocentric velocity, with peak/sky-distance annotations suppressed; CSV declares its velocity frame and mixed-pointing status. A repoint before any accepted block uses a fresh receiver boundary instead.
- Existing saved observations are never edited. Fixed-pointing/drift coordinates remain approximate; no encoder or full time-dependent Doppler/beam correction added. Recomputed LSR view of a non-mixed observation still uses the current pointing approximation, not verified time-averaged astrophysical coordinates.

## Files in this patch

- `.github/workflows/tests.yml`
- `acceptance/hardware_common.py`
- `acceptance/hardware_panel.py`
- `acceptance/hardware_worker.py`
- `hline/app.py`
- `hline/background_capture.py` (new)
- `hline/observations.py`
- `hline/processing.py`
- `hline/sdr.py`
- `hline/spectrum.py`
- `tests/test_patch07.py` (noise-like fake fixture and assert capture success)
- `tests/test_patch08.py` (new)
- `tests/test_patch08_qt.py` (new; added to mandatory Windows/Linux Qt test job)
- `tests/test_test_manager_qt.py`
- `PATCH08_NOTES.md` (this file)

## Install and test (GitHub working copy only)

1. Close H-Line Station, Test Manager, SDR# and other SDR programs. Extract Patch 08 to a temporary directory.
2. Copy the patch's contents, including hidden `.github` folder, to `F:\GitHub\HLineStation` and replace matching files. Do not copy into your original Downloads H-Line Station installation or isolated acceptance test data. Do not delete existing files.
3. GitHub Desktop: confirm branch `stage1-consolidated-repairs`, review the changes and commit as `Patch 08: Scientific integrity and calibration reliability`. Do not include unrelated files/bytecode or personal observations. Push origin, then wait for the new GitHub Actions run. Do not mistake earlier Patch 07 success for the new commit's status.
4. After Actions pass, open `Run-Test-Manager.bat` in the GitHub working copy, choose Hardware Tests, deselect the five prior test groups, and select **Patch 08: automatic background, cancellation and pointing boundary** only (new option is unchecked by default).
5. Follow existing hardware safety confirmation: exactly one RTL-SDR, close other SDR programs, disconnect the Discovery Dish/LNA and any DC-short RF load and follow the panel's antenna port guidance. Use the existing trusted original DLL path and report folder. Confirm safety and click Run selected hardware tests. No manual USB unplug/replug in this case.
6. The new case checks successful equal-count calibration at 1420.40575 +/- 2.5 MHz, verified center/sample-rate readbacks, cancellation preserving the active calibration bytes and saved capture evidence, and separate segments across a software repoint. It performs no actual dish movement. Upload the generated HLS_Hardware_*.zip for review. The five Patch 07 cases passed previously; targeted Patch 08 validation does not automatically recertify all of them.

## Release gates still open

- New Windows CI run and targeted native RTL-SDR hardware acceptance.
- Scientific reference tests using Discovery Dish/LNA and HI reference data; complete RF-chain profiles, real calibration and uncertainty, long-duration observing and RSP1B.
- Windows migration/preferences, installer/executable, clean machine smoke testing and release.
- Clean generated tracked Python bytecode in a separate repository maintenance commit. No change to .gitignore or original data in this patch.

## Completed development validation

- Linux Python 3.12, PySide6 Essentials 6.12.1: 121 pytest tests passed (31 new versus Patch 07), no skips; 7 subtests passed. Actual Qt repoint/cancel tests and fake-radio short-read, cancel, restoration failure, validity and persistence tests included.
- Final isolated acceptance: 10/10 passed, no skips, 59.051 seconds aggregate; 50 tested-source fingerprints matched afterward, archive integrity PASS. Earlier run with injected PYTHONPATH could not find pytest in child processes because the runner intentionally removes PYTHONPATH; rerun in a real isolated environment succeeded. No application failure was inferred from that setup error.
- Historical replay: 87/87 valid spectra yielded finite outputs, one original FFT mismatch rejected and preserved. Three raw fallbacks including both original false-peak cases, exact sorted raw dB with no peaks for the two cases. Original archive SHA256 unchanged: d1f57022ca193058fc11c1a469ea5f6bccd639f3d7b91553a88217e0fa233ddd.
- No physical RTL-SDR or Windows testing carried out for Patch 08 here. New native test requires the existing local receiver and driver. No data or DLL included in package.
