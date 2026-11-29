# Manual acceptance environment for Lernfaro (Phase 1J.3-C16).
#
# One command per operation, on a home that is completely separate from the
# repository's own data:
#
#   .\scripts\manual_acceptance.ps1 -Action start     # backend + frontend
#   .\scripts\manual_acceptance.ps1 -Action status    # health of both services
#   .\scripts\manual_acceptance.ps1 -Action open      # open the app in a browser
#   .\scripts\manual_acceptance.ps1 -Action stop      # stop only these services
#   .\scripts\manual_acceptance.ps1 -Action restart   # stop + start, data kept
#   .\scripts\manual_acceptance.ps1 -Action seed      # synthetic admin + learner
#   .\scripts\manual_acceptance.ps1 -Action reset     # archive + fresh home
#
# Nothing here touches D:\Project\DeepTutor-Product\data: the runtime home is
# -TestHome below, and every service is started with DEEPTUTOR_HOME pointing at it.
# Reset never deletes: it renames the home to <home>-reset-<timestamp>.

[CmdletBinding()]
param(
    [ValidateSet('start', 'status', 'open', 'stop', 'restart', 'seed', 'reset')]
    [string]$Action = 'status',
    [string]$TestHome = 'D:\AI\release-validation\c16\manual',
    [int]$BackendPort = 8410,
    [int]$FrontendPort = 3410,
    [switch]$ConfirmReset
)

$ErrorActionPreference = 'Stop'
$Repo = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$Python = Join-Path $Repo '.venv\Scripts\python.exe'
$Web = Join-Path $Repo 'web'
$Run = Join-Path $TestHome 'run'
$Logs = Join-Path $TestHome 'logs'
$Url = "http://127.0.0.1:$FrontendPort"
$ApiBase = "http://127.0.0.1:$BackendPort"

function Get-HomePath {
    if (-not (Test-Path $TestHome)) { New-Item -ItemType Directory -Path $TestHome -Force | Out-Null }
    foreach ($dir in @($Run, $Logs)) {
        if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
    }
    return (Resolve-Path $TestHome).Path
}

function Get-Pids {
    $pids = @{}
    foreach ($name in @('backend', 'frontend')) {
        $file = Join-Path $Run "$name.pid"
        if (Test-Path $file) {
            $value = (Get-Content $file -Raw).Trim()
            if ($value -match '^\d+$') { $pids[$name] = [int]$value }
        }
    }
    return $pids
}

function Test-Alive([int]$ProcessId) {
    return [bool](Get-Process -Id $ProcessId -ErrorAction SilentlyContinue)
}

function Test-Reachable([string]$Endpoint) {
    # The app root answers with a redirect to /login, so anything below 400
    # means the service is serving; only an error or no answer is a failure.
    try {
        $response = Invoke-WebRequest -Uri $Endpoint -UseBasicParsing -TimeoutSec 4 -MaximumRedirection 0
        return ($response.StatusCode -lt 400)
    } catch {
        $status = 0
        if ($_.Exception.Response) { $status = [int]$_.Exception.Response.StatusCode }
        return ($status -ge 200 -and $status -lt 400)
    }
}

function Wait-Health([string]$Endpoint, [int]$TimeoutSeconds = 60) {
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        if (Test-Reachable $Endpoint) { return $true }
        Start-Sleep -Seconds 2
    }
    return $false
}

function Set-SystemSettings {
    # The Product reads its ports from data/user/settings/system.json. Merging
    # instead of overwriting keeps any other setting the operator configured.
    $settingsDir = Join-Path $TestHome 'data\user\settings'
    if (-not (Test-Path $settingsDir)) { New-Item -ItemType Directory -Path $settingsDir -Force | Out-Null }
    $file = Join-Path $settingsDir 'system.json'
    $settings = @{}
    if (Test-Path $file) {
        try {
            # Plain ConvertFrom-Json keeps this working on Windows PowerShell 5.1,
            # which has no -AsHashtable.
            $existing = Get-Content $file -Raw | ConvertFrom-Json
            foreach ($property in $existing.PSObject.Properties) {
                $settings[$property.Name] = $property.Value
            }
        } catch { $settings = @{} }
    }
    $settings['backend_port'] = $BackendPort
    $settings['frontend_port'] = $FrontendPort
    ($settings | ConvertTo-Json -Depth 8) | Set-Content -Path $file -Encoding UTF8
}

