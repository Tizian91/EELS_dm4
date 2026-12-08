# Startet die EELS-GUI in der HyperSpy-conda-Umgebung.
$py = "C:\Users\uk008135\AppData\Local\miniconda3\envs\HyperSpy\python.exe"
$here = Split-Path -Parent $MyInvocation.MyCommand.Definition
Set-Location $here
& $py -m eels_app.main
