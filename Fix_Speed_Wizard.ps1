[CmdletBinding()]
param()

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$ScriptDir = if ($PSScriptRoot) { $PSScriptRoot } else { Split-Path -Path $MyInvocation.MyCommand.Path -Parent }
$Rclone = Join-Path $ScriptDir 'bin\rclone.exe'
$RunnerCmd = Join-Path $ScriptDir 'Run_Move_Insta360.cmd'
$DownloadsDir = Join-Path $env:USERPROFILE 'Downloads'
$GcloudCandidates = @(
    (Join-Path $env:LOCALAPPDATA 'Google\Cloud SDK\google-cloud-sdk\bin\gcloud.cmd'),
    (Join-Path $env:ProgramFiles 'Google\Cloud SDK\google-cloud-sdk\bin\gcloud.cmd'),
    (Join-Path ${env:ProgramFiles(x86)} 'Google\Cloud SDK\google-cloud-sdk\bin\gcloud.cmd')
)
$Gcloud = $GcloudCandidates | Where-Object { $_ -and (Test-Path -LiteralPath $_) } | Select-Object -First 1

function Format-CmdArg {
    param([AllowEmptyString()][string]$Arg)
    if ($Arg.Length -eq 0) { return '""' }
    if ($Arg -notmatch '[\s"]') { return $Arg }
    return '"' + ($Arg -replace '(\\*)"', '$1$1\"' -replace '(\\+)$', '$1$1') + '"'
}

function Invoke-CaptureCmd {
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [string[]]$Arguments = @()
    )
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $FilePath
    $psi.Arguments = (($Arguments | ForEach-Object { Format-CmdArg $_ }) -join ' ')
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.StandardOutputEncoding = [System.Text.Encoding]::UTF8
    $psi.StandardErrorEncoding = [System.Text.Encoding]::UTF8

    $proc = New-Object System.Diagnostics.Process
    $proc.StartInfo = $psi
    [void]$proc.Start()
    $outTask = $proc.StandardOutput.ReadToEndAsync()
    $errTask = $proc.StandardError.ReadToEndAsync()
    $proc.WaitForExit()
    return [PSCustomObject]@{
        ExitCode = $proc.ExitCode
        StdOut   = $outTask.Result
        StdErr   = $errTask.Result
    }
}

function Invoke-InteractiveCmd {
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [string[]]$Arguments = @()
    )
    $prevPref = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & $FilePath @Arguments
        return $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prevPref
    }
}

function Get-ActiveGcloudAccount {
    param([string]$GcloudPath)
    $res = Invoke-CaptureCmd -FilePath $GcloudPath -Arguments @('auth', 'list', '--format=json', '--quiet')
    if ($res.ExitCode -ne 0 -or [string]::IsNullOrWhiteSpace($res.StdOut)) {
        return $null
    }
    try {
        $trimmed = $res.StdOut.Trim()
        if ($trimmed -eq '[]') { return $null }
        $parsed = $trimmed | ConvertFrom-Json
        if ($null -eq $parsed) { return $null }
        foreach ($entry in @($parsed)) {
            if ($entry -and $entry.status -eq 'ACTIVE' -and -not [string]::IsNullOrWhiteSpace([string]$entry.account)) {
                return [string]$entry.account
            }
        }
    } catch {
        return $null
    }
    return $null
}

function Wait-ForOAuthJson {
    param(
        [hashtable]$BeforeSnapshot,
        [int]$TimeoutMinutes = 15
    )
    $deadline = (Get-Date).AddMinutes($TimeoutMinutes)
    while ((Get-Date) -lt $deadline) {
        $candidates = @(Get-ChildItem -LiteralPath $DownloadsDir -File -Filter 'client_secret*.json' -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending)
        foreach ($file in $candidates) {
            $isNew = (-not $BeforeSnapshot.ContainsKey($file.FullName)) -or ($file.LastWriteTimeUtc -gt $BeforeSnapshot[$file.FullName])
            if (-not $isNew) { continue }
            try {
                $raw = Get-Content -LiteralPath $file.FullName -Raw -ErrorAction Stop
                $json = $raw | ConvertFrom-Json -ErrorAction Stop
                $inst = $json.PSObject.Properties['installed']
                if ($inst -and $null -ne $inst.Value) {
                    $cidProp = $inst.Value.PSObject.Properties['client_id']
                    $csecProp = $inst.Value.PSObject.Properties['client_secret']
                    if ($cidProp -and $csecProp -and -not [string]::IsNullOrWhiteSpace([string]$cidProp.Value) -and -not [string]::IsNullOrWhiteSpace([string]$csecProp.Value)) {
                        return [PSCustomObject]@{
                            FilePath     = $file.FullName
                            ClientId     = ([string]$cidProp.Value).Trim()
                            ClientSecret = ([string]$csecProp.Value).Trim()
                        }
                    }
                }
            } catch {
                # File might still be downloading; retry on next poll
            }
        }
        Start-Sleep -Seconds 2
    }
    return $null
}

