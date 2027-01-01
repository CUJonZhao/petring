@echo off
rem Drag one or more dog photos onto this file.
setlocal
set "PYTHONUTF8=1"
if not defined DOG3D_HOME set "DOG3D_HOME=D:\ComfyUI\dog3d"
if "%~1"=="" (
  echo Drag a dog photo onto this file.
  pause
  exit /b 1
)
"%DOG3D_HOME%\venv\Scripts\python.exe" "%~dp0make_dog.py" %* --home "%DOG3D_HOME%"
pause
