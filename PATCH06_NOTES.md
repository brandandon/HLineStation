# Patch 06 — Consolidated acceptance repairs

Development checkpoint for `stage1-consolidated-repairs`; not a release build.

## Starting source and data preservation

The starting tree was reconstructed from HLS.zip plus the already-approved Patch 05, portability fix, AT-01 fix, automated acceptance Phases 1–3 and Phase 3 Qt event fix. All 45 normalized fingerprints in HLS_Hardware_nu12ylwt.zip matched the reconstructed tree before editing. The latest local Git commit ID was unavailable in that report. The original backup ZIP, its observations, the supplied hardware reports, and the public repository were not changed. No recorded observations, user settings, serial numbers or DLLs are included in this patch.

## Implemented changes

- Baseline: never invent line-free outer-band windows when both physical velocity flanks lack coverage; recheck two-sided coverage after clipping; discard failed fit candidates; return the entire original PSD in dB on failure, without background division, DC notch, spike removal or smoothing. Zero background normalization also falls back safely. Raw files remain unchanged.
- Peak candidates: require two-sided line-free noise support and a local prominence threshold in addition to existing width and separation rules. This deliberately conservative heuristic may reject very broad or weak true lines; it is not validated on real hydrogen-line observations.
- AT-02 provenance: distinguish retained reference, compatibility at save, identity mismatch fields and actual application in a view recomputed from the exact saved average. Record effective mode, fallback, fit diagnostics and velocity correction at save. Do not claim the recomputed view was displayed throughout the segment. Saved raw PSD remains uncorrected. Missing/invalid references are explicit. Existing files are not rewritten.
- RTL-SDR: optional USB serial and direct-sampling readback, requested and driver-reported center frequency, tuner and applied gain. Reject mismatched tuning readback and direct sampling reported at tuner-band frequencies. Verify temporary calibration retunes too. Readbacks are driver state, not proof of PLL lock or RF accuracy. Retry checks known serial against the interrupted receiver; missing serial retains index-based behavior and cannot establish identity. Serial uniqueness (including common duplicate factory serials) is not established. Calibration key includes serial when available, so older hardware calibrations without that serial will not automatically match. They are preserved, not deleted. Full antenna/RF-chain identity still outstanding.
- Save reason: internally stopping for acquisition settings now records `settings_change`, and storage-only transition records `storage_change`. Operator stops remain `receiver_stop`.
- Persistent save indication: permanent status-bar label with UTC time and path tooltip, save/cleanup error state; restore latest readable recent observation (up to 20 by filename) from current folder at startup. Historical files are read-only.
- Spectrum warning: layout-managed wrapped title with full-text tooltip, specific incompatible-background wording; actual Windows rendering remains to be checked.
- Storage help: remove outdated restart instruction.
- Test Manager: prefer a Python environment that actually imports required dependencies, fall back to known original venv; no automatic installs. Direct script launcher remains the supported route. Show executed/selected count for cancellation; clarify open antenna port safety. Find GitHub Desktop's bundled Git in its standard per-user location if Git is absent from PATH. Other installations may still report Git identity unavailable.
- Acceptance cases now assert save reasons, persistent save status, calibration compatibility/application metadata, and driver readback on physical acquisition. New non-GUI tests exercise raw fallback, no line-free coverage, prominence, serial key and driver diagnostics. Existing GUI cancellation test now checks that canceled cases do not increment execution progress.

## Driver investigation

The original archived rtlsdr.dll has SHA-256 9805b8c6195d12c43e670ea99462a62814e5953dfa8b3f113e3c9c702b0e5b54, matching the prior hardware reports. PE export inspection found rtlsdr_get_center_freq, rtlsdr_get_direct_sampling and rtlsdr_get_usb_strings. The existing application did not explicitly enable direct sampling; the messages may come from internal driver initialization and retuning. The actual reason for the PLL message is not established. No DLL replacement or EEPROM modification was made. Driver API reference: https://github.com/rtlsdrblog/rtl-sdr-blog/blob/master/include/rtl-sdr.h .

## Verification in development environment

- `python -m pytest -q tests`: 65 passed, 3 skipped (Qt-dependent tests/modules; PySide6 unavailable here).
- `python -m compileall -q hline acceptance tests`: passed.
- Replay original hardware observations b4a7f71d_0009 and _0010 using stored receiver settings and default processing settings, baseline mode, zero velocity correction: both return raw fallback, zero peaks, full-spectrum values equal to 10*log10(raw PSD) sorted by velocity. This is a numerical safety regression, not scientific calibration verification.
- No local Qt runtime or physical receiver testing. CI and all local automated simulator/hardware cases must be rerun. Do not merge before these checks. Driver warning resolution, measured RF frequency, true scientific accuracy and full physical identity/RF-chain validation remain open.

## Installation

Copy all files in this archive into F:\GitHub\HLineStation on stage1-consolidated-repairs, preserving relative paths. Do not copy over the original application or the older acceptance-test copy. Commit and push; verify all six CI jobs. After passing CI, run the Test Manager simulator suite; repeat hardware groups with explicit authorization. Hardware captures may include serial identifiers; keep report archives private unless intentionally sanitized.
