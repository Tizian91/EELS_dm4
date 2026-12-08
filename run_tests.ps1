# Fuehrt die Testsuite in der HyperSpy-conda-Umgebung aus.
# Nur schnelle Unit-Tests:  $env:FAST=1; ./run_tests.ps1
$py = "C:\Users\uk008135\AppData\Local\miniconda3\envs\HyperSpy\python.exe"
$here = Split-Path -Parent $MyInvocation.MyCommand.Definition
Set-Location $here
$env:PYTHONPATH = $here
& $py -m unittest discover -s tests -t $here -p "test_*.py" -v
