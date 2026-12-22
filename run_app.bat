@echo off
setlocal
set "SCRIPT_DIR=%~dp0"
if exist "%SCRIPT_DIR%.venv\Scripts\pythonw.exe" (
    start "" "%SCRIPT_DIR%.venv\Scripts\pythonw.exe" "%SCRIPT_DIR%data_analyst_app.py" %*
    exit /b 0
)
if exist "%SCRIPT_DIR%.venv\Scripts\python.exe" (
    "%SCRIPT_DIR%.venv\Scripts\python.exe" "%SCRIPT_DIR%data_analyst_app.py" %*
    exit /b %ERRORLEVEL%
)
where pythonw >nul 2>nul
if %ERRORLEVEL%==0 (
    start "" pythonw "%SCRIPT_DIR%data_analyst_app.py" %*
    exit /b 0
)
python "%SCRIPT_DIR%data_analyst_app.py" %*
