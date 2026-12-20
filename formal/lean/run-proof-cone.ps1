param(
    [Parameter(Mandatory = $true)]
    [string]$Experiment,
    [string]$OutputPath
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$ExperimentPath = [System.IO.Path]::GetFullPath((Join-Path $RepoRoot $Experiment))
$Config = Get-Content -LiteralPath $ExperimentPath -Raw -Encoding utf8 | ConvertFrom-Json
if ($Config.schema_version -ne "knowledge-galaxy.proof-route-experiment.3") {
    throw "Unsupported proof-route experiment schema: $($Config.schema_version)"
}
if (-not $OutputPath) { $OutputPath = "work/proof-cone-$($Config.id).json" }
$OutputPath = [System.IO.Path]::GetFullPath((Join-Path $RepoRoot $OutputPath))
New-Item -ItemType Directory -Path (Split-Path -Parent $OutputPath) -Force | Out-Null

$Entries = @($Config.routes) + @($Config.baseline)
$Targets = @($Entries | ForEach-Object { $_.declaration })
$Modules = @($Entries | ForEach-Object { $_.module } | Sort-Object -Unique)
$ArchiveModules = @($Modules | Where-Object { $_ -like "Archive.*" })

$LocalLean = Join-Path $RepoRoot "work\lean\elan\toolchains\leanprover--lean4---v4.36.0-rc2\bin\lean.exe"
if (Test-Path -LiteralPath $LocalLean) {
    $LeanExe = $LocalLean
} else {
    $LeanCommand = Get-Command lean -ErrorAction SilentlyContinue
    if (-not $LeanCommand) { throw "Lean was not found. Install the toolchain from formal/lean/lean-toolchain first." }
    $LeanExe = $LeanCommand.Source
}

$PackageRoot = Join-Path $PSScriptRoot ".lake\packages"
$MathlibRoot = Join-Path $PackageRoot "mathlib"
if (-not (Test-Path -LiteralPath (Join-Path $MathlibRoot ".lake\build\lib\lean"))) {
    throw "mathlib oleans are missing. Run 'lake update' and 'lake exe cache get' in formal/lean first."
}
$ProjectOlean = Join-Path $PSScriptRoot ".lake\build\lib\lean"
New-Item -ItemType Directory -Path (Join-Path $ProjectOlean "KnowledgeGalaxy") -Force | Out-Null
$LibraryPaths = @($ProjectOlean)
$LibraryPaths += Get-ChildItem -LiteralPath $PackageRoot -Directory | ForEach-Object {
    Join-Path $_.FullName ".lake\build\lib\lean"
} | Where-Object { Test-Path -LiteralPath $_ }
$env:LEAN_PATH = $LibraryPaths -join [System.IO.Path]::PathSeparator

Push-Location $PSScriptRoot
try {
    # Archive files are part of the pinned mathlib checkout but are not in its build cache.
    # Compile only the requested Archive modules into this project's ignored build directory.
    foreach ($Module in $ArchiveModules) {
        $Relative = ($Module -replace "\.", "\") + ".lean"
        $Source = Join-Path $MathlibRoot $Relative
        $Olean = Join-Path $ProjectOlean (($Module -replace "\.", "\") + ".olean")
        if (-not (Test-Path -LiteralPath $Source)) { throw "Archive source not found: $Source" }
        if ((Test-Path -LiteralPath $Olean) -and ((Get-Item $Olean).LastWriteTime -gt (Get-Item $Source).LastWriteTime)) {
            continue
        }
        New-Item -ItemType Directory -Path (Split-Path -Parent $Olean) -Force | Out-Null
        & $LeanExe -R $MathlibRoot -o $Olean $Source
        if ($LASTEXITCODE -ne 0) { throw "Archive module compilation failed: $Module" }
    }
    & $LeanExe -o ".lake\build\lib\lean\KnowledgeGalaxy\ExtractProofCone.olean" "KnowledgeGalaxy\ExtractProofCone.lean"
    if ($LASTEXITCODE -ne 0) { throw "ExtractProofCone.lean compilation failed." }
    & $LeanExe --run "ProofConeMain.lean" $OutputPath $Config.extraction_scope ($Modules -join ",") @Targets
    if ($LASTEXITCODE -ne 0) { throw "Lean proof-cone extraction failed." }
} finally {
    Pop-Location
}

Write-Output "Lean proof cone written to $OutputPath ($($Targets.Count) targets, $($Modules.Count) imported modules)"
