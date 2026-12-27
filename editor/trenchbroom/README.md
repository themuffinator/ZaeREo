# ZaeREo for TrenchBroom

Close TrenchBroom. Copy the `games/ZaeREo` folder into the editor’s user `games` directory.
Keep the files in their original subdirectories.

Open TrenchBroom, choose **ZaeREo**, and point the game path at a local development
directory with `baseq2` and `zaereo` side by side. Use your own Rerelease data
for `baseq2` and the extracted full mod for `zaereo`. Enable `zaereo` under Mods in Map Properties.
Look for `info_player_start` and `monster_sentien` to check both entity sets.
Use a Quake II map format and your usual Quake II compiler toolchain.

This add-on supplies entity definitions and game settings. It does not install
an engine, compile maps or change your launch options. Keep your map sources
and compiled output outside the retail game directory.
