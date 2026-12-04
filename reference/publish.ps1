$ErrorActionPreference = 'Stop'
$script = Join-Path $PSScriptRoot '..\tools\publish.py'
if ($env:Z1_BOOTSTRAP_PYTHON) {
    & $env:Z1_BOOTSTRAP_PYTHON $script $PSScriptRoot @args
} elseif (Get-Command py -ErrorAction SilentlyContinue) {
    & py -3 $script $PSScriptRoot @args
} else {
    & python $script $PSScriptRoot @args
}
exit $LASTEXITCODE
