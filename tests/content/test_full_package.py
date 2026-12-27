"""Regression checks for the files the player and editor packages consume."""

from __future__ import annotations

import hashlib
from io import BytesIO
import json
from pathlib import Path
import re
import struct
import sys
import tempfile
import unittest
import zipfile
import zlib

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from arena_navigation import ARENAS, OVERLAY, inspect_graph, validate
from package_editors import EDITORS, base_fgd, package
from prepare_content import BUNDLE, MANIFEST, OLD_LOG, original_assets, runtime_manifest, verify, wheel_files
from validate_runtime import load_manifest
from zaero_material_assets import WHEEL_ICONS


class PackageContentTests(unittest.TestCase):
    def test_tracked_content_matches_canonical_and_original_inventories(self):
        manifest = verify(BUNDLE, MANIFEST)
        self.assertEqual(len(original_assets()), 952)
        self.assertEqual(len(manifest["assets"]), 1089)
        paths = {row["path"] for row in manifest["assets"]}
        self.assertEqual(sum(p.endswith(".bsp") for p in paths), 20)
        self.assertEqual(sum(p.endswith("_glow.png") for p in paths), 119)
        self.assertEqual(len(manifest["required_loose_paths"]), 9)
        self.assertFalse(paths & {OLD_LOG, "gamex86.dll", "gamei386.so", "default.cfg"})
        self.assertEqual(manifest, load_manifest(MANIFEST))

    def test_old_ftp_log_is_excluded_without_mutating_the_input_manifest(self):
        old = {"assets": [{"path": OLD_LOG, "size": 3186, "source": "pak0.pak"}], "excluded": []}
        result = runtime_manifest(old)
        self.assertEqual(result["assets"], [])
        self.assertEqual(result["excluded"][0]["path"], OLD_LOG)
        self.assertEqual(len(old["assets"]), 1)

    def test_wheel_pairs_are_reproducible_and_keep_a_matching_silhouette(self):
        generated = {icon.path: icon for icon in wheel_files(BUNDLE)}
        self.assertEqual(len(generated), len(WHEEL_ICONS) * 2)
        source = (ROOT / "src/g_items.cpp").read_text(encoding="utf-8")
        for icon in WHEEL_ICONS:
            self.assertIn(f'/* icon */ "{icon}"', source)
            states = []
            for suffix in ("", "_selected"):
                path = f"pics/wheel/{icon}{suffix}.png"
                png = (BUNDLE / path).read_bytes()
                self.assertEqual(png, generated[path].data)
                self.assertEqual(struct.unpack_from(">IIBB", png, 16), (24, 24, 8, 6))
                data_size, chunk = struct.unpack_from(">I4s", png, 33)
                self.assertEqual(chunk, b"IDAT")
                raw = zlib.decompress(png[41:41 + data_size])
                pixels = b"".join(raw[i * 97 + 1:(i + 1) * 97] for i in range(24))
                self.assertGreater(pixels[3::4].count(255), 40)
                self.assertGreater(pixels[3::4].count(0), 100)
                states.append(pixels)
            self.assertEqual(states[0][3::4], states[1][3::4])
            self.assertNotEqual(*states)

    def test_navigation_covers_every_arena_start_but_is_optional(self):
        result = validate(BUNDLE)
        self.assertEqual(set(result), set(ARENAS))
        self.assertEqual(sum(case["starts"] for case in result.values()), 72)
        project = json.loads((ROOT / "pack/mapdb.json").read_text())
        self.assertFalse(any(row.get("bot") for row in project["maps"]))
        self.assertFalse((ROOT / "pack/bots/navigation").exists())

    def test_bad_navigation_cannot_enable_bots(self):
        raw = (OVERLAY / "zdm1.nav").read_bytes()
        for corrupted in (b"", b"xxxx" + raw[4:], raw[:-1], raw + b"\0"):
            with self.assertRaises(ValueError):
                inspect_graph(corrupted, [(0, 0, 0)])
        with self.assertRaisesRegex(ValueError, "No waypoint"):
            inspect_graph(raw, [(0, 0, 500000)])


class EditorKitTests(unittest.TestCase):
    def test_base_definitions_match_the_registry_and_preserve_flag_positions(self):
        fgd = base_fgd()
        self.assertIn(" = info_player_start :", fgd)
        self.assertNotIn(" = misc_fireball :", fgd)
        self.assertNotIn(" = monster_sentien :", fgd)
        self.assertIn('65536 : "ACCEL" : 0', fgd)
        self.assertEqual(len(re.findall(r"^@(?:Point|Solid)Class ", fgd, re.M)), 257)

    def test_each_editor_gets_a_complete_deterministic_addon(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "kit.zip"
            first = package(target)
            self.assertEqual(first, package(target))
            self.assertEqual(hashlib.sha256(target.read_bytes()).hexdigest(), first)
            with zipfile.ZipFile(target) as kit:
                for editor in EDITORS:
                    with zipfile.ZipFile(BytesIO(kit.read(f"zaereo-{editor}.zip"))) as addon:
                        paths = addon.namelist()
                        self.assertNotIn("game_x64.dll", paths)
                        fgds = [addon.read(name).decode() for name in paths if name.endswith(".fgd")]
                        self.assertEqual(sum(s.count(" = monster_sentien :") for s in fgds), 1)
                        self.assertEqual(sum(s.count(" = worldspawn :") for s in fgds), 1)
                        self.assertEqual(sum(s.count(" = info_player_start :") for s in fgds), 1)
                        self.assertIn("LICENSE.txt", paths)
                        if editor == "trenchbroom":
                            config = json.loads(addon.read("games/ZaeREo/GameConfig.cfg"))
                            self.assertEqual(config["faceattribs"]["contentflags"][29]["name"], "ladder")
                        else:
                            self.assertIn("gamepacks/games/zaereo.game", paths)


if __name__ == "__main__":
    unittest.main()
