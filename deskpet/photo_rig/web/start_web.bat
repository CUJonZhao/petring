@echo off
rem Starts the dog site on this computer. Close this window to stop it.
setlocal
set "PYTHONUTF8=1"
if not defined DOG3D_HOME set "DOG3D_HOME=D:\ComfyUI\dog3d"
"%DOG3D_HOME%\venv\Scripts\python.exe" "%~dp0server.py" --home "%DOG3D_HOME%" %*
pause
