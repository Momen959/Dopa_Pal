@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"

set FORCE_BUILD=0
if /i "%~1"=="--build" set FORCE_BUILD=1
if /i "%~1"=="-b" set FORCE_BUILD=1

set DOCKER_BUILDKIT=1
set COMPOSE_DOCKER_CLI_BUILD=1

echo Starting dopaPal local stack + Electron desktop client...

if not exist .env (
    echo Creating .env from .env.example...
    copy .env.example .env >nul
)

docker info >nul 2>&1
if %errorlevel% neq 0 (
    echo Error: Docker is not running. Please start Docker Desktop and try again.
    pause
    exit /b 1
)

echo Cleaning stale containers (preserving database volumes)...
docker compose down --remove-orphans >nul 2>&1

REM Only rebuild backend image when missing, dependencies/Dockerfile changed, or --build is passed.
set NEED_BUILD=%FORCE_BUILD%
docker image inspect dopapal_system-backend >nul 2>&1
if %errorlevel% neq 0 set NEED_BUILD=1

set DEPS_HASH=
for /f "usebackq delims=" %%H in (`powershell -NoProfile -Command "$f = @('server/pyproject.toml','server/uv.lock','server/Dockerfile') | Where-Object { Test-Path $_ }; $s = ($f | ForEach-Object { (Get-FileHash $_ -Algorithm SHA256).Hash }) -join ''; if ($s) { [BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash([Text.Encoding]::UTF8.GetBytes($s))).Replace('-','') }"`) do set DEPS_HASH=%%H

set STAMP_FILE=.backend-deps.sha256
set PREV_HASH=
if exist "%STAMP_FILE%" set /p PREV_HASH=<"%STAMP_FILE%"
if not "%DEPS_HASH%"=="%PREV_HASH%" set NEED_BUILD=1

if "%NEED_BUILD%"=="1" (
    echo Building and starting backend services ^(uv wheel cache enabled^)...
    docker compose up -d --build
    if !errorlevel! neq 0 (
        echo Failed to start Docker backend containers.
        pause
        exit /b 1
    )
    if defined DEPS_HASH >"%STAMP_FILE%" echo %DEPS_HASH%
) else (
    echo Backend dependencies unchanged — reusing existing Docker image ^(pass --build to force^).
    docker compose up -d
    if !errorlevel! neq 0 (
        echo Failed to start Docker backend containers.
        pause
        exit /b 1
    )
)

echo Waiting for backend health at http://127.0.0.1:8000/health ...
powershell -NoProfile -Command "for ($i=0; $i -lt 30; $i++) { try { $r = Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 'http://127.0.0.1:8000/health'; if ($r.StatusCode -eq 200) { exit 0 } } catch {}; Start-Sleep -Seconds 1 }; exit 1"
if %errorlevel% neq 0 (
    echo Warning: Backend did not respond healthy within 30s. Check 'docker compose logs backend'.
) else (
    echo Backend is healthy at http://localhost:8000/docs
)

findstr /i /r "^LLM_PROVIDER=ollama" .env >nul 2>&1
if %errorlevel% equ 0 (
    powershell -NoProfile -Command "try { Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 'http://127.0.0.1:11434/api/tags' | Out-Null; exit 0 } catch { exit 1 }"
    if %errorlevel% neq 0 (
        echo Note: LLM_PROVIDER=ollama is enabled, but local Ollama is not responding on port 11434.
        echo       Run 'ollama serve' if you want local LLM enrichment; deterministic fallback still works.
    )
)

where npm >nul 2>&1
if %errorlevel% neq 0 (
    echo Warning: npm / Node.js is not installed, so the Electron desktop client cannot be launched.
    echo Install Node.js 18+ and run: npm --prefix client install ^&^& npm --prefix client run dev
    echo.
    echo --- Streaming live backend logs [Press Ctrl+C to stop] ---
    docker compose logs -f backend
    exit /b 0
)

if not exist client\node_modules (
    echo Installing Electron client dependencies...
    call npm --prefix client install
    if %errorlevel% neq 0 (
        echo Failed to install client dependencies.
        pause
        exit /b 1
    )
)

echo.
echo dopaPal backend is up (API docs: http://localhost:8000/docs).
echo Launching Electron desktop client... [Press Ctrl+C to stop client]
echo To stop Docker backend later, run: docker compose down
echo.
set ELECTRON_RUN_AS_NODE=
call npm --prefix client run dev
