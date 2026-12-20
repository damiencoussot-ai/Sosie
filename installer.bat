@echo off
rem La fenêtre reste ouverte quoi qu'il arrive, pour pouvoir lire les messages
if not defined SOSIE_AUTO if not "%SOSIE_FENETRE%"=="1" (
  set "SOSIE_FENETRE=1"
  cmd /k ""%~f0" %*"
  exit /b
)
setlocal
chcp 65001 >nul
rem Windows PowerShell doit charger SES modules, même si l'installation est lancée depuis PowerShell 7
set "PSModulePath="
title Installation de Sosie
cd /d "%~dp0"
rem Repère « tout est prêt » : effacé ici, réécrit seulement si tout réussit
if exist installation_ok.txt del installation_ok.txt

echo ==========================================================
echo   Installation de Sosie - tout se fait en un seul clic
echo   Si elle est interrompue, relance-la : elle reprend là
echo   où elle s'était arrêtée.
echo ==========================================================
echo.

rem ---------- Le dossier convient-il ? ----------
echo "%~dp0" | findstr /i "OneDrive Dropbox" >nul && (
  echo [ATTENTION] Sosie est dans un dossier synchronisé : OneDrive ou Dropbox.
  echo             Les modèles, plusieurs Go, seraient envoyés sur internet et des fichiers bloqués.
  echo             Déplace le dossier Sosie dans C:\Sosie par exemple, puis relance.
  call :PAUSE & exit /b 1
)
echo "%~dp0" | findstr /i /c:"Program Files" >nul && (
  echo [ATTENTION] Sosie ne peut pas écrire dans Program Files.
  echo             Déplace le dossier Sosie dans C:\Sosie par exemple, puis relance.
  call :PAUSE & exit /b 1
)
echo test> "%~dp0.ecriture_test" 2>nul
if not exist "%~dp0.ecriture_test" (
  echo [ERREUR] Impossible d'écrire dans ce dossier. Déplace Sosie dans C:\Sosie puis relance.
  call :PAUSE & exit /b 1
)
del "%~dp0.ecriture_test" >nul 2>&1

rem Tout reste dans le dossier de Sosie (modèles, fichiers temporaires) :
rem l'espace vérifié est donc bien celui qui sera utilisé.
set "HF_HOME=%~dp0modeles\hf"
set "TORCH_HOME=%~dp0modeles\torch"
if not exist "%~dp0temp" mkdir "%~dp0temp"
set "TEMP=%~dp0temp"
set "TMP=%~dp0temp"

rem ================= [1/7] Vérifications =================
echo [1/7] Vérifications...
set "MODELES_OK=1"
set "PYEXE="
set "PYARG="
py -3.12 --version >nul 2>&1 && (set "PYEXE=py" & set "PYARG=-3.12")
if not defined PYEXE if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "PYEXE=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not defined PYEXE python -c "import sys; sys.exit(0 if sys.version_info[:2]==(3,12) else 1)" >nul 2>&1 && set "PYEXE=python"
if defined PYEXE goto PYTHON_OK
echo       Python 3.12 absent : installation automatique, sans droits administrateur...
winget install -e --id Python.Python.3.12 --scope user --silent --accept-package-agreements --accept-source-agreements
if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "PYEXE=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not defined PYEXE goto PAS_DE_PYTHON
:PYTHON_OK
echo       Python : OK

set "MODE=%~1"
if "%MODE%"=="" goto MODE_AUTO
if /i "%MODE%"=="nvidia" goto MODE_CHOISI
if /i "%MODE%"=="amd" goto MODE_CHOISI
if /i "%MODE%"=="cpu" goto MODE_CHOISI
echo [ERREUR] Mode inconnu : "%MODE%". Utilise installer.bat, ou installer.bat nvidia / amd / cpu.
call :PAUSE & exit /b 1

:MODE_AUTO
set "GPU=aucune"
for /f "usebackq delims=" %%G in (`powershell -NoProfile -Command "(Get-CimInstance Win32_VideoController).Name -join ' / '"`) do set "GPU=%%G"
rem un « & » dans un nom de carte casserait les lignes suivantes : on le remplace
set "GPU=%GPU:&=et%"
echo       Cartes graphiques : %GPU%
set MODE=cpu
echo "%GPU%" | findstr /i "Radeon" >nul && set MODE=amd
echo "%GPU%" | findstr /i "NVIDIA" >nul && set MODE=nvidia
:MODE_CHOISI
echo       Mode : %MODE%

