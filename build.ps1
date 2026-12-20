$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

$Python = $env:PYTHON_EXE
if (-not $Python) {
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd) { $Python = $cmd.Source }
}
if (-not $Python) {
    $pyLauncher = Get-Command py -ErrorAction SilentlyContinue
    if ($pyLauncher) {
        $Python = (& py -3.12 -c "import sys; print(sys.executable)" 2>$null)
        if (-not $Python) { $Python = (& py -3 -c "import sys; print(sys.executable)" 2>$null) }
    }
}
if (-not $Python -or -not (Test-Path $Python)) {
    throw "Python 3.12+ not found in PATH. Set `$env:PYTHON_EXE or install Python."
}

if (-not (Get-Command gcc -ErrorAction SilentlyContinue)) {
    throw "MinGW-w64 gcc not found in PATH."
}

Write-Host "[1/2] Compiling keybf.exe..."
& gcc -O3 -maes "-msse4.1" -fopenmp -Wall -Wextra -o "$Root\keybf.exe" "$Root\keybf.c" -static
if ($LASTEXITCODE -ne 0) {
    throw "gcc failed with exit code $LASTEXITCODE"
}

Write-Host "[2/2] Packaging dist\SilverKeyDumper.exe..."
$pyArgs = @(
    "-m", "PyInstaller",
    "--noconfirm",
    "--clean",
    "--onefile",
    "--windowed",
    "--uac-admin",
    "--name", "SilverKeyDumper",
    "--add-binary", "$Root\keybf.exe;."
)
if (Test-Path "$Root\assets\gratia.ico") {
    $pyArgs += @("--icon", "$Root\assets\gratia.ico")
}
if (Test-Path "$Root\assets") {
    $pyArgs += @("--add-data", "$Root\assets;assets")
}
$pyArgs += "$Root\gui.py"

& $Python @pyArgs
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller failed with exit code $LASTEXITCODE"
}

Write-Host "Done: $Root\dist\SilverKeyDumper.exe"
