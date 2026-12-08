# Baut die EELS-GUI als Windows-Programm (Ordner dist\EELS-Auswertung\ mit
# EELS-Auswertung.exe). Benoetigt die conda-Umgebung "EELS-build"
# (HyperSpy-Pakete + PyInstaller), angelegt mit:
#   conda create -n EELS-build -c conda-forge python=3.11 hyperspy=2.4.0 `
#     exspy=0.3.2 pyqt=5.15 matplotlib=3.10 numpy=2.4 h5py dask numba scipy `
#     scikit-image markdown-it-py=4.3 pooch pyinstaller
#
# Optionen:
#   ./build_exe.ps1            Fenster-Programm (ohne Konsole)
#   ./build_exe.ps1 -Console   mit Konsolenfenster (Fehlersuche)
param([switch]$Console)

$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Definition
Set-Location $here

$envRoot = Join-Path $env:LOCALAPPDATA "miniconda3\envs\EELS-build"
$py = Join-Path $envRoot "python.exe"
if (-not (Test-Path $py)) { throw "Build-Umgebung nicht gefunden: $envRoot" }

# GOS "dft" aus dem pooch-Cache mitpacken (falls vorhanden)
$gos = Get-ChildItem (Join-Path $env:LOCALAPPDATA "pooch\pooch\Cache") `
    -Filter "*Segger_Guzzinati_Kohl_1.5.0.gosh" -ErrorAction SilentlyContinue |
    Select-Object -First 1
if ($gos) { $env:EELS_GOS_FILE = $gos.FullName } else { $env:EELS_GOS_FILE = "" }

if ($Console) { $env:EELS_CONSOLE = "1" } else { $env:EELS_CONSOLE = "0" }

# Bibliotheken der conda-Env (Qt, MKL, HDF5 ...) muessen fuer PyInstaller
# auffindbar sein.
$env:PATH = "$envRoot;$envRoot\Library\bin;$envRoot\Scripts;$env:PATH"

# PyInstaller schreibt seine INFO-Zeilen nach stderr; PowerShell 5.1 wuerde das
# mit "Stop" als Fehler werten -> fuer den Aufruf lockern, Exitcode pruefen.
$ErrorActionPreference = "Continue"
& $py -m PyInstaller --noconfirm --clean `
    --distpath (Join-Path $here "dist") `
    --workpath (Join-Path $here "build") `
    (Join-Path $here "packaging\eels.spec") 2>&1 | ForEach-Object { "$_" }
$ErrorActionPreference = "Stop"
if ($LASTEXITCODE -ne 0) { throw "PyInstaller fehlgeschlagen ($LASTEXITCODE)" }

# Lizenz + Fremdkomponenten-Hinweise sichtbar neben die exe legen
$out = Join-Path $here "dist\EELS-Auswertung"
Copy-Item (Join-Path $here "LICENSE") (Join-Path $out "LICENSE.txt") -Force
Copy-Item (Join-Path $here "THIRD_PARTY_NOTICES.md") $out -Force

Write-Host ""
Write-Host "Fertig: $here\dist\EELS-Auswertung\EELS-Auswertung.exe"
