$ErrorActionPreference = 'Stop'
$script = Join-Path $PSScriptRoot 'tools\new_game.py'
if ($env:Z1_BOOTSTRAP_PYTHON) {
    & $env:Z1_BOOTSTRAP_PYTHON $script @args
} elseif (Get-Command py -ErrorAction SilentlyContinue) {
    & py -3 $script @args
} else {
    & python $script @args
}
exit $LASTEXITCODE
