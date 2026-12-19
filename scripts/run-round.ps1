# EF Image Tool: lint, tests, build, signing check, and a silent install and uninstall test, in one run.
# Run it from a NORMAL PowerShell window, never an Administrator one. Paste this one line:
#   powershell -NoProfile -ExecutionPolicy Bypass -File "D:\EF Image Tool\src\scripts\run-round.ps1"
# A later round passes its own number, for example: ... -File "...\run-round.ps1" -Round R004
# Everything it prints is also saved to the round's build log, for example:
#   D:\EF-Ops\outbox\image-tool\R003-artifacts\build.log
# Nothing is deleted, nothing is published, and the program is not run except by the self-test in the build.
#
# THE SCREEN LOCK (DEC-084). There is one lock for the whole family: D:\EF-Ops\_lock\screen.lock. It is always there and says IDLE or BUSY.
# This script claims it only when it says IDLE, writes "BUSY EF Image Tool <time>" while it works, and writes IDLE again
# when it ends, also when it stops on an error. It never creates the file and never deletes it.
param([string]$Round = 'R003')
$ErrorActionPreference = 'Stop'

$root = 'D:\EF Image Tool\src'
$venvScripts = 'D:\EF Image Tool\venv\Scripts'
$signingFolder = 'D:\EF Image Tool\signing'
$outboxRound = Join-Path 'D:\EF-Ops\outbox\image-tool' ($Round + '-artifacts')
$logFile = Join-Path $outboxRound 'build.log'
$lock = 'D:\EF-Ops\_lock\screen.lock'
$startMenuFolder = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\EF Image Tool'
$appId = '{6B0F3A52-8E1D-4C4B-9E7A-EF1A6E7700C1}_is1'
$failure = $null
$signProblems = @()
$claimed = $false

# Refuse an Administrator window: the test must run as the person does, in a normal window.
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if ($isAdmin) { Write-Host 'This is an Administrator window. Close it and open a normal PowerShell window, then run the line again.'; return }

# Claim the screen only when the lock says IDLE. Nothing below starts until the claim is made.
if (-not (Test-Path -LiteralPath $lock)) { Write-Host "The screen lock file is missing: $lock. This script never creates it. Ask the EF Tools app chat to put it back, then run the line again."; return }
$state = (Get-Content -LiteralPath $lock -Raw)
if ($null -eq $state) { $state = '' }
$state = $state.Trim()
if ($state -notmatch '^IDLE') {
    if ($state -match '^BUSY') { Write-Host "Another chat is using the screen: $state"; Write-Host 'Wait until it says IDLE, then run the line again. Nothing was started.' }
    else { Write-Host "The screen lock says something this script does not know: ""$state"". Nothing was started. Ask the EF Tools app chat." }
    return
}
Set-Content -LiteralPath $lock -Value ('BUSY EF Image Tool ' + (Get-Date -Format 'yyyy-MM-dd HH:mm'))
$claimed = $true

