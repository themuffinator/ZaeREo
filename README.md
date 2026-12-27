# ZaeREo

Team Evolve’s Zaero mission pack, ported to the Quake II Rerelease game API.
The full Windows x64 package includes all 14 campaign maps, six deathmatch
arenas, four cinematics and the original Zaero media. You need fnTech2 x64
and your own Quake II Rerelease data. A separate Zaero installation is optional.

**Development build.** We tested direct starts, saves and reloads on all 14
campaign maps at every difficulty in fnTech2. A full playthrough is still
pending. See the
[map results and known warnings](docs/compatibility/map-matrix.md) before
starting a long run.

## Play with fnTech2

1. Extract the full ZIP into a new, writable directory outside both game
   installations. Keep the `zaereo` folder intact. The optional `-arenas`
   build adds navigation for the six deathmatch arenas.
2. Open PowerShell in the directory that contains `zaereo`. Set these two
   paths for your machine. The Rerelease path must contain `baseq2`.
3. Start the launcher with Python 3.11 or newer.

~~~powershell
$env:FNTECH2_BIN = "D:\Games\fnTech2"
$env:Q2RERELEASE_ENGINE_ROOT = "D:\Games\Quake II\rerelease"
python .\zaereo\play_fntech2.py
~~~

The launcher starts a **new game** on Normal. Use `--skill 0` for Easy,
`--skill 2` for Hard or `--skill 3` for Nightmare. Add `--skip-intro` to go
straight to Outer Perimeter. To continue a game, load your save from the
in-game menu. Back up `zaereo/save` before upgrading. Saves may be
incompatible between development builds.

fnTech2 starts windowed in its `q2re` profile. The launcher checks the actual
window before selecting the mod. Leave it open while you play. If startup
fails, check `play-fntech2.log` and `fntech2-window.json` beside the mod
folder. Close any running fnTech2 client before retrying.

The full package includes `game_x64.dll`, a loose `mapdb.json`, two PAKs and
nine loose runtime assets. The [packing notes](pack/README.md) explain why
some assets stay loose. The importer kit is a separate option for rebuilding
the content from an existing Zaero 1.1 installation. Follow `IMPORT_ASSETS.txt`
in that ZIP before starting the launcher.

## What has been tested

| Area | Evidence | Still to check |
| --- | --- | --- |
| Single player | Both the intro and direct start reach `zbase1`. All 14 maps load, save and reload at 40 Hz. Playing the outro directly reaches the victory card. | Objectives, backtracking, inventory carried between units, boss fight, fade and return to the menu |
| Co-op | The dedicated server loads all 14 maps. | Multiple players, respawn, reconnect and shared progress |
| Deathmatch | The server loads all 20 maps. The optional arena package loads six NAV3 files with two bots per arena. | Route quality, matches with human players and every individual spawn |
| HUD | fnTech2 renders the weapon and item wheels using Zaero art. | Split-screen isolation and controller selection |

These results apply to fnTech2. The legacy-v1 one-stage KEX reports predate
the current launch checks. See the [compatibility matrix](docs/compatibility/feature-matrix.md),
[entity contracts](docs/compatibility/entity-matrix.md) and
[known quirks](docs/compatibility/quirks.md) for the remaining checks.

## Build and verify

Use Windows x64, Visual Studio C++ Build Tools, PowerShell 7, Python 3.11+,
Git LFS and vcpkg. Copy [.zaereo.local.example.json](.zaereo.local.example.json)
to `.zaereo.local.json` for local paths. Leave the content fields empty to
use the tracked bundle. The tools also recognize `FNTECH2_BIN`,
`Q2RERELEASE_ENGINE_ROOT` and `VCPKG_ROOT`.

~~~powershell
git lfs pull
./tools/bootstrap.ps1
python tools/prepare_content.py
./tools/package_windows.ps1
./tools/package_windows.ps1 -ArenaNavigation
python tools/package_editors.py
$version = (Get-Content VERSION -Raw).Trim()
./tools/run_fntech2.ps1 -Archive "dist/zaereo-windows-x64-v$version-arenas.zip"
~~~

The package command builds Release, runs the tests, verifies both DLL
exports, and compares two builds of every PAK and ZIP. Outputs, manifests
and SHA-256 checksums go to `dist/`. Use `-DistributionMode importer-kit`
for the smaller kit or `-AllowDirty` for local work in progress.

For a quick check, add `-Mode sp -Map zbase1` to the runner. The full run
uses a fresh home under `.install/runtime-reports/` and writes `report.json`,
engine logs, saves and screenshots there. The six arena checks run only with
the navigation overlay. The [editor kit](editor/README.md) contains separate
packs for TrenchBroom, NetRadiant-Custom and VibeRadiant.

The [port roadmap](docs/ZAERO_PORT_ROADMAP.md) records the comparison with
[REBLIVION](https://github.com/themuffinator/REBLIVION). See
[CONTRIBUTING.md](CONTRIBUTING.md) for the development workflow. The optional
KEX installer still uses the managed per-user directory and supports
`-WhatIf` to preview changes. Keep the retail engine directory read-only.

## Mapping for Zaero

The DLL recognizes the original maps by their entity data. Custom maps can
opt in with the exact worldspawn key `"zaero_mapper_contract" "1"` or a
recognized Zaero classname. Set the key to `"0"` to opt out. Invalid or
duplicate values disable the extra mapper rules. The map name alone never
enables them. The DLL checks the same classification when it loads a save.

## Release status

These builds are for local testing. A public release still requires a clean
tagged commit, matching readiness evidence and approval of the draft. The
[asset inventory](docs/provenance/ASSET_SOURCES.md) and
[third-party notices](THIRD_PARTY_NOTICES.md) cover the supplied material.

## Reporting problems

Use the repository issue forms. Include the version or commit, map, entry
point, difficulty, mode and player count. Explain what you expected and what
happened. Share a log and a save from just before the problem if you can.

Report security issues privately as described in [SECURITY.md](SECURITY.md).

## Credits, license, and trademarks

Zaero was created by its original team (Team Evolve) and released, source and
assets, under the GNU General Public License. Quake and Quake II were created by
id Software, and the Rerelease game DLL is likewise GPL software. ZaeREo
contributors are building this independent compatibility port on top of that
freely licensed work; the original authors' credits and notices are preserved in
the ported content, as the GPL requires.

The target baseline is the
[Quake II Rerelease game DLL](https://github.com/id-Software/quake2-rerelease-dll).
ZaeREo as a whole is distributed under the GPL v2 (see [LICENSE](LICENSE) and
[LICENSE_SCOPE.md](LICENSE_SCOPE.md)); consult [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)
for component-level attribution before reuse or redistribution.

Quake, Quake II, Zaero, and related names and marks belong to their respective
owners. This project is unofficial and is not affiliated with or endorsed by id
Software, Bethesda Softworks, Nightdive Studios, or Zaero's original team.