function Start-Manual {
    $null = Get-HomePath
    Set-SystemSettings

    $pids = Get-Pids
    if ($pids['backend'] -and (Test-Alive $pids['backend'])) {
        Write-Host "backend already running (pid $($pids['backend']))"
    } else {
        $env:DEEPTUTOR_HOME = $TestHome
        $env:BACKEND_HOST = '127.0.0.1'
        $env:BACKEND_PORT = "$BackendPort"
        # The backend reads AUTH_ENABLED at import; the Next proxy reads
        # DEEPTUTOR_AUTH_ENABLED. Both are set so the two agree.
        $env:AUTH_ENABLED = 'true'
        $env:DEEPTUTOR_AUTH_ENABLED = 'true'
        $env:DEEPTUTOR_PRODUCT_AUDIENCE = 'adults_only'
        # Synthetic course and practice generation: the deterministic providers
        # spend nothing and contact no network. The manual environment must not
        # need a paid credential to be walked through.
        $env:DEEPTUTOR_COURSE_FACTORY_PROVIDER = 'deterministic-test-fake'
        $env:DEEPTUTOR_QUESTION_DRAFTING_PROVIDER = 'deterministic-test-fake'
        $env:PYTHONIOENCODING = 'utf-8'
        $backend = Start-Process -FilePath $Python `
            -ArgumentList '-m', 'deeptutor.api.run_server' `
            -WorkingDirectory $Repo `
            -RedirectStandardOutput (Join-Path $Logs 'backend.out.log') `
            -RedirectStandardError (Join-Path $Logs 'backend.err.log') `
            -PassThru -WindowStyle Hidden
        $backend.Id | Set-Content (Join-Path $Run 'backend.pid')
        Write-Host "backend started (pid $($backend.Id)) on $ApiBase"
    }

    if (-not (Test-Path (Join-Path $Web '.next'))) {
        throw "web\.next is missing: run 'npm run build' in web\ once, then start again."
    }

    $pids = Get-Pids
    if ($pids['frontend'] -and (Test-Alive $pids['frontend'])) {
        Write-Host "frontend already running (pid $($pids['frontend']))"
    } else {
        $env:DEEPTUTOR_API_BASE_URL = $ApiBase
        # The backend reads AUTH_ENABLED at import; the Next proxy reads
        # DEEPTUTOR_AUTH_ENABLED. Both are set so the two agree.
        $env:AUTH_ENABLED = 'true'
        $env:DEEPTUTOR_AUTH_ENABLED = 'true'
        $env:NEXT_TELEMETRY_DISABLED = '1'
        $next = Join-Path $Web 'node_modules\next\dist\bin\next'
        $frontend = Start-Process -FilePath 'node' `
            -ArgumentList "`"$next`"", 'start', '-p', "$FrontendPort" `
            -WorkingDirectory $Web `
            -RedirectStandardOutput (Join-Path $Logs 'frontend.out.log') `
            -RedirectStandardError (Join-Path $Logs 'frontend.err.log') `
            -PassThru -WindowStyle Hidden
        $frontend.Id | Set-Content (Join-Path $Run 'frontend.pid')
        Write-Host "frontend started (pid $($frontend.Id)) on $Url"
    }

    $backendReady = Wait-Health "$ApiBase/health"
    $frontendReady = Wait-Health $Url 90
    Write-Host "backend health:  $(if ($backendReady) { 'ok' } else { 'FAILED - see ' + (Join-Path $Logs 'backend.err.log') })"
    Write-Host "frontend health: $(if ($frontendReady) { 'ok' } else { 'FAILED - see ' + (Join-Path $Logs 'frontend.err.log') })"
    if ($backendReady -and $frontendReady) {
        Write-Host "open $Url with:  .\scripts\manual_acceptance.ps1 -Action open"
    }
}

function Stop-Manual {
    $pids = Get-Pids
    foreach ($name in @('frontend', 'backend')) {
        $processId = $pids[$name]
        if (-not $processId) { Write-Host "$name not running (no pid file)"; continue }
        if (-not (Test-Alive $processId)) {
            Write-Host "$name not running (pid $processId gone)"
            Remove-Item (Join-Path $Run "$name.pid") -ErrorAction SilentlyContinue
            continue
        }
        # Only the recorded process and its children: no pattern matching, so a
        # shell whose command line mentions "node" or "uvicorn" is never hit.
        $children = Get-CimInstance Win32_Process -Filter "ParentProcessId=$processId" -ErrorAction SilentlyContinue
        foreach ($child in $children) { Stop-Process -Id $child.ProcessId -Force -ErrorAction SilentlyContinue }
        Stop-Process -Id $processId -Force -ErrorAction SilentlyContinue
        Remove-Item (Join-Path $Run "$name.pid") -ErrorAction SilentlyContinue
        Write-Host "$name stopped (pid $processId)"
    }
}

function Show-Status {
    $pids = Get-Pids
    foreach ($name in @('backend', 'frontend')) {
        $processId = $pids[$name]
        $state = if ($processId -and (Test-Alive $processId)) { "running (pid $processId)" } else { 'stopped' }
        Write-Host ("{0,-9} {1}" -f $name, $state)
    }
    foreach ($pair in @(@('backend', "$ApiBase/health"), @('frontend', $Url))) {
        if (Test-Reachable $pair[1]) {
            Write-Host ("{0,-9} {1} -> serving" -f $pair[0], $pair[1])
        } else {
            Write-Host ("{0,-9} {1} -> unreachable" -f $pair[0], $pair[1])
        }
    }
    Write-Host "home      $TestHome"
    foreach ($name in @('backend.out.log', 'backend.err.log', 'frontend.out.log', 'frontend.err.log')) {
        $path = Join-Path $Logs $name
        if (Test-Path $path) { Write-Host "log       $path" }
    }
}

switch ($Action) {
    'start' { Start-Manual }
    'status' { Show-Status }
    'open' { Start-Process $Url; Write-Host "opened $Url" }
    'stop' { Stop-Manual }
    'restart' { Stop-Manual; Start-Sleep -Seconds 2; Start-Manual }
    'seed' {
        & $Python (Join-Path $Repo 'scripts\manual_acceptance_seed.py') --home $TestHome --api $ApiBase
        if ($LASTEXITCODE -ne 0) { throw "seeding failed (exit $LASTEXITCODE)" }
    }
    'reset' {
        if (-not $ConfirmReset) {
            throw "reset archives $TestHome and starts an empty one. Re-run with -ConfirmReset once you have saved any evidence you need."
        }
        Stop-Manual
        $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
        $archive = "$TestHome-reset-$stamp"
        Move-Item -Path $TestHome -Destination $archive
        Write-Host "previous home archived at $archive (nothing deleted)"
        Start-Manual
    }
}
