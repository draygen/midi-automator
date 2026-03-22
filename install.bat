@echo off
setlocal

set TASK_NAME=MidiVolumeWatcher
set SCRIPT_DIR=%~dp0
set SCRIPT=%SCRIPT_DIR%watcher.pyw

:: Find pythonw.exe next to the current python.exe
for /f "delims=" %%i in ('python -c "import sys,os; print(os.path.join(os.path.dirname(sys.executable), 'pythonw.exe'))"') do set PYTHONW=%%i

echo Installing dependencies...
python -m pip install mido python-rtmidi pycaw comtypes --quiet

echo.
echo Registering Task Scheduler task: %TASK_NAME%
schtasks /delete /tn "%TASK_NAME%" /f >nul 2>&1
schtasks /create ^
  /tn "%TASK_NAME%" ^
  /tr "\"%PYTHONW%\" \"%SCRIPT%\"" ^
  /sc ONLOGON ^
  /ru "%USERNAME%" ^
  /rl HIGHEST ^
  /f

if %ERRORLEVEL% == 0 (
    echo.
    echo Done! MidiVolume will start automatically at login.
    echo Starting it now...
    schtasks /run /tn "%TASK_NAME%"
) else (
    echo.
    echo Failed to register task. Try running this script as Administrator.
)

pause
