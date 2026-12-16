@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "OMP_NUM_THREADS=4"
set "MKL_NUM_THREADS=4"
echo LinguaAI - Writing preview
echo Wait for "Application startup complete", then open http://127.0.0.1:8793/
echo Press Ctrl+C to stop the preview and release memory.
".venv\Scripts\python.exe" -B -X utf8 -m uvicorn writing_guided_preview:app --host 127.0.0.1 --port 8793 --workers 1 --no-access-log
if errorlevel 1 pause
