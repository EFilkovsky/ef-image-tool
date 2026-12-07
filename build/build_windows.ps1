# Builds EF Image Tool on Windows: checks, the program folder, the self-test, the portable zip and the installer.
# Run from the repository folder in PowerShell:   .\build\build_windows.ps1
# The GitHub check (.github\workflows\ci.yml) runs this same script on a clean Windows machine.
# Signing (once an Artifact Signing account exists): set EF_SIGN_COMMAND to the signtool command line that
# ends in $f, for example:  signtool.exe sign /v /fd SHA256 /tr http://timestamp.acs.microsoft.com /td SHA256
#   /dlib <path>\Azure.CodeSigning.Dlib.dll /dmdf <path>\metadata.json $f
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)

function Run($exe, [string[]]$arguments) {
    & $exe @arguments
    if ($LASTEXITCODE -ne 0) { throw "$exe $($arguments -join ' ') failed with exit code $LASTEXITCODE" }
}

Run python @('-m', 'pip', 'install', '--disable-pip-version-check', '-r', 'requirements-build.txt')
Run python @('-m', 'ruff', 'check', 'app', 'tests')
Run python @('-m', 'pytest')

Remove-Item -Recurse -Force build\dist, build\work, build\samples, build\selftest-out -ErrorAction SilentlyContinue
Run python @('-m', 'PyInstaller', '--noconfirm', '--clean', '--distpath', 'build\dist', '--workpath', 'build\work',
             'build\efimagetool.spec')
$exe = 'build\dist\EF Image Tool\EF Image Tool.exe'
Copy-Item THIRD-PARTY-NOTICES.txt 'build\dist\EF Image Tool\'   # next to the exe, where people look

# EF Image Tool ships no HEIF or HEVC code (Windows decodes HEIC photos). Stop if any file in the program
# folder looks like one, and say what was checked so the build log shows the result either way.
$progDir = (Resolve-Path 'build\dist\EF Image Tool').Path
$files = @(Get-ChildItem -Path $progDir -Recurse -File | ForEach-Object { $_.FullName.Substring($progDir.Length + 1) })
$found = @($files | Where-Object { $_ -match '(?i)heif|de265|x265|hevc' })
Write-Host "HEIF/HEVC check: $($files.Count) files in the program folder checked for heif, de265, x265 or hevc: $($found.Count) found."
if ($found.Count -gt 0) {
    $found | ForEach-Object { Write-Host "  $_" }
    throw 'The program folder holds HEIF or HEVC files. EF Image Tool must not ship them.'
}

if ($env:EF_SIGN_COMMAND) {
    Run cmd @('/c', ($env:EF_SIGN_COMMAND -replace '\$f', "`"$exe`""))
}

# Self-test: the built program converts tricky sample pictures to every format and checks nothing came out blank.
Run python @('tests\make_samples.py', 'build\samples')
$p = Start-Process -FilePath $exe -ArgumentList @('--selftest', 'build\samples', 'build\selftest-out') -Wait -PassThru
Get-Content 'build\selftest-out\selftest.txt' -ErrorAction SilentlyContinue | ForEach-Object { Write-Host "selftest: $_" }
if ($p.ExitCode -ne 0) { throw "Self-test failed (exit $($p.ExitCode)). See build\selftest-out\selftest.txt" }

$version = (& python -c "import sys; sys.path.insert(0, 'app'); from version import APP_VERSION; print(APP_VERSION)").Trim()
# The build is for the machine type of the Python that runs it: x64 (AMD64) or Windows on ARM (ARM64).
$arm = (& python -c "import platform; print(platform.machine())").Trim() -eq 'ARM64'
$suffix = if ($arm) { '-arm64' } else { '' }
Compress-Archive -Path 'build\dist\EF Image Tool' -DestinationPath "build\dist\EF-Image-Tool-$version-portable$suffix.zip" -Force

$iscc = Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6\ISCC.exe'
$isccArgs = @("/DAppVersion=$version")
if ($arm) { $isccArgs += @('/DARM64') }
if ($env:EF_SIGN_COMMAND) { $isccArgs += @('/DSIGN', "/Sefsign=$($env:EF_SIGN_COMMAND)") }
Run $iscc ($isccArgs + @('build\installer.iss'))
Write-Host "Done: build\dist\EF-Image-Tool-Setup-$version$suffix.exe and build\dist\EF-Image-Tool-$version-portable$suffix.zip"
# Sizes and checksums in the log, for the download page and for anyone who wants to check a download
$installed = (Get-ChildItem -Path 'build\dist\EF Image Tool' -Recurse -File | Measure-Object -Property Length -Sum).Sum
Write-Host ("Program folder: {0:N0} bytes ({1:N0} MB)" -f $installed, ($installed / 1MB))
Get-ChildItem 'build\dist\*.exe', 'build\dist\*.zip' | ForEach-Object {
    Write-Host ("{0}: {1:N0} bytes ({2:N1} MB), SHA-256 {3}" -f $_.Name, $_.Length, ($_.Length / 1MB),
                (Get-FileHash $_.FullName -Algorithm SHA256).Hash.ToLower())
}
