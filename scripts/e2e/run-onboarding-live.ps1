# Live acceptance gate orchestrator for SmartTutor Phase 4.52
$ErrorActionPreference = "Continue"
$repoRoot = "D:\Project\DeepTutor-Product"
$webRoot = "$repoRoot\web"
$apiPort = 8331
$webPort = 3331
$apiUrl = "http://127.0.0.1:$apiPort"
$webUrl = "http://127.0.0.1:$webPort"
$installHome = "$repoRoot\.tmp-e2e-homes\onboarding"
$logDir = "$repoRoot\.tmp-e2e-homes\logs"
New-Item -ItemType Directory -Path $logDir -Force | Out-Null
New-Item -ItemType Directory -Path $installHome -Force | Out-Null

$env:DEEPTUTOR_HOME = $installHome
$env:DEEPTUTOR_PRODUCT_AUDIENCE = "adults_only"
$env:DEEPTUTOR_COURSE_FACTORY_PROVIDER = "deterministic-test-fake"
$env:DEEPTUTOR_QUESTION_DRAFTING_PROVIDER = "deterministic-test-fake"
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONUTF8 = "1"
$env:NEXT_PUBLIC_API_BASE = $apiUrl
$env:NEXT_PUBLIC_AUTH_ENABLED = "true"

Write-Host "=== Starting backend on $apiPort ==="
$backendLog = "$logDir\backend.log"
$frontendLog = "$logDir\frontend.log"
$backend = Start-Process -FilePath "$repoRoot\.venv\Scripts\python.exe" -ArgumentList "-m","uvicorn","deeptutor.api.main:app","--host","127.0.0.1","--port",$apiPort -WorkingDirectory $repoRoot -RedirectStandardOutput $backendLog -RedirectStandardError "$logDir\backend-err.log" -PassThru

# Wait for backend readiness
Write-Host "Waiting for backend readiness..."
$backendReady = $false
for ($i = 0; $i -lt 120; $i++) {
  try { $r = Invoke-WebRequest -Uri "$apiUrl/api/auth/status" -UseBasicParsing -ErrorAction SilentlyContinue; if ($r.StatusCode -eq 200) { $backendReady = $true; break } } catch {}
  Start-Sleep -Milliseconds 500
}
if (-not $backendReady) { Write-Host "Backend failed to start"; Get-Content $backendLog -Tail 50; exit 1 }
Write-Host "Backend ready"

Write-Host "=== Starting frontend on $webPort ==="
$frontend = Start-Process -FilePath "node" -ArgumentList "node_modules/next/dist/bin/next.js","start","--hostname","127.0.0.1","--port",$webPort -WorkingDirectory $webRoot -RedirectStandardOutput $frontendLog -RedirectStandardError "$logDir\frontend-err.log" -PassThru

# Wait for frontend readiness
Write-Host "Waiting for frontend readiness..."
$frontendReady = $false
for ($i = 0; $i -lt 120; $i++) {
  try { $r = Invoke-WebRequest -Uri "$webUrl/login" -UseBasicParsing -ErrorAction SilentlyContinue; if ($r.StatusCode -eq 200) { $frontendReady = $true; break } } catch {}
  Start-Sleep -Milliseconds 500
}
if (-not $frontendReady) { Write-Host "Frontend failed to start"; Get-Content $frontendLog -Tail 50; exit 1 }
Write-Host "Frontend ready"

Write-Host "=== Running Playwright onboarding suite ==="
$testLog = "$logDir\playwright.log"
$env:E2E_LIVE_API = $apiUrl
$env:E2E_LIVE_WEB = $webUrl
$env:E2E_TEST_ROOT = "$repoRoot\.tmp-e2e-homes"
$env:DEEPTUTOR_HOME = $installHome
$playwright = Start-Process -FilePath "node" -ArgumentList "node_modules/playwright/cli.js","test","--project=live-e2e","tests/e2e-live/onboarding.live.ts","--reporter=list,json" -WorkingDirectory $webRoot -RedirectStandardOutput $testLog -RedirectStandardError "$logDir\playwright-err.log" -PassThru
$playwright.WaitForExit()
$exitCode = $playwright.ExitCode
Write-Host "Playwright exit code: $exitCode"
$testOutput = Get-Content $testLog -Raw -ErrorAction SilentlyContinue
Write-Host "=== Playwright output ==="
Write-Host $testOutput

# Stop services
Write-Host "=== Stopping services ==="
Stop-Process -Id $frontend.Id -Force -ErrorAction SilentlyContinue
Stop-Process -Id $backend.Id -Force -ErrorAction SilentlyContinue

if ($exitCode -eq 0) { Write-Host "LIVE ACCEPTANCE: PASSED" } else { Write-Host "LIVE ACCEPTANCE: FAILED" }
exit $exitCode
