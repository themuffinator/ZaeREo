# Exercise a local asset-full ZIP without writing to either engine installation.
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$Archive,
    [string]$FnTech2Bin = "",
    [string]$EngineRoot = "",
    [ValidateSet("all", "sp", "coop", "dm", "bots", "intro", "direct", "outro")][string]$Mode = "all",
    [ValidateRange(0, 3)][int]$Skill = 1,
    [string]$Map = ""
)

$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "zaereo_paths.ps1")
$workspace = Split-Path -Parent $PSScriptRoot
$config = Get-ZaeREoLocalConfiguration $workspace
$engine = Resolve-ZaeREoEngineRoot -WorkspacePath $workspace -Configuration $config -EngineRoot $EngineRoot
if (-not $engine) { throw "Specify -EngineRoot or set Q2RERELEASE_ENGINE_ROOT." }
$bin = Resolve-ZaeREoPath -ExplicitValue $FnTech2Bin -EnvironmentNames @("FNTECH2_BIN") `
    -Configuration $config -ConfigurationNames @("fnTech2Bin") -WorkspacePath $workspace `
    -Description "fnTech2 x64 binaries" -Discovery {
        $candidate = Join-Path (Split-Path -Parent $workspace) "fnTech2/meson/build/win64-dev"
        if (Test-Path -LiteralPath $candidate -PathType Container) { return $candidate }
    }
if (-not $bin) { throw "Specify -FnTech2Bin or set FNTECH2_BIN to the directory containing fntech2.exe." }

$arguments = @(
    (Join-Path $PSScriptRoot "run_fntech2.py"),
    "--archive", (Resolve-Path -LiteralPath $Archive).Path, "--engine", $engine,
    "--bin-dir", $bin, "--mode", $Mode.ToLowerInvariant(), "--skill", $Skill
)
if ($Map) { $arguments += @("--map", $Map) }
& python @arguments
if ($LASTEXITCODE -ne 0) { throw "fnTech2 verification failed. See the runtime report above." }
