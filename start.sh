#!/usr/bin/env bash
# Vaglio - private CV screening (beta). macOS / Linux launcher.
set -e
cd "$(dirname "$0")"

command -v python3 >/dev/null || { echo "Python 3 is not installed: https://www.python.org/downloads/"; exit 1; }
command -v ollama  >/dev/null || { echo "Ollama is not installed: https://ollama.com/download"; exit 1; }
ollama list >/dev/null 2>&1 || { echo "Starting Ollama..."; (ollama serve >/dev/null 2>&1 &); sleep 5; }

if [ ! -x .venv/bin/python ]; then
  echo "Creating a private Python environment (first time only)..."
  python3 -m venv .venv
fi
# shellcheck disable=SC1091
source .venv/bin/activate

if [ ! -f .venv/.installed ]; then
  echo "Installing requirements (first time only)..."
  python -m pip install --quiet --upgrade pip
  python -m pip install --quiet -r requirements.txt
  echo "Downloading the AI models (first time only, about 1 GB)..."
  ollama pull hf.co/LiquidAI/LFM2.5-350M-GGUF:Q4_K_M
  ollama pull qwen3.5:0.8b
  lit models pull ocria-nano || true
  touch .venv/.installed
fi

echo
echo "Vaglio is starting at http://127.0.0.1:8000 (Ctrl+C to stop)"
echo "Everything runs on this computer. Try it with the files in sample-cvs/."
( sleep 4; (command -v open >/dev/null && open http://127.0.0.1:8000) || (command -v xdg-open >/dev/null && xdg-open http://127.0.0.1:8000) || true ) &
python app.py
