@echo off
rem Installe Atelier Image, verifie son fonctionnement et cree le raccourci sur le bureau.
rem   installer.bat        processeur (CPU)
rem   installer.bat dml    GPU AMD, Intel ou NVIDIA via DirectML
setlocal
cd /d "%~dp0"
rem Python ecrit le rapport en Windows-1252 : sans cela, les accents sont illisibles.
chcp 1252 >nul
rem Un PYTHONPATH externe peut casser pip (truststore injecte deux fois : RecursionError).
set "PYTHONPATH="
set "MODE=cpu"
if /i "%~1"=="dml" set "MODE=dml"
set "PYV=.venv-%MODE%\Scripts\python.exe"
set "LOG=%~dp0rapport-installation.txt"
echo Atelier Image - rapport d'installation (%MODE%) - %DATE% %TIME%> "%LOG%"
ver >> "%LOG%"

echo [1/5] Installation des dependances...
set "ATELIER_INSTALL_ONLY=1"
call run.bat %MODE%
if errorlevel 1 goto :erreur
set "ATELIER_INSTALL_ONLY="

echo [2/5] Modeles d'IA (175 Mo)
echo GFPGAN contient des composants a usage non commercial.
set "REP=O"
set /p "REP=Telecharger les modeles ? [O/n] "
if /i "%REP%"=="n" goto :verifier
"%PYV%" scripts\download_models.py >> "%LOG%" 2>&1
if errorlevel 1 echo   Telechargement en echec : l'application fonctionnera sans IA.

:verifier
echo [3/5] Verification du materiel et d'un traitement d'essai...
"%PYV%" scripts\check_install.py >> "%LOG%" 2>&1
if errorlevel 1 goto :erreur

echo [4/5] Tests automatiques...
"%PYV%" -m pip install -q -r requirements-dev.txt >> "%LOG%" 2>&1
if errorlevel 1 goto :erreur
"%PYV%" -m pytest -q tests >> "%LOG%" 2>&1
if errorlevel 1 echo   Au moins un test a echoue : voir le rapport.

echo [5/5] Raccourci sur le bureau...
"%PYV%" scripts\make_icon.py >> "%LOG%" 2>&1
set "APPDIR=%~dp0"
powershell -NoProfile -Command "$ErrorActionPreference='Stop'; $lnk=Join-Path ([Environment]::GetFolderPath('Desktop')) 'Atelier Image.lnk'; $s=(New-Object -ComObject WScript.Shell).CreateShortcut($lnk); $s.TargetPath=Join-Path $env:APPDIR 'run.bat'; $s.Arguments=$env:MODE; $s.WorkingDirectory=$env:APPDIR; $s.IconLocation=Join-Path $env:APPDIR 'atelier.ico'; $s.Save(); Write-Output ('Raccourci cree : ' + $lnk)" >> "%LOG%" 2>&1
if errorlevel 1 goto :erreur

echo.
type "%LOG%"
echo.
echo Termine. Double-cliquez sur "Atelier Image" sur le bureau.
echo Ne deplacez pas ce dossier, sinon relancez installer.bat.
pause
exit /b 0

:erreur
echo.
type "%LOG%"
echo.
echo Installation interrompue. Envoyez le contenu de rapport-installation.txt.
pause
exit /b 1
