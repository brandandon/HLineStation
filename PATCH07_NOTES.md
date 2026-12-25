# Patch 07 — RTL-SDR initialization and reliability

**Base:** Patch 06, reported Git commit `9009432425647816e878432d3db10b4853d39f5a`.
The archived sources were reconstructed in an isolated development directory and all 46 normalized source fingerprints in the December 24 Patch 06 hardware report matched before editing. No original application, receiver DLL, settings, calibrations or observations were accessed for writes.

## Finding and repair

The December 24 standalone diagnostic (HLS_RTL_Diagnostic_20261225T010602_077933Z.zip; filename uses UTC) tested the same H-Line DLL in three open/read/close cycles for each sequence. All six cycles delivered samples. Rate-first resulted in direct sampling mode 2 after setting the rate at the driver's initial 0-Hz center; tuning to 1420.405750 MHz returned to direct mode 0 but logged an R82XX PLL warning on each cycle. Center/rate/center stayed in mode 0 and emitted no native warnings in three cycles.

The Patch 07 startup order is center frequency → sample rate → reapply center → PPM → gain → verify. A reported high-frequency direct-sampling mode after initial center or rate is rejected. Final center and sample-rate readbacks are checked; absent optional exports remain explicitly unknown in ordinary operation. For the known bench-test DLL, physical Test 1 requires these readbacks and mode 0 for all three saved segments. This change applies to all fresh receiver starts, including reconnect and changed settings.

Additional safeguards:
- Stage-specific initialization errors and checks on gain mode/list, AGC disable, and buffer reset.
- Reject zero, out-of-range, or odd byte counts (valid nonzero even short reads remain valid).
- Report close errors; clear the handle before checking return to avoid double close.
- Announce receiving only after a settling read of sufficient length. Preserve raw observation saving and calibration compatibility.
- Check sample-rate and center-frequency driver readbacks on background retunes.
- Record initialization sequence and intermediate direct modes in receiver diagnostics already saved with the observation.
- No new bias-tee commands or driver replacement.

## Installation — GitHub working copy only

1. Close H-Line Station, Test Manager and SDR#.
2. Extract this ZIP to a separate temporary folder.
3. Copy its contents (including the `.github` folder) into `F:\GitHub\HLineStation`, replacing only the files listed below. Do not copy into the original Downloads installation or acceptance-test private-data folder.
4. Review changes in GitHub Desktop, on branch `stage1-consolidated-repairs`, and commit as `Patch 07: RTL-SDR initialization reliability`. Do not discard unrelated local changes. Push origin and wait for GitHub Actions.
5. Once Actions are green, launch the repo's existing `Run-Test-Manager.bat`. Run the first Hardware Tests group only (Detection, sustained acquisition and repeated start/stop). Close other SDR programs, connect exactly one RTL-SDR, leave the antenna port open, and check the safety confirmation. Upload the new HLS_Hardware_*.zip for review before other groups.

Changed files:
- `hline/rtlsdr_lite.py`
- `hline/sdr.py`
- `acceptance/hardware_worker.py`
- `.github/workflows/tests.yml` (includes new receiver tests in mandatory Qt regression job)
- `tests/test_patch07.py` (new)
- `PATCH07_NOTES.md` (new)

## Validation and limitations

The short diagnostic did not reproduce error -9 and absence of warnings is not independent PLL lock or RF frequency verification. The patch is a targeted repair based on observed behavior, not confirmation that the intermittent hardware error is resolved. Fresh Windows CI and physical acceptance remain required. The diagnostic DLL's SHA256 is unchanged; no binary is included. The original source/settings/calibrations/observations are not part of the patch.

### Completed development checks (Linux, Python 3.12, PySide6 6.12.1)
- All 90 regression tests passed, including 19 new Patch 07 tests (15 wrapper tests and 4 Qt worker tests), no skips; 7 parameterized subtests passed.
- All 10 isolated simulator acceptance workflows passed, no skips; 57.33 seconds aggregate. Source fingerprint unchanged during the run; report ZIP integrity passed.
- No actual USB hardware was accessed in development. Local test results do not replace Windows CI and hardware acceptance.
