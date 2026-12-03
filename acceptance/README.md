# H-Line Station automated acceptance engine — phase 1

This development-only package adds nine simulator workflow cases (four parameterized settings cases) and a local report runner. Production application files are unchanged. The tests exercise real MainWindow, simulator threads and SettingsDialog widgets with programmatic dialog acceptance, not desktop mouse clicks. The integration duration is shortened for automation. The recovery case models unexpected termination by stopping the worker without finalizing the checkpoint; it does not kill an OS process. Qt test dialogs are captured rather than blocking. Hardware is explicitly forbidden by the fixture. No unattended hardware tests, graphical Test Manager, or true process-crash tests are included yet.

## Local Windows run

From the repair-branch repository folder, with H-Line Station closed, use an existing Python environment with the project's GUI dependencies and pytest installed. Example PowerShell:

```powershell
& "$env:USERPROFILE\Downloads\HLineStation\.venv\Scripts\python.exe" acceptance/run_acceptance.py --output "$env:USERPROFILE\Downloads\HLineStation_Test_Reports"
```

This is a software-only run. A unique report directory contains fresh isolated temporary settings, calibration and observations, plus a log, JUnit XML and source hashes. The ZIP includes only the latter diagnostics (not test spectra, settings or calibrations); review logs for local paths before sharing. The runner times out after 240 seconds by default. No production data is migrated or deleted. No administrator privileges or remote access are needed. A missing dependency causes failure rather than silently skipping the GUI workflows. Existing regression tests can be run with `python -m pytest -q tests`.

GitHub adds two simulator acceptance jobs alongside the existing four jobs. CI exports a report ZIP even when tests fail. These new jobs have not yet been executed with Qt in the authoring environment. A green run is needed before declaring the new suite operational. Existing known scientific and display findings remain open, including AT-02 and storage-help text. Do not merge into main until acceptance is complete.

## Phase 2: graphical Test Manager

Double-click `Run-Test-Manager.bat` from the repository, or use the existing Python environment:

```powershell
Set-Location F:\GitHub\HLineStation
& "$env:USERPROFILE\Downloads\HLineStation\.venv\Scripts\python.exe" acceptance/test_manager.py
```

The launcher uses a repository-local virtual environment if present, otherwise the original H-Line Station environment. It checks dependencies but never installs anything automatically. If pytest is absent, install it in a dedicated test virtual environment or explicitly approve its installation in the existing environment. The full dependencies are `requirements.txt` plus pytest. No administrator privileges or remote runner are required.

Select any of ten cases (the nine existing simulator workflows plus abrupt process exit). All are selected by default. Each runs in its own subprocess, with separate temporary app data, observations and calibration storage. The crash case starts a disposable simulator child, validates a real checkpoint and deliberately exits via `os._exit(73)` without shutdown handlers, then tests recovery in a fresh window. It is not a test of power loss or failure during a disk write. Only this dedicated test child is deliberately exited; no existing H-Line Station process is targeted. Physical receiver access is blocked in the tests.

Cancel after current test is cooperative: the active case finishes or reaches its 90-second timeout, all remaining selected cases are marked canceled, and a report ZIP is produced. Closing the manager during a run requests cancellation instead of closing immediately. No test is run in the background after the manager exits normally. The suite is intentionally sequential to reduce load on the everyday PC. Avoid editing or switching repository branches while tests run.

The default report folder is Downloads/HLineStation_Test_Reports; use Choose report folder to change it. Each execution creates a unique folder and ZIP. Reports contain per-case XML and logs, summary.json, raw and newline-normalized source SHA-256 hashes, and Git commit and tracked-change status (if Git is installed and available). Source hashes are compared at start and end; cross-machine source identity can be checked using normalized hashes. A skipped, missing, or failed case is not reported as passed. The ZIP excludes test spectra, private settings and calibration files. Scratch data remains in the uniquely named run folder; after reviewing the report you may manually delete that run folder. No automatic upload is performed. Review logs for local paths before sharing.

Command-line selection: `python acceptance/run_acceptance.py --case storage --case process_crash --output AcceptanceReports`. Omit `--case` for all ten. The timeout is now per case, not per suite. CI runs all ten and exports the new report format on both Windows and Ubuntu; Qt lifecycle CI additionally checks the manager's selection/cancellation controls. Artifact upload uses the Node 24-based v6 action. The graphical manager and new crash case have not been executed with Qt in the authoring environment. Guided physical RTL-SDR tests and executable packaging remain future phases. No application source changes or scientific fixes are part of this package.
