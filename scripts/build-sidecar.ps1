$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$python = "$root\.venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    python -m venv .venv
}

& $python -m pip install --upgrade pip
& $python -m pip install torch --index-url https://download.pytorch.org/whl/cpu
& $python -m pip install -r requirements-desktop.txt
& $python -m pip install pyinstaller

$targetTriple = (rustc -vV | Select-String "^host:").Line.Split(":")[1].Trim()
$distDir = "$root\src-tauri\binaries\build"

& $python -m PyInstaller `
    --noconfirm `
    --clean `
    --onefile `
    --name signer `
    --paths "$root\python" `
    --add-data "$root\python\templates;templates" `
    --add-data "$root\python\assets;assets" `
    --collect-all torch `
    --collect-all transformers `
    --collect-all cv2 `
    --collect-all weasyprint `
    --distpath $distDir `
    "$root\python\signer_cli.py"

$source = "$distDir\signer.exe"
$destination = "$root\src-tauri\binaries\signer-$targetTriple.exe"
Copy-Item -Force $source $destination
Remove-Item -Recurse -Force $distDir
Write-Host "Built sidecar: $destination"