try {
    New-Item -ItemType Directory -Force -Path $outboxRound | Out-Null
    Start-Transcript -Path $logFile -Force | Out-Null
    Write-Host ('Round ' + $Round + ', started ' + (Get-Date -Format 'yyyy-MM-dd HH:mm'))

    Set-Location -LiteralPath $root
    $env:PATH = "$venvScripts;$signingFolder;$env:PATH"
    $env:EF_SIGN_COMMAND = 'cmd /c sign.cmd $f'

    function Invoke-Checked([string]$title, [scriptblock]$command) {
        Write-Host ''
        Write-Host "== $title"
        $global:LASTEXITCODE = 0
        & $command
        if ($LASTEXITCODE -ne 0) { throw "$title failed (exit code $LASTEXITCODE)" }
    }

    Invoke-Checked 'Python version (must be 3.12)' {
        $version = (& python -c "import sys; print(sys.version.split()[0])").Trim()
        Write-Host "Python $version"
        if (-not $version.StartsWith('3.12.')) { throw "Python 3.12 is needed, found $version" }
    }
    Invoke-Checked 'Lint (ruff)' { python -m ruff check app tests }
    Invoke-Checked 'Tests (pytest)' { python -m pytest -q }
    Invoke-Checked 'Build: program folder, self-test, signing, portable zip, installer' {
        & .\build\build_windows.ps1
    }

    $installer = Get-ChildItem -LiteralPath 'build\dist' -Filter 'EF-Image-Tool-Setup-*.exe' |
        Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if (-not $installer) { throw 'No installer was found in build\dist' }
    $programPath = (Resolve-Path -LiteralPath 'build\dist\EF Image Tool\EF Image Tool.exe').Path
    Write-Host "Installer: $($installer.FullName)"

    $testFolder = Join-Path $env:TEMP ('efit-verify-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
    $installDir = Join-Path $testFolder 'EF Image Tool'
    $installedExe = Join-Path $installDir 'EF Image Tool.exe'
    $uninstaller = Join-Path $installDir 'unins000.exe'

    Write-Host ''
    Write-Host "== Silent install, for this user only (/CURRENTUSER), into $installDir (no desktop icon, right-click menu or Send to)"
    $install = Start-Process -FilePath $installer.FullName -PassThru -Wait -ArgumentList (
        '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CURRENTUSER "/DIR=' + $installDir +
        '" "/MERGETASKS=!desktopicon,!contextmenu,!sendto"')
    Write-Host "Installer exit code: $($install.ExitCode)"
    if ($install.ExitCode -ne 0) { throw "Silent install failed (exit code $($install.ExitCode))" }
    if (-not (Test-Path -LiteralPath $installedExe)) { throw "Program not found after install: $installedExe" }
    if (-not (Test-Path -LiteralPath $uninstaller)) { throw "Uninstaller not found after install: $uninstaller" }

    Write-Host ''
    Write-Host '== Install record and Start menu'
    $userRecord = Test-Path -LiteralPath "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\$appId"
    $machineRecord = Test-Path -LiteralPath "HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\$appId"
    Write-Host "Install record: for this user $userRecord, for all users $machineRecord (for this test: user yes, all users no)"
    if (-not $userRecord -or $machineRecord) { throw 'The install did not register for this user only' }
    $startItems = @(Get-ChildItem -LiteralPath $startMenuFolder -ErrorAction SilentlyContinue)
    Write-Host 'Start menu items:'
    $startItems | ForEach-Object { Write-Host "  $($_.Name)" }
    $donate = @($startItems | Where-Object { $_.Name -like 'Donate*' })
    Write-Host "Donate shortcuts in the Start menu: $($donate.Count) (must be 0)"
    if ($donate.Count -gt 0) { throw 'A Donate shortcut is still in the Start menu' }

    Write-Host ''
    Write-Host "== Signatures: Get-AuthenticodeSignature on the program, the installer and the uninstaller"
    $targets = [ordered]@{
        'program'     = $programPath
        'installer'   = $installer.FullName
        'uninstaller' = (Resolve-Path -LiteralPath $uninstaller).Path
    }
    foreach ($name in $targets.Keys) {
        $sig = Get-AuthenticodeSignature -LiteralPath $targets[$name]
        $who = if ($sig.SignerCertificate) { $sig.SignerCertificate.Subject } else { '(no certificate)' }
        Write-Host ("{0}: {1} | {2} | {3}" -f $name, $sig.Status, $sig.StatusMessage, $who)
        if ($sig.Status -ne 'Valid') { $signProblems += $name }
    }

    Write-Host ''
    Write-Host '== Silent uninstall (no prompt, so settings, presets and logs are kept)'
    $remove = Start-Process -FilePath $uninstaller -PassThru -Wait `
        -ArgumentList '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART'
    Write-Host "Uninstaller exit code: $($remove.ExitCode)"
    if ($remove.ExitCode -ne 0) { throw "Silent uninstall failed (exit code $($remove.ExitCode))" }
    Write-Host "Program still in the test folder after uninstall: $(Test-Path -LiteralPath $installedExe) (must be False)"
    if (Test-Path -LiteralPath $installedExe) { throw 'The program is still there after uninstall' }
    Write-Host "Start menu folder still there after uninstall: $(Test-Path -LiteralPath $startMenuFolder) (must be False)"

    if ($signProblems.Count -gt 0) {
        throw "Windows' check did not say Valid for: $($signProblems -join ', ')"
    }
    Write-Host ''
    Write-Host 'RESULT: every step passed, and Get-AuthenticodeSignature says Valid for all three files.'
}
catch {
    $failure = $_
    Write-Host ''
    Write-Host "RESULT: FAILED: $($_.Exception.Message)"
}
finally {
    try { Stop-Transcript | Out-Null } catch { }
    # Release the screen whether the run passed or stopped on an error. Never created, never deleted.
    if ($claimed) { Set-Content -LiteralPath $lock -Value 'IDLE' }
}
if ($failure) { exit 1 }