function Restart-BackupWindow {
    $targets = Get-CimInstance Win32_Process | Where-Object {
        $_.ProcessId -ne $PID -and
        $_.Name -in @('cmd.exe', 'powershell.exe', 'rclone.exe', 'instapi360.exe') -and
        $_.CommandLine -match 'Run_Move_Insta360|move_insta360_to_gdrive|rclone_move_'
    }
    foreach ($t in $targets) {
        Write-Host ("  Stopping old backup process PID {0} ({1})..." -f $t.ProcessId, $t.Name)
        Stop-Process -Id $t.ProcessId -Force -ErrorAction SilentlyContinue
    }
    Start-Sleep -Seconds 1
    $res = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
        CommandLine      = ('cmd.exe /c "{0}"' -f $RunnerCmd)
        CurrentDirectory = $ScriptDir
    }
    if ($res.ReturnValue -ne 0) {
        throw "Could not restart Run_Move_Insta360.cmd (code $($res.ReturnValue)). Please double-click it manually."
    }
    Write-Host ("  Restarted Run_Move_Insta360.cmd (PID {0})!" -f $res.ProcessId) -ForegroundColor Green
}

Clear-Host
Write-Host '================================================================' -ForegroundColor Cyan
Write-Host '   Fix Google Drive Speed (Wizard) - Zero Copy-Paste Mode' -ForegroundColor Cyan
Write-Host '================================================================' -ForegroundColor Cyan
Write-Host ''
Write-Host 'Right now Google is slowing down rclone because everyone shares'
Write-Host 'one public key. This 2-minute wizard gives rclone YOUR OWN FREE'
Write-Host 'personal Google Drive key so uploads stop getting throttled.'
Write-Host ''
Write-Host '  - Nothing is typed or pasted.'
Write-Host '  - Keys stay ONLY on your PC (never sent anywhere else).'
Write-Host '  - When you click Download JSON, this wizard finishes itself'
Write-Host '    and restarts your backup automatically.'
Write-Host ''
[void](Read-Host 'Press ENTER to begin (or press Ctrl+C to cancel)')

if (-not (Test-Path -LiteralPath $Rclone)) {
    throw "Missing rclone binary: $Rclone"
}

$projId = $null

# --- Step 1: Prepare Google Cloud project + enable Google Drive API ---
Write-Host ''
Write-Host '--- Step 1/3: Prepare your FREE Google Cloud project ---' -ForegroundColor Cyan

