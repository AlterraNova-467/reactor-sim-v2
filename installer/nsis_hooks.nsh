; NSIS installer hooks for Reactor Sim v2.
; POSTINSTALL launches the hidden WSL2/OpenMC bootstrapper. The hook fails
; closed if the bootstrapper returns a non-zero exit code other than 3010
; (reboot required after enabling WSL2).

!macro NSIS_HOOK_PREINSTALL
  DetailPrint "Reactor Sim v2: preparing Windows install"
!macroend

!macro NSIS_HOOK_POSTINSTALL
  DetailPrint "Reactor Sim v2: starting hidden WSL2 and OpenMC bootstrap"
  StrCpy $1 "$INSTDIR\installer\bootstrap_wsl_openmc.ps1"
  ${If} ${FileExists} "$INSTDIR\resources\installer\bootstrap_wsl_openmc.ps1"
    StrCpy $1 "$INSTDIR\resources\installer\bootstrap_wsl_openmc.ps1"
  ${EndIf}
  nsExec::ExecToLog '"$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File "$1" -InstallRoot "$INSTDIR"'
  Pop $0
  ${If} $0 == 3010
    DetailPrint "WSL2 enablement requires a reboot. Re-run Reactor Sim v2 after restart to finish OpenMC setup."
  ${ElseIf} $0 != 0
    DetailPrint "WSL2/OpenMC bootstrap failed with exit code $0"
    Abort "WSL2/OpenMC bootstrap failed with exit code $0"
  ${EndIf}
!macroend

!macro NSIS_HOOK_PREUNINSTALL
  DetailPrint "Reactor Sim v2: uninstall starting"
!macroend

!macro NSIS_HOOK_POSTUNINSTALL
  DetailPrint "Reactor Sim v2: uninstall finished"
!macroend
