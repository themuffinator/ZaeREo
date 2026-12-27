# Mapping for ZaeREo

Download or build `zaereo-leveldesign.zip`, then extract the ZIP for your
editor. Its README gives the installation path. Keep your own Quake II
Rerelease data and the extracted `zaereo` directory side by side in a
development tree. Game data and compilers are separate from the editor kit.

| Editor | Files in its ZIP |
| --- | --- |
| NetRadiant-Custom | `gamepacks/games/zaereo.game` and separate base and mod FGDs |
| VibeRadiant | A native game descriptor, mod detection and separate base and mod FGDs |
| TrenchBroom | `games/ZaeREo/GameConfig.cfg` and one combined FGD |

The [Zaero schema](entities.json) covers the 27 custom classes present in the
maps and seven more from the original code. The spelling `monster_sentien`
is intentional. Use the [entity matrix](../docs/compatibility/entity-matrix.md)
for the status of individual keys, flags and save behavior.

Build the kit from the repository root after changing the schema.

~~~powershell
python tools/generate_editor_defs.py
python tools/generate_editor_defs.py --check
python tools/package_editors.py
~~~

The four checked-in FGDs contain the same Zaero definitions. At packaging
time the generator adds 257 registered Quake II classes from the DLL’s
`QUAKED` annotations, including the keys used by Zaero’s maps. Together they
cover every classname found in the original BSPs. The base list is a starting
point for mapping. Some Rerelease extensions need additional definitions.
