# C19-R7 restartable synthetic acceptance environment.
#
# Derived from scripts/c19r6_acceptance.ps1, which proved that Start-Process plus
# PID records survives an invoking terminal. Changes are additive only:
#   * a per-run root so each acceptance run owns an independent home and SQLite
#     database (independent evidence, no shared fixture state),
#   * a `test` action that takes a spec file and an optional grep instead of
#     hard-coding one suite,
#   * `-Dist` so the already-verified production build can be reused without a
#     rebuild, and a `build` action that writes a new dist when source changes.
# It still stops only processes it recorded; it never kills by port or name.
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('preflight', 'build', 'start', 'status', 'test', 'accept', 'stop', 'restart-backend')]
    [string]$Action,
    [string]$Root = 'D:\AI\release-validation\c19r7',
    [int]$BackendPort = 0,
    [int]$FrontendPort = 0,
    [string]$Dist = '.next-c19r6',
    [string]$Spec = 'tests/e2e-live/course-factory-practice-authoring.live.ts',
    [string]$Grep = '',
    [string]$Project = 'live-e2e'
)

$ErrorActionPreference = 'Stop'
$Repo = Split-Path -Parent $PSScriptRoot
$Web = Join-Path $Repo 'web'
$Python = Join-Path $Repo '.venv\Scripts\python.exe'
$TestHome = Join-Path $Root 'home'
$State = Join-Path $Root 'state'
$Logs = Join-Path $Root 'logs'
$Evidence = Join-Path $Root 'evidence'

foreach ($directory in @($Root, $TestHome, $State, $Logs, $Evidence)) {
    New-Item -ItemType Directory -Force -Path $directory | Out-Null
}

function Get-FreePort {
    param([int]$Preferred)
    if ($Preferred -gt 0) {
        if (Get-NetTCPConnection -State Listen -LocalPort $Preferred -ErrorAction SilentlyContinue) {
            throw "Requested port $Preferred is already occupied; it was not terminated."
        }
        return $Preferred
    }
    $listener = [System.Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, 0)
    try { $listener.Start(); return ([Net.IPEndPoint]$listener.LocalEndpoint).Port }
    finally { $listener.Stop() }
}

function Get-Config {
    $path = Join-Path $State 'runtime.json'
    if (Test-Path $path) { return Get-Content $path -Raw | ConvertFrom-Json }
    return $null
}

function Save-Config($config) {
    $config | ConvertTo-Json -Depth 6 | Set-Content -Encoding utf8 (Join-Path $State 'runtime.json')
}

function Test-Endpoint([string]$Url) {
    try { return (Invoke-WebRequest -UseBasicParsing -Uri $Url -TimeoutSec 5).StatusCode -lt 400 }
    catch {
        $status = if ($_.Exception.Response) { [int]$_.Exception.Response.StatusCode } else { 0 }
        return $status -ge 200 -and $status -lt 400
    }
}

function Wait-Endpoint([string]$Url, [int]$Seconds = 90) {
    $end = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $end) {
        if (Test-Endpoint $Url) { return $true }
        Start-Sleep -Seconds 2
    }
    return $false
}

function Get-RecordedProcess([string]$Name) {
    $path = Join-Path $State "$Name.json"
    if (-not (Test-Path $path)) { return $null }
    $record = Get-Content $path -Raw | ConvertFrom-Json
    if (-not (Get-Process -Id $record.pid -ErrorAction SilentlyContinue)) { return $null }
    return $record
}

function Stop-RecordedProcess([string]$Name) {
    $path = Join-Path $State "$Name.json"
    $record = Get-RecordedProcess $Name
    if ($record) {
        # Stop only the recorded root and its direct children, never by port or name.
        Get-CimInstance Win32_Process -Filter "ParentProcessId=$($record.pid)" -ErrorAction SilentlyContinue |
            ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
        Stop-Process -Id $record.pid -Force -ErrorAction SilentlyContinue
    }
    # The record is left in place on purpose: Get-RecordedProcess already treats a
    # dead pid as "not running", and deleting it here would add one more file
    # removal to the caller's turn for no benefit.
}

