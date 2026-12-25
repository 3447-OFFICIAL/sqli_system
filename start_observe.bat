@echo off
rem Run the proxy for one application with its own model, in observe mode: every statement is
rem forwarded to MySQL, and what would have been refused is only recorded. Nothing is blocked.
rem
rem   start_observe.bat wordpress [mysql host:port]    proxy on 127.0.0.1:3307
rem   start_observe.bat redmine   [mysql host:port]    proxy on 127.0.0.1:3308
rem
rem MySQL defaults to 127.0.0.1:3306. Point the application at the proxy port, without TLS.
rem Decisions go to data\observe.db with literals replaced by "?". To see them on the dashboard,
rem start the API with the same DATABASE_URL.
setlocal
cd /d "%~dp0"

set "PORT="
if "%~1"=="wordpress" set "PORT=3307"
if "%~1"=="redmine" set "PORT=3308"
if not defined PORT (
    echo Usage: start_observe.bat wordpress^|redmine [mysql host:port]
    exit /b 2
)
set "SERVER=%~2"
if not defined SERVER set "SERVER=127.0.0.1:3306"

set "PYTHON=.venv\Scripts\python.exe"
if not exist "%PYTHON%" set "PYTHON=venv\Scripts\python.exe"
set "HERE=%CD:\=/%"
set "DATABASE_URL=sqlite:///%HERE%/data/observe.db"
echo Observe mode, %~1 model: 127.0.0.1:%PORT% to %SERVER%. Nothing is blocked.
echo DATABASE_URL=%DATABASE_URL%

"%PYTHON%" -m semantiguard.proxy --mode observe --model data\models\live_%~1 --listen 127.0.0.1:%PORT% --server %SERVER%
