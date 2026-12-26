@echo off
REM EventFlow quick start for Windows: double-click this file, or run run.bat
cd /d "%~dp0"
if not exist venv (
  echo Creating virtual environment (first run only)...
  python -m venv venv
)
call venv\Scripts\activate
pip install -q -r requirements.txt
python manage.py migrate
echo.
echo Open http://127.0.0.1:8000/  (stop the server with Ctrl+C)
python manage.py runserver
