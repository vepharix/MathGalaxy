param(
    [string]$AnchorFile = "work/g4-anchors.txt",
    [string]$OutputPath = "work/g4-anchor-graph.json",
    [int]$MinTypeUses = 10,
    [int]$MinFunctionUses = 100,
    [int]$VisitLimit = 4000
)

# G4 anchor graph (model paper section 39): imports all of Mathlib once, walks references between anchors.
$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$AnchorFile = [System.IO.Path]::GetFullPath((Join-Path $RepoRoot $AnchorFile))
$OutputPath = [System.IO.Path]::GetFullPath((Join-Path $RepoRoot $OutputPath))

$LeanExe = Join-Path $RepoRoot "work\lean\elan\toolchains\leanprover--lean4---v4.36.0-rc2\bin\lean.exe"
if (-not (Test-Path -LiteralPath $LeanExe)) { $LeanExe = (Get-Command lean).Source }
$PackageRoot = Join-Path $PSScriptRoot ".lake\packages"
$ProjectOlean = Join-Path $PSScriptRoot ".lake\build\lib\lean"
New-Item -ItemType Directory -Path (Join-Path $ProjectOlean "KnowledgeGalaxy") -Force | Out-Null
$LibraryPaths = @($ProjectOlean) + (Get-ChildItem -LiteralPath $PackageRoot -Directory | ForEach-Object {
    Join-Path $_.FullName ".lake\build\lib\lean" } | Where-Object { Test-Path -LiteralPath $_ })
$env:LEAN_PATH = $LibraryPaths -join [System.IO.Path]::PathSeparator

# Archive modules named by "import" lines in the anchor file (1000.yaml theorems proved in mathlib's
# Archive). They are not in mathlib's build cache: compile them into this project's ignored build directory.
$MathlibRoot = Join-Path $PackageRoot "mathlib"
$ArchiveModules = @(Get-Content -LiteralPath $AnchorFile -Encoding utf8 | Where-Object { $_ -like "import Archive.*" } |
    ForEach-Object { $_.Substring(7).Trim() })

Push-Location $PSScriptRoot
try {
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
    & $LeanExe -o ".lake\build\lib\lean\KnowledgeGalaxy\ExtractAnchorGraph.olean" "KnowledgeGalaxy\ExtractAnchorGraph.lean"
    if ($LASTEXITCODE -ne 0) { throw "ExtractAnchorGraph.lean compilation failed." }
    & $LeanExe --run "AnchorGraphMain.lean" $OutputPath $AnchorFile $MinTypeUses $MinFunctionUses $VisitLimit
    if ($LASTEXITCODE -ne 0) { throw "Lean anchor-graph extraction failed." }
} finally {
    Pop-Location
}