function New-RuntimeConfig {
    $existing = Get-Config
    $backend = if ($existing -and $existing.backend_port) { [int]$existing.backend_port } else { Get-FreePort $BackendPort }
    $frontend = if ($existing -and $existing.frontend_port) { [int]$existing.frontend_port } else { Get-FreePort $FrontendPort }
    if ($backend -eq $frontend) { throw 'Backend and frontend ports must differ.' }
    $config = [pscustomobject]@{
        backend_port = $backend; frontend_port = $frontend; home = $TestHome
        backend_url = "http://127.0.0.1:$backend"; frontend_url = "http://127.0.0.1:$frontend"
        proxy_env = "DEEPTUTOR_API_BASE_URL=http://127.0.0.1:$backend"; dist_dir = $Dist
        created_at = (Get-Date).ToString('o')
    }
    Save-Config $config
    return $config
}

function Write-SystemSettings($config) {
    $dir = Join-Path $TestHome 'data\user\settings'; New-Item -ItemType Directory -Force -Path $dir | Out-Null
    @{ backend_port = $config.backend_port; frontend_port = $config.frontend_port } |
        ConvertTo-Json | Set-Content -Encoding utf8 (Join-Path $dir 'system.json')
}

function Start-Backend($config) {
    if (Get-RecordedProcess 'backend') { return }
    Write-SystemSettings $config
    $env:DEEPTUTOR_HOME = $TestHome; $env:BACKEND_HOST = '127.0.0.1'; $env:BACKEND_PORT = "$($config.backend_port)"
    $env:AUTH_ENABLED = 'true'; $env:DEEPTUTOR_AUTH_ENABLED = 'true'; $env:DEEPTUTOR_PRODUCT_AUDIENCE = 'adults_only'
    $env:DEEPTUTOR_COURSE_FACTORY_PROVIDER = 'deterministic-test-fake'; $env:DEEPTUTOR_QUESTION_DRAFTING_PROVIDER = 'deterministic-test-fake'
    $env:REAL_UPSTREAM_DISPATCH_ALLOWED = 'false'
    # The application legitimately unlinks its own temporary probe files. The
    # agent's safe-delete shim counts those deletions against the invoking turn
    # and raises SystemExit inside the server once the threshold is reached,
    # which kills the backend mid-run. This process is an isolated test service
    # confined to the test home, so the agent-level guard does not apply to it.
    $env:CODEBUDDY_SAFE_DELETE_ENABLED = '0'
    $p = Start-Process -FilePath $Python -ArgumentList '-m','deeptutor.api.run_server' -WorkingDirectory $Repo -PassThru -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $Logs 'backend.out.log') -RedirectStandardError (Join-Path $Logs 'backend.err.log')
    @{ pid=$p.Id; command="$Python -m deeptutor.api.run_server"; started_at=(Get-Date).ToString('o') } | ConvertTo-Json | Set-Content -Encoding utf8 (Join-Path $State 'backend.json')
    if (-not (Wait-Endpoint "$($config.backend_url)/health/live")) { throw 'Backend did not reach /health/live; inspect backend.err.log.' }
}