if ($Gcloud) {
    $activeAccount = Get-ActiveGcloudAccount -GcloudPath $Gcloud
    if ([string]::IsNullOrWhiteSpace([string]$activeAccount)) {
        Write-Host 'A browser tab will open: sign in to your Google account and click Allow.' -ForegroundColor Yellow
        $loginExit = Invoke-InteractiveCmd -FilePath $Gcloud -Arguments @('auth', 'login', '--quiet')
        if ($loginExit -ne 0) {
            throw 'Google Cloud sign-in did not complete.'
        }
        $activeAccount = Get-ActiveGcloudAccount -GcloudPath $Gcloud
    }
    Write-Host ("Signed in to Google Cloud as: {0}" -f $activeAccount) -ForegroundColor Green

    $projRes = Invoke-CaptureCmd -FilePath $Gcloud -Arguments @('projects', 'list', '--limit=20', '--format=json(projectId,name)', '--quiet')
    $projJson = $projRes.StdOut
    $projects = @()
    if ($projRes.ExitCode -eq 0 -and -not [string]::IsNullOrWhiteSpace($projJson) -and $projJson.Trim() -ne '[]') {
        $parsed = $projJson | ConvertFrom-Json
        if ($null -ne $parsed) { $projects = @($parsed) }
    }

    $reuse = $projects | Where-Object { $_.projectId -match 'insta360|rclone|gdrive' } | Select-Object -First 1
    if ($reuse) {
        $projId = [string]$reuse.projectId
        Write-Host ("Reusing existing project: {0}" -f $projId) -ForegroundColor Green
    } else {
        $rand = Get-Random -Minimum 1000 -Maximum 9999
        $candidateId = "insta360-gdrive-$rand"
        Write-Host ("Creating FREE project '{0}'..." -f $candidateId)
        $createRes = Invoke-CaptureCmd -FilePath $Gcloud -Arguments @('projects', 'create', $candidateId, '--name=Insta360 Drive Backup', '--quiet')
        if ($createRes.ExitCode -eq 0) {
            $projId = $candidateId
            Write-Host ("Created project: {0}" -f $projId) -ForegroundColor Green
        } else {
            Write-Host 'Google asked you to accept first-time terms in the browser.' -ForegroundColor Yellow
            Start-Process 'https://console.cloud.google.com/projectcreate'
            Write-Host '1. In the browser tab that just opened, accept terms (if shown) and click CREATE.'
            Write-Host '2. Wait 10 seconds until the new project finishes creating.'
            $manualId = (Read-Host '3. Paste the Project ID (or just press ENTER to auto-detect)').Trim()
            if (-not [string]::IsNullOrWhiteSpace($manualId)) {
                $projId = $manualId
            } else {
                $projRes2 = Invoke-CaptureCmd -FilePath $Gcloud -Arguments @('projects', 'list', '--limit=20', '--format=json(projectId,name)', '--quiet')
                if ($projRes2.ExitCode -eq 0 -and -not [string]::IsNullOrWhiteSpace($projRes2.StdOut) -and $projRes2.StdOut.Trim() -ne '[]') {
                    $p2 = @($projRes2.StdOut | ConvertFrom-Json)
                    if ($p2.Count -gt 0) { $projId = [string]$p2[0].projectId }
                }
            }
            if ([string]::IsNullOrWhiteSpace([string]$projId)) {
                throw "No Google Cloud project selected. Create one at console.cloud.google.com and re-run this wizard."
            }
        }
    }

    Write-Host ("Enabling Google Drive API on '{0}'..." -f $projId)
    $enableExit = Invoke-InteractiveCmd -FilePath $Gcloud -Arguments @('services', 'enable', 'drive.googleapis.com', "--project=$projId", '--quiet')
    if ($enableExit -ne 0) {
        Write-Host 'Could not auto-enable Drive API via gcloud; opening API page in browser.' -ForegroundColor Yellow
        Start-Process "https://console.cloud.google.com/apis/library/drive.googleapis.com?project=$projId"
        [void](Read-Host 'Click ENABLE in the browser, then press ENTER here')
    } else {
        Write-Host 'Google Drive API enabled!' -ForegroundColor Green
    }
} else {
    Write-Host 'Opening Google Cloud Console in your browser...' -ForegroundColor Yellow
    Start-Process 'https://console.cloud.google.com/projectcreate'
    $projId = (Read-Host 'Create a project, enable Google Drive API, then paste Project ID here').Trim()
    if ([string]::IsNullOrWhiteSpace($projId)) { throw 'Project ID cannot be empty.' }
}

# --- Step 2: 4-click OAuth JSON download (auto-detected from Downloads) ---
Write-Host ''
Write-Host '--- Step 2/3: Do these 4 easy clicks in the browser ---' -ForegroundColor Cyan

$beforeFiles = @{}
Get-ChildItem -LiteralPath $DownloadsDir -File -Filter 'client_secret*.json' -ErrorAction SilentlyContinue | ForEach-Object {
    $beforeFiles[$_.FullName] = $_.LastWriteTimeUtc
}

$authUrl = "https://console.cloud.google.com/auth/overview?project=$projId"
Start-Process $authUrl

