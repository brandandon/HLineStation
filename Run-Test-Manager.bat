@echo off
setlocal
cd /d "%~dp0"
set "PYTHON=%~dp0.venv\Scripts\python.exe"
call :check_python
if not errorlevel 1 goto launch
set "PYTHON=%USERPROFILE%\Downloads\HLineStation\.venv\Scripts\python.exe"
call :check_python
if not errorlevel 1 goto launch
echo No suitable Python environment found. Requires PySide6, pytest, numpy, pyqtgraph, ephem and erfa.
echo See acceptance\README.md. Nothing was installed automatically.
pause
exit /b 1
:launch
"%PYTHON%" acceptance\test_manager.py
set "RESULT=%errorlevel%"
if not "%RESULT%"=="0" pause
exit /b %RESULT%
:check_python
if not exist "%PYTHON%" exit /b 1
"%PYTHON%" -c "import PySide6, pytest, numpy, pyqtgraph, ephem, erfa" >nul 2>&1
exit /b %errorlevel%
