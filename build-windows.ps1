$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot

$venv = Join-Path $PSScriptRoot '.venv-build'
$python = Join-Path $venv 'Scripts\python.exe'

if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    if (-not (Get-Command py -ErrorAction SilentlyContinue)) {
        throw 'Python 3.12 with the Windows Python Launcher is required to create the build environment.'
    }

    & py -3.12 -m venv $venv
    if ($LASTEXITCODE -ne 0) {
        throw 'Failed to create the Python 3.12 build environment.'
    }
}

& $python -c "import sys; print(sys.version); assert sys.version_info[:2] == (3, 12), 'Build requires Python 3.12'"
if ($LASTEXITCODE -ne 0) {
    throw 'The .venv-build environment must use Python 3.12. Remove it and rerun this script to recreate it.'
}

& $python -m pip install -r (Join-Path $PSScriptRoot 'requirements-build.txt')
if ($LASTEXITCODE -ne 0) {
    throw 'Failed to install the executable build dependencies.'
}

& $python -c "import tkinter; print(tkinter.Tcl().eval('info patchlevel'))"
if ($LASTEXITCODE -ne 0) {
    throw 'Tkinter/Tcl is unavailable. Install or repair Python 3.12 with Tcl/Tk enabled.'
}

& $python -m PyInstaller --noconfirm --clean (Join-Path $PSScriptRoot 'QuiltingTools.spec')
if ($LASTEXITCODE -ne 0) {
    throw 'PyInstaller failed to build the executable.'
}

$executable = Join-Path $PSScriptRoot 'dist\QuiltingTools.exe'
if (-not (Test-Path -LiteralPath $executable -PathType Leaf)) {
    throw "PyInstaller completed without creating $executable"
}

Write-Host "Built $executable"
