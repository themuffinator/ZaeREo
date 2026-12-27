from pathlib import Path
import json
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(shutil.which("pwsh"), "PowerShell 7 required")
class InstallerTests(unittest.TestCase):
    def test_importer_preflights_every_loose_asset_and_validates_before_copy(self):
        # Exercise the shipped script with a minimal two-file import. The last
        # file conflicts, so touching even the first file would be a regression.
        with tempfile.TemporaryDirectory() as temp:
            mod = Path(temp) / "zaereo"
            tools = mod / "tools"
            tools.mkdir(parents=True)
            script = tools / "complete_importer_kit.ps1"
            shutil.copyfile(ROOT / "tools" / script.name, script)
            (tools / "zaero_material_assets.py").touch()
            (tools / "import_legacy_assets.py").write_text(
                """import json, sys
from pathlib import Path
if "--dry-run" not in sys.argv:
    root = Path(sys.argv[sys.argv.index("--output") + 1])
    files = ["sprites/new.pcx", "video/intro.cin"]
    for name in files:
        (root/name).parent.mkdir(parents=True, exist_ok=True)
        (root/name).write_bytes(b"imported")
    Path(sys.argv[sys.argv.index("--manifest") + 1]).write_text(
        json.dumps({"required_loose_paths": files}))
""", encoding="utf-8")
            (tools / "make_pak.py").write_text(
                "from pathlib import Path\nimport sys\nPath(sys.argv[2]).write_bytes(b'PAK')\n",
                encoding="utf-8",
            )
            validator = tools / "validate_runtime.py"
            validator.write_text("import sys\nsys.exit(7 if '--stage' in sys.argv else 0)\n", encoding="utf-8")
            (mod / "pak0.pak").touch()
            (mod / "mapdb.json").touch()
            intro = mod / "video/intro.cin"
            intro.parent.mkdir()
            intro.write_bytes(b"original")

            def run(*args):
                return subprocess.run(
                    ["pwsh", "-NoProfile", "-File", str(script), "-ZaeroLegacyRoot", temp, *args],
                    cwd=mod, capture_output=True, text=True, timeout=60,
                )

            conflict = run()
            self.assertNotEqual(conflict.returncode, 0)
            self.assertIn("already exists", conflict.stderr)
            failed = run("-Overwrite")
            self.assertNotEqual(failed.returncode, 0)
            self.assertIn("exit code 7", failed.stderr)
            self.assertEqual(intro.read_bytes(), b"original")
            for name in ("sprites", "pak1.pak", ".zaereo-asset-manifest.json", "IMPORT-COMPLETE.txt"):
                self.assertFalse((mod / name).exists(), name)
            self.assertFalse(list(mod.glob(".zaereo-import-work*")))

            validator.write_text("# Accept this fixture\n", encoding="utf-8")
            success = run("-Overwrite")
            self.assertEqual(success.returncode, 0, success.stderr)
            self.assertIn("play_fntech2.py", success.stdout)
            self.assertEqual((mod / "pak1.pak").read_bytes(), b"PAK")
            self.assertEqual(intro.read_bytes(), b"imported")
            self.assertEqual((mod / "sprites/new.pcx").read_bytes(), b"imported")
            self.assertTrue((mod / "IMPORT-COMPLETE.txt").is_file())
            self.assertFalse(list(mod.glob(".zaereo-import-work*")))

    def test_safe_updates_preserve_saves_and_preflight_all_conflicts(self):
        # Exercise the real installer functions without bootstrapping an engine or compiler.
        script = r"""
$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest
. ./tools/zaereo_paths.ps1
$source = (Resolve-Path ./tools/install_dev.ps1).Path
$ast = [System.Management.Automation.Language.Parser]::ParseFile($source, [ref]$null, [ref]$null)
foreach ($fn in $ast.FindAll({param($node) $node -is [Management.Automation.Language.FunctionDefinitionAst]}, $false)) {
    . ([scriptblock]::Create($fn.Extent.Text))
}
Install-ManagedCopy $env:STAGE $env:DEST
"""
        with tempfile.TemporaryDirectory() as temp:
            stage = Path(temp) / "stage"
            dest = Path(temp) / "user/zaereo"
            stage.mkdir()
            (dest / "save").mkdir(parents=True)
            protected = ("settings.cfg", "keybinds.cfg", "fntech2config.cfg", "save/slot.sav", "qconsole.log")
            for name in protected:
                (dest / name).write_bytes(b"player")
            manifest = ".zaereo-managed-files.json"
            owned = ["game_x64.dll", "mapdb.json", "pak0.pak", manifest]
            data = {"product": "ZaeREo developer install", "schema_version": 2, "files": owned}
            for name in owned[:-1]:
                (stage / name).write_bytes(b"updated")
            (stage / manifest).write_text(json.dumps(data))

            def install():
                return subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", "-Command", script],
                                      cwd=ROOT, env=dict(os.environ, STAGE=str(stage), DEST=str(dest)),
                                      capture_output=True, text=True, timeout=60)

            # A late collision must leave even the first file untouched.
            (dest / "pak0.pak").write_bytes(b"custom")
            conflict = install()
            self.assertIn("unmanaged file", conflict.stderr)
            self.assertFalse((dest / "game_x64.dll").exists())
            self.assertEqual((dest / "pak0.pak").read_bytes(), b"custom")
            (dest / "pak0.pak").unlink()
            first = install()
            self.assertEqual(first.returncode, 0, first.stderr)
            (stage / "mapdb.json").write_bytes(b"new map list")
            update = install()
            self.assertEqual(update.returncode, 0, update.stderr)
            self.assertEqual((dest / "mapdb.json").read_bytes(), b"new map list")
            data["files"].append("fntech2config.cfg")
            (dest / manifest).write_text(json.dumps(data))
            unsafe = install()
            self.assertIn("claims player data", unsafe.stderr)
            for name in protected:
                self.assertEqual((dest / name).read_bytes(), b"player")


if __name__ == "__main__":
    unittest.main()
