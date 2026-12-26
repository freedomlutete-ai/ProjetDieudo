@echo off
rem Atelier Image - installation et lancement sous Windows.
rem   run.bat        processeur (CPU)
rem   run.bat dml    GPU AMD, Intel ou NVIDIA via DirectML
setlocal
cd /d "%~dp0"
rem Un PYTHONPATH externe peut casser pip (truststore injecte deux fois : RecursionError).
set "PYTHONPATH="

set "PY="
py -3 -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>&1 && set "PY=py -3"
if not defined PY python -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>&1 && set "PY=python"
if not defined PY (
  echo Python 3.11 ou plus recent est requis : https://www.python.org/downloads/windows/
  pause
  exit /b 1
)

set "MODE=cpu"
if /i "%~1"=="dml" set "MODE=dml"
set "VENV=.venv-%MODE%"

if not exist "%VENV%\ok.txt" (
  echo Installation des dependances, quelques minutes la premiere fois...
  %PY% -m venv "%VENV%" || goto :erreur
  "%VENV%\Scripts\python.exe" -m pip install --upgrade pip -q || goto :erreur
  "%VENV%\Scripts\python.exe" -m pip install -r requirements.txt || goto :erreur
  if "%MODE%"=="dml" (
    "%VENV%\Scripts\python.exe" -m pip uninstall -y onnxruntime || goto :erreur
    "%VENV%\Scripts\python.exe" -m pip install onnxruntime-directml || goto :erreur
  )
  echo ok> "%VENV%\ok.txt"
)

if defined ATELIER_INSTALL_ONLY exit /b 0

set "ATELIER_OPEN=1"
"%VENV%\Scripts\python.exe" -m backend.main
if errorlevel 1 goto :erreur
exit /b 0

:erreur
echo.
echo Une erreur est survenue. Pour reinstaller : supprimez le dossier %VENV% puis relancez.
pause
exit /b 1
