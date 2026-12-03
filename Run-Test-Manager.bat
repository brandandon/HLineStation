@echo off
setlocal
cd /d "%~dp0"
set "PYTHON=%~dp0.venv\Scripts\python.exe"
if not exist "%PYTHON%" set "PYTHON=%USERPROFILE%\Downloads\HLineStation\.venv\Scripts\python.exe"
if not exist "%PYTHON%" (
    echo Python environment not found. See acceptance\README.md for launch instructions.
    pause
    exit /b 1
)
"%PYTHON%" -c "import PySide6, pytest, numpy, pyqtgraph, ephem, erfa"
if errorlevel 1 (
    echo Required test dependencies are missing. No dependencies were installed automatically.
    echo See acceptance\README.md.
    pause
    exit /b 1
)
"%PYTHON%" acceptance\test_manager.py
if errorlevel 1 pause
endlocal