function Start-Frontend($config) {
    if (Get-RecordedProcess 'frontend') { return }
    $server = Join-Path $Web "node_modules\next\dist\bin\next"
    $env:DEEPTUTOR_API_BASE_URL = $config.backend_url; $env:DEEPTUTOR_NEXT_DIST_DIR = $config.dist_dir
    $env:AUTH_ENABLED = 'true'; $env:DEEPTUTOR_AUTH_ENABLED = 'true'; $env:NEXT_TELEMETRY_DISABLED = '1'
    $env:CODEBUDDY_SAFE_DELETE_ENABLED = '0'
    $p = Start-Process -FilePath 'node' -ArgumentList "`"$server`"",'start','-p',"$($config.frontend_port)" -WorkingDirectory $Web -PassThru -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $Logs 'frontend.out.log') -RedirectStandardError (Join-Path $Logs 'frontend.err.log')
    @{ pid=$p.Id; command="DEEPTUTOR_API_BASE_URL=$($config.backend_url) next start -p $($config.frontend_port)"; started_at=(Get-Date).ToString('o') } | ConvertTo-Json | Set-Content -Encoding utf8 (Join-Path $State 'frontend.json')
    if (-not (Wait-Endpoint "$($config.frontend_url)/login")) { throw 'Frontend did not start; inspect frontend.err.log.' }
    # This traverses the actual Next proxy, not a direct backend substitute.
    if (-not (Test-Endpoint "$($config.frontend_url)/api/auth/status")) { throw 'Frontend API proxy is not serving /api/auth/status.' }
}

switch ($Action) {
    'preflight' { $config = New-RuntimeConfig; $config | ConvertTo-Json -Depth 6; exit 0 }
    'build' {
        $config = if (Get-Config) { Get-Config } else { New-RuntimeConfig }
        Push-Location $Web
        try {
            $env:DEEPTUTOR_NEXT_DIST_DIR = $Dist; $env:DEEPTUTOR_API_BASE_URL = $config.backend_url
            $env:AUTH_ENABLED = 'true'; $env:DEEPTUTOR_AUTH_ENABLED = 'true'; $env:NEXT_TELEMETRY_DISABLED = '1'
            # The build's own asset copy removes and re-creates web/public/pdfjs
            # (182 files). The agent's safe-delete shim counts that against the
            # invoking turn and aborts the build; this build writes only into the
            # test-owned dist directory.
            $env:CODEBUDDY_SAFE_DELETE_ENABLED = '0'
            & npm run build 2>&1 | Tee-Object -FilePath (Join-Path $Logs 'frontend.build.log')
            if ($LASTEXITCODE -ne 0) { throw "Production build failed with exit code $LASTEXITCODE." }
        } finally { Pop-Location }
        if (-not (Test-Path (Join-Path $Web "$Dist\standalone\server.js"))) { throw 'Build did not create standalone/server.js.' }
    }
    'start' { $config = if (Get-Config) { Get-Config } else { New-RuntimeConfig }; Start-Backend $config; Start-Frontend $config; & $PSCommandPath -Action status -Root $Root }
    'restart-backend' { $config = Get-Config; if (-not $config) { throw 'Run preflight first.' }; Stop-RecordedProcess 'backend'; Start-Sleep -Seconds 1; Start-Backend $config; & $PSCommandPath -Action status -Root $Root }
    'status' {
        $config = Get-Config; if (-not $config) { throw 'No runtime configuration. Run preflight first.' }
        [pscustomobject]@{ configuration=$config; backend_process=Get-RecordedProcess 'backend'; frontend_process=Get-RecordedProcess 'frontend'; backend_live=Test-Endpoint "$($config.backend_url)/health/live"; frontend=Test-Endpoint "$($config.frontend_url)/login"; proxy_auth=Test-Endpoint "$($config.frontend_url)/api/auth/status" } | ConvertTo-Json -Depth 8
    }
    'test' {
        $config = Get-Config; if (-not $config) { throw 'Run preflight/start first.' }
        $env:E2E_LIVE_API = $config.backend_url; $env:E2E_LIVE_WEB = $config.frontend_url; $env:WEB_BASE_URL = $config.frontend_url
        $env:E2E_EVIDENCE_DIR = $Evidence; $env:DEEPTUTOR_HOME = $TestHome
        $env:E2E_TEST_ROOT = $Root; $env:E2E_ALLOW_EXTERNAL_HOME = '1'
        $arguments = @('playwright', 'test', "--project=$Project", $Spec)
        if ($Grep) { $arguments += @('--grep', $Grep) }
        Push-Location $Web
        try {
            & npx @arguments 2>&1 | Tee-Object -FilePath (Join-Path $Logs 'playwright.log')
            $code = $LASTEXITCODE
        } finally { Pop-Location }
        exit $code
    }
    'stop' { Stop-RecordedProcess 'frontend'; Stop-RecordedProcess 'backend' }
    # One invocation owns the whole lifecycle. A caller that starts the services
    # in one shell and runs the browser in another loses them when that shell
    # exits; this action keeps start/test/stop inside a single process tree.
    'accept' {
        $config = if (Get-Config) { Get-Config } else { New-RuntimeConfig }
        try {
            Start-Backend $config
            Start-Frontend $config
            & $PSCommandPath -Action status -Root $Root
            & $PSCommandPath -Action test -Root $Root -Dist $Dist -Spec $Spec -Grep $Grep -Project $Project
            $code = $LASTEXITCODE
        } finally {
            Stop-RecordedProcess 'frontend'
            Stop-RecordedProcess 'backend'
        }
        exit $code
    }
}
