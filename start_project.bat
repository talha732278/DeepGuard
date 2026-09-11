@echo off
cd /d D:\deepfake-detector
call venv\Scripts\activate.bat
set HF_HOME=D:\huggingface_cache
set HF_HUB_DISABLE_XET=1
echo.
echo Environment ready. You're in D:\deepfake-detector with the venv active.
echo.
cmd /k
