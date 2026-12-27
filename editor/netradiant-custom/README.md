# ZaeREo for NetRadiant-Custom

Close NetRadiant-Custom. Merge `gamepacks` into the editor’s gamepack directory so `games/zaereo.game` sits alongside your other game descriptors.
Keep the files in their original subdirectories.

Open NetRadiant-Custom, choose **ZaeREo**, and point the game path at a local development
directory with `baseq2` and `zaereo` side by side. Use your own Rerelease data
for `baseq2` and the extracted full mod for `zaereo`. Select `zaereo` as the active mod.
Look for `info_player_start` and `monster_sentien` to check both entity sets.
Use a Quake II map format and your usual Quake II compiler toolchain.

This add-on supplies entity definitions and game settings. It does not install
an engine, compile maps or change your launch options. Keep your map sources
and compiled output outside the retail game directory.
