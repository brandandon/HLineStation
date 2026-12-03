# H-Line Station automated acceptance engine — phase 1

This development-only package adds nine simulator workflow cases (four parameterized settings cases) and a local report runner. Production application files are unchanged. The tests exercise real MainWindow, simulator threads and SettingsDialog widgets with programmatic dialog acceptance, not desktop mouse clicks. The integration duration is shortened for automation. The recovery case models unexpected termination by stopping the worker without finalizing the checkpoint; it does not kill an OS process. Qt test dialogs are captured rather than blocking. Hardware is explicitly forbidden by the fixture. No unattended hardware tests, graphical Test Manager, or true process-crash tests are included yet.

## Local Windows run

From the repair-branch repository folder, with H-Line Station closed, use an existing Python environment with the project's GUI dependencies and pytest installed. Example PowerShell:

```powershell
& "$env:USERPROFILE\Downloads\HLineStation\.venv\Scripts\python.exe" acceptance/run_acceptance.py --output "$env:USERPROFILE\Downloads\HLineStation_Test_Reports"
```

This is a software-only run. A unique report directory contains fresh isolated temporary settings, calibration and observations, plus a log, JUnit XML and source hashes. The ZIP includes only the latter diagnostics (not test spectra, settings or calibrations); review logs for local paths before sharing. The runner times out after 240 seconds by default. No production data is migrated or deleted. No administrator privileges or remote access are needed. A missing dependency causes failure rather than silently skipping the GUI workflows. Existing regression tests can be run with `python -m pytest -q tests`.

GitHub adds two simulator acceptance jobs alongside the existing four jobs. CI exports a report ZIP even when tests fail. These new jobs have not yet been executed with Qt in the authoring environment. A green run is needed before declaring the new suite operational. Existing known scientific and display findings remain open, including AT-02 and storage-help text. Do not merge into main until acceptance is complete.
