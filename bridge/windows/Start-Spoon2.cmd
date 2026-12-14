@echo off
setlocal
set "SPOON2_PY=%LOCALAPPDATA%\Spoon2\venv\Scripts\python.exe"
if not exist "%SPOON2_PY%" (
    py -3 -m venv "%LOCALAPPDATA%\Spoon2\venv"
    if errorlevel 1 (
        echo Could not create the Spoon2 environment. Install Python 3 and the py launcher.
        exit /b 1
    )
)
"%SPOON2_PY%" -c "from websockets.asyncio.client import connect" >nul 2>&1
if errorlevel 1 (
    "%SPOON2_PY%" -m pip install -r "%~dp0..\requirements.txt"
    if errorlevel 1 exit /b 1
)
"%SPOON2_PY%" "%~dp0spoon2_bridge.py" %*
exit /b %errorlevel%
