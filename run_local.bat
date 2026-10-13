@echo off
REM run_local.bat - run IdeaGraph on Windows. Double-click, or from a terminal:
REM   run_local.bat          install into .venv (first time only) and start the app
REM   run_local.bat --demo   use the built-in stand-in LLM: no API key needed
setlocal EnableDelayedExpansion
cd /d "%~dp0"

set PORT=8510
set DEMO=0
:args
if "%~1"=="" goto run
if /I "%~1"=="--demo" set DEMO=1
if /I "%~1"=="--port" (
  set PORT=%~2
  shift
)
shift
goto args

:run
where py >nul 2>&1 && (set PY=py -3) || (set PY=python)
%PY% -c "import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)" 2>nul || (
  echo Python 3.10 or newer is required. Install it from https://www.python.org/downloads/ ^(tick "Add to PATH"^) and rerun.
  pause & exit /b 1
)

if not exist .venv (
  echo ^> creating .venv
  %PY% -m venv .venv || (pause & exit /b 1)
)
call .venv\Scripts\activate.bat

if not "%IDEAGRAPH_SKIP_INSTALL%"=="1" (
  if not exist .venv\.installed (
    echo ^> installing dependencies ^(first run takes a few minutes^)
    python -m pip install --upgrade pip >nul
    python -m pip install torch --index-url https://download.pytorch.org/whl/cpu || (pause & exit /b 1)
    python -m pip install -r requirements.txt || (pause & exit /b 1)
    type nul > .venv\.installed
  )
)

if not exist .env (
  copy .env.example .env >nul
  echo ^> created .env from .env.example - add your provider key there ^(IDEAGRAPH_PROVIDER + *_API_KEY^).
)
if not exist data mkdir data
if not exist output mkdir output
if not defined IDEAGRAPH_SINGLE_USER set IDEAGRAPH_SINGLE_USER=1

if "%DEMO%"=="1" (
  start "IdeaGraph stand-in LLM" /min python -m tools.stub_llm --port 8099
  set IDEAGRAPH_PROVIDER=kimi
  set IDEAGRAPH_MODEL=stub-1
  set KIMI_BASE_URL=http://127.0.0.1:8099/v1
  set KIMI_API_KEY=sk-local-stub
  set NO_PROXY=127.0.0.1,localhost
  echo ^> demo mode: stand-in LLM on port 8099 ^(placeholder ideas, no key needed^)
)

echo ^> IdeaGraph -^> http://localhost:%PORT%   ^(close this window to stop^)
python -m streamlit run app.py --server.port %PORT% --server.address 127.0.0.1 --browser.gatherUsageStats false
pause
