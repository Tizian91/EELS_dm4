# Startet die EELS-GUI in der passenden conda-Umgebung.
#
# Die Umgebung wird automatisch gesucht (kein fester Pfad, siehe
# tools/find_python.ps1). Eigener Pfad zur python.exe:
#   $env:EELS_PYTHON = "...\python.exe"; ./run_gui.ps1

$here = Split-Path -Parent $MyInvocation.MyCommand.Definition
. (Join-Path $here "tools\find_python.ps1")

$py = Find-EelsPython
if (-not $py) {
    Write-Host "Keine passende conda-Umgebung gefunden (gesucht: $($EelsEnvNames -join ', ') mit exspy)." -ForegroundColor Red
    Write-Host "Anlegen mit:  conda env create -f environment.yml -n EELS"
    Read-Host "Enter zum Schliessen"
    exit 1
}

Set-Location $here
Write-Host "Starte EELS-GUI mit $py"
& $py -m eels_app.main
if ($LASTEXITCODE -ne 0) {
    Write-Host "Die GUI wurde mit Fehlercode $LASTEXITCODE beendet." -ForegroundColor Red
    Read-Host "Enter zum Schliessen"
}
