# Windows entry point for rustc. No package download.
$ErrorActionPreference = 'Stop'
$source = Join-Path $PSScriptRoot 'policy.rs'
$compiler = Join-Path $env:USERPROFILE '.cargo\bin\rustc.exe'
if (-not (Test-Path -LiteralPath $compiler)) { $compiler = (Get-Command rustc -ErrorAction Stop).Source }
$env:Path = (Split-Path -Parent $compiler) + ';' + $env:Path
$test = Join-Path $env:TEMP ('nr-policy-' + [guid]::NewGuid().ToString('N') + '.exe')
& $compiler --edition=2021 --test $source -o $test
if ($LASTEXITCODE) { throw 'rustc test compilation' }
& $test
if ($LASTEXITCODE) { throw 'policy unit tests' }
& $compiler --edition=2021 --crate-type=cdylib --target=wasm32-unknown-unknown -C opt-level=z -C panic=abort -C strip=symbols $source -o (Join-Path $PSScriptRoot '..\static\route.wasm')
if ($LASTEXITCODE) { throw 'wasm compile' }
& $compiler --edition=2021 --crate-type=cdylib -C opt-level=s -C panic=abort -C strip=symbols $source -o (Join-Path $PSScriptRoot 'night_policy.dll')
if ($LASTEXITCODE) { throw 'native compile' }
