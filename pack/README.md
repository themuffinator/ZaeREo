# Runtime layout

The Windows packager and developer installer share this layout.

| Location in `zaereo/` | Contents |
| --- | --- |
| `mapdb.json` | One loose episode database beside the DLL |
| `pak0.pak` | `zaero.cfg`, `zaerostart.cfg` and 368 material descriptors |
| `pak1.pak` | 943 original files, 119 glow maps and 18 wheel icons |
| `sprites/` and `video/` | Seven plasma-sprite files, `intro.cin` and `outro.cin` |
| `pak2.pak` | Reserved for private runtime fixtures and excluded from the full mod |

`-ArenaNavigation` adds six `bots/navigation/zdm*.nav` files to the project
PAK and marks only those arenas for bots in the loose database.
The [navigation checker](../tools/arena_navigation.py) validates the graphs
against all 72 arena starts before either script adds them.

Run `python tools/prepare_content.py` to verify the tracked files. To build a
complete, checked mod, use `./tools/package_windows.ps1`. Its stage check
reads both PAK indexes, rejects conflicting paths and compares every imported
asset with the manifest. Neither the staging files nor the resulting ZIPs
belong in Git.

## Verified legacy input

The importer recognizes the supplied Zaero 1.1 archive set by SHA-256:

- `pak0.pak`: `1de0161318cb946dbaad1ad6ac9abe375d3aa1da57f3571fdee3e5549cb0fafd`
- `pak1.pak`: `3806e4cc59564e5a081518adf04fc608d79159b1e31d073b6699f0a3a34b4973`
- `pak2.pak`: `e0b043599386f5b39701919f334de37d21011dd254630e17504dece497fec82e`

The deterministic precedence is `pak0.pak`, then `pak1.pak`, then `pak2.pak`,
then the seven explicitly named loose plasma-sprite files and the loose
`video/intro.cin` and `video/outro.cin`. Later layers replace earlier paths.
The importer rejects path traversal, duplicates, case-only collisions, unknown
retail hashes, and missing loose files.

Legacy native libraries, demos, saves, screenshots, `default.cfg`, and
`autoexec`/`autoexec.cfg` are excluded. In particular, the retail `default.cfg`
starts with `unbindall` and must never replace Rerelease user configuration.

## Rerelease materials and glow maps

The checked-in `textures/**/*.mat` files are text-only Rerelease material
descriptors generated from verified Zaero texture names. They contain only
Rerelease material tokens such as `clank`, `glass`, or `splash`, and belong to
the project-owned `pak0.pak` contribution.

Regenerate them from a local import when the texture inventory changes:

```powershell
python tools/zaero_material_assets.py generate-mats `
  --source-root .install/imported/zaereo `
  --output-root pack
```

The [content manifest](../content/zaero-asset-manifest.json) records the
source file for each glow map and wheel icon. The original HUD tiles remain
available to the game. The importer regenerates the two wheel states from
each of nine Zaero PCX files and excludes the old FTP transfer log.

## `mapdb.json` limitation

Quake II Rerelease does not provide a documented fragment-merge mechanism for
mod `mapdb.json` files. The checked-in file is therefore a Zaero-only database: it declares the exact cinematic start chain, 14 campaign
maps, and six deathmatch maps, and leaves the stock episodes in the base game.

`tools/merge_mapdb.py` provides the private mechanical merge. It reads either a
selected loose `mapdb.json` or the exact member from a selected Rerelease PAK,
requires that member's SHA-256, a reviewed data-build identifier, explicit
episode/map insertion indices, and a content root containing every referenced
Zaero BSP/cinematic; output and report paths must be beneath `.install`. It
preserves unknown base fields and upstream array order, atomically writes the
generated result, and proves inverse reconstruction when the Zaero records are
removed. Before a release claims stock-menu coexistence, an owner must still
select a supported data-build hash and menu position and test the result in
game. The combined database is locally generated. Note that the Rerelease *base*
`mapdb.json` bytes are Nightdive's commercial game data, not GPL Zaero content,
so a shipped database entry carries only the Zaero records rather than
redistributing the base file. Copying a stale database from another project would
silently discard future upstream entries. The console command `exec zaerostart.cfg` remains independent
of this menu limitation.
