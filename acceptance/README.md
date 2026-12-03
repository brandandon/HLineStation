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

## Phase 3: guided local RTL-SDR hardware testing (initial development)

The new Hardware Tests tab launches a separate disposable Windows worker only after explicit RF safety confirmation and a second confirmation dialog. It refuses hardware runs on hosted CI. Simulator testing and hardware testing cannot run concurrently in the same manager. Use the original trusted application folder containing `drivers/rtlsdr.dll`; the hardware worker checks the loaded path and records its SHA-256. No driver is included, installed, or uploaded. The existing test launcher can be used as before; direct script and `python -m acceptance.test_manager` invocation are supported.

Close normal H-Line Station, SDR#, and other receiver programs. Disconnect the Discovery Dish/LNA and use a DC-safe antenna or DC-blocked termination. Software bias-tee activation is disabled, but hardware always-on bias tees are not controlled by software. Connect exactly one RTL-SDR. Keep the same physical receiver connected throughout, except when explicitly prompted; device index and count checks cannot establish serial identity. Do not connect a second receiver during tests. Hardware tests are bench tests, not measurements of sky emission.

Initial three selected groups: detection/sustained acquisition (20-second timed measurement plus startup), repeated starts/stops, four live setting changes, manual calibration compatibility/restoration and archive checksum, and baseline numerical safety. The settings metadata reflects requested receiver settings; the driver description is captured, but actual RF tuning accuracy is not independently measured. Optional reconnect and cancel-retry groups are **unchecked by default**. Follow the live prompts to unplug and reconnect the same receiver; the automatic retry case uses the production retry intervals (three attempts). The cancel-retry case confirms no automatic start after cancel and reconnect, then starts manually. The worker stops on first failure; it does not run subsequent tests in an unknown hardware state.

Cancellation signals the worker to stop and save its isolated acquisition. A 20-second cancellation timeout or 12-minute overall watchdog terminates only that disposable worker if necessary; a forced termination is recorded as a failure/incomplete run, not a clean cancellation. Disconnect/reconnect the test device only after the worker has exited if a hung driver prevents normal cleanup. No administrator access or remote runner is required. Unique run folders contain test settings and raw data; report ZIP contains diagnostics, source fingerprints (when worker reaches report creation), isolated observation/calibration NPZs and parent exit status. Local file paths and bench spectra may appear; inspect before sharing. Nothing uploads automatically. Original user data is not copied or read by the worker. No automatic cleanup of reports or scratch directories. Do not edit or switch branches during tests.

Phase 3 does not yet validate actual dongle operation, RF accuracy, actual hydrogen emission, physical device serial matching, automatic off-frequency calibration on hardware, RSP1B, screenshots/history, or executable packaging. CI exercises the guard and GUI controls without touching devices. The first local hardware test should select only the acquisition group, then review its report before selecting settings or guided unplug tests. Production application code and scientific repair findings are unchanged.
