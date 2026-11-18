@echo off
setlocal
set DEEPTUTOR_HOME=D:\Project\DeepTutor-Product\.tmp-e2e-homes\debug-home
set DEEPTUTOR_PRODUCT_AUDIENCE=adults_only
set PYTHONIOENCODING=utf-8
set NEXT_PUBLIC_API_BASE=http://127.0.0.1:8331
set NEXT_PUBLIC_AUTH_ENABLED=true

echo Starting backend...
start "debug-backend" /b "D:\Project\DeepTutor-Product\.venv\Scripts\python.exe" -m uvicorn deeptutor.api.main:app --host 127.0.0.1 --port 8331

echo Waiting for backend...
for /L %%i in (1,1,30) do (
    curl -s -o nul http://127.0.0.1:8331/api/auth/status >nul 2>&1
    if !errorlevel! equ 0 goto backend_ok
    timeout /t 1 >nul
)
echo BACKEND FAILED
goto end

:backend_ok
echo Backend ready.

cd /d "D:\Project\DeepTutor-Product\web"
echo Starting frontend...
start "debug-frontend" /b node node_modules/next/dist/bin/next.js start --hostname 127.0.0.1 --port 3331

echo Waiting for frontend...
for /L %%i in (1,1,30) do (
    curl -s -o nul http://127.0.0.1:3331/login >nul 2>&1
    if !errorlevel! equ 0 goto frontend_ok
    timeout /t 1 >nul
)
echo FRONTEND FAILED
goto end

:frontend_ok
echo Frontend ready.
echo SERVICES_READY

:end
