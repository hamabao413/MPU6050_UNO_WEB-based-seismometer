\
@echo off
setlocal

cd /d "%~dp0"

echo [INFO] UNO Web Seismograph - Windows launcher
echo [INFO] Working dir: %cd%

if not exist ".venv" (
  echo [INFO] Creating venv...
  py -3 -m venv .venv
  if errorlevel 1 (
    echo [ERR] Failed to create venv. Please install Python 3.10+ and ensure "py" launcher exists.
    pause
    exit /b 1
  )
)

call ".venv\Scripts\activate.bat"
if errorlevel 1 (
  echo [ERR] Failed to activate venv.
  pause
  exit /b 1
)

echo [INFO] Installing requirements...
python -m pip install --upgrade pip
pip install -r requirements.txt
if errorlevel 1 (
  echo [ERR] pip install failed.
  pause
  exit /b 1
)

echo [INFO] Starting server...
echo [INFO] If you need to specify COM port: edit the line below to: python app.py --port COM5
python app.py

pause
