param([string]$OutputPath = "work/mathlib-degrees.tsv")

# Unfiltered in/out degree of every Mathlib declaration (research log 2026.12.16).
$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$OutputPath = [System.IO.Path]::GetFullPath((Join-Path $RepoRoot $OutputPath))
$LeanExe = Join-Path $RepoRoot "work\lean\elan\toolchains\leanprover--lean4---v4.36.0-rc2\bin\lean.exe"
if (-not (Test-Path -LiteralPath $LeanExe)) { $LeanExe = (Get-Command lean).Source }
$PackageRoot = Join-Path $PSScriptRoot ".lake\packages"
$env:LEAN_PATH = (Get-ChildItem -LiteralPath $PackageRoot -Directory | ForEach-Object {
    Join-Path $_.FullName ".lake\build\lib\lean" } | Where-Object { Test-Path -LiteralPath $_ }) -join [System.IO.Path]::PathSeparator
& $LeanExe --run (Join-Path $PSScriptRoot "DegreeStats.lean") $OutputPath
if ($LASTEXITCODE -ne 0) { throw "Lean degree statistics failed." }
