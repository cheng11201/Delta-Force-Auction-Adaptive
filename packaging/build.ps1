param([string]$Python = ".\.venv\Scripts\python.exe", [switch]$ReuseRuntime)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Push-Location $root
try {
    $compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
    $options = @()
    if ($ReuseRuntime) { $options += '--app-only' }
    & $Python -B -X utf8 packaging/bundle.py @options
    if ($LASTEXITCODE -ne 0) { throw "Bundle failed ($LASTEXITCODE)" }
    New-Item -ItemType Directory -Force dist | Out-Null
    $exe = 'dist\AuctionAdaptive-1.0.0-win-x64.exe'
    $argsList = @('/nologo','/codepage:65001','/target:winexe','/platform:x64','/optimize+',
        '/reference:System.dll','/reference:System.Core.dll','/reference:System.Drawing.dll',
        '/reference:System.Windows.Forms.dll','/reference:System.IO.Compression.dll',
        '/reference:System.IO.Compression.FileSystem.dll',
        '/resource:build\runtime.zip,runtime.zip','/resource:build\app.zip,app.zip',
        "/out:$exe",'packaging\Launcher.cs','build\PackageId.cs')
    & $compiler @argsList
    if ($LASTEXITCODE -ne 0) { throw "Compile failed ($LASTEXITCODE)" }
    $hash = (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash.ToLowerInvariant()
    "$hash  $(Split-Path $exe -Leaf)" | Set-Content -LiteralPath 'dist\SHA256SUMS.txt' -Encoding ascii
    Get-Item $exe | Select-Object FullName,Length
} finally { Pop-Location }
