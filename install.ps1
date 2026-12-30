# Gets uv (which gets Python), then starts the workbench. Everything stays in cache\.
#   .\install.ps1            open the menu
#   .\install.ps1 status     any workbench command
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$uv = Join-Path $root 'cache\uv\uv.exe'

if (-not (Test-Path $uv)) {
    $version = '0.13.15'
    $sha256 = 'acd56d3aa1f34368c52f7f5d3230abdf3e17f43247c396c0096821f5219b5c6c'
    $zip = Join-Path $root 'cache\uv\uv.zip'
    New-Item -ItemType Directory -Force (Split-Path $uv) | Out-Null
    Write-Host "Downloading uv $version..."
    [Net.ServicePointManager]::SecurityProtocol = 'Tls12'
    $ProgressPreference = 'SilentlyContinue'   # the progress bar makes downloads very slow
    Invoke-WebRequest -UseBasicParsing -OutFile $zip `
        "https://github.com/astral-sh/uv/releases/download/$version/uv-x86_64-pc-windows-msvc.zip"
    if ((Get-FileHash $zip -Algorithm SHA256).Hash -ne $sha256) { Remove-Item $zip; throw 'uv download is corrupt. Run again.' }
    Expand-Archive -Force $zip (Split-Path $uv)
    Remove-Item $zip
    # first run: what the model library needs to compress (it is tried again when first used)
    & (Join-Path $root 'workbench.cmd') compress --setup | Out-Null
}

& (Join-Path $root 'workbench.cmd') @args
exit $LASTEXITCODE
