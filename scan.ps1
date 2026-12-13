# usage: ./scan.ps1 <object.stl> --out <dir> [--seed N] [--rovers R] [--crane C] [--no-eval]
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root
$py = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { $py = "python" }
& $py -m runner.scan @args
exit $LASTEXITCODE
