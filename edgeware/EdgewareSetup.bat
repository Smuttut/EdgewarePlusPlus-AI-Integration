@echo off
setlocal

reg Query "HKLM\Hardware\Description\System\CentralProcessor\0" | find /i "x86" > NUL && set OS=32BIT || set OS=64BIT

:: cd to script's directory in case Windows sets the working directory to something else
cd /D "%~dp0"

echo +==============[ Welcome to Edgeware++ Setup~ ]==============+
echo Python version:
py --version
echo:
echo NOTE: Python versions older than 3.12 might have compatability issues.
echo If you are on one of these versions and experience issues with Edgeware++, try uninstalling them
echo and running this installer again. (or download it yourself if you know what you're doing!)
echo:

if not %errorlevel%==0 (
  echo Could not find Python.
  echo Downloading installer from python.org, please wait...

  if %OS%==32BIT powershell -Command "Invoke-WebRequest https://www.python.org/ftp/python/3.12.6/python-3.12.6.exe -OutFile pyinstaller.exe"
  if %OS%==64BIT powershell -Command "Invoke-WebRequest https://www.python.org/ftp/python/3.12.6/python-3.12.6-amd64.exe -OutFile pyinstaller.exe"

  echo Done downloading executable.
  echo Please complete installation through the installer before continuing, make sure "Add Python to PATH" is checked.
  start "Python Installer" "%CD%\pyinstaller.exe"
  pause

  py --version
  if not %errorlevel%==0 (
    echo Python still could not be found.
    pause
    exit /b 1
  )
)

echo pip version:
py -m pip --version
if not %errorlevel%==0 (
  echo Could not find pip.
  echo Installing pip with ensurepip...
  py -m ensurepip --upgrade

  py -m pip --version
  if not %errorlevel%==0 (
    echo pip still could not be found.
    pause
    exit /b 1
  )
)

:: ---- Virtual environment ----
:: Edgeware++ installs into a local .venv so its heavy deps (torch,
:: pocket-tts, etc.) don't leak into your system Python and clash with
:: other Python setups. The launchers (config.bat / edgeware.bat /
:: panic.bat) always use this venv.
echo:
echo Setting up virtual environment (.venv)...
if exist .venv\Scripts\python.exe (
  echo Found existing .venv.
) else (
  echo Creating .venv...
  py -m venv .venv
  if not %errorlevel%==0 (
    echo Failed to create .venv.
    pause
    exit /b 1
  )
)

echo Installing requirements into .venv...
.venv\Scripts\python.exe -m pip install --upgrade pip
.venv\Scripts\python.exe -m pip install -r requirements.txt
if not %errorlevel%==0 (
  echo Failed to install requirements.
  pause
  exit /b 1
)

:: Remove stale generated .pyw launchers from older setup versions —
:: the committed .bat launchers replace them (they always use the venv).
del /q config.pyw edgeware.pyw panic.pyw 2> NUL

if not exist data\libmpv-2.dll (
  echo Installing libmpv...
  if not exist data mkdir data
  if not exist data\7z.exe powershell -Command "Invoke-WebRequest https://7-zip.org/a/7zr.exe -OutFile data\7z.exe"
  if not exist data\mpv.7z (
    if %OS%==32BIT powershell -Command "Invoke-WebRequest https://sourceforge.net/projects/mpv-player-windows/files/libmpv/mpv-dev-i686-20250420-git-3600c71.7z/download -UserAgent 'Wget' -OutFile data\mpv.7z"
    if %OS%==64BIT powershell -Command "Invoke-WebRequest https://sourceforge.net/projects/mpv-player-windows/files/libmpv/mpv-dev-x86_64-20250420-git-3600c71.7z/download -UserAgent 'Wget' -OutFile data\mpv.7z"
  )
  data\7z.exe e data\mpv.7z -odata libmpv-2.dll

  if not exist data\libmpv-2.dll (
    echo Failed to install libmpv.
    pause
    exit /b 1
  )
)

echo Edgeware++ is ready, and will now start the config file for you.
echo:
echo For first time users, here are the files you'll want to run to use Edgeware++ in the future:
echo config.bat: runs the config window which allows changing Edgeware++ settings
echo edgeware.bat: starts Edgeware++ with the config settings you have saved
echo panic.bat: kills Edgeware++ and all currently spawned popups
pause
start "Edgeware++ Config" "%CD%\config.bat"
exit /b 0
