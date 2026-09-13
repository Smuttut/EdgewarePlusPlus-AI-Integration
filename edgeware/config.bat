@echo off
:: Edgeware++ config window launcher.
:: Uses the local .venv (created by EdgewareSetup.bat) so torch/pocket-tts
:: stay isolated from your system Python. python.exe = console window stays
:: open while the app runs (real sys.stderr, so HF/tqdm downloads work).
cd /D "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Edgeware++: .venv not found. Run EdgewareSetup.bat first.
  pause
)
start "" .venv\Scripts\python.exe src\main_config.py
