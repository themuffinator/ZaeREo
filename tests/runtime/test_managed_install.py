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
