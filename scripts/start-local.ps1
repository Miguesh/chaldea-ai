param(
    [ValidateRange(1024, 65535)]
    [int]$Port = 8765,
    [string]$Database,
    [switch]$SkipBuild
)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path $PSScriptRoot -Parent
Push-Location -LiteralPath $projectRoot
try {
    uv sync --locked
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    if (-not $SkipBuild) {
        npm.cmd --prefix frontend ci --no-fund
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        npm.cmd --prefix frontend run build
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }
    $serverArgs = @('run', '--locked', 'python', '-m', 'chaldea_ai')
    if ($Database) {
        $serverArgs += @('--db', $Database)
    }
    $serverArgs += @('serve', '--port', "$Port")
    uv @serverArgs
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}
