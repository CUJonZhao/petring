@echo off
rem Run once: a separate Python 3.13 with Blender's bpy, used to put the skeleton into a dog. Needs setup_generator.bat first.
setlocal
set "PYTHONUTF8=1"
if not defined DOG3D_HOME set "DOG3D_HOME=D:\ComfyUI\dog3d"
set "PY=%DOG3D_HOME%\venv\Scripts\python.exe"
set "RIG=%DOG3D_HOME%\rig"
set "UV_CACHE_DIR=%DOG3D_HOME%\uv-cache"
set "UV_PYTHON_INSTALL_DIR=%DOG3D_HOME%\python"
set "UV_LINK_MODE=copy"
if exist "%DOG3D_HOME%\setup_web_done.txt" del "%DOG3D_HOME%\setup_web_done.txt"
"%PY%" -m pip install --disable-pip-version-check uv==0.14.0 || goto failed
if not exist "%RIG%\Scripts\python.exe" ( "%PY%" -m uv venv --managed-python --python 3.13 "%RIG%" || goto failed )
"%PY%" -m uv pip install --python "%RIG%\Scripts\python.exe" bpy==5.3.1 || goto failed
"%RIG%\Scripts\python.exe" -c "import bpy; print('[setup] Blender', bpy.app.version_string)" || goto failed
if exist "%UV_CACHE_DIR%" rmdir /s /q "%UV_CACHE_DIR%"
echo ok> "%DOG3D_HOME%\setup_web_done.txt"
echo [setup] ready. Start the site with start_web.bat
pause
exit /b 0
:failed
echo failed> "%DOG3D_HOME%\setup_web_done.txt"
echo [setup] this step failed; run this file again to continue
pause
exit /b 1
