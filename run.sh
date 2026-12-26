#!/bin/bash
# EventFlow quick start for macOS / Linux:  bash run.sh
cd "$(dirname "$0")"
if [ ! -d venv ]; then
  echo "Creating virtual environment (first run only)..."
  python3 -m venv venv || { echo "Could not create venv. Is Python 3 installed?"; exit 1; }
fi
source venv/bin/activate
pip install -q -r requirements.txt || { echo "pip install failed. Check your internet connection."; exit 1; }
python manage.py migrate
echo ""
echo "Open http://127.0.0.1:8000/  (stop the server with Ctrl+C)"
python manage.py runserver
