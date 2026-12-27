[CmdletBinding(SupportsShouldProcess = $true, ConfirmImpact = "Medium")]
param(
    [string]$WorkspaceRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path,
    [string]$EngineRoot = "",
    [string]$UserRoot = "",
    [string]$GameRoot = "",
    [switch]$ReplaceUnmanaged,
    [string]$ContentRoot = "",
    [string]$AssetManifest = "",
    [string]$RuntimeFixtureRoot = "",
    [ValidateSet("Debug", "Release")]
    [string]$Configuration = "Debug",
    [switch]$SkipBuild,
    [switch]$NoPak,
    [switch]$ArenaNavigation,
    [switch]$Link,
    [switch]$Launch,
    [string]$Executable = ""
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest
. (Join-Path $PSScriptRoot "zaereo_paths.ps1")

function Assert-StrictChildPath {
    param(
        [Parameter(Mandatory = $true)][string]$Parent,
        [Parameter(Mandatory = $true)][string]$Child,
        [string]$Description = "path"
    )

    $parentPath = (Get-ZaeREoFullPath $Parent).TrimEnd([IO.Path]::DirectorySeparatorChar, [IO.Path]::AltDirectorySeparatorChar)
    $childPath = (Get-ZaeREoFullPath $Child).TrimEnd([IO.Path]::DirectorySeparatorChar, [IO.Path]::AltDirectorySeparatorChar)
    $prefix = $parentPath + [IO.Path]::DirectorySeparatorChar
    if (-not $childPath.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) {
        throw "$Description must remain below '$parentPath': $childPath"
    }
    return $childPath
}


function Get-PythonCommand {
    $python = Get-Command python -ErrorAction SilentlyContinue
    if ($python) {
        return @($python.Source)
    }
    $launcher = Get-Command py -ErrorAction SilentlyContinue
    if ($launcher) {
        return @($launcher.Source, "-3")
    }
    throw "Python 3 was not found in PATH. Run tools/bootstrap.ps1 first."
}

function Invoke-PythonTool {
    param([string[]]$PythonCommand, [string]$Script, [string[]]$Arguments)

    $command = $PythonCommand[0]
    $prefix = @($PythonCommand | Select-Object -Skip 1)
    & $command @prefix $Script @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Python tool failed with exit code ${LASTEXITCODE}: $Script"
    }
}

function Reset-OwnedDirectory {
    param([string]$OwnedRoot, [string]$Target)

    $safeTarget = Assert-StrictChildPath $OwnedRoot $Target "generated directory"
    if (Test-Path -LiteralPath $safeTarget) {
        $item = Get-Item -LiteralPath $safeTarget -Force
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw "Refusing to recursively remove a reparse point: $safeTarget"
        }
        Remove-Item -LiteralPath $safeTarget -Recurse -Force
    }
    New-Item -ItemType Directory -Path $safeTarget -Force | Out-Null
}

function Get-SafeRelativePath {
    param([string]$RelativePath, [string]$Root)

    if (-not $RelativePath -or [IO.Path]::IsPathRooted($RelativePath) -or
        $RelativePath.Contains(":") -or $RelativePath -match '(^|[\\/])\.\.([\\/]|$)') {
        throw "Unsafe managed relative path: '$RelativePath'"
    }
    $candidate = Get-ZaeREoFullPath (Join-Path $Root $RelativePath)
    [void](Assert-StrictChildPath $Root $candidate "managed file")
    return $candidate
}

