; Sosie - installateur Windows (NSIS). Fabriqué par GitHub Actions :
;   makensis /DVERSION=1.0.0 sosie.nsi   (depuis le dossier installateur, avec ..\publie\Sosie.exe déjà compilé)
; Installation pour l'utilisateur seul, sans droits administrateur, dans %LOCALAPPDATA%\Programs\Sosie :
; le moteur de voix doit pouvoir écrire dans son dossier (environnement Python, modèles, voix).
Unicode true
ManifestDPIAware true
SetCompressor /SOLID lzma

!ifndef VERSION
  !define VERSION "1.0.0"
!endif
!define NOM "Sosie"
!define EDITEUR "Damien Coussot"
!define CLE_DESINSTALLATION "Software\Microsoft\Windows\CurrentVersion\Uninstall\Sosie"

Name "${NOM}"
OutFile "..\Sosie-Setup-${VERSION}.exe"
InstallDir "$LOCALAPPDATA\Programs\Sosie"
InstallDirRegKey HKCU "Software\Sosie" "Dossier"
RequestExecutionLevel user
BrandingText "${NOM} ${VERSION}"
VIProductVersion "${VERSION}.0"
VIAddVersionKey /LANG=1036 "ProductName" "${NOM}"
VIAddVersionKey /LANG=1036 "CompanyName" "${EDITEUR}"
VIAddVersionKey /LANG=1036 "FileDescription" "Installation de Sosie"
VIAddVersionKey /LANG=1036 "FileVersion" "${VERSION}"
VIAddVersionKey /LANG=1036 "ProductVersion" "${VERSION}"
VIAddVersionKey /LANG=1036 "LegalCopyright" "${EDITEUR}"

!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "FileFunc.nsh"

!define MUI_ICON "..\app\Ressources\Sosie.ico"
!define MUI_UNICON "..\app\Ressources\Sosie.ico"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TITLE "Bienvenue dans l'installation de Sosie"
!define MUI_WELCOMEPAGE_TEXT "Sosie fait parler tes amis avec leur propre voix, avec leur accord : texte, soundboard et voix en direct pour Discord et tes jeux.$\r$\n$\r$\nL'installation de Sosie.exe ne prend que quelques secondes. Au premier lancement, Sosie prépare son moteur de voix tout seul : compte 20 à 45 minutes et environ 18 Go d'espace libre, une seule fois.$\r$\n$\r$\nAucun droit administrateur n'est demandé."
!define MUI_FINISHPAGE_RUN "$INSTDIR\Sosie.exe"
!define MUI_FINISHPAGE_RUN_TEXT "Lancer Sosie maintenant"
!define MUI_FINISHPAGE_TITLE "Sosie est installé"
!define MUI_FINISHPAGE_TEXT "Au premier lancement, Sosie prépare son moteur de voix : laisse la fenêtre ouverte et le PC connecté à internet."

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_LICENSE "..\LICENCES.md"
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "French"

;------------------------------------------------------------------------------------------------
; Sosie ouvert pendant une mise à jour ou une désinstallation : on prévient, puis on ferme seulement
; le Sosie de ce dossier (pas un autre programme du même nom) et son moteur, et on attend qu'ils soient
; vraiment arrêtés (fichiers libérés) avant de continuer. Le dossier passe par une variable
; d'environnement : aucun souci avec une apostrophe dans le nom d'utilisateur.
!define PS_SOSIE "$$d = $$env:SOSIE_DIR; $$p = @(Get-Process Sosie, python, pythonw -ErrorAction SilentlyContinue | Where-Object { $$_.Path -and $$_.Path.StartsWith($$d + '\', [StringComparison]::OrdinalIgnoreCase) })"
!macro FERMER_SOSIE un
Function ${un}FermerSosie
  System::Call 'kernel32::SetEnvironmentVariable(t "SOSIE_DIR", t "$INSTDIR")i'
  ; l'installateur est un programme 32 bits : son PowerShell par défaut aussi, et un programme 32 bits
  ; ne voit pas le chemin de Sosie.exe (64 bits). Sysnative donne le vrai PowerShell 64 bits.
  StrCpy $R9 "$WINDIR\Sysnative\WindowsPowerShell\v1.0\powershell.exe"
  ${IfNot} ${FileExists} "$R9"
    StrCpy $R9 "powershell.exe"
  ${EndIf}
  nsExec::Exec '"$R9" -NoProfile -ExecutionPolicy Bypass -Command "${PS_SOSIE}; if ($$p.Count) { exit 0 } else { exit 1 }"'
  Pop $0
  ${If} $0 == 0
    MessageBox MB_OKCANCEL|MB_ICONEXCLAMATION "Sosie est ouvert : il va être fermé, avec la soundboard et la voix en direct.$\r$\n$\r$\nOK pour continuer, Annuler pour arrêter." /SD IDOK IDOK fermer
    Abort
    fermer:
    nsExec::Exec '"$R9" -NoProfile -ExecutionPolicy Bypass -Command "${PS_SOSIE}; $$p | Stop-Process -Force -ErrorAction SilentlyContinue; $$fin = (Get-Date).AddSeconds(20); do { Start-Sleep -Milliseconds 300; ${PS_SOSIE} } while ($$p.Count -and (Get-Date) -lt $$fin); if ($$p.Count) { exit 1 } else { exit 0 }"'
    Pop $0
    ${If} $0 != 0
      MessageBox MB_OK|MB_ICONSTOP "Sosie n'a pas pu être fermé. Ferme-le toi-même, puis relance l'installation." /SD IDOK
      Abort
    ${EndIf}
  ${EndIf}
