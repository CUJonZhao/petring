@echo off
rem Installs a separate ComfyUI with TRELLIS.2. Downloads about 9 GB of models plus PyTorch.
setlocal
set "PYTHONUTF8=1"
if not defined DOG3D_HOME set "DOG3D_HOME=D:\ComfyUI\dog3d"
set "BASE=D:\ComfyUI\venv\Scripts\python.exe"
if not exist "%BASE%" set "BASE=python"
"%BASE%" "%~dp0setup_generator.py" "%DOG3D_HOME%"
pause