if defined SOSIE_ESSAI goto ESPACE_OK
set "LETTRE=%~d0"
set "LETTRE=%LETTRE:~0,1%"
set "LIBRE="
for /f "usebackq delims=" %%L in (`powershell -NoProfile -Command "[math]::Floor((Get-PSDrive -Name '%LETTRE%').Free / 1GB)"`) do set "LIBRE=%%L"
if not defined LIBRE (
  echo [ATTENTION] Impossible de mesurer l'espace libre sur %LETTRE%: - il faut environ 18 Go.
  echo             Appuie sur une touche pour continuer quand même, ou ferme la fenêtre.
  call :PAUSE
  goto ESPACE_OK
)
echo       Espace libre sur %LETTRE%: : %LIBRE% Go - 18 Go nécessaires, tout reste dans ce dossier
if %LIBRE% LSS 18 goto PAS_D_ESPACE
:ESPACE_OK
echo.

if exist env\Scripts\python.exe goto ENV_OK
echo       Création de l'environnement...
if exist env rmdir /s /q env
"%PYEXE%" %PYARG% -m venv env
if not exist env\Scripts\python.exe goto ECHEC_ENV
:ENV_OK
set "PY=env\Scripts\python.exe"
"%PY%" -m pip install --upgrade pip wheel >nul 2>&1
rem uv : télécharge en parallèle, 2 à 3 fois plus rapide que pip. Si uv manque ou échoue, pip prend le relais.
rem Son cache reste dans le dossier de Sosie et est vidé à la fin.
set "UV_CACHE_DIR=%~dp0temp\uv"
set "UV_LINK_MODE=copy"
set "UV_HTTP_TIMEOUT=300"
set "UV_NO_PROGRESS=1"
set "UV="
if not exist env\Scripts\uv.exe "%PY%" -m pip install uv==0.14.0 >nul 2>&1
if exist env\Scripts\uv.exe set "UV=%~dp0env\Scripts\uv.exe"
if defined UV echo       Installateur rapide uv prêt.

rem ================= [2/7] Moteur de calcul (PyTorch) =================
echo [2/7] Moteur de calcul pour le mode %MODE% - le plus long : plusieurs minutes...
if /i "%MODE%"=="cpu" goto TORCH_CPU_DEJA
call :VERIF_GPU >nul 2>&1 && (echo       Déjà installé et fonctionnel, étape sautée. & goto DEPS)
"%PY%" -m pip uninstall -y torch torchaudio >nul 2>&1
if /i "%MODE%"=="nvidia" goto NVIDIA
goto AMD

:NVIDIA
call :UV_TORCH cu128 || "%PY%" -m pip install torch==2.9.1 torchaudio==2.9.1 --index-url https://download.pytorch.org/whl/cu128
call :VERIF_GPU && goto DEPS_REFAIRE
echo       Le pilote NVIDIA semble trop ancien : essai avec CUDA 12.6...
"%PY%" -m pip uninstall -y torch torchaudio >nul 2>&1
call :UV_TORCH cu126 || "%PY%" -m pip install torch==2.9.1 torchaudio==2.9.1 --index-url https://download.pytorch.org/whl/cu126
call :VERIF_GPU && goto DEPS_REFAIRE
echo [ATTENTION] Carte NVIDIA inutilisable : passage en mode processeur.
echo             Mets à jour le pilote NVIDIA puis relance installer.bat.
goto CPU_FORCE

:AMD
echo       Cartes compatibles : Radeon RX 7000 / RX 9000 récentes, pilote AMD 26.2.2 ou plus.
set "R=https://repo.radeon.com/rocm/windows/rocm-rel-7.2.1"
set "ROCM_PAQUETS="%R%/rocm_sdk_core-7.2.1-py3-none-win_amd64.whl" "%R%/rocm_sdk_devel-7.2.1-py3-none-win_amd64.whl" "%R%/rocm_sdk_libraries_custom-7.2.1-py3-none-win_amd64.whl" "%R%/rocm-7.2.1.tar.gz""
set "ROCM_TORCH="%R%/torch-2.9.1%%2Brocm7.2.1-cp312-cp312-win_amd64.whl" "%R%/torchaudio-2.9.1%%2Brocm7.2.1-cp312-cp312-win_amd64.whl""
if not defined UV goto AMD_PIP
"%UV%" pip install --python "%PY%" --no-cache %ROCM_PAQUETS% && "%UV%" pip install --python "%PY%" --no-cache %ROCM_TORCH% && goto AMD_VERIF
echo       uv a échoué : nouvel essai avec pip...
:AMD_PIP
"%PY%" -m pip install --no-cache-dir %ROCM_PAQUETS%
if errorlevel 1 goto AMD_KO
"%PY%" -m pip install --no-cache-dir %ROCM_TORCH%
if errorlevel 1 goto AMD_KO
:AMD_VERIF
call :VERIF_GPU && goto DEPS_REFAIRE
:AMD_KO
echo [ATTENTION] Carte AMD inutilisable : modèle non pris en charge ou pilote trop ancien.
echo             Passage en mode processeur. Avec le pilote AMD 26.2.2+, relance installer.bat.
goto CPU_FORCE

