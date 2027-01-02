# Patch 11.1 — Application responsiveness

## Reason
On the dedicated Windows observing PC, Patch 11 acquisition made Settings tabs
take roughly 15 seconds to respond while other Windows applications remained
responsive. Stopping acquisition restored normal response. An installation audit
verified all 62 Patch 11 source fingerprints and the RTL-SDR DLL, both launch
scripts, all 66 observed spectra, and the active calibration's receiver settings.
The live receiver serial is checked by acquisition, not the offline audit.

A controlled Linux/offscreen Qt reproduction also showed timer delays during
scripted receiver-process acquisition. The native wait loop is a suspected
contributor to Python callback scheduling contention; this does not prove the
sole cause of the Windows delay.

## Changes
- Shorten the QProcess ready-read wait from 50 ms to 10 ms, with a 5 ms Python
  scheduling yield between waits. Preserve buffering, message ordering,
  complete PSD decoding, acquisition generations, and watchdog thresholds.
- Add a regression test that opens the actual Settings dialog, switches
  tabs repeatedly while a scripted native-receiver substitute supplies
  spectra through the child IPC, and checks event timing and saved observation.
- Run the regression as part of mandatory Qt CI and local installer smoke test.

No DSP, receiver settings, DLL, calibration, observation storage or reconnection
policy changes. No existing observation files are removed, moved or replaced.
Unrelated old update folders are left untouched. No driver updates required.
Windows GUI/RDP and physical receiver verification remain pending.

## Installation
Use the dedicated-PC update ZIP from a fresh separate extraction folder.
Do not merge payloads or manually copy files into the installed app.
The updater verifies the exact Patch 11 source, checks its own payload,
backs up changed files, verifies Patch 11.1, tests isolated Qt and scripted
receiver paths, and rolls back on failure. No SDR is opened by the tests.
