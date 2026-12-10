@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  py -3 -m venv .venv
  if errorlevel 1 python -m venv .venv
)
".venv\Scripts\python.exe" -m pip install -r requirements-app.txt
if errorlevel 1 exit /b %errorlevel%
if not "%NO_FOOD_ID%"=="1" (
  ".venv\Scripts\python.exe" -m pip install -r requirements-food.txt
  if errorlevel 1 exit /b 1
)
start "" http://localhost:5000
".venv\Scripts\python.exe" app\app.py %*