function Copy-TreeFiles {
    param([string]$Source, [string]$Destination, [string[]]$ExcludeRelative = @())

    $sourcePath = Get-ZaeREoFullPath $Source
    $destinationPath = Get-ZaeREoFullPath $Destination
    $excluded = @{}
    foreach ($relative in $ExcludeRelative) {
        $excluded[$relative.Replace("\", "/").ToLowerInvariant()] = $true
    }
    foreach ($directory in Get-ChildItem -LiteralPath $sourcePath -Directory -Recurse -Force) {
        if ($directory.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw "Refusing to traverse a reparse-point directory: $($directory.FullName)"
        }
    }
    foreach ($file in Get-ChildItem -LiteralPath $sourcePath -File -Recurse -Force) {
        if ($file.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw "Refusing to copy a reparse point: $($file.FullName)"
        }
        $relative = [IO.Path]::GetRelativePath($sourcePath, $file.FullName)
        $normalized = $relative.Replace("\", "/")
        if ($excluded.ContainsKey($normalized.ToLowerInvariant())) {
            continue
        }
        $target = Get-SafeRelativePath $relative $destinationPath
        New-Item -ItemType Directory -Path (Split-Path -Parent $target) -Force | Out-Null
        Copy-Item -LiteralPath $file.FullName -Destination $target -Force
    }
}

function Assert-NoTreeCollisions {
    param([string]$FirstRoot, [string]$SecondRoot, [string]$Description)

    $first = Get-ZaeREoFullPath $FirstRoot
    $second = Get-ZaeREoFullPath $SecondRoot
    foreach ($file in Get-ChildItem -LiteralPath $second -File -Recurse -Force) {
        if ($file.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw "Refusing to inspect a reparse point: $($file.FullName)"
        }
        $relative = [IO.Path]::GetRelativePath($second, $file.FullName)
        $candidate = Get-SafeRelativePath $relative $first
        if (Test-Path -LiteralPath $candidate) {
            throw "$Description has an ownership collision at $relative"
        }
        $parentRelative = Split-Path -Parent $relative
        while ($parentRelative) {
            $parent = Get-SafeRelativePath $parentRelative $first
            if (Test-Path -LiteralPath $parent -PathType Leaf) {
                throw "$Description has a file/directory ownership collision at $parentRelative"
            }
            $parentRelative = Split-Path -Parent $parentRelative
        }
    }
}

function Get-ManagedFiles {
    param([string]$Root)

    $rootPath = Get-ZaeREoFullPath $Root
    $files = foreach ($file in Get-ChildItem -LiteralPath $rootPath -File -Recurse -Force) {
        if ($file.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw "Managed stage contains a reparse point: $($file.FullName)"
        }
        [IO.Path]::GetRelativePath($rootPath, $file.FullName).Replace("\", "/")
    }
    return @($files | Sort-Object)
}

function Install-ManagedCopy {
    param([string]$Stage, [string]$Destination, [bool]$ReplaceUnmanaged = $false)

    $stagePath = Get-ZaeREoFullPath $Stage
    $destinationPath = Get-ZaeREoFullPath $Destination
    $manifestName = ".zaereo-managed-files.json"
    $manifestPath = Join-Path $destinationPath $manifestName
    $previous = @()
    if (Test-Path -LiteralPath $destinationPath) {
        $destinationItem = Get-Item -LiteralPath $destinationPath -Force
        if ($destinationItem.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw "Copy mode will not replace a linked mod directory: $destinationPath"
        }
        if (-not $destinationItem.PSIsContainer) {
            throw "Developer install target is not a directory: $destinationPath"
        }
        if (Test-Path -LiteralPath $manifestPath -PathType Leaf) {
            try {
                $oldManifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
                if ($oldManifest.schema_version -ne 2 -or $oldManifest.product -ne "ZaeREo developer install" -or
                    $oldManifest.files -isnot [array]) {
                    throw "Unrecognized developer manifest."
                }
                $previous = @($oldManifest.files)
            }
            catch {
                throw "Previous developer install manifest is invalid; no files were removed: $manifestPath"
            }
        }
    }
    else {
        New-Item -ItemType Directory -Path $destinationPath -Force | Out-Null
    }

    $current = Get-ManagedFiles $stagePath
    $currentSet = @{}
    foreach ($relative in $current) {
        $currentSet[$relative.ToLowerInvariant()] = $true
    }
    $previousSet = @{}
    foreach ($relative in $previous) {
        if ($relative -isnot [string]) {
            throw "Previous developer install manifest contains a non-string path."
        }
        [void](Get-SafeRelativePath $relative $destinationPath)
        $normalized = $relative.Replace("\", "/")
        $runtimeFile = $normalized -match '^(pak[012]\.pak|mapdb\.json|game_x64\.dll|DEVELOPMENT\.txt|\.zaereo-managed-files\.json|zaero(start)?\.cfg|maps\.lst)$'
        $looseAsset = $normalized -match '^(bots/navigation|env|maps|models|pics|sound|sprites|textures|video)/.+\.(bsp|cin|mat|md2|nav|pcx|png|sp2|tga|wal|wav)$'
        if ((-not $runtimeFile -and -not $looseAsset) -or
            $normalized -match '(^|/)\.(/|$)|//|[. ]/|[%*?]') {
            throw "Previous manifest claims player data or an unknown path: $relative"
        }
        $previousSet[$normalized] = $true
    }

    # Validate all destinations before updating any file. A directory containing
    # only user settings and saves is a normal first install for KEX.
    foreach ($relative in @($previous) + @($current)) {
        $target = Get-SafeRelativePath $relative $destinationPath
        $entry = $target
        while ($entry -ne $destinationPath) {
            if (Test-Path -LiteralPath $entry) {
                $item = Get-Item -LiteralPath $entry -Force
                if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
                    throw "Refusing to update through a reparse point: $entry"
                }
                if (($entry -eq $target) -eq $item.PSIsContainer) {
                    throw "Managed install file/directory conflict: $entry"
                }
            }
            $entry = Split-Path -Parent $entry
        }
        if ((Test-Path -LiteralPath $target) -and -not $previousSet.ContainsKey($relative.Replace("\", "/")) -and
            $relative -ne $manifestName -and -not $ReplaceUnmanaged) {
            throw "Refusing to overwrite an unmanaged file: $target"
        }
    }
    foreach ($relative in $previousSet.Keys) {
        $target = Get-SafeRelativePath $relative $destinationPath
        if (-not $currentSet.ContainsKey($relative) -and (Test-Path -LiteralPath $target -PathType Leaf)) {
            Remove-Item -LiteralPath $target -Force
        }
    }
    foreach ($relative in @($current | Where-Object { $_ -ne $manifestName }) + @($manifestName)) {
        $source = Get-SafeRelativePath $relative $stagePath
        $target = Get-SafeRelativePath $relative $destinationPath
        New-Item -ItemType Directory -Path (Split-Path -Parent $target) -Force | Out-Null
        Copy-Item -LiteralPath $source -Destination $target -Force
    }
}

$workspacePath = Get-ZaeREoFullPath $WorkspaceRoot
if (-not (Test-Path -LiteralPath $workspacePath -PathType Container)) {
    throw "Workspace does not exist: $workspacePath"
}
$configurationData = Get-ZaeREoLocalConfiguration $workspacePath
$installRoots = Resolve-ZaeREoInstallRoots `
    -WorkspacePath $workspacePath `
    -Configuration $configurationData `
    -EngineRoot $EngineRoot `
    -UserRoot $UserRoot `
    -GameRoot $GameRoot
$enginePath = $installRoots.EngineRoot
$userRootPath = $installRoots.UserRoot

if ($Launch -and $GameRoot) {
    throw "The verified client requires a per-user installation. Omit -Launch for an explicit portable install."
}

$defaultContent = Join-Path $workspacePath "content\zaero"
if (-not (Test-Path -LiteralPath $defaultContent -PathType Container)) {
    $defaultContent = Join-Path $workspacePath ".install\imported\zaereo"
}
$contentPath = Resolve-ZaeREoPath `
    -ExplicitValue $ContentRoot `
    -EnvironmentNames @("ZAEREO_CONTENT_ROOT") `
    -Configuration $configurationData `
    -ConfigurationNames @("zaeroImportedRoot", "zaereoContentRoot") `
    -WorkspacePath $workspacePath `
    -Discovery { if (Test-Path -LiteralPath $defaultContent -PathType Container) { $defaultContent } else { "" } } `
    -Description "Verified imported content root"
if (-not $contentPath -or -not (Test-Path -LiteralPath $contentPath -PathType Container)) {
    throw "Verified imported content was not found. Run import_legacy_assets.py or pass -ContentRoot."
}

$defaultManifest = $contentPath.TrimEnd("\", "/") + "-asset-manifest.json"
$manifestPath = Resolve-ZaeREoPath `
    -ExplicitValue $AssetManifest `
    -EnvironmentNames @("ZAEREO_ASSET_MANIFEST") `
    -Configuration $configurationData `
    -ConfigurationNames @("zaeroAssetManifest", "zaereoAssetManifest") `
    -WorkspacePath $workspacePath `
    -Discovery { if (Test-Path -LiteralPath $defaultManifest -PathType Leaf) { $defaultManifest } else { "" } } `
    -Description "Verified asset manifest"
if (-not $manifestPath -or -not (Test-Path -LiteralPath $manifestPath -PathType Leaf)) {
    throw "The importer asset manifest is required to prove the known retail PAK hashes."
}

$python = Get-PythonCommand
$prepareTool = Join-Path $workspacePath "tools\prepare_content.py"
$validateTool = Join-Path $workspacePath "tools\validate_runtime.py"
$pakTool = Join-Path $workspacePath "tools\make_pak.py"
$buildTool = Join-Path $workspacePath "tools\build_game.ps1"
$packSource = Join-Path $workspacePath "pack"
$binaryPath = Join-Path $workspacePath "build\$Configuration\game_x64.dll"
foreach ($required in @($validateTool, $pakTool, $buildTool, $packSource)) {
    if (-not (Test-Path -LiteralPath $required)) {
        throw "Required repository input is missing: $required"
    }
}

$runtimeFixturePath = ""
$runtimeFixtureFiles = @()
if ($RuntimeFixtureRoot.Trim()) {
    $ownedFixtureRoot = Join-Path $workspacePath ".install\runtime-fixtures"
    $runtimeFixturePath = Get-ZaeREoFullPath $RuntimeFixtureRoot $workspacePath
    [void](Assert-StrictChildPath $ownedFixtureRoot $runtimeFixturePath "runtime fixture root")
    if (-not (Test-Path -LiteralPath $runtimeFixturePath -PathType Container)) {
        throw "Runtime fixture root does not exist: $runtimeFixturePath"
    }
    $fixtureRootItem = Get-Item -LiteralPath $runtimeFixturePath -Force
    if ($fixtureRootItem.Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw "Runtime fixture root cannot be a reparse point: $runtimeFixturePath"
    }
    foreach ($directory in Get-ChildItem -LiteralPath $runtimeFixturePath -Directory -Recurse -Force) {
        if ($directory.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw "Runtime fixture contains a reparse-point directory: $($directory.FullName)"
        }
    }
    $runtimeFixtureFiles = @(Get-ChildItem -LiteralPath $runtimeFixturePath -File -Recurse -Force)
    if (-not $runtimeFixtureFiles.Count) {
        throw "Runtime fixture root contains no files: $runtimeFixturePath"
    }
    foreach ($file in $runtimeFixtureFiles) {
        if ($file.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw "Runtime fixture contains a reparse point: $($file.FullName)"
        }
        $relative = [IO.Path]::GetRelativePath($runtimeFixturePath, $file.FullName).Replace("\", "/")
        if ($relative -cnotmatch '^maps/zaereo_fixture_[a-z0-9_]+\.bsp$') {
            throw "Runtime fixtures may contain only maps/zaereo_fixture_[a-z0-9_]+.bsp: $relative"
        }
        foreach ($baseRoot in @($contentPath, $packSource)) {
            if (Test-Path -LiteralPath (Join-Path $baseRoot $relative) -PathType Leaf) {
                throw "Runtime fixture refuses to replace existing content: $relative"
            }
        }
    }
}

Write-Host "Validating imported content and retail provenance manifest..."
Invoke-PythonTool $python $prepareTool @(
    "--root", $contentPath,
    "--manifest", $manifestPath
)

if (-not $SkipBuild) {
    if ($PSCmdlet.ShouldProcess($binaryPath, "Build $Configuration game DLL")) {
        & $buildTool -WorkspaceRoot $workspacePath -Configuration $Configuration
        if ($LASTEXITCODE -ne 0) {
            throw "Game build failed with exit code $LASTEXITCODE."
        }
    }
}
if (-not $WhatIfPreference -and -not (Test-Path -LiteralPath $binaryPath -PathType Leaf)) {
    throw "Built game DLL was not found: $binaryPath"
}

$installRoot = Join-Path $workspacePath ".install"
$workRoot = Join-Path $installRoot "dev-work"
$importWork = Join-Path $workRoot "imported"
$projectWork = Join-Path $workRoot "project"
$fixtureWork = Join-Path $workRoot "fixtures"
$stagePath = Join-Path $installRoot "zaereo"
$targetPath = $installRoots.TargetPath
[void](Assert-StrictChildPath $userRootPath $targetPath "mod install target")

if ($WhatIfPreference) {
    Write-Host "WhatIf plan: stage project-owned pak0.pak beside importer-owned pak1.pak."
    if ($runtimeFixturePath) {
        Write-Host "WhatIf plan: add $($runtimeFixtureFiles.Count) private generated runtime fixture BSP(s) in pak2.pak from $runtimeFixturePath."
    }
    Write-Host "WhatIf plan: stage $binaryPath and runtime content at $stagePath."
    Write-Host "WhatIf plan: install only managed files into $targetPath."
    return
}

if ($PSCmdlet.ShouldProcess($workRoot, "Recreate owned developer work directory")) {
    New-Item -ItemType Directory -Path $installRoot -Force | Out-Null
    Reset-OwnedDirectory $installRoot $workRoot
    New-Item -ItemType Directory -Path $importWork -Force | Out-Null
    New-Item -ItemType Directory -Path $projectWork -Force | Out-Null
    Invoke-PythonTool $python $prepareTool @(
        "--root", $contentPath, "--manifest", $manifestPath, "--output", $importWork
    )
    $manifestPath = "$importWork-asset-manifest.json"
    Copy-TreeFiles $packSource $projectWork @("README.md")
    if ($ArenaNavigation) {
        Invoke-PythonTool $python (Join-Path $workspacePath "tools\arena_navigation.py") @(
            "--content", $importWork, "--stage", $projectWork
        )
    }
    if ($runtimeFixturePath) {
        New-Item -ItemType Directory -Path $fixtureWork -Force | Out-Null
        Copy-TreeFiles $runtimeFixturePath $fixtureWork
    }
    Assert-NoTreeCollisions $projectWork $importWork "Project/import runtime content"
    Invoke-PythonTool $python $validateTool @(
        "--root", $importWork,
        "--manifest", $manifestPath,
        "--strict"
    )
    if ($runtimeFixturePath) {
        Assert-NoTreeCollisions $projectWork $fixtureWork "Project/runtime fixture content"
        Assert-NoTreeCollisions $importWork $fixtureWork "Import/runtime fixture content"
    }
}

$assetData = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
$loosePaths = @($assetData.required_loose_paths)
if ($loosePaths.Count -eq 0 -or @($loosePaths | Where-Object { $_ -isnot [string] }).Count -ne 0) {
    throw "Importer manifest does not declare the required loose runtime paths."
}

if ($PSCmdlet.ShouldProcess($stagePath, "Recreate owned developer stage")) {
    Reset-OwnedDirectory $installRoot $stagePath
    Copy-Item -LiteralPath $binaryPath -Destination (Join-Path $stagePath "game_x64.dll") -Force
    if ($NoPak) {
        Copy-TreeFiles $projectWork $stagePath
        Copy-TreeFiles $importWork $stagePath
        if ($runtimeFixturePath) {
            Copy-TreeFiles $fixtureWork $stagePath
        }
    }
    else {
        Invoke-PythonTool $python $pakTool @($projectWork, (Join-Path $stagePath "pak0.pak"), "--exclude", "mapdb.json")
        Copy-Item -LiteralPath (Join-Path $projectWork "mapdb.json") -Destination $stagePath
        $pakArguments = @($importWork, (Join-Path $stagePath "pak1.pak"))
        foreach ($relative in $loosePaths) {
            $pakArguments += @("--exclude", ([string]$relative))
        }
        Invoke-PythonTool $python $pakTool $pakArguments
        foreach ($relative in $loosePaths) {
            $source = Get-SafeRelativePath ([string]$relative) $importWork
            if (-not (Test-Path -LiteralPath $source -PathType Leaf)) {
                throw "Required loose runtime file is missing: $relative"
            }
            $target = Get-SafeRelativePath ([string]$relative) $stagePath
            New-Item -ItemType Directory -Path (Split-Path -Parent $target) -Force | Out-Null
            Copy-Item -LiteralPath $source -Destination $target -Force
        }
        if ($runtimeFixturePath) {
            Invoke-PythonTool $python $pakTool @($fixtureWork, (Join-Path $stagePath "pak2.pak"))
        }
        Invoke-PythonTool $python $validateTool @(
            "--stage", $stagePath,
            "--manifest", $manifestPath
        )
    }

    $commit = (& git -C $workspacePath rev-parse HEAD 2>$null | Out-String).Trim()
    if ($LASTEXITCODE -ne 0 -or -not $commit) {
        $commit = "unknown"
    }
    @(
        "ZaeREo development installation",
        "Configuration: $Configuration",
        "Source commit: $commit",
        "Content provenance: known Zaero retail PAK hashes verified",
        $(if ($runtimeFixturePath) { "Private runtime fixtures: $($runtimeFixtureFiles.Count) managed BSP(s)" } else { "Private runtime fixtures: none" }),
        "Generated UTC: $([DateTime]::UtcNow.ToString('yyyy-MM-ddTHH:mm:ssZ'))"
    ) | Set-Content -LiteralPath (Join-Path $stagePath "DEVELOPMENT.txt") -Encoding utf8

    $projectFiles = if ($NoPak) { Get-ManagedFiles $projectWork } else { @("pak0.pak", "mapdb.json") }
    $importedFiles = if ($NoPak) { Get-ManagedFiles $importWork } else { @("pak1.pak") + $loosePaths }
    $generatedFiles = @("game_x64.dll", "DEVELOPMENT.txt")
    if ($runtimeFixturePath) {
        if ($NoPak) {
            $generatedFiles += Get-ManagedFiles $fixtureWork
        }
        else {
            $generatedFiles += "pak2.pak"
        }
    }
    $managedFiles = @(Get-ManagedFiles $stagePath) + ".zaereo-managed-files.json"
    $managedManifest = [ordered]@{
        schema_version = 2
        product = "ZaeREo developer install"
        files = @($managedFiles | Sort-Object -Unique)
        ownership = [ordered]@{
            project = @($projectFiles | Sort-Object -Unique)
            imported = @($importedFiles | Sort-Object -Unique)
            generated = @($generatedFiles | Sort-Object -Unique)
        }
    }
    $managedManifest | ConvertTo-Json -Depth 4 | Set-Content `
        -LiteralPath (Join-Path $stagePath ".zaereo-managed-files.json") -Encoding utf8
}

if ($Link) {
    if (Test-Path -LiteralPath $targetPath) {
        $targetItem = Get-Item -LiteralPath $targetPath -Force
        if (-not ($targetItem.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw "Link mode will not replace a real directory: $targetPath"
        }
        $linkTarget = @($targetItem.Target)[0]
        if (-not $linkTarget -or (Get-ZaeREoFullPath ([string]$linkTarget) $userRootPath) -ne (Get-ZaeREoFullPath $stagePath)) {
            throw "Existing link does not point to the owned ZaeREo stage: $targetPath"
        }
        Write-Host "Developer link already points to $stagePath"
    }
    elseif ($PSCmdlet.ShouldProcess($targetPath, "Create directory junction to $stagePath")) {
        New-Item -ItemType Junction -Path $targetPath -Target $stagePath | Out-Null
    }
}
elseif ($PSCmdlet.ShouldProcess($targetPath, "Update ZaeREo-managed developer files")) {
    Install-ManagedCopy $stagePath $targetPath ([bool]$ReplaceUnmanaged)
}

Write-Host "Developer stage: $stagePath"
Write-Host "Engine/data root: $enginePath (read-only)"
Write-Host "User-data root:   $userRootPath"
Write-Host "Installed mod:    $targetPath"
if ($Launch -and -not $WhatIfPreference) {
    & (Join-Path $PSScriptRoot "run_game.ps1") -WorkspaceRoot $workspacePath `
        -EngineRoot $enginePath -UserRoot $userRootPath -Executable $Executable -Map zbase1
}
