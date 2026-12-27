from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from play_fntech2 import campaign_script, start_client, windowed
from run_fntech2 import check_log, check_scene, commands, scene_commands, unpack, validate_save
from summarize_fntech2 import check_window
from zaero_material_assets import encode_png_rgba


class FnTech2Tests(unittest.TestCase):
    def test_only_a_captioned_non_popup_window_is_valid(self):
        self.assertTrue(windowed(0x16CF0000))
        for bad in (0, 0x80000000, 0x96CF0000, 0x00800000):
            self.assertFalse(windowed(bad))

    def test_probe_and_play_use_the_same_episode_and_safe_command_paths(self):
        self.assertIn("exec zaerostart.cfg", campaign_script(1, False, False))
        self.assertNotIn("quit", campaign_script(1, False, False))
        self.assertIn("cl_beginmapcmd", campaign_script(1, False, True))
        self.assertIn("map zbase1", campaign_script(2, True, False))
        with self.assertRaises(ValueError):
            commands(["zbase1;quit"], 1)
        probe = commands(["zbase1"], 1)
        self.assertLess(probe.index("set game zaereo"), probe.index("map zbase1"))
        self.assertLess(probe.index("save check_zbase1"), probe.index("load check_zbase1"))

    def test_cinematic_modes_use_the_player_entry_points(self):
        self.assertEqual(scene_commands("intro", 3), campaign_script(3, False, True))
        self.assertEqual(scene_commands("direct", 2), campaign_script(2, True, True))
        end = scene_commands("outro", 1)
        self.assertIn('gamemap "outro.cin+victory.pcx"', end)
        self.assertLess(end.index("cl_changemapcmd"), end.index("gamemap"))

    def test_outro_requires_playback_transition_and_a_finished_frame(self):
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp) / "zaereo"
            log = f"""Game profile: q2re (test)
ZAEREO_VERIFIED
Loaded game library from {stage / "game_x64.dll"}
Game API version: 2023
SpawnServer: outro.cin
Input #0, idcin, from 'video/outro.cin':
Error reading packet: Invalid data found when processing input
SpawnServer: victory.pcx
ZAEREO_COMPLETE
==== ShutdownGame ====
"""
            with self.assertRaises(FileNotFoundError):
                check_scene(log, stage, "outro")
            for missing in ("victory.pcx", "Input #0", "ZAEREO_VERIFIED", "ZAEREO_COMPLETE"):
                with self.subTest(missing=missing), self.assertRaises(ValueError):
                    check_scene(log.replace(missing, ""), stage, "outro")
            frame = stage / "screenshots/zaero_victory.png"
            frame.parent.mkdir(parents=True)
            frame.write_bytes(encode_png_rgba(1, 1, bytes(4)))
            case = check_scene(log, stage, "outro")
            self.assertEqual(case["sequence"], ["outro.cin", "victory.pcx"])
            self.assertEqual(case["warnings"], ["outro.cin: Error reading packet: Invalid data found when processing input"])
            with self.assertRaises(ValueError):
                check_scene(log + "invalid worldspawn\n", stage, "outro")

    def test_summary_rejects_unsafe_or_missing_window_evidence(self):
        check_window({"exit": 0, "window": ["0x16cf0000"]})
        for styles in ([], ["0x80000000"], ["0x16cf0000", "0x80000000"]):
            with self.assertRaises(ValueError):
                check_window({"exit": 0, "window": styles})

    def test_popup_aborts_before_mod_selection_and_unrelated_windows_are_untouched(self):
        with tempfile.TemporaryDirectory() as root:
            engine = Path(root) / "rerelease"
            (engine / "baseq2").mkdir(parents=True)
            exe = Path(root) / "bin/fntech2.exe"
            exe.parent.mkdir()
            exe.touch()
            home = Path(root) / "private"
            home.mkdir()
            report = {}
            with patch("play_fntech2.require_idle") as idle, \
                    patch("play_fntech2.window_styles", return_value=[0x16CF0000, 0x80000000]) as probe, \
                    patch("play_fntech2.subprocess.Popen") as launch:
                process = launch.return_value
                process.pid = 4096
                process.poll.side_effect = [None, 1]
                process.wait.return_value = 1
                with self.assertRaisesRegex(RuntimeError, "Non-windowed"):
                    start_client(home, engine, exe, "set game zaereo", report, verify=True, timeout=30)
                idle.assert_called_once_with(exe)
                args = launch.call_args.args[0]
                self.assertNotIn("game", args)
                self.assertNotIn("zaereo", args)
                self.assertEqual(args[args.index("vid_fullscreen") + 1], "0")
                self.assertEqual(args[args.index("v_windowmode") + 1], "0")
                probe.assert_called_once_with(4096)
                process.kill.assert_called_once()
                self.assertNotIn("window", report)
                self.assertIn("unsafe_window", report)
            self.assertFalse(list((engine / "baseq2").iterdir()))
            self.assertFalse(list((home / "baseq2").iterdir()))

    def test_mixed_up_dedicated_server_and_stale_map_are_rejected(self):
        stage = Path("zaereo")
        case = """Game profile: q2re (Quake II Rerelease)
Opening UDP socket: 127.0.0.1:29653
Loaded game library from zaereo/game_x64.dll
Game API version: 2023
SpawnServer: zdm1
Zaero map scope: map=zdm1 content=active mapper=enabled reason=shipped-entity-lump entity-sha256={}.
"sv_fps" is "40"
"deathmatch" is "1"
"coop" is "0"
"skill" is "1"
Current map: zdm1
==== ShutdownGame ====
""".format("a" * 64)
        self.assertIn("zdm1", check_log(case, stage, "dm", ["zdm1"], 1))
        for broken in (case.replace("zaereo/", "baseq2/"), case.replace("Current map: zdm1", "Current map: zdm2"),
                       case.replace('"40"', '"10"'), case.replace("shipped-entity-lump", "signature")):
            with self.assertRaises(ValueError):
                check_log(broken, stage, "dm", ["zdm1"], 1)
        with self.assertRaisesRegex(ValueError, "expected a packaged graph"):
            check_log(case, stage, "bots", ["zdm1"], 1)

    def test_archive_traversal_and_case_collisions_are_rejected(self):
        with tempfile.TemporaryDirectory() as root:
            archive = Path(root) / "bad.zip"
            for member in ("zaereo/../outside", "baseq2/config.cfg", "zaereo/Pak0.pak"):
                with zipfile.ZipFile(archive, "w") as z:
                    z.writestr("zaereo/pak0.pak", b"")
                    z.writestr(member, b"")
                with tempfile.TemporaryDirectory() as home, self.assertRaises(ValueError):
                    unpack(archive, Path(home))

    def test_png_header_alone_does_not_prove_a_frame_finished(self):
        with tempfile.TemporaryDirectory() as home:
            stage = Path(home)
            slot = stage / "save/check_zbase1"
            slot.mkdir(parents=True)
            (slot / "server.ssv").write_bytes(b"server")
            (slot / "game.ssv").write_text(json.dumps({"game": {"maxclients": 1}, "clients": [{}]}))
            state = {"entities": {"1": {"classname": "player", "health": 100}},
                     "level": {"mapname": "zbase1", "zaero_content_active": True,
                               "zaero_mapper_contract": True, "zaero_entity_lump_sha256": [0] * 32, "time": 25}}
            (slot / "zbase1.sav").write_text(json.dumps(state))
            (stage / "screenshots").mkdir()
            (stage / "screenshots/zbase1.png").write_bytes(b"\x89PNG\r\n\x1a\n" + bytes(12))
            with self.assertRaisesRegex(ValueError, "incomplete PNG"):
                validate_save(stage, "zbase1", "00" * 32)


if __name__ == "__main__":
    unittest.main()
