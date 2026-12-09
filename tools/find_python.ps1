# Gemeinsame Suche nach der python.exe der EELS-conda-Umgebung.
# Wird von run_gui.ps1 und run_tests.ps1 per Dot-Sourcing eingebunden.
#
# Gesucht wird ohne festen Pfad: in Frage kommen die Umgebungsnamen unten,
# verwendet wird die erste, in der exspy installiert ist.
# Eigener Pfad zur python.exe:  $env:EELS_PYTHON = "...\python.exe"

$EelsEnvNames = @("EELS", "HyperSpy")

function Find-EelsPython {
    if ($env:EELS_PYTHON -and (Test-Path $env:EELS_PYTHON)) { return $env:EELS_PYTHON }

    # Kandidaten: von conda registrierte Umgebungen + uebliche Installationsorte
    $dirs = @()
    $registry = Join-Path $env:USERPROFILE ".conda\environments.txt"
    if (Test-Path $registry) { $dirs += Get-Content $registry | Where-Object { $_.Trim() } }
    $roots = @("$env:USERPROFILE\miniconda3", "$env:LOCALAPPDATA\miniconda3",
               "$env:USERPROFILE\anaconda3", "$env:USERPROFILE\miniforge3",
               "$env:ProgramData\miniconda3", "$env:ProgramData\anaconda3")
    foreach ($r in $roots) { foreach ($n in $EelsEnvNames) { $dirs += Join-Path $r "envs\$n" } }

    foreach ($n in $EelsEnvNames) {
        foreach ($d in ($dirs | Select-Object -Unique)) {
            if ((Split-Path $d -Leaf) -ne $n) { continue }
            $py = Join-Path $d "python.exe"
            $exspy = Join-Path $d "Lib\site-packages\exspy"
            if ((Test-Path $py) -and (Test-Path $exspy)) { return $py }
        }
    }
    return $null
}
