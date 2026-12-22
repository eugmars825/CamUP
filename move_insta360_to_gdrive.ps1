[CmdletBinding()]
param(
    [string]$DriveRemote = 'gdrive',
    [string]$DriveFolder = 'Insta360',
    [ValidateSet('auto', 'sg', 'global', 'us', 'jp', 'cn')]
    [string]$Region = 'auto',
    [ValidateSet('Flat', 'ByMediaId')]
    [string]$Layout = 'Flat',
    [string]$StagingDir = '',
    [string]$ManifestPath = '',
    [int]$Transfers = 2,
    [int]$MaxRetries = 2,
    [ValidateSet('Auto', 'DriveFS', 'Rclone')]
    [string]$UploadMode = 'Auto',
    [string]$DriveFsRoot = 'G:\My Drive',
    [switch]$NoPipeline,
    [switch]$DryRun,
    [switch]$CheckEnvOnly,
    [switch]$Force
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$ScriptDir = if ($PSScriptRoot) { $PSScriptRoot } else { Split-Path -Path $MyInvocation.MyCommand.Path -Parent }
if ([string]::IsNullOrWhiteSpace($StagingDir)) {
    $StagingDir = Join-Path $ScriptDir '_staging'
}
if ([string]::IsNullOrWhiteSpace($ManifestPath)) {
    $ManifestPath = Join-Path $ScriptDir 'transfer_manifest.csv'
}

$Instapi = Join-Path $ScriptDir 'bin\instapi360.exe'
$Rclone  = Join-Path $ScriptDir 'bin\rclone.exe'

function Format-ProcessArgument {
    param([Parameter(Mandatory = $true)][AllowEmptyString()][string]$Arg)
    if ($Arg.Length -eq 0) { return '""' }
    if ($Arg -notmatch '[\s"]') { return $Arg }
    $sb = New-Object System.Text.StringBuilder
    [void]$sb.Append('"')
    $backslashes = 0
    foreach ($ch in $Arg.ToCharArray()) {
        if ($ch -eq '\') {
            $backslashes++
        } elseif ($ch -eq '"') {
            [void]$sb.Append('\', ($backslashes * 2) + 1)
            [void]$sb.Append('"')
            $backslashes = 0
        } else {
            if ($backslashes -gt 0) {
                [void]$sb.Append('\', $backslashes)
                $backslashes = 0
            }
            [void]$sb.Append($ch)
        }
    }
    if ($backslashes -gt 0) {
        [void]$sb.Append('\', $backslashes * 2)
    }
    [void]$sb.Append('"')
    return $sb.ToString()
}

function Invoke-NativeCapture {
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [string[]]$Arguments = @()
    )
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $FilePath
    $psi.Arguments = (($Arguments | ForEach-Object { Format-ProcessArgument $_ }) -join ' ')
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.StandardOutputEncoding = [System.Text.Encoding]::UTF8
    $psi.StandardErrorEncoding = [System.Text.Encoding]::UTF8

    $proc = New-Object System.Diagnostics.Process
    $proc.StartInfo = $psi
    [void]$proc.Start()

    $stdoutTask = $proc.StandardOutput.ReadToEndAsync()
    $stderrTask = $proc.StandardError.ReadToEndAsync()
    $proc.WaitForExit()

    return [PSCustomObject]@{
        ExitCode = $proc.ExitCode
        StdOut   = $stdoutTask.Result
        StdErr   = $stderrTask.Result
    }
}

function Find-ChromiumExecutable {
    if ($env:CHROME -and (Test-Path -LiteralPath $env:CHROME)) {
        return $env:CHROME
    }

    $standardCandidates = @(
        (Join-Path $env:ProgramFiles 'Google\Chrome\Application\chrome.exe'),
        (Join-Path ${env:ProgramFiles(x86)} 'Google\Chrome\Application\chrome.exe'),
        (Join-Path $env:LOCALAPPDATA 'Google\Chrome\Application\chrome.exe')
    )
    foreach ($candidate in $standardCandidates) {
        if ($candidate -and (Test-Path -LiteralPath $candidate)) {
            return $candidate
        }
    }

    $pwRoot = Join-Path $env:LOCALAPPDATA 'ms-playwright'
    if (Test-Path -LiteralPath $pwRoot) {
        $pwMatch = Get-ChildItem -LiteralPath $pwRoot -Directory -Filter 'chromium-*' -ErrorAction SilentlyContinue |
            Sort-Object Name -Descending |
            ForEach-Object { Join-Path $_.FullName 'chrome-win64\chrome.exe' } |
            Where-Object { Test-Path -LiteralPath $_ } |
            Select-Object -First 1
        if ($pwMatch) {
            return $pwMatch
        }
    }

    $edgeCandidates = @(
        (Join-Path ${env:ProgramFiles(x86)} 'Microsoft\Edge\Application\msedge.exe'),
        (Join-Path $env:ProgramFiles 'Microsoft\Edge\Application\msedge.exe')
    )
    foreach ($candidate in $edgeCandidates) {
        if ($candidate -and (Test-Path -LiteralPath $candidate)) {
            return $candidate
        }
    }

    return $null
}

function ConvertTo-SafeName {
    param([AllowEmptyString()][string]$Name)
    $safe = [System.Text.RegularExpressions.Regex]::Replace($Name, '[^\p{L}\p{N}._-]', '_')
    if ($safe -match '^\.*$') {
        return "_$safe"
    }
    return $safe
}

function Convert-HumanSizeToBytes {
    param([string]$SizeText)
    if ($SizeText -match '^(\d+(?:\.\d+)?)\s+(B|KB|MB|GB|TB)$') {
        $val = [double]$Matches[1]
        switch ($Matches[2]) {
            'B'  { return [int64][math]::Round($val) }
            'KB' { return [int64][math]::Round($val * 1KB) }
            'MB' { return [int64][math]::Round($val * 1MB) }
            'GB' { return [int64][math]::Round($val * 1GB) }
            'TB' { return [int64][math]::Round($val * 1TB) }
        }
    }
    return [int64]0
}

function Format-Bytes {
    param([int64]$Bytes)
    $units = @('B', 'KB', 'MB', 'GB', 'TB')
    $val = [double]$Bytes
    $idx = 0
    while ($val -ge 1024.0 -and $idx -lt ($units.Length - 1)) {
        $val /= 1024.0
        $idx++
    }
    if ($idx -eq 0) {
        return ('{0} B' -f $Bytes)
    }
    return ('{0:N2} {1}' -f $val, $units[$idx])
}

function Get-DriveFreeBytes {
    param([string]$TargetPath)
    $fullPath = [System.IO.Path]::GetFullPath($TargetPath)
    $root = [System.IO.Path]::GetPathRoot($fullPath)
    $info = New-Object System.IO.DriveInfo($root)
    return [int64]$info.AvailableFreeSpace
}

function Get-RcloneRemoteIndex {
    param([string]$RemotePath)
    $index = @{}
    $res = Invoke-NativeCapture -FilePath $Rclone -Arguments @(
        'lsjson', $RemotePath, '--recursive', '--files-only', '--hash'
    )
    if ($res.ExitCode -ne 0) {
        throw "rclone lsjson failed (exit $($res.ExitCode)): $($res.StdErr.Trim())"
    }
    $raw = $res.StdOut.Trim()
    if ([string]::IsNullOrWhiteSpace($raw) -or $raw -eq '[]') {
        return $index
    }
    $parsed = $raw | ConvertFrom-Json
    if ($null -eq $parsed) {
        return $index
    }
    foreach ($entry in @($parsed)) {
        if ($null -eq $entry) { continue }
        $relPath = ([string]$entry.Path) -replace '\\', '/'
        $md5 = $null
        $hashesProp = $entry.PSObject.Properties['Hashes']
        if ($hashesProp -and $null -ne $hashesProp.Value) {
            $md5Prop = $hashesProp.Value.PSObject.Properties['md5']
            if ($md5Prop -and -not [string]::IsNullOrWhiteSpace([string]$md5Prop.Value)) {
                $md5 = ([string]$md5Prop.Value).ToLowerInvariant()
            }
        }
        $index[$relPath] = [PSCustomObject]@{
            Size = [int64]$entry.Size
            Md5  = $md5
        }
    }
    return $index
}

function ConvertTo-HexMd5 {
    param([AllowEmptyString()][AllowNull()][string]$RawMd5)
    if ([string]::IsNullOrWhiteSpace($RawMd5) -or $RawMd5.Trim() -eq '-') {
        return $null
    }
    $trimmed = $RawMd5.Trim()
    if ($trimmed -match '^[0-9a-fA-F]{32}$') {
        return $trimmed.ToLowerInvariant()
    }
    try {
        $bytes = [System.Convert]::FromBase64String($trimmed)
        if ($bytes.Length -eq 16) {
            return ([System.BitConverter]::ToString($bytes).Replace('-', '').ToLowerInvariant())
        }
    } catch {
        # Not valid base64
    }
    return $null
}

function Test-RemotePartMatches {
    param(
        [hashtable]$RemoteIndex,
        [string]$RelPath,
        [int64]$ExpectedSize,
        [string]$ExpectedMd5
    )
    if (-not $RemoteIndex.ContainsKey($RelPath)) {
        return $false
    }
    $remote = $RemoteIndex[$RelPath]
    if ($remote.Size -ne $ExpectedSize) {
        return $false
    }
    if (-not [string]::IsNullOrWhiteSpace($ExpectedMd5) -and $ExpectedMd5 -ne '-' -and -not [string]::IsNullOrWhiteSpace($remote.Md5)) {
        return ($remote.Md5 -eq $ExpectedMd5.ToLowerInvariant())
    }
    return $true
}

function Get-Insta360MediaList {
    param([string]$RegionName)
    $res = Invoke-NativeCapture -FilePath $Instapi -Arguments @(
        '--region', $RegionName, 'list', '--count', '100', '--all'
    )
    if ($res.ExitCode -ne 0) {
        throw "instapi360 list failed for region '$RegionName' (exit $($res.ExitCode)): $($res.StdErr.Trim())"
    }
    $items = New-Object System.Collections.Generic.List[object]
    $lines = $res.StdOut -split "`r?`n"
    foreach ($line in $lines) {
        if ($line -match '^(\S+)\s+(\d+(?:\.\d+)?\s+(?:B|KB|MB|GB|TB))\s+(\d+)\s+part\(s\)\s+(.*)$') {
            $items.Add([PSCustomObject]@{
                MediaId     = $Matches[1]
                SizeText    = $Matches[2]
                ApproxBytes = (Convert-HumanSizeToBytes -SizeText $Matches[2])
                PartCount   = [int]$Matches[3]
                Name        = $Matches[4].Trim()
            })
        }
    }
    return ,$items.ToArray()
}

function Get-Insta360Parts {
    param(
        [string]$RegionName,
        [string]$MediaId
    )
    $res = Invoke-NativeCapture -FilePath $Instapi -Arguments @(
        '--region', $RegionName, 'parts', $MediaId
    )
    if ($res.ExitCode -ne 0) {
        throw "instapi360 parts failed for '$MediaId' (exit $($res.ExitCode)): $($res.StdErr.Trim())"
    }
    $parts = New-Object System.Collections.Generic.List[object]
    $lines = $res.StdOut -split "`r?`n"
    foreach ($line in $lines) {
        if ($line -match '^([^\t]+)\t(\d+)\t([^\t]+)$') {
            $fileName = $Matches[1]
            $md5Hex = ConvertTo-HexMd5 -RawMd5 $Matches[3]
            $parts.Add([PSCustomObject]@{
                FileName = $fileName
                SafeName = (ConvertTo-SafeName -Name $fileName)
                Size     = [int64]$Matches[2]
                Md5      = $md5Hex
            })
        }
    }
    return ,$parts.ToArray()
}

function Write-ManifestEntry {
    param(
        [string]$MediaId,
        [string]$Name,
        [int]$Parts,
        [int64]$Bytes,
        [string]$DestSubpath,
        [string]$Status,
        [string]$Notes
    )
    $row = [PSCustomObject]@{
        Timestamp   = (Get-Date -Format 'yyyy-MM-dd HH:mm:ss')
        MediaId     = $MediaId
        Name        = $Name
        Parts       = $Parts
        Bytes       = $Bytes
        DestSubpath = $DestSubpath
        Status      = $Status
        Notes       = $Notes
    }
    $row | Export-Csv -LiteralPath $ManifestPath -Append -NoTypeInformation -Encoding UTF8
}

# --- 1. Validate local binaries & environment ---
if (-not (Test-Path -LiteralPath $Instapi)) {
    throw "Missing binary: $Instapi"
}
if (-not (Test-Path -LiteralPath $Rclone)) {
    throw "Missing binary: $Rclone"
}

$ChromePath = Find-ChromiumExecutable
$SessionFile = Join-Path $env:APPDATA 'instapi360\instapi360\config\session.json'

if ($CheckEnvOnly) {
    $instVer = (Invoke-NativeCapture -FilePath $Instapi -Arguments @('--version')).StdOut.Trim()
    $rcVerLines = (Invoke-NativeCapture -FilePath $Rclone -Arguments @('version')).StdOut -split "`r?`n"
    $rcVer = if ($rcVerLines.Length -gt 0) { $rcVerLines[0].Trim() } else { 'unknown' }
    $stagingFree = Get-DriveFreeBytes -TargetPath $StagingDir
    $sessionExists = Test-Path -LiteralPath $SessionFile
    $remotesOut = (Invoke-NativeCapture -FilePath $Rclone -Arguments @('listremotes')).StdOut
    $remoteLines = @($remotesOut -split "`r?`n" | ForEach-Object { $_.Trim() } | Where-Object { $_ })
    $hasRemote = ($remoteLines -contains "${DriveRemote}:")

    Write-Host '=== Environment Check ===' -ForegroundColor Cyan
    Write-Host "instapi360 : $instVer ($Instapi)"
    Write-Host "rclone     : $rcVer ($Rclone)"
    Write-Host "Chromium   : $(if ($ChromePath) { $ChromePath } else { 'NOT FOUND' })"
    Write-Host "Staging    : $StagingDir ($(Format-Bytes $stagingFree) free)"
    Write-Host "Target     : ${DriveRemote}:${DriveFolder}"
    Write-Host "Insta360 session file : $(if ($sessionExists) { 'PRESENT' } else { 'NOT SET (will open login on first run)' }) ($SessionFile)"
    Write-Host "rclone remote '${DriveRemote}:' : $(if ($hasRemote) { 'CONFIGURED' } else { 'NOT SET (will open OAuth on first run)' })"
    exit 0
}

Write-Host '=== Insta360+ Cloud -> Google Drive Transfer ===' -ForegroundColor Cyan
Write-Host "Target Google Drive folder : ${DriveRemote}:${DriveFolder}"
Write-Host "Staging folder             : $StagingDir ($(Format-Bytes (Get-DriveFreeBytes -TargetPath $StagingDir)) free)"
Write-Host "Layout                     : $Layout"
Write-Host "Mode                       : $(if ($DryRun) { 'DRY RUN (no downloads/uploads)' } else { 'LIVE TRANSFER (rolling clip-by-clip)' })"
Write-Host ''

# --- 2. One-time interactive auth ---
$whoamiRes = Invoke-NativeCapture -FilePath $Instapi -Arguments @('whoami')
if ($whoamiRes.ExitCode -ne 0) {
    if (-not $ChromePath) {
        throw 'No Chrome/Chromium/Edge browser found for interactive Insta360 login. Set $env:CHROME to your browser executable path.'
    }
    $env:CHROME = $ChromePath
    $chromeDir = Split-Path -Path $ChromePath -Parent
    if ($env:PATH -notlike "*$chromeDir*") {
        $env:PATH = "$chromeDir;$env:PATH"
    }
    Write-Host 'Step 1/2: Insta360+ sign-in required.' -ForegroundColor Yellow
    Write-Host "Opening Chromium ($ChromePath) at the Insta360 login page..."
    Write-Host 'Please sign in and solve any captcha. The browser will close automatically once captured.'
    & $Instapi login
    if ($LASTEXITCODE -ne 0) {
        throw "instapi360 login failed with exit code $LASTEXITCODE."
    }
    $whoamiRes = Invoke-NativeCapture -FilePath $Instapi -Arguments @('whoami')
    if ($whoamiRes.ExitCode -ne 0) {
        throw "instapi360 whoami failed after login: $($whoamiRes.StdErr.Trim())"
    }
}
Write-Host 'Insta360+ account connected:' -ForegroundColor Green
Write-Host ($whoamiRes.StdOut.Trim())
Write-Host ''

$remotesRes = Invoke-NativeCapture -FilePath $Rclone -Arguments @('listremotes')
if ($remotesRes.ExitCode -ne 0) {
    throw "rclone listremotes failed: $($remotesRes.StdErr.Trim())"
}
$remotesList = @($remotesRes.StdOut -split "`r?`n" | ForEach-Object { $_.Trim() } | Where-Object { $_ })
if ($remotesList -notcontains "${DriveRemote}:") {
    Write-Host "Step 2/2: Google Drive authorization required for rclone remote '${DriveRemote}:'." -ForegroundColor Yellow
    Write-Host 'A browser window will open. Sign in to Google and approve Drive access (scope=drive).'
    & $Rclone config create $DriveRemote drive scope=drive
    if ($LASTEXITCODE -ne 0) {
        throw "rclone config create failed with exit code $LASTEXITCODE."
    }
    $remotesRes = Invoke-NativeCapture -FilePath $Rclone -Arguments @('listremotes')
    $remotesList = @($remotesRes.StdOut -split "`r?`n" | ForEach-Object { $_.Trim() } | Where-Object { $_ })
    if ($remotesList -notcontains "${DriveRemote}:") {
        throw "rclone remote '${DriveRemote}:' was not created."
    }
}
$aboutRes = Invoke-NativeCapture -FilePath $Rclone -Arguments @('about', "${DriveRemote}:", '--json')
if ($aboutRes.ExitCode -ne 0) {
    throw "Failed to connect to Google Drive remote '${DriveRemote}:': $($aboutRes.StdErr.Trim())"
}
$aboutObj = $null
if (-not [string]::IsNullOrWhiteSpace($aboutRes.StdOut)) {
    $aboutObj = $aboutRes.StdOut | ConvertFrom-Json
}
Write-Host "Google Drive remote '${DriveRemote}:' connected." -ForegroundColor Green
Write-Host ''

# --- 3. Auto-detect Insta360 region ---
$activeRegion = $Region
$mediaItems = @()
if ($Region -eq 'auto') {
    Write-Host 'Detecting Insta360+ cloud region...' -ForegroundColor Cyan
    foreach ($candidate in @('sg', 'global', 'us', 'jp', 'cn')) {
        try {
            $found = Get-Insta360MediaList -RegionName $candidate
            Write-Host "  region '$candidate': $($found.Count) item(s)"
            if ($found.Count -gt 0) {
                $activeRegion = $candidate
                $mediaItems = $found
                break
            }
        } catch {
            Write-Host "  region '$candidate': error ($($_.Exception.Message))" -ForegroundColor DarkYellow
        }
    }
    if ($activeRegion -eq 'auto') {
        $activeRegion = 'global'
    }
} else {
    $mediaItems = Get-Insta360MediaList -RegionName $activeRegion
}

function Get-MediaBreakdown {
    param([object[]]$Items)
    $videos = 0
    $images = 0
    $other = 0
    foreach ($m in $Items) {
        $ext = [System.IO.Path]::GetExtension([string]$m.Name).ToLowerInvariant()
        if ($ext -in @('.insv', '.mp4', '.mov', '.mkv', '.avi', '.m4v')) {
            $videos++
        } elseif ($ext -in @('.jpg', '.jpeg', '.insp', '.dng', '.png', '.heic', '.raw', '.tif', '.tiff', '.webp')) {
            $images++
        } else {
            $other++
        }
    }
    return [PSCustomObject]@{
        Videos = $videos
        Images = $images
        Other  = $other
    }
}

function Start-ClipDownloadAsync {
    param(
        [string]$RegionName,
        [string]$MediaId,
        [string]$SafeMediaId,
        [string]$TargetStagingDir
    )
    $outLog = Join-Path $TargetStagingDir ("dl_out_{0}.log" -f $SafeMediaId)
    $errLog = Join-Path $TargetStagingDir ("dl_err_{0}.log" -f $SafeMediaId)
    foreach ($lf in @($outLog, $errLog)) {
        if (Test-Path -LiteralPath $lf) {
            Remove-Item -LiteralPath $lf -Force -ErrorAction SilentlyContinue
        }
    }
    $argsList = @('--region', $RegionName, 'download', $MediaId, '--out', $TargetStagingDir, '--resume')
    $proc = Start-Process -FilePath $Instapi -ArgumentList $argsList -RedirectStandardOutput $outLog -RedirectStandardError $errLog -NoNewWindow -PassThru
    # Cache process handle so Windows PowerShell 5.1 populates .ExitCode on completion.
    $null = $proc.Handle
    return [PSCustomObject]@{
        MediaId = $MediaId
        Process = $proc
        OutLog  = $outLog
        ErrLog  = $errLog
    }
}

function Stop-ClipDownloadAsync {
    param([object]$Handle)
    if ($null -eq $Handle) { return }
    try {
        if ($Handle.Process -and -not $Handle.Process.HasExited) {
            $Handle.Process.Kill()
            [void]$Handle.Process.WaitForExit(3000)
        }
    } catch {
        # Best effort cleanup
    }
    foreach ($lf in @($Handle.OutLog, $Handle.ErrLog)) {
        if ($lf -and (Test-Path -LiteralPath $lf)) {
            Remove-Item -LiteralPath $lf -Force -ErrorAction SilentlyContinue
        }
    }
}

function Test-LocalPartsValid {
    param(
        [string]$LocalClipDir,
        [object[]]$Parts
    )
    foreach ($p in $Parts) {
        $localFile = Join-Path $LocalClipDir $p.SafeName
        if (-not (Test-Path -LiteralPath $localFile)) {
            return [PSCustomObject]@{ Valid = $false; Reason = "Missing file: $($p.SafeName)" }
        }
        $actualLen = (Get-Item -LiteralPath $localFile).Length
        if ($actualLen -ne $p.Size) {
            return [PSCustomObject]@{ Valid = $false; Reason = "Size mismatch on $($p.SafeName): got $actualLen, expected $($p.Size)" }
        }
    }
    return [PSCustomObject]@{ Valid = $true; Reason = '' }
}

function Wait-ClipDownloadAsync {
    param(
        [object]$Handle,
        [string]$LocalClipDir,
        [object[]]$Parts
    )
    if (-not $Handle.Process.HasExited) {
        Write-Host "  Waiting for prefetched download to finish..."
        $Handle.Process.WaitForExit()
    }
    $exitCode = $Handle.Process.ExitCode
    $errText = ''
    if ($Handle.ErrLog -and (Test-Path -LiteralPath $Handle.ErrLog)) {
        $errText = (Get-Content -LiteralPath $Handle.ErrLog -Raw -ErrorAction SilentlyContinue)
    }
    foreach ($lf in @($Handle.OutLog, $Handle.ErrLog)) {
        if ($lf -and (Test-Path -LiteralPath $lf)) {
            Remove-Item -LiteralPath $lf -Force -ErrorAction SilentlyContinue
        }
    }
    # Verify exact local part files first so a null ExitCode in PS 5.1 never discards a valid prefetch.
    $check = Test-LocalPartsValid -LocalClipDir $LocalClipDir -Parts $Parts
    if ($check.Valid) {
        return [PSCustomObject]@{ Ok = $true; Reason = '' }
    }
    if ($null -ne $exitCode -and $exitCode -ne 0) {
        $detail = if (-not [string]::IsNullOrWhiteSpace($errText)) { ($errText -replace '\r?\n', ' ').Trim() } else { "instapi360 exited with code $exitCode" }
        if ($detail.Length -gt 240) { $detail = $detail.Substring(0, 240) }
        return [PSCustomObject]@{ Ok = $false; Reason = $detail }
    }
    if (-not [string]::IsNullOrWhiteSpace($errText)) {
        $detail = ($errText -replace '\r?\n', ' ').Trim()
        if ($detail.Length -gt 240) { $detail = $detail.Substring(0, 240) }
        return [PSCustomObject]@{ Ok = $false; Reason = "$($check.Reason) ($detail)" }
    }
    return [PSCustomObject]@{ Ok = $false; Reason = $check.Reason }
}

function Test-AllPartsInRemote {
    param(
        [hashtable]$RemoteIndex,
        [string]$SafeMediaId,
        [object[]]$Parts
    )
    $allFlat = $true
    $allSub = $true
    foreach ($p in $Parts) {
        if (-not (Test-RemotePartMatches -RemoteIndex $RemoteIndex -RelPath $p.SafeName -ExpectedSize $p.Size -ExpectedMd5 $p.Md5)) {
            $allFlat = $false
        }
        $subRel = "$SafeMediaId/$($p.SafeName)"
        if (-not (Test-RemotePartMatches -RemoteIndex $RemoteIndex -RelPath $subRel -ExpectedSize $p.Size -ExpectedMd5 $p.Md5)) {
            $allSub = $false
        }
    }
    return [PSCustomObject]@{
        Matched     = ($allFlat -or $allSub)
        AllInFlat   = $allFlat
        ExistingSub = $(if ($allFlat) { '' } else { $SafeMediaId })
    }
}

$totalClips = $mediaItems.Count
$breakdown = Get-MediaBreakdown -Items $mediaItems
[int64]$totalApproxBytes = 0
foreach ($m in $mediaItems) {
    $totalApproxBytes += [int64]$m.ApproxBytes
}
$breakdownText = "$($breakdown.Videos) videos, $($breakdown.Images) images" + $(if ($breakdown.Other -gt 0) { ", $($breakdown.Other) other" } else { '' })
Write-Host "Selected region: $activeRegion | Found $totalClips file(s): $breakdownText" -ForegroundColor Cyan

if ($totalClips -eq 0) {
    Write-Host 'No media items found in Insta360+ Cloud. Nothing to transfer.' -ForegroundColor Yellow
    exit 0
}

# --- 4. Google Drive target folder & quota preflight ---
$remoteRoot = "${DriveRemote}:${DriveFolder}"
$mkdirRes = Invoke-NativeCapture -FilePath $Rclone -Arguments @('mkdir', $remoteRoot)
if ($mkdirRes.ExitCode -ne 0) {
    throw "Failed to ensure Google Drive folder '$remoteRoot': $($mkdirRes.StdErr.Trim())"
}
$remoteIndex = Get-RcloneRemoteIndex -RemotePath $remoteRoot
$existingFileCount = $remoteIndex.Count
[int64]$existingBytes = 0
foreach ($val in $remoteIndex.Values) {
    $existingBytes += [int64]$val.Size
}

[int64]$driveFreeBytes = -1
if ($aboutObj) {
    $freeProp = $aboutObj.PSObject.Properties['free']
    if ($freeProp -and $null -ne $freeProp.Value) {
        $driveFreeBytes = [int64]$freeProp.Value
    }
}
$stagingFreeBytes = Get-DriveFreeBytes -TargetPath $StagingDir

function Find-DriveFsMetadataDb {
    $dfsRoot = Join-Path $env:LOCALAPPDATA 'Google\DriveFS'
    if (-not (Test-Path -LiteralPath $dfsRoot)) { return $null }
    $dbs = @(Get-ChildItem -LiteralPath $dfsRoot -Recurse -Filter 'metadata_sqlite_db' -File -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending)
    foreach ($db in $dbs) {
        if ($db.DirectoryName -notmatch 'Crashpad|webview2') {
            return $db.FullName
        }
    }
    return $null
}

function Start-DriveFsIfStopped {
    $running = Get-Process -Name 'GoogleDriveFS' -ErrorAction SilentlyContinue
    if ($running) { return }
    $exe = Get-ChildItem -Path 'C:\Program Files\Google\Drive File Stream' -Filter 'GoogleDriveFS.exe' -Recurse -Depth 2 -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($exe) {
        Write-Host '  [DriveFS] GoogleDriveFS exited; restarting automatically...' -ForegroundColor DarkYellow
        [void](Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
            CommandLine      = ('"{0}"' -f $exe.FullName)
            CurrentDirectory = $exe.DirectoryName
        })
        for ($w = 0; $w -lt 20; $w++) {
            if (Test-Path -LiteralPath (Join-Path $DriveFsRoot $DriveFolder)) { break }
            Start-Sleep -Seconds 2
        }
    }
}

function Wait-DriveFsCloudSync {
    param(
        [Parameter(Mandatory = $true)][object[]]$Parts,
        [Parameter(Mandatory = $true)][string]$DbPath,
        [int]$TimeoutMinutes = 45
    )
    if ($Parts.Count -eq 0) {
        return [PSCustomObject]@{ Ok = $true; Reason = 'All parts already synced'; RateLimited = $false }
    }
    $pyExe = (Get-Command python -ErrorAction SilentlyContinue)
    if (-not $pyExe) {
        return [PSCustomObject]@{ Ok = $false; Reason = 'python not found for DriveFS SQLite verification'; RateLimited = $false }
    }
    [int64]$totalBytes = 0
    foreach ($p in $Parts) {
        $totalBytes += [int64]$p.Size
    }
    $effectiveTimeoutMin = [math]::Max($TimeoutMinutes, [int][math]::Ceiling($totalBytes / (3MB * 60)) + 20)
    $effectiveTimeoutMin = [math]::Min(360, $effectiveTimeoutMin)
    $specsJson = ($Parts | ForEach-Object { @{ name = $_.SafeName; size = [int64]$_.Size } } | ConvertTo-Json -Compress)
    if ($Parts.Count -eq 1) { $specsJson = "[$specsJson]" }
    $tmpSpec = Join-Path $StagingDir ("_dfs_check_{0}.json" -f ([guid]::NewGuid().ToString('N').Substring(0, 8)))
    [System.IO.File]::WriteAllText($tmpSpec, $specsJson, (New-Object System.Text.UTF8Encoding($false)))

    $pyCode = @'
import json, sqlite3, sys
db_path, spec_path = sys.argv[1], sys.argv[2]
parts = json.load(open(spec_path, encoding='utf-8'))
con = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True, timeout=3.0)
try:
    ops = con.execute('SELECT COUNT(*) FROM operations').fetchone()[0]
    confirmed = 0
    for p in parts:
        row = con.execute(
            "SELECT id FROM items WHERE local_title=? AND file_size=? AND trashed=0 "
            "AND id IS NOT NULL AND id != '' AND id NOT LIKE 'local-%' LIMIT 1",
            (p['name'], int(p['size'])),
        ).fetchone()
        if row:
            confirmed += 1
    print(f'{confirmed}/{len(parts)}|{ops}')
finally:
    con.close()
'@

    $startTime = Get-Date
    $deadline = $startTime.AddMinutes($effectiveTimeoutMin)
    $lastReport = [datetime]::MinValue
    try {
        while ((Get-Date) -lt $deadline) {
            Start-DriveFsIfStopped
            $res = Invoke-NativeCapture -FilePath $pyExe.Source -Arguments @('-c', $pyCode, $DbPath, $tmpSpec)
            if ($res.ExitCode -eq 0 -and $res.StdOut.Trim() -match '^(\d+)/(\d+)\|(\d+)$') {
                $conf = [int]$Matches[1]
                $tot = [int]$Matches[2]
                $ops = [int]$Matches[3]
                if ($conf -ge $tot -and $ops -le 2) {
                    return [PSCustomObject]@{ Ok = $true; Reason = "Cloud-confirmed $conf/$tot (ops=$ops)"; RateLimited = $false }
                }
                if (((Get-Date) - $lastReport).TotalSeconds -ge 15) {
                    $elapsedMin = [math]::Floor(((Get-Date) - $startTime).TotalMinutes)
                    $cFree = [math]::Round((Get-DriveFreeBytes -TargetPath 'C:\') / 1GB, 1)
                    $stagingRoot = [System.IO.Path]::GetPathRoot([System.IO.Path]::GetFullPath($StagingDir))
                    $sFree = [math]::Round((Get-DriveFreeBytes -TargetPath $stagingRoot) / 1GB, 1)
                    Write-Host ("  [DriveFS] Cloud-confirmed {0}/{1} part(s) | pending ops: {2} | elapsed {3}/{4}m | C: {5} GB free | {6} {7} GB free" -f $conf, $tot, $ops, $elapsedMin, $effectiveTimeoutMin, $cFree, $stagingRoot, $sFree) -ForegroundColor DarkCyan
                    $lastReport = Get-Date
                }
            }
            Start-Sleep -Seconds 3
        }
        $rateLimited = $false
        $reason = "Timed out after ${effectiveTimeoutMin}m waiting for DriveFS cloud sync"
        try {
            $logDir = Join-Path $env:LOCALAPPDATA 'Google\DriveFS\Logs'
            if (Test-Path -LiteralPath $logDir) {
                $latestLog = Get-ChildItem -LiteralPath $logDir -Filter 'drive_fs*.txt' -File -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 1
                if ($latestLog) {
                    $tailLines = @(Get-Content -LiteralPath $latestLog.FullName -Tail 80 -ErrorAction SilentlyContinue)
                    if (@($tailLines | Where-Object { $_ -match 'userRateLimitExceeded|dailyLimitExceeded|storageQuotaExceeded|750' }).Count -gt 0) {
                        $rateLimited = $true
                        $reason = "$reason (DriveFS log indicates possible daily quota/rate limit)"
                    }
                }
            }
        } catch {
            # Best-effort log inspection only
        }
        return [PSCustomObject]@{ Ok = $false; Reason = $reason; RateLimited = $rateLimited }
    } finally {
        Remove-Item -LiteralPath $tmpSpec -Force -ErrorAction SilentlyContinue
    }
}

$activeUploadMode = $UploadMode
$driveFsTargetRoot = Join-Path $DriveFsRoot $DriveFolder
$driveFsDbPath = Find-DriveFsMetadataDb
if ($UploadMode -eq 'Auto') {
    $dfsRunning = $null -ne (Get-Process -Name 'GoogleDriveFS' -ErrorAction SilentlyContinue)
    if ($dfsRunning -and (Test-Path -LiteralPath $driveFsTargetRoot) -and $driveFsDbPath) {
        $activeUploadMode = 'DriveFS'
    } else {
        $activeUploadMode = 'Rclone'
    }
} elseif ($UploadMode -eq 'DriveFS') {
    Start-DriveFsIfStopped
    if (-not (Test-Path -LiteralPath $driveFsTargetRoot) -or -not $driveFsDbPath) {
        Write-Host '  WARNING: DriveFS unavailable; falling back to Rclone.' -ForegroundColor DarkYellow
        $activeUploadMode = 'Rclone'
    }
}

Write-Host ''
Write-Host '--- Preflight Summary ---' -ForegroundColor Cyan
Write-Host "Insta360+ Cloud files   : $totalClips ($breakdownText)"
Write-Host "Already in Drive folder : $existingFileCount file(s) ($(Format-Bytes $existingBytes))"
Write-Host "Google Drive free quota : $(if ($driveFreeBytes -ge 0) { Format-Bytes $driveFreeBytes } else { 'unknown / unlimited' })"
Write-Host "Local staging free space: $(Format-Bytes $stagingFreeBytes) ($StagingDir)"
Write-Host "Pipeline mode           : $(if ($NoPipeline) { 'OFF (sequential)' } else { 'ON (prefetch next file while uploading; max 2 items in staging)' })"
if ($activeUploadMode -eq 'DriveFS') {
    Write-Host "Upload backend          : DriveFS ($driveFsTargetRoot : Google Drive for Desktop, zero rclone QPM limit)" -ForegroundColor Green
} else {
    Write-Host "Upload backend          : Rclone (--transfers=$Transfers --drive-chunk-size=128M --tpslimit=4 --tpslimit-burst=2 --retries=3 --log-level=INFO)"
}
Write-Host ''

if ($DryRun) {
    Write-Host '--- File List (Dry Run: Videos & Images) ---' -ForegroundColor Cyan
    $i = 0
    foreach ($m in $mediaItems) {
        $i++
        Write-Host ('[{0}/{1}] {2} | {3} | {4} part(s) | {5}' -f $i, $totalClips, $m.MediaId, $m.SizeText, $m.PartCount, $m.Name)
    }
    Write-Host ''
    Write-Host 'Dry run complete. No files were downloaded or uploaded.' -ForegroundColor Green
    exit 0
}

[int64]$estimatedRemaining = [math]::Max([int64]0, $totalApproxBytes - $existingBytes)
if ($driveFreeBytes -ge 0 -and $driveFreeBytes -lt $estimatedRemaining -and -not $Force) {
    Write-Host ("WARNING: Google Drive free quota ({0}) is less than estimated remaining footage ({1})." -f (Format-Bytes $driveFreeBytes), (Format-Bytes $estimatedRemaining)) -ForegroundColor Red
    $answer = Read-Host 'Continue anyway? [Y/N]'
    if ($answer -notin @('y', 'Y', 'yes', 'YES')) {
        Write-Host 'Aborted by user.' -ForegroundColor Yellow
        exit 1
    }
}

# --- 5. Rolling pipelined download -> verify -> rclone move (auto-removes local staging) ---
if (-not (Test-Path -LiteralPath $StagingDir)) {
    New-Item -ItemType Directory -Force -Path $StagingDir | Out-Null
}
if (-not (Test-Path -LiteralPath $ManifestPath)) {
    'Timestamp,MediaId,Name,Parts,Bytes,DestSubpath,Status,Notes' | Set-Content -LiteralPath $ManifestPath -Encoding UTF8
}

$movedCount = 0
$skippedCount = 0
$failedCount = 0
$claimedFlatNames = @{}
$stopForUploadLimit = $false
$consecutiveDriveFsFails = 0
$partsCache = @{}
$prefetchHandle = $null
$pipelineEnabled = (-not $NoPipeline)

function Resolve-PartsCached {
    param([string]$MediaId)
    if ($partsCache.ContainsKey($MediaId)) {
        return ,$partsCache[$MediaId]
    }
    $resolved = Get-Insta360Parts -RegionName $activeRegion -MediaId $MediaId
    $partsCache[$MediaId] = $resolved
    return ,$resolved
}

try {
    for ($idx = 0; $idx -lt $totalClips; $idx++) {
        $item = $mediaItems[$idx]
        $clipNum = $idx + 1
        $safeMediaId = ConvertTo-SafeName -Name $item.MediaId
        Write-Host ('=== [{0}/{1}] {2} ({3}) ===' -f $clipNum, $totalClips, $item.Name, $item.SizeText) -ForegroundColor Cyan

        # Resolve exact parts for this item (video or image)
        $parts = @()
        try {
            $parts = Resolve-PartsCached -MediaId $item.MediaId
        } catch {
            Write-Host "  ERROR resolving parts: $($_.Exception.Message)" -ForegroundColor Red
            Write-ManifestEntry -MediaId $item.MediaId -Name $item.Name -Parts 0 -Bytes $item.ApproxBytes -DestSubpath '' -Status 'FAILED_PARTS' -Notes $_.Exception.Message
            $failedCount++
            continue
        }

        if ($parts.Count -eq 0) {
            Write-Host '  ERROR: No downloadable parts returned for item.' -ForegroundColor Red
            Write-ManifestEntry -MediaId $item.MediaId -Name $item.Name -Parts 0 -Bytes 0 -DestSubpath '' -Status 'FAILED_PARTS' -Notes 'No parts returned'
            $failedCount++
            continue
        }

        [int64]$clipBytes = 0
        foreach ($p in $parts) {
            $clipBytes += $p.Size
        }

        # Check if already present in Google Drive (Flat or ByMediaId)
        $remoteCheck = Test-AllPartsInRemote -RemoteIndex $remoteIndex -SafeMediaId $safeMediaId -Parts $parts
        if ($remoteCheck.Matched) {
            if ($prefetchHandle -and $prefetchHandle.MediaId -eq $item.MediaId) {
                Stop-ClipDownloadAsync -Handle $prefetchHandle
                $prefetchHandle = $null
            }
            Write-Host "  SKIPPED: All $($parts.Count) part(s) already verified in Google Drive." -ForegroundColor DarkGreen
            if ($remoteCheck.AllInFlat) {
                foreach ($p in $parts) {
                    $claimedFlatNames[$p.SafeName] = $item.MediaId
                }
            }
            Write-ManifestEntry -MediaId $item.MediaId -Name $item.Name -Parts $parts.Count -Bytes $clipBytes -DestSubpath $remoteCheck.ExistingSub -Status 'SKIPPED_ALREADY_IN_DRIVE' -Notes 'Size/MD5 matched'
            $skippedCount++
            continue
        }

        # Determine destination (with collision protection for Flat layout)
        $destSubpath = ''
        if ($Layout -eq 'ByMediaId') {
            $destSubpath = $safeMediaId
        } else {
            $hasCollision = $false
            foreach ($p in $parts) {
                if ($claimedFlatNames.ContainsKey($p.SafeName) -and $claimedFlatNames[$p.SafeName] -ne $item.MediaId) {
                    $hasCollision = $true
                    break
                }
                if ($remoteIndex.ContainsKey($p.SafeName) -and -not (Test-RemotePartMatches -RemoteIndex $remoteIndex -RelPath $p.SafeName -ExpectedSize $p.Size -ExpectedMd5 $p.Md5)) {
                    $hasCollision = $true
                    break
                }
            }
            if ($hasCollision) {
                $destSubpath = $safeMediaId
                Write-Host "  INFO: Filename collision detected at root; placing item under subfolder '$safeMediaId'." -ForegroundColor DarkYellow
            }
        }

        $destRemote = if ([string]::IsNullOrEmpty($destSubpath)) { $remoteRoot } else { "$remoteRoot/$destSubpath" }
        $localClipDir = Join-Path $StagingDir $safeMediaId

        # Download (reusing prefetched download if available, else retry loop)
        $downloadOk = $false
        $lastDownloadError = ''
        $startAttempt = 1

        $gDestDir = $null
        if ($activeUploadMode -eq 'DriveFS') {
            $gDestDir = if ([string]::IsNullOrEmpty($destSubpath)) { $driveFsTargetRoot } else { Join-Path $driveFsTargetRoot $destSubpath }
        }

        # Check if every part NOT yet in Google Drive already exists locally or in DriveFS folder (avoids re-downloading partial clips like #237)
        $partsMissingRemote = @($parts | Where-Object {
            $rk = if ([string]::IsNullOrEmpty($destSubpath)) { $_.SafeName } else { "$destSubpath/$($_.SafeName)" }
            -not (Test-RemotePartMatches -RemoteIndex $remoteIndex -RelPath $rk -ExpectedSize $_.Size -ExpectedMd5 $_.Md5)
        })
        $partsNeedingDownload = $partsMissingRemote
        if ($activeUploadMode -eq 'DriveFS' -and $gDestDir) {
            $partsNeedingDownload = @($partsMissingRemote | Where-Object {
                $gCandidate = Join-Path $gDestDir $_.SafeName
                -not ((Test-Path -LiteralPath $gCandidate) -and (Get-Item -LiteralPath $gCandidate).Length -eq $_.Size)
            })
        }
        if ($partsMissingRemote.Count -gt 0 -and $partsNeedingDownload.Count -eq 0) {
            Write-Host "  All $($partsMissingRemote.Count) remaining part(s) already present in DriveFS folder; waiting for cloud sync." -ForegroundColor DarkGreen
            $downloadOk = $true
        } elseif ($partsNeedingDownload.Count -gt 0 -and (Test-LocalPartsValid -LocalClipDir $localClipDir -Parts $partsNeedingDownload).Valid) {
            Write-Host ("  Using {0} already-staged remaining part(s) (skipping re-download of {1} part(s) already in Drive/DriveFS)." -f $partsNeedingDownload.Count, ($parts.Count - $partsNeedingDownload.Count)) -ForegroundColor DarkGreen
            $downloadOk = $true
        }

        if (-not $downloadOk -and $prefetchHandle -and $prefetchHandle.MediaId -eq $item.MediaId) {
            $prefResult = Wait-ClipDownloadAsync -Handle $prefetchHandle -LocalClipDir $localClipDir -Parts $parts
            $prefetchHandle = $null
            if ($prefResult.Ok) {
                Write-Host "  Prefetched download verified ($(Format-Bytes $clipBytes))." -ForegroundColor DarkGreen
                $downloadOk = $true
            } else {
                $lastDownloadError = $prefResult.Reason
                Write-Host "  WARNING: Prefetch incomplete ($lastDownloadError); retrying..." -ForegroundColor DarkYellow
            }
        } elseif ($prefetchHandle) {
            Stop-ClipDownloadAsync -Handle $prefetchHandle
            $prefetchHandle = $null
        }

        if (-not $downloadOk) {
            for ($attempt = $startAttempt; $attempt -le $MaxRetries; $attempt++) {
                Write-Host "  Downloading ($attempt/$MaxRetries) -> $localClipDir ($(Format-Bytes $clipBytes))"
                & $Instapi --region $activeRegion download $item.MediaId --out $StagingDir --resume
                $dlExit = $LASTEXITCODE

                if ($dlExit -eq 0) {
                    $check = Test-LocalPartsValid -LocalClipDir $localClipDir -Parts $parts
                    if ($check.Valid) {
                        $downloadOk = $true
                        break
                    }
                    $lastDownloadError = $check.Reason
                    Write-Host "  WARNING: $lastDownloadError" -ForegroundColor DarkYellow
                } else {
                    $lastDownloadError = "instapi360 download exited with code $dlExit"
                    Write-Host "  WARNING: $lastDownloadError" -ForegroundColor DarkYellow
                }
            }
        }

        if (-not $downloadOk) {
            Write-Host "  FAILED_DOWNLOAD: Leaving partial file(s) for --resume ($lastDownloadError)" -ForegroundColor Red
            Write-ManifestEntry -MediaId $item.MediaId -Name $item.Name -Parts $parts.Count -Bytes $clipBytes -DestSubpath $destSubpath -Status 'FAILED_DOWNLOAD' -Notes $lastDownloadError
            $failedCount++
            continue
        }

        # Start background prefetch for the NEXT non-skipped item before uploading current item
        if ($pipelineEnabled -and $null -eq $prefetchHandle) {
            for ($peek = $idx + 1; $peek -lt $totalClips; $peek++) {
                $nextItem = $mediaItems[$peek]
                $nextSafeId = ConvertTo-SafeName -Name $nextItem.MediaId
                try {
                    $nextParts = Resolve-PartsCached -MediaId $nextItem.MediaId
                    if ($nextParts.Count -eq 0) { continue }
                    $nextRemoteCheck = Test-AllPartsInRemote -RemoteIndex $remoteIndex -SafeMediaId $nextSafeId -Parts $nextParts
                    if ($nextRemoteCheck.Matched) { continue }
                    $prefetchHandle = Start-ClipDownloadAsync -RegionName $activeRegion -MediaId $nextItem.MediaId -SafeMediaId $nextSafeId -TargetStagingDir $StagingDir
                    Write-Host "  [Pipeline] Pre-downloading next item in background: $($nextItem.Name)" -ForegroundColor DarkCyan
                    break
                } catch {
                    # Let the main loop log parts resolution errors cleanly when it reaches that item
                    break
                }
            }
        }

        # Upload & clean staging (DriveFS first-party desktop sync OR stabilized rclone move)
        if ($activeUploadMode -eq 'DriveFS') {
            if (-not $gDestDir) {
                $gDestDir = if ([string]::IsNullOrEmpty($destSubpath)) { $driveFsTargetRoot } else { Join-Path $driveFsTargetRoot $destSubpath }
            }
            if (-not (Test-Path -LiteralPath $gDestDir)) {
                New-Item -ItemType Directory -Force -Path $gDestDir | Out-Null
            }
            $needsDiskCopy = $false
            foreach ($p in $parts) {
                $relKey = if ([string]::IsNullOrEmpty($destSubpath)) { $p.SafeName } else { "$destSubpath/$($p.SafeName)" }
                if (Test-RemotePartMatches -RemoteIndex $remoteIndex -RelPath $relKey -ExpectedSize $p.Size -ExpectedMd5 $p.Md5) { continue }
                $gCandidate = Join-Path $gDestDir $p.SafeName
                if (-not ((Test-Path -LiteralPath $gCandidate) -and (Get-Item -LiteralPath $gCandidate).Length -eq $p.Size)) {
                    $needsDiskCopy = $true
                    break
                }
            }
            if ($needsDiskCopy) {
                [int64]$minFree = [math]::Max([int64]25GB, [math]::Min([int64]60GB, $clipBytes + [int64]10GB))
                $curFree = Get-DriveFreeBytes -TargetPath $StagingDir
                if ($curFree -lt $minFree) {
                    Write-Host ("  [DriveFS] Low disk space ({0} free, need {1}); waiting up to 30m for cache eviction..." -f (Format-Bytes $curFree), (Format-Bytes $minFree)) -ForegroundColor DarkYellow
                    $waitUntil = (Get-Date).AddMinutes(30)
                    while ((Get-Date) -lt $waitUntil) {
                        Start-Sleep -Seconds 15
                        $curFree = Get-DriveFreeBytes -TargetPath $StagingDir
                        if ($curFree -ge $minFree) { break }
                    }
                    if ($curFree -lt [int64]20GB) {
                        $spaceErr = "Insufficient free space on staging/cache drive ($(Format-Bytes $curFree) free)"
                        Write-Host "  FAILED_UPLOAD: $spaceErr" -ForegroundColor Red
                        Write-ManifestEntry -MediaId $item.MediaId -Name $item.Name -Parts $parts.Count -Bytes $clipBytes -DestSubpath $destSubpath -Status 'FAILED_UPLOAD' -Notes $spaceErr
                        $failedCount++
                        $stopForUploadLimit = $true
                        break
                    }
                }
            }
            $partsToWait = New-Object System.Collections.Generic.List[object]
            $copyOk = $true
            $copyErr = ''
            Write-Host "  Uploading via Google Drive for Desktop -> $gDestDir"
            foreach ($p in $parts) {
                $relKey = if ([string]::IsNullOrEmpty($destSubpath)) { $p.SafeName } else { "$destSubpath/$($p.SafeName)" }
                $localFile = Join-Path $localClipDir $p.SafeName
                if (Test-RemotePartMatches -RemoteIndex $remoteIndex -RelPath $relKey -ExpectedSize $p.Size -ExpectedMd5 $p.Md5) {
                    if (Test-Path -LiteralPath $localFile) {
                        Remove-Item -LiteralPath $localFile -Force -ErrorAction SilentlyContinue
                    }
                    continue
                }
                $gDestFile = Join-Path $gDestDir $p.SafeName
                if ((Test-Path -LiteralPath $gDestFile) -and (Get-Item -LiteralPath $gDestFile).Length -eq $p.Size) {
                    if (Test-Path -LiteralPath $localFile) {
                        Remove-Item -LiteralPath $localFile -Force -ErrorAction SilentlyContinue
                    }
                    $partsToWait.Add($p)
                    continue
                }
                if (-not (Test-Path -LiteralPath $localFile)) {
                    $copyOk = $false
                    $copyErr = "Missing local file before DriveFS copy: $($p.SafeName)"
                    break
                }
                try {
                    Copy-Item -LiteralPath $localFile -Destination $gDestFile -Force
                    $gLen = (Get-Item -LiteralPath $gDestFile).Length
                    if ($gLen -ne $p.Size) {
                        $copyOk = $false
                        $copyErr = "DriveFS copy size mismatch on $($p.SafeName): got $gLen, expected $($p.Size)"
                        break
                    }
                    # Immediately delete verified staging copy from _staging
                    Remove-Item -LiteralPath $localFile -Force -ErrorAction SilentlyContinue
                    $partsToWait.Add($p)
                } catch {
                    $copyOk = $false
                    $copyErr = "DriveFS copy failed on $($p.SafeName): $($_.Exception.Message)"
                    break
                }
            }
            if (Test-Path -LiteralPath $localClipDir) {
                $remainingFiles = @(Get-ChildItem -LiteralPath $localClipDir -Force -Recurse -ErrorAction SilentlyContinue)
                if ($remainingFiles.Count -eq 0) {
                    Remove-Item -LiteralPath $localClipDir -Force -ErrorAction SilentlyContinue
                }
            }
            if ($copyOk) {
                $syncRes = Wait-DriveFsCloudSync -Parts $partsToWait.ToArray() -DbPath $driveFsDbPath
                if ($syncRes.Ok) {
                    $consecutiveDriveFsFails = 0
                    foreach ($p in $parts) {
                        $relKey = if ([string]::IsNullOrEmpty($destSubpath)) { $p.SafeName } else { "$destSubpath/$($p.SafeName)" }
                        $remoteIndex[$relKey] = [PSCustomObject]@{
                            Size = $p.Size
                            Md5  = $p.Md5
                        }
                        if ([string]::IsNullOrEmpty($destSubpath)) {
                            $claimedFlatNames[$p.SafeName] = $item.MediaId
                        }
                    }
                    Write-Host ("  MOVED: Verified in Google Drive cloud & removed from local staging ({0})." -f $syncRes.Reason) -ForegroundColor Green
                    Write-ManifestEntry -MediaId $item.MediaId -Name $item.Name -Parts $parts.Count -Bytes $clipBytes -DestSubpath $destSubpath -Status 'MOVED' -Notes 'DriveFS verified'
                    $movedCount++
                } else {
                    $consecutiveDriveFsFails++
                    Write-Host "  FAILED_UPLOAD: $($syncRes.Reason)" -ForegroundColor Red
                    Write-ManifestEntry -MediaId $item.MediaId -Name $item.Name -Parts $parts.Count -Bytes $clipBytes -DestSubpath $destSubpath -Status 'FAILED_UPLOAD' -Notes $syncRes.Reason
                    $failedCount++
                    if ($syncRes.RateLimited -or $consecutiveDriveFsFails -ge 2) {
                        Write-Host ''
                        Write-Host 'DriveFS sync stalled or Google Drive 750 GB / 24h daily upload cap may be reached. Stopping cleanly to prevent staging pile-up.' -ForegroundColor Yellow
                        Write-Host 'Re-run Run_Move_Insta360.cmd later (with -DriveFolder "Insata 360") to resume safely.' -ForegroundColor Yellow
                        $stopForUploadLimit = $true
                        break
                    }
                }
            } else {
                Write-Host "  FAILED_UPLOAD: $copyErr" -ForegroundColor Red
                Write-ManifestEntry -MediaId $item.MediaId -Name $item.Name -Parts $parts.Count -Bytes $clipBytes -DestSubpath $destSubpath -Status 'FAILED_UPLOAD' -Notes $copyErr
                $failedCount++
            }
            continue
        }

        Write-Host "  Uploading via rclone move -> $destRemote"
        $rcLogFile = Join-Path $StagingDir ("rclone_move_{0}.log" -f $safeMediaId)
        if (Test-Path -LiteralPath $rcLogFile) {
            Remove-Item -LiteralPath $rcLogFile -Force -ErrorAction SilentlyContinue
        }

        & $Rclone move $localClipDir $destRemote `
            "--transfers=$Transfers" `
            '--checkers=8' `
            '--retries=3' `
            '--low-level-retries=10' `
            '--tpslimit=4' `
            '--tpslimit-burst=2' `
            '--checksum' `
            '--drive-chunk-size=128M' `
            '--drive-stop-on-upload-limit' `
            '--stats=10s' `
            '--stats-one-line' `
            '--progress' `
            '--log-level=INFO' `
            "--log-file=$rcLogFile"
        $moveExit = $LASTEXITCODE

        $rcLogText = ''
        if (Test-Path -LiteralPath $rcLogFile) {
            $rcLogText = Get-Content -LiteralPath $rcLogFile -Raw -ErrorAction SilentlyContinue
            Remove-Item -LiteralPath $rcLogFile -Force -ErrorAction SilentlyContinue
        }

        if ($moveExit -eq 0) {
            if (Test-Path -LiteralPath $localClipDir) {
                $remainingFiles = @(Get-ChildItem -LiteralPath $localClipDir -Force -Recurse -ErrorAction SilentlyContinue)
                if ($remainingFiles.Count -eq 0) {
                    Remove-Item -LiteralPath $localClipDir -Force -ErrorAction SilentlyContinue
                }
            }
            foreach ($p in $parts) {
                $relKey = if ([string]::IsNullOrEmpty($destSubpath)) { $p.SafeName } else { "$destSubpath/$($p.SafeName)" }
                $remoteIndex[$relKey] = [PSCustomObject]@{
                    Size = $p.Size
                    Md5  = $p.Md5
                }
                if ([string]::IsNullOrEmpty($destSubpath)) {
                    $claimedFlatNames[$p.SafeName] = $item.MediaId
                }
            }
            Write-Host "  MOVED: Verified & removed from local staging." -ForegroundColor Green
            Write-ManifestEntry -MediaId $item.MediaId -Name $item.Name -Parts $parts.Count -Bytes $clipBytes -DestSubpath $destSubpath -Status 'MOVED' -Notes 'OK'
            $movedCount++
        } else {
            $note = if (-not [string]::IsNullOrWhiteSpace($rcLogText)) {
                $errLines = @($rcLogText -split "`r?`n" | Where-Object { $_ -match 'ERROR|NOTICE|Failed|retry|EOF|403|429|503|limit' -and $_ -notmatch 'shared Google Drive client_id' })
                $joined = if ($errLines.Count -gt 0) { $errLines -join ' | ' } else { ($rcLogText -replace '\r?\n', ' ').Trim() }
                $joined.Trim()
            } else {
                "rclone move exited with code $moveExit"
            }
            if ($note.Length -gt 300) {
                $note = $note.Substring(0, 300)
            }
            Write-Host "  FAILED_UPLOAD: $note" -ForegroundColor Red
            Write-ManifestEntry -MediaId $item.MediaId -Name $item.Name -Parts $parts.Count -Bytes $clipBytes -DestSubpath $destSubpath -Status 'FAILED_UPLOAD' -Notes $note
            $failedCount++

            if ($rcLogText -match 'upload limit|userRateLimitExceeded|quotaExceeded|daily limit|storageQuotaExceeded') {
                Write-Host ''
                Write-Host 'Google Drive upload/storage limit reached. Stopping cleanly.' -ForegroundColor Yellow
                Write-Host 'Re-run Run_Move_Insta360.cmd later (e.g. after 24h for the 750 GB/day limit) to resume from where it stopped.' -ForegroundColor Yellow
                $stopForUploadLimit = $true
                break
            }
        }
    }
} finally {
    if ($prefetchHandle) {
        Stop-ClipDownloadAsync -Handle $prefetchHandle
        $prefetchHandle = $null
    }
}

# --- 6. Final Post-Transfer Verification Audit ---
Write-Host ''
Write-Host '=== Final Verification Audit ===' -ForegroundColor Cyan
$finalIndex = Get-RcloneRemoteIndex -RemotePath $remoteRoot
[int64]$finalBytes = 0
foreach ($val in $finalIndex.Values) {
    $finalBytes += [int64]$val.Size
}

Write-Host "Moved this run               : $movedCount"
Write-Host "Skipped (already in Drive)   : $skippedCount"
Write-Host "Failed                       : $failedCount"
Write-Host "Verified files in Drive      : $($finalIndex.Count) file(s) ($(Format-Bytes $finalBytes)) in '$remoteRoot'"
Write-Host "Manifest log                 : $ManifestPath"
Write-Host ''
Write-Host 'IMPORTANT: Nothing was deleted from Insta360+ Cloud.' -ForegroundColor Yellow
if ($failedCount -eq 0 -and -not $stopForUploadLimit) {
    Write-Host "All clips succeeded! You can now double-check '$DriveFolder' in Google Drive and delete from Insta360+ Cloud whenever you are ready." -ForegroundColor Green
    exit 0
} else {
    Write-Host 'Some clips did not finish. Re-run this script to resume safely.' -ForegroundColor Yellow
    exit 1
}