:TORCH_CPU_DEJA
rem Déjà la version processeur ? (une version carte graphique ne compte pas)
"%PY%" -c "import torch,sys; sys.exit(0 if torch.version.cuda is None and getattr(torch.version,'hip',None) is None else 1)" >nul 2>&1 && (echo       Déjà installé, étape sautée. & goto DEPS)
:CPU_FORCE
set MODE=cpu
"%PY%" -m pip uninstall -y torch torchaudio >nul 2>&1
call :UV_TORCH cpu || "%PY%" -m pip install torch==2.9.1 torchaudio==2.9.1 --index-url https://download.pytorch.org/whl/cpu
if errorlevel 1 goto ECHEC_RESEAU

:DEPS_REFAIRE
if exist env\deps_ok.txt del env\deps_ok.txt

rem ================= [3/7] Sosie et ses modules =================
:DEPS
echo.
echo [3/7] Sosie et ses modules - versions figées, testées ensemble...
copy /b requirements.txt+contraintes.txt env\deps_voulu.txt >nul
if not exist env\deps_ok.txt goto DEPS_INSTALLER
fc /b env\deps_ok.txt env\deps_voulu.txt >nul 2>&1 || goto DEPS_INSTALLER
rem Le repère ne suffit pas : on vérifie que tout est réellement présent et cohérent
"%PY%" -c "import importlib.metadata as m, sys; sys.exit(0 if m.version('chatterbox-tts')=='0.1.7' else 1)" >nul 2>&1 || goto DEPS_INSTALLER
"%PY%" -c "import chatterbox.mtl_tts, chatterbox.vc, gradio, faster_whisper, librosa, sounddevice, soundcard, pynput, sklearn, imageio_ffmpeg, qrcode, num2words, pyloudnorm, perth; assert perth.PerthImplicitWatermarker is not None" >nul 2>&1 || goto DEPS_INSTALLER
rem pip check se plaint toujours de chatterbox-tts : il demande torch 2.6, on utilise volontairement la 2.9.1.
rem Seules ses lignes sont ignorées ; tout autre conflit relance l'installation.
"%PY%" -m pip check > env\pip_check.txt 2>&1
findstr /v /b /c:"chatterbox-tts " /c:"No broken requirements" env\pip_check.txt | findstr /r "[a-z]" >nul && goto DEPS_INSTALLER
echo       Déjà à jour et vérifié, étape sautée.
goto ISOLATION
:DEPS_INSTALLER
call :UV_DEPS && goto DEPS_FAIT
if defined UV echo       uv a échoué : nouvel essai avec pip...
"%PY%" -m pip install --force-reinstall chatterbox-tts==0.1.7 --no-deps
if errorlevel 1 goto ECHEC_RESEAU
"%PY%" -m pip install -r requirements.txt -c contraintes.txt
if errorlevel 1 goto ECHEC_RESEAU
:DEPS_FAIT
copy /y env\deps_voulu.txt env\deps_ok.txt >nul

