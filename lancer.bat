@echo off
chcp 65001 >nul
title Sosie
cd /d "%~dp0"
if not exist env\Scripts\python.exe (
  echo Lance d'abord installer.bat
  pause
  exit /b 1
)
echo test> "%~dp0.ecriture_test" 2>nul
if not exist "%~dp0.ecriture_test" (
  echo [ERREUR] Sosie ne peut pas écrire dans son dossier. Déplace-le dans C:\Sosie puis relance.
  pause
  exit /b 1
)
del "%~dp0.ecriture_test" >nul 2>&1
echo "%~dp0" | findstr /i "OneDrive Dropbox" >nul && echo [ATTENTION] Sosie est dans un dossier synchronisé : déplace-le dans C:\Sosie pour éviter les blocages.
rem Modèles et fichiers temporaires restent dans le dossier de Sosie
set "HF_HOME=%~dp0modeles\hf"
set "TORCH_HOME=%~dp0modeles\torch"
if not exist "%~dp0temp" mkdir "%~dp0temp"
set "TEMP=%~dp0temp"
set "TMP=%~dp0temp"
set "GRADIO_TEMP_DIR=%~dp0temp\gradio"
echo Démarrage de Sosie... La page s'ouvre dans ton navigateur.
echo Ne ferme pas cette fenêtre tant que tu utilises Sosie.
env\Scripts\python.exe -m sosie.app
pause
