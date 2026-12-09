!macro NSIS_HOOK_PREINSTALL
  ExecWait "$SYSDIR\taskkill.exe /F /T /IM nominatif-analyst-desktop.exe"
  ExecWait "$SYSDIR\taskkill.exe /F /T /IM nominatif-desktop-service.exe"
!macroend

!macro NSIS_HOOK_PREUNINSTALL
  ExecWait "$SYSDIR\taskkill.exe /F /T /IM nominatif-analyst-desktop.exe"
  ExecWait "$SYSDIR\taskkill.exe /F /T /IM nominatif-desktop-service.exe"
!macroend