rem ================= [4/7] Isolation de la voix =================
:ISOLATION
echo.
echo [4/7] Module d'isolation de la voix - retire le son du jeu et la musique...
rem audio-separator a besoin de ffmpeg : on lui donne celui que Sosie a déjà, sans rien installer dans Windows
if not exist outils\ffmpeg.exe "%PY%" -c "import imageio_ffmpeg, shutil, os; os.makedirs('outils', exist_ok=True); shutil.copyfile(imageio_ffmpeg.get_ffmpeg_exe(), os.path.join('outils', 'ffmpeg.exe'))"
if not exist outils\ffmpeg.exe echo [ATTENTION] ffmpeg introuvable pour l'isolation de la voix.
if not exist env_isolation\Scripts\python.exe goto ISO_INSTALLER
if not exist env_isolation\iso_ok.txt goto ISO_INSTALLER
fc /b env_isolation\iso_ok.txt contraintes_isolation.txt >nul 2>&1 || goto ISO_INSTALLER
env_isolation\Scripts\python.exe -c "from audio_separator.separator import Separator; import audio_separator.separator.architectures.mdx_separator, audio_separator.separator.architectures.vr_separator" >nul 2>&1 || goto ISO_INSTALLER
echo       Déjà installé et vérifié, étape sautée.
goto SEEDVC
:ISO_INSTALLER
if exist env_isolation rmdir /s /q env_isolation
"%PYEXE%" %PYARG% -m venv env_isolation
env_isolation\Scripts\python.exe -m pip install --upgrade pip >nul 2>&1
rem audioread : audio-separator l'importe sans le déclarer, et librosa 1.0 ne l'apporte plus
rem onnxruntime-directml : l'isolation tourne sur la carte graphique (AMD ou NVIDIA), 5 à 10 fois plus vite.
rem Il remplace onnxruntime (version processeur) : les deux ne peuvent pas cohabiter.
call :UV_ISO || (env_isolation\Scripts\python.exe -m pip uninstall -y onnxruntime >nul 2>&1 & env_isolation\Scripts\python.exe -m pip install audio-separator onnxruntime-directml audioread -c contraintes_isolation.txt)
if not errorlevel 1 env_isolation\Scripts\python.exe -c "from audio_separator.separator import Separator; import audio_separator.separator.architectures.mdx_separator, audio_separator.separator.architectures.vr_separator"
if not errorlevel 1 copy /y contraintes_isolation.txt env_isolation\iso_ok.txt >nul
if errorlevel 1 (
  echo [ATTENTION] Module d'isolation non installé. Sosie marche quand même,
  echo             mais ne pourra pas retirer le son du jeu. Relance installer.bat plus tard.
  if exist env_isolation rmdir /s /q env_isolation
)

rem ================= [5/7] Voix en direct (Seed-VC) =================
:SEEDVC
echo.
echo [5/7] Moteur de voix en direct : Seed-VC, sans entraînement...
set "SEEDVC_VERSION=51383efd921027683c89e5348211d93ff12ac2a8"
rem empreinte du contenu de cette version : chaque fichier et son chemin, voir telecharger_seedvc.ps1
set "SEEDVC_EMPREINTE=52de38bac1677726114e82cdc17ac0d118f2ebbc42047bdbb6486cb3a9c07ad5"
if /i "%MODE%"=="cpu" (
  echo       Ignoré : la voix en direct a besoin d'une carte graphique NVIDIA ou AMD.
  goto APPLIO
)
if exist seedvc\version.txt (
  findstr /x /c:"%SEEDVC_VERSION%" seedvc\version.txt >nul && (echo       Déjà installé, étape sautée. & goto APPLIO)
)
if exist seedvc rmdir /s /q seedvc
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0telecharger_seedvc.ps1" -Version "%SEEDVC_VERSION%" -Empreinte "%SEEDVC_EMPREINTE%" -Temp "%TEMP%" -Destination "%~dp0seedvc"
if errorlevel 1 if exist seedvc rmdir /s /q seedvc
if not exist seedvc\real-time-gui.py (
  echo [ATTENTION] Seed-VC n'a pas pu être téléchargé. La voix en direct sera indisponible :
  echo             relance installer.bat plus tard.
  goto APPLIO
)
echo %SEEDVC_VERSION%> seedvc\version.txt
echo       Seed-VC installé - licence GPL-3.0.

rem ================= [5b/7] Entraînement des voix (Applio) =================
:APPLIO
echo.
echo [5b/7] Module d'entraînement des voix : la voix en direct la plus réaliste...
set "APPLIO_VERSION=23af57b680ed0eefff02a1ca106386cb4a142b98"
rem empreinte du contenu de cette version : chaque fichier et son chemin, voir telecharger_seedvc.ps1
set "APPLIO_EMPREINTE=799f260525f0369faa70bc60b9dd420751db1dc157393ba909a6c045db33d9b8"
if /i "%MODE%"=="cpu" if not defined SOSIE_ESSAI (
  echo       Ignoré : l'entraînement a besoin d'une carte graphique NVIDIA ou AMD.
  goto MODELES
)
if exist applio\version.txt (
  findstr /x /c:"%APPLIO_VERSION%" applio\version.txt >nul && (echo       Déjà installé, étape sautée. & goto MODELES)
)
rem les voix déjà entraînées sont rangées avec chaque voix (voix\...\modele) : rien n'est perdu ici
if exist applio rmdir /s /q applio
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0telecharger_seedvc.ps1" -Version "%APPLIO_VERSION%" -Empreinte "%APPLIO_EMPREINTE%" -Temp "%TEMP%" -Destination "%~dp0applio" -Depot "IAHispano/Applio" -Nom "Applio"
if errorlevel 1 if exist applio rmdir /s /q applio
if not exist applio\rvc\train\train.py (
  echo [ATTENTION] Le module d'entraînement n'a pas pu être téléchargé : relance l'installation plus tard.
  goto MODELES
)
echo %APPLIO_VERSION%> applio\version.txt
echo       Module d'entraînement installé - code d'Applio, licence MIT.

