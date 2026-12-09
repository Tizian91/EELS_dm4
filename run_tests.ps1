# Fuehrt die Testsuite in der EELS-conda-Umgebung aus.
# Nur schnelle Unit-Tests:  $env:FAST=1; ./run_tests.ps1
# Umgebung wird automatisch gesucht (tools/find_python.ps1);
# eigener Pfad:  $env:EELS_PYTHON = "...\python.exe"

$here = Split-Path -Parent $MyInvocation.MyCommand.Definition
. (Join-Path $here "tools\find_python.ps1")

$py = Find-EelsPython
if (-not $py) {
    Write-Host "Keine passende conda-Umgebung gefunden (gesucht: $($EelsEnvNames -join ', ') mit exspy)." -ForegroundColor Red
    exit 1
}

Set-Location $here
$env:PYTHONPATH = $here
& $py -m unittest discover -s tests -t $here -p "test_*.py" -v
exit $LASTEXITCODE
