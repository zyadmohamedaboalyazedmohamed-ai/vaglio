@echo off
setlocal
cd /d "%~dp0"
title Vaglio - private CV screening

echo.
echo  ==========================================
echo    Vaglio - private CV screening (beta)
echo  ==========================================
echo.

where python >nul 2>nul
if errorlevel 1 (
  echo  [!] Python is not installed. Download it from https://www.python.org/downloads/
  echo      During setup tick "Add python.exe to PATH", then run start.bat again.
  pause & exit /b 1
)
where ollama >nul 2>nul
if errorlevel 1 (
  echo  [!] Ollama is not installed. Download it from https://ollama.com/download
  echo      then run start.bat again.
  pause & exit /b 1
)

rem Make sure the Ollama server is running
ollama list >nul 2>nul
if errorlevel 1 (
  echo  Starting Ollama...
  start "" /min ollama serve
  timeout /t 5 >nul
)

if not exist ".venv\Scripts\python.exe" (
  echo  Creating a private Python environment ^(first time only^)...
  python -m venv .venv
  if errorlevel 1 ( echo  [!] Could not create the environment. & pause & exit /b 1 )
)
call ".venv\Scripts\activate.bat"

if not exist ".venv\.installed" (
  echo  Installing requirements ^(first time only, a few minutes^)...
  python -m pip install --quiet --upgrade pip
  python -m pip install --quiet -r requirements.txt
  if errorlevel 1 ( echo  [!] Installing requirements failed. & pause & exit /b 1 )
  echo  Downloading the AI models ^(first time only, about 1 GB^)...
  ollama pull hf.co/LiquidAI/LFM2.5-350M-GGUF:Q4_K_M
  ollama pull qwen3.5:0.8b
  lit models pull ocria-nano 2>nul
  echo ok> ".venv\.installed"
)

echo.
echo  Vaglio is starting at http://127.0.0.1:8000  (close this window to stop it)
echo  Everything runs on this computer. Try it with the files in the "sample-cvs" folder.
echo.
start "" cmd /c "timeout /t 4 >nul & start http://127.0.0.1:8000"
python app.py
pause
