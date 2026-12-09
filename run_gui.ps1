# Startet die EELS-GUI in der passenden conda-Umgebung.
#
# Die Umgebung wird automatisch gesucht (kein fester Pfad): in Frage kommen
# die Namen unten, verwendet wird die erste, in der exspy installiert ist.
# Eigener Pfad zur python.exe:  $env:EELS_PYTHON = "...\python.exe"; ./run_gui.ps1

$envNames = @("EELS", "HyperSpy")

function Find-EelsPython {
    if ($env:EELS_PYTHON -and (Test-Path $env:EELS_PYTHON)) { return $env:EELS_PYTHON }

    # Kandidaten: von conda registrierte Umgebungen + uebliche Installationsorte
    $dirs = @()
    $registry = Join-Path $env:USERPROFILE ".conda\environments.txt"
    if (Test-Path $registry) { $dirs += Get-Content $registry | Where-Object { $_.Trim() } }
    $roots = @("$env:USERPROFILE\miniconda3", "$env:LOCALAPPDATA\miniconda3",
               "$env:USERPROFILE\anaconda3", "$env:USERPROFILE\miniforge3",
               "$env:ProgramData\miniconda3", "$env:ProgramData\anaconda3")
    foreach ($r in $roots) { foreach ($n in $envNames) { $dirs += Join-Path $r "envs\$n" } }

    foreach ($n in $envNames) {
        foreach ($d in ($dirs | Select-Object -Unique)) {
            if ((Split-Path $d -Leaf) -ne $n) { continue }
            $py = Join-Path $d "python.exe"
            $exspy = Join-Path $d "Lib\site-packages\exspy"
            if ((Test-Path $py) -and (Test-Path $exspy)) { return $py }
        }
    }
    return $null
}

$py = Find-EelsPython
if (-not $py) {
    Write-Host "Keine passende conda-Umgebung gefunden (gesucht: $($envNames -join ', ') mit exspy)." -ForegroundColor Red
    Write-Host "Anlegen mit:  conda env create -f environment.yml -n EELS"
    Read-Host "Enter zum Schliessen"
    exit 1
}

$here = Split-Path -Parent $MyInvocation.MyCommand.Definition
Set-Location $here
Write-Host "Starte EELS-GUI mit $py"
& $py -m eels_app.main
if ($LASTEXITCODE -ne 0) {
    Write-Host "Die GUI wurde mit Fehlercode $LASTEXITCODE beendet." -ForegroundColor Red
    Read-Host "Enter zum Schliessen"
}
