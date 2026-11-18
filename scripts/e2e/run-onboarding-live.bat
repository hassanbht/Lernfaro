@echo off
setlocal enabledelayedexpansion
set REPO_ROOT=D:\Project\DeepTutor-Product
set WEB_ROOT=%REPO_ROOT%\web
set API_PORT=8331
set WEB_PORT=3331
set API_URL=http://127.0.0.1:%API_PORT%
set WEB_URL=http://127.0.0.1:%WEB_PORT%
set INSTALL_HOME=%REPO_ROOT%\.tmp-e2e-homes\onboarding
set LOG_DIR=%REPO_ROOT%\.tmp-e2e-homes\logs

mkdir "%INSTALL_HOME%" 2>nul
mkdir "%LOG_DIR%" 2>nul

set DEEPTUTOR_HOME=%INSTALL_HOME%
set DEEPTUTOR_PRODUCT_AUDIENCE=adults_only
set DEEPTUTOR_COURSE_FACTORY_PROVIDER=deterministic-test-fake
set DEEPTUTOR_QUESTION_DRAFTING_PROVIDER=deterministic-test-fake
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1
set NEXT_PUBLIC_API_BASE=%API_URL%
set NEXT_PUBLIC_AUTH_ENABLED=true

echo ==========================================
echo Starting backend on %API_PORT%
echo ==========================================
start "backend" /b "%REPO_ROOT%\.venv\Scripts\python.exe" -m uvicorn deeptutor.api.main:app --host 127.0.0.1 --port %API_PORT% > "%LOG_DIR%\backend.log" 2>&1

echo Waiting for backend...
set /a bcount=0
:backend_wait
curl -s -o nul "%API_URL%/api/auth/status" >nul 2>&1
if errorlevel 1 (
    set /a bcount+=1
    if %bcount% lss 60 (
        timeout /t 1 >nul
        goto backend_wait
    ) else (
        echo Backend failed to start
        type "%LOG_DIR%\backend.log"
        exit /b 1
    )
)
echo Backend ready

echo ==========================================
echo Starting frontend on %WEB_PORT%
echo ==========================================
start "frontend" /b node node_modules/next/dist/bin/next.js start --hostname 127.0.0.1 --port %WEB_PORT% > "%LOG_DIR%\frontend.log" 2>&1

echo Waiting for frontend...
set /a fcount=0
:frontend_wait
curl -s -o nul "%WEB_URL%/login" >nul 2>&1
if errorlevel 1 (
    set /a fcount+=1
    if %fcount% lss 60 (
        timeout /t 1 >nul
        goto frontend_wait
    ) else (
        echo Frontend failed to start
        type "%LOG_DIR%\frontend.log"
        exit /b 1
    )
)
echo Frontend ready

echo ==========================================
echo Running Playwright onboarding suite
echo ==========================================
cd /d "%WEB_ROOT%"
set E2E_LIVE_API=%API_URL%
set E2E_LIVE_WEB=%WEB_URL%
set E2E_TEST_ROOT=%REPO_ROOT%\.tmp-e2e-homes
set DEEPTUTOR_HOME=%INSTALL_HOME%
node node_modules/playwright/cli.js test --project=live-e2e tests/e2e-live/onboarding.live.ts --reporter=list,json > "%LOG_DIR%\playwright.log" 2>&1
set PLAYWRIGHT_EXIT=%ERRORLEVEL%

echo Playwright exit code: %PLAYWRIGHT_EXIT%
type "%LOG_DIR%\playwright.log"

:: Stop services
echo ==========================================
echo Stopping services
echo ==========================================
taskkill /F /IM python.exe >nul 2>&1
taskkill /F /IM node.exe >nul 2>&1

if %PLAYWRIGHT_EXIT% equ 0 (
    echo LIVE ACCEPTANCE: PASSED
    exit /b 0
) else (
    echo LIVE ACCEPTANCE: FAILED
    exit /b 1
)