Write-Host ''
Write-Host '  CLICK 1: If you see "Get Started", click it:' -ForegroundColor White
Write-Host '           - App name: MyBackup'
Write-Host '           - Support email: pick your Google email'
Write-Host '           - Audience: External'
Write-Host '           - Developer email: same Google email'
Write-Host '           - Check the agreement box and click Create.'
Write-Host ''
Write-Host '  CLICK 2: On the left menu, click "Audience":' -ForegroundColor White
Write-Host '           - Under "Test users", click "+ Add users"'
Write-Host '           - Type your Google email address -> Save'
Write-Host ''
Write-Host '  CLICK 3: On the left menu, click "Clients" -> "+ Create client":' -ForegroundColor White
Write-Host '           - Application type: Desktop app'
Write-Host '           - Click Create.'
Write-Host ''
Write-Host '  CLICK 4: Click "Download JSON" on the popup!' -ForegroundColor Green
Write-Host '           (DO NOT copy/paste anything. Just download it.)'
Write-Host ''
Write-Host ("Watching '{0}' for your downloaded client_secret*.json (up to 15 min)..." -f $DownloadsDir) -ForegroundColor Yellow

$oauth = Wait-ForOAuthJson -BeforeSnapshot $beforeFiles -TimeoutMinutes 15
if ($null -eq $oauth) {
    throw "Timed out waiting for client_secret*.json in $DownloadsDir. Re-run Fix_Speed_Wizard.cmd to try again."
}
Write-Host ("Detected downloaded key file: {0}" -f (Split-Path $oauth.FilePath -Leaf)) -ForegroundColor Green

# --- Step 3: Save key to rclone, verify, delete temp JSON, restart backup ---
Write-Host ''
Write-Host '--- Step 3/3: Connecting rclone with your personal key ---' -ForegroundColor Cyan
Write-Host 'A browser tab will open once more.' -ForegroundColor Yellow
Write-Host '  - Choose your Google account.'
Write-Host '  - If you see "Google hasn''t verified this app", click "Continue".'
Write-Host '  - Click "Allow" / "Continue".'
Write-Host ''

$rcUpdateExit = Invoke-InteractiveCmd -FilePath $Rclone -Arguments @('config', 'update', 'gdrive', "client_id=$($oauth.ClientId)", "client_secret=$($oauth.ClientSecret)", 'scope=drive')
if ($rcUpdateExit -ne 0) {
    throw "rclone config update failed (exit $rcUpdateExit). Keep the downloaded JSON file and try again."
}

Write-Host ''
Write-Host 'Testing Google Drive connection...'
$aboutErr = ''
$psi = New-Object System.Diagnostics.ProcessStartInfo
$psi.FileName = $Rclone
$psi.Arguments = 'about gdrive:'
$psi.UseShellExecute = $false
$psi.CreateNoWindow = $true
$psi.RedirectStandardOutput = $true
$psi.RedirectStandardError = $true
$p = [System.Diagnostics.Process]::Start($psi)
$aboutOut = $p.StandardOutput.ReadToEnd()
$aboutErr = $p.StandardError.ReadToEnd()
$p.WaitForExit()

if ($p.ExitCode -ne 0) {
    throw "Google Drive test failed (exit $($p.ExitCode)): $($aboutErr.Trim())"
}
if ($aboutErr -match 'shared Google Drive client_id') {
    Write-Host 'WARNING: rclone still reported the shared client_id notice.' -ForegroundColor DarkYellow
} else {
    Write-Host 'VERIFIED: Personal Google Drive key active (NO shared rate-limit warning)!' -ForegroundColor Green
}
Write-Host ($aboutOut.Trim())

# Clean up downloaded JSON secret from Downloads for safety
Remove-Item -LiteralPath $oauth.FilePath -Force -ErrorAction SilentlyContinue
Write-Host 'Removed temporary client_secret*.json from Downloads for safety.' -ForegroundColor DarkGreen

Write-Host ''
Write-Host 'Restarting your Insta360+ Cloud backup at full speed...' -ForegroundColor Cyan
Restart-BackupWindow

Write-Host ''
Write-Host '================================================================' -ForegroundColor Green
Write-Host '  ALL DONE! Your backup is now running on your own fast key!' -ForegroundColor Green
Write-Host '  All 235+ already-moved files are skipped automatically.' -ForegroundColor Green
Write-Host '================================================================' -ForegroundColor Green