rem ================= [6/7] Téléchargement des modèles =================
:MODELES
if defined SOSIE_ESSAI goto VERIF_FINALE
echo.
echo [6/7] Téléchargement des modèles - environ 5,5 Go, une seule fois...
echo       Licences : Chatterbox, Whisper, audio-separator sous licence MIT - détail dans LICENCES.md
"%PY%" -m sosie.prechargement || set "MODELES_OK=0"
if exist env_isolation\Scripts\python.exe (
  env_isolation\Scripts\python.exe isoler.py --precharger || set "MODELES_OK=0"
)
if "%MODELES_OK%"=="0" (
  echo.
  echo [ATTENTION] Certains modèles n'ont pas pu être téléchargés : connexion coupée ?
  echo             Sosie marchera, mais les téléchargera au premier usage, ce qui sera long.
  echo             Conseil : relance installer.bat maintenant, il ne refera que ce qui manque.
)

rem ================= [7/7] Vérification finale =================
:VERIF_FINALE
echo.
echo [7/7] Vérification finale...
"%PY%" -m sosie.diagnostic
if not exist config.json copy config.exemple.json config.json >nul
echo %MODE%> mode.txt
rem le cache de uv a servi : on rend la place sur le disque
if defined UV "%UV%" cache clean >nul 2>&1
if not "%MODELES_OK%"=="0" echo ok> installation_ok.txt
echo.
echo ==========================================================
if "%MODELES_OK%"=="0" echo   Installation terminée, SAUF certains modèles : relance installer.bat.
if not "%MODELES_OK%"=="0" echo   Installation terminée ! Lance Sosie avec lancer.bat
echo ==========================================================
call :PAUSE
exit /b 0

rem ---------- Installations rapides avec uv : code 1 si uv est absent ou échoue (pip prend le relais) ----------
:UV_TORCH
if not defined UV exit /b 1
"%UV%" pip install --python "%PY%" torch==2.9.1 torchaudio==2.9.1 --index-url https://download.pytorch.org/whl/%1
exit /b %errorlevel%

:UV_DEPS
if not defined UV exit /b 1
"%UV%" pip install --python "%PY%" --reinstall-package chatterbox-tts chatterbox-tts==0.1.7 --no-deps || exit /b 1
"%UV%" pip install --python "%PY%" -r requirements.txt -c contraintes.txt
exit /b %errorlevel%

:UV_ISO
if not defined UV exit /b 1
"%UV%" pip uninstall --python env_isolation\Scripts\python.exe onnxruntime >nul 2>&1
"%UV%" pip install --python env_isolation\Scripts\python.exe audio-separator onnxruntime-directml audioread -c contraintes_isolation.txt
exit /b %errorlevel%

rem ---------- Pause, sauf quand Sosie.exe installe lui-même : personne à qui la demander ----------
:PAUSE
if not defined SOSIE_AUTO pause
exit /b 0

rem ---------- La carte graphique calcule-t-elle vraiment ? ----------
:VERIF_GPU
"%PY%" -c "import torch,sys; ok=torch.cuda.is_available(); print('      Carte graphique OK :', torch.cuda.get_device_name(0)) if ok else print('      Carte graphique non disponible'); x=(torch.ones(256,256,device='cuda')@torch.ones(256,256,device='cuda')).sum().item() if ok else 0; sys.exit(0 if ok and x==256**3 else 1)"
exit /b %errorlevel%

:PAS_DE_PYTHON
echo [ERREUR] Python 3.12 n'a pas pu être installé automatiquement.
echo Installe-le depuis python.org en cochant "Add python.exe to PATH", puis relance installer.bat.
call :PAUSE & exit /b 1
:PAS_D_ESPACE
echo [ERREUR] Pas assez de place : %LIBRE% Go libres, il en faut 18.
echo Libère de la place - Velox peut t'aider - puis relance installer.bat.
call :PAUSE & exit /b 1
:ECHEC_ENV
echo [ERREUR] Impossible de créer l'environnement Python.
call :PAUSE & exit /b 1
:ECHEC_RESEAU
echo [ERREUR] Un téléchargement a échoué. Vérifie ta connexion internet,
echo puis relance installer.bat : il reprendra là où il s'est arrêté.
call :PAUSE & exit /b 1