FunctionEnd
!macroend
!insertmacro FERMER_SOSIE ""
!insertmacro FERMER_SOSIE "un."

Function .onInit
  Call FermerSosie
FunctionEnd

Section "Sosie" SEC_SOSIE
  SectionIn RO
  SetOutPath "$INSTDIR"
  SetOverwrite on
  File "..\publie\Sosie.exe"

  ; moteur de voix (Python) : le code est remplacé à chaque mise à jour,
  ; l'environnement, les modèles et les voix restent (installer.bat ne refait que ce qui a changé)
  SetOutPath "$INSTDIR\moteur"
  File "..\installer.bat"
  File "..\lancer.bat"
  File "..\isoler.py"
  File "..\temps_reel_seedvc.py"
  File "..\temps_reel_applio.py"
  File "..\telecharger_seedvc.ps1"
  File "..\requirements.txt"
  File "..\contraintes.txt"
  File "..\contraintes_isolation.txt"
  File "..\config.exemple.json"
  File "..\LISEZMOI.md"
  File "..\LICENCES.md"
  File "..\PLAN_DE_TEST.md"
  ${IfNot} ${FileExists} "$INSTDIR\moteur\prononciations.json"
    File "..\prononciations.json"
  ${EndIf}
  SetOutPath "$INSTDIR\moteur\sosie"
  File "..\sosie\*.py"
  ; un nouveau code demande une vérification de l'installation au prochain lancement
  Delete "$INSTDIR\moteur\version_installee.txt"
  RMDir /r "$INSTDIR\moteur\sosie\__pycache__"

  SetOutPath "$INSTDIR"
  WriteUninstaller "$INSTDIR\Desinstaller.exe"
  CreateShortcut "$DESKTOP\Sosie.lnk" "$INSTDIR\Sosie.exe" "" "$INSTDIR\Sosie.exe" 0
  CreateDirectory "$SMPROGRAMS\Sosie"
  CreateShortcut "$SMPROGRAMS\Sosie\Sosie.lnk" "$INSTDIR\Sosie.exe" "" "$INSTDIR\Sosie.exe" 0
  CreateShortcut "$SMPROGRAMS\Sosie\Désinstaller Sosie.lnk" "$INSTDIR\Desinstaller.exe"

  WriteRegStr HKCU "Software\Sosie" "Dossier" "$INSTDIR"
  WriteRegStr HKCU "${CLE_DESINSTALLATION}" "DisplayName" "${NOM}"
  WriteRegStr HKCU "${CLE_DESINSTALLATION}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${CLE_DESINSTALLATION}" "Publisher" "${EDITEUR}"
  WriteRegStr HKCU "${CLE_DESINSTALLATION}" "DisplayIcon" "$INSTDIR\Sosie.exe"
  WriteRegStr HKCU "${CLE_DESINSTALLATION}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${CLE_DESINSTALLATION}" "UninstallString" '"$INSTDIR\Desinstaller.exe"'
  WriteRegStr HKCU "${CLE_DESINSTALLATION}" "QuietUninstallString" '"$INSTDIR\Desinstaller.exe" /S'
  WriteRegDWORD HKCU "${CLE_DESINSTALLATION}" "NoModify" 1
  WriteRegDWORD HKCU "${CLE_DESINSTALLATION}" "NoRepair" 1
  ${GetSize} "$INSTDIR" "/S=0K" $0 $1 $2
  IntFmt $0 "0x%08X" $0
  WriteRegDWORD HKCU "${CLE_DESINSTALLATION}" "EstimatedSize" "$0"
SectionEnd

Function un.onInit
  Call un.FermerSosie
FunctionEnd

Section "Uninstall"
  Delete "$DESKTOP\Sosie.lnk"
  RMDir /r "$SMPROGRAMS\Sosie"
  Delete "$INSTDIR\Sosie.exe"
  Delete "$INSTDIR\Desinstaller.exe"
  DeleteRegKey HKCU "${CLE_DESINSTALLATION}"
  DeleteRegKey HKCU "Software\Sosie"
  RMDir /r "$LOCALAPPDATA\Sosie\webview"
  RMDir "$LOCALAPPDATA\Sosie"

  ; voix créées, soundboard et modèles téléchargés (environ 18 Go) : on demande, et on garde par défaut
  ; (en silencieux, /S, tout est gardé : une réinstallation est alors immédiate)
  MessageBox MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON2 "Supprimer aussi tes voix, ta soundboard et les modèles téléchargés (environ 18 Go) ?$\r$\n$\r$\nNon : tout est gardé, et une réinstallation de Sosie sera immédiate." /SD IDNO IDYES tout_supprimer
  Goto fin
  tout_supprimer:
    RMDir /r "$INSTDIR\moteur"
  fin:
  RMDir "$INSTDIR"
SectionEnd
