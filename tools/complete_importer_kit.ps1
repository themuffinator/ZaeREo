[CmdletBinding(SupportsShouldProcess = $true, ConfirmImpact = "Medium")]
param(
    [string]$ZaeroLegacyRoot = "",
    [string]$ModRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path,
    [switch]$Overwrite
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

function Get-FullPath {
    param([string]$Path, [string]$Base)
    $expanded = [Environment]::ExpandEnvironmentVariables($Path.Trim())
    if (-not [IO.Path]::IsPathRooted($expanded)) {
        $expanded = Join-Path $Base $expanded
    }
    return [IO.Path]::GetFullPath($expanded)
}

function Assert-ChildPath {
    param([string]$Parent, [string]$Child)
    $parentPath = (Get-FullPath $Parent $Parent).TrimEnd("\", "/")
    $childPath = (Get-FullPath $Child $Parent).TrimEnd("\", "/")
    if (-not $childPath.StartsWith($parentPath + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
        throw "Path escapes the selected ZaeREo directory: $childPath"
    }
    return $childPath
}

function Invoke-Python {
    param([string]$Script, [string[]]$Arguments)
    $python = Get-Command python -ErrorAction SilentlyContinue
    if ($python) {
        & $python.Source $Script @Arguments
    }
    else {
        $launcher = Get-Command py -ErrorAction SilentlyContinue
        if (-not $launcher) {
            throw "Python 3 was not found in PATH."
        }
        & $launcher.Source -3 $Script @Arguments
    }
    if ($LASTEXITCODE -ne 0) {
        throw "Python tool failed with exit code ${LASTEXITCODE}: $Script"
    }
}

function Get-ImportDestination {
    param([string]$Root, [string]$Relative)
    $target = Assert-ChildPath $Root (Join-Path $Root $Relative)
    $parent = Split-Path -Parent $target
    while ($parent -and $parent -ne $Root.TrimEnd("\", "/")) {
        if (Test-Path -LiteralPath $parent) {
            $item = Get-Item -LiteralPath $parent -Force
            if (-not $item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
                throw "Expected a regular directory inside the importer kit: $parent"
            }
        }
        $parent = Split-Path -Parent $parent
    }
    if (Test-Path -LiteralPath $target) {
        $item = Get-Item -LiteralPath $target -Force
        if ($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw "Expected a regular file inside the importer kit: $target"
        }
        if (-not $Overwrite) {
            throw "File already exists. Use a fresh extraction or pass -Overwrite for importer-managed files: $target"
        }
    }
    return $target
}

$modPath = Get-FullPath $ModRoot (Get-Location).Path
if (-not (Test-Path -LiteralPath $modPath -PathType Container)) {
    throw "ZaeREo directory does not exist: $modPath"
}
$localConfigPath = Join-Path $modPath ".zaereo.local.json"
$localValue = ""
if (Test-Path -LiteralPath $localConfigPath -PathType Leaf) {
    try {
        $localConfig = Get-Content -LiteralPath $localConfigPath -Raw | ConvertFrom-Json
        $property = $localConfig.PSObject.Properties["zaeroLegacyRoot"]
        if ($null -ne $property -and $property.Value -is [string]) {
            $localValue = $property.Value.Trim()
        }
    }
    catch {
        throw "Could not parse '$localConfigPath': $($_.Exception.Message)"
    }
}

$legacyValue = if ($ZaeroLegacyRoot.Trim()) {
    Write-Host "Zaero source resolved from explicit parameter."
    $ZaeroLegacyRoot
}
elseif ($env:ZAERO_LEGACY_ROOT -and $env:ZAERO_LEGACY_ROOT.Trim()) {
    Write-Host "Zaero source resolved from ZAERO_LEGACY_ROOT."
    $env:ZAERO_LEGACY_ROOT
}
elseif ($localValue) {
    Write-Host "Zaero source resolved from ignored .zaereo.local.json."
    $localValue
}
else {
    throw "Pass -ZaeroLegacyRoot, set ZAERO_LEGACY_ROOT, or configure zaeroLegacyRoot. No content is downloaded."
}
$legacyPath = Get-FullPath $legacyValue $modPath
if (-not (Test-Path -LiteralPath $legacyPath -PathType Container)) {
    throw "Legacy Zaero directory does not exist: $legacyPath"
}

$importTool = Join-Path $PSScriptRoot "import_legacy_assets.py"
$materialTool = Join-Path $PSScriptRoot "zaero_material_assets.py"
$pakTool = Join-Path $PSScriptRoot "make_pak.py"
$validateTool = Join-Path $PSScriptRoot "validate_runtime.py"
foreach ($tool in @($importTool, $materialTool, $pakTool, $validateTool)) {
    if (-not (Test-Path -LiteralPath $tool -PathType Leaf)) {
        throw "Importer kit is incomplete: $tool"
    }
}

$workPath = Assert-ChildPath $modPath (Join-Path $modPath (".zaereo-import-work-" + [guid]::NewGuid().ToString("N")))
$raw = Join-Path $workPath "assets"
$stage = Join-Path $workPath "zaereo"
$manifestPath = Join-Path $stage ".zaereo-asset-manifest.json"
$pakPath = Join-Path $stage "pak1.pak"
$verificationPak = Join-Path $workPath "verification.pak"
foreach ($name in @("pak0.pak", "mapdb.json")) {
    if (-not (Test-Path -LiteralPath (Join-Path $modPath $name) -PathType Leaf)) {
        throw "Extract the complete importer kit before running this tool. Missing $name."
    }
}
$files = @("pak1.pak", ".zaereo-asset-manifest.json", "IMPORT-COMPLETE.txt")
foreach ($name in $files) { [void](Get-ImportDestination $modPath $name) }

Write-Host "Verifying the known Zaero retail PAK hashes before writing content..."
Invoke-Python $importTool @(
    "--source", $legacyPath,
    "--output", $raw,
    "--manifest", $manifestPath,
    "--dry-run"
)

if ($WhatIfPreference) {
    Write-Host "WhatIf plan: create a private import workspace below $modPath."
    Write-Host "WhatIf plan: verify both PAKs, the map database and nine loose assets before installation."
    return
}

if (-not $PSCmdlet.ShouldProcess($modPath, "Install hash-verified Zaero runtime content")) { return }
New-Item -ItemType Directory -Path $workPath | Out-Null
try {
    New-Item -ItemType Directory -Path $stage | Out-Null
    Invoke-Python $importTool @("--source", $legacyPath, "--output", $raw, "--manifest", $manifestPath)
    Invoke-Python $validateTool @("--root", $raw, "--manifest", $manifestPath, "--strict")

    $manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
    $loosePaths = @($manifest.required_loose_paths)
    if ($loosePaths.Count -eq 0 -or @($loosePaths | Where-Object { $_ -isnot [string] }).Count -ne 0) {
        throw "Verified importer manifest has no valid required_loose_paths list."
    }
    $pakArguments = @($raw, $verificationPak)
    foreach ($relative in $loosePaths) {
        [void](Get-ImportDestination $modPath $relative)
        $pakArguments += @("--exclude", [string]$relative)
    }
    Invoke-Python $pakTool $pakArguments
    $pakArguments[1] = $pakPath
    Invoke-Python $pakTool $pakArguments
    $firstHash = (Get-FileHash -LiteralPath $verificationPak -Algorithm SHA256).Hash
    $secondHash = (Get-FileHash -LiteralPath $pakPath -Algorithm SHA256).Hash
    if ($firstHash -ne $secondHash) {
        throw "Deterministic PAK verification failed: $firstHash != $secondHash"
    }

    foreach ($name in @("pak0.pak", "mapdb.json")) {
        Copy-Item -LiteralPath (Join-Path $modPath $name) -Destination $stage
    }
    foreach ($relative in $loosePaths) {
        $source = Assert-ChildPath $raw (Join-Path $raw $relative)
        $target = Assert-ChildPath $stage (Join-Path $stage $relative)
        New-Item -ItemType Directory -Path (Split-Path -Parent $target) -Force | Out-Null
        Copy-Item -LiteralPath $source -Destination $target
    }
    Invoke-Python $validateTool @("--stage", $stage, "--manifest", $manifestPath)

    @(
        "ZaeREo importer kit completed locally.",
        "Known Zaero retail PAK hashes: verified",
        "pak1.pak SHA-256: $($secondHash.ToLowerInvariant())",
        "Includes generated glow maps and Q2RE wheel icons. See LICENSE_SCOPE.md for terms."
    ) | Set-Content -LiteralPath (Join-Path $stage "IMPORT-COMPLETE.txt") -Encoding utf8
    foreach ($name in ($loosePaths + $files)) {
        $target = Get-ImportDestination $modPath $name
        New-Item -ItemType Directory -Path (Split-Path -Parent $target) -Force | Out-Null
        Copy-Item -LiteralPath (Join-Path $stage $name) -Destination $target -Force:$Overwrite
    }
}
finally {
    if (Test-Path -LiteralPath $workPath) {
        $workItem = Get-Item -LiteralPath $workPath -Force
        if ($workItem.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw "Private import workspace became a reparse point; refusing recursive cleanup: $workPath"
        }
        Remove-Item -LiteralPath $workPath -Recurse -Force
    }
}

Write-Host "Zaero is ready in $modPath"
Write-Host "SHA256 $($secondHash.ToLowerInvariant())"
Write-Host "Follow README.html to set the fnTech2 and Rerelease data paths, then run python .\play_fntech2.py from this folder."
