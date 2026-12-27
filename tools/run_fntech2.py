#!/usr/bin/env python3
"""Exercise a local Windows asset-full build with fnTech2's q2re profile."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile
import zipfile

from make_pak import sha256_file, validate_pak_path
from play_fntech2 import campaign_script, require_idle, start_client
from prepare_content import MANIFEST, ROOT
from release_manifest import verify_manifest
from validate_runtime import load_manifest, validate_stage


def unpack(archive: Path, home: Path) -> dict:
    """Use a fresh home. Only execute the DLL built from this checkout."""
    seen = set()
    with zipfile.ZipFile(archive) as package:
        for member in package.infolist():
            name = validate_pak_path(member.filename)
            if (not name.startswith("zaereo/") or name.casefold() in seen
                    or stat.S_ISLNK(member.external_attr >> 16)
                    or any(p.endswith((" ", ".")) for p in name.split("/"))):
                raise ValueError(f"Unexpected or ambiguous archive member {name}")
            seen.add(name.casefold())
            dest = home / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            with package.open(member) as src, dest.open("xb") as dst:
                shutil.copyfileobj(src, dst)
    stage = home / "zaereo"
    verify_manifest(stage, stage / "MANIFEST.json")
    metadata = json.loads((stage / "BUILD-METADATA.json").read_text(encoding="utf-8"))
    if metadata["distribution_mode"] != "asset-full" or metadata["configuration"] not in ("Release", "Debug"):
        raise ValueError("Expected a Windows asset-full build")
    dll = sha256_file(stage / "game_x64.dll")
    if dll != sha256_file(ROOT / "build" / metadata["configuration"] / "game_x64.dll"):
        raise ValueError("The archive DLL differs from the local build. Rebuild the package first.")
    counts = validate_stage(stage, manifest=load_manifest(MANIFEST))
    return dict(sha256=sha256_file(archive), dll_sha256=dll, assets=counts,
                commit=metadata["source_commit"], dirty=metadata["working_tree_dirty"])


def commands(maps: list[str], skill: int) -> str:
    lines = ["echo ZAEREO_VERIFIED", "set vid_fullscreen 0", "set v_windowmode 0",
             "set game zaereo", "wait 30", "set deathmatch 0", "set coop 0",
             f"set skill {skill}", "set sv_fps 40"]
    for name in maps:
        if not re.fullmatch("[a-z0-9]+", name):
            raise ValueError(f"Invalid map name {name!r}")
        lines += [f"echo START_{name}", f"map {name}", "wait 135", "sv_fps", "skill",
                  "coop", "deathmatch", "status", f"save check_{name}", "wait 30",
                  f"load check_{name}", "wait 130", "status", f"screenshotpng {name}",
                  "wait 15", f"echo DONE_{name}"]
    return "\n".join([*lines, "echo ZAEREO_COMPLETE", "quit", ""])


def run_engine(home: Path, engine: Path, exe: Path, mode: str, maps: list[str],
               skill: int, report: dict) -> str:
    if mode == "sp":
        return start_client(home, engine, exe, commands(maps, skill), report,
                            verify=True, timeout=120 + 50 * len(maps))
    args = [str(exe), "+set", "com_gameProfile", "q2re", "+set", "basedir", str(engine),
            "+set", "homedir", str(home), "+set", "libdir", str(home),
            "+set", "vid_fullscreen", "0", "+set", "v_windowmode", "0",
            "+set", "net_ip", "127.0.0.1", "+set", "net_ip6", "::1",
            "+set", "net_enable_ipv6", "0", "+set", "public", "0",
            "+set", "developer", "1", "+set", "logfile", "2", "+set", "sv_fps", "40"]
    args += ["+set", "game", "zaereo", "+set", "net_port", "29653",
             "+set", "maxclients", "4", "+set", "skill", str(skill),
             "+set", "deathmatch", str(int(mode != "coop")),
             "+set", "coop", str(int(mode == "coop"))]
    if mode == "bots":
        args += ["+set", "bot_nav_backend", "legacy"]
    for name in maps:
        args += ["+map", name]
        if mode == "bots":
            args += ["force", "+wait", "20", "+addbots", "2", "+wait", "125"]
        else:
            args += ["+wait", "60"]
        args += ["+sv_fps", "+deathmatch", "+coop", "+skill", "+status"]
    args += ["+quit"]

    out = home / f"{mode}.log"
    require_idle(exe)
    with out.open("xb") as console:
        with subprocess.Popen(args, cwd=home, stdout=console, stderr=subprocess.STDOUT,
                              creationflags=subprocess.CREATE_NO_WINDOW) as proc:
            report["pid"] = proc.pid
            try:
                proc.wait(timeout=60 + 40 * len(maps))
            finally:
                if proc.poll() is None:
                    proc.kill()
                report["exit"] = proc.wait()
    if proc.returncode:
        raise RuntimeError(f"fnTech2 failed to run {mode}. See {out}")
    return out.read_text(encoding="utf-8", errors="replace")


def validate_save(stage: Path, name: str, digest: str) -> dict:
    slot = stage / "save" / f"check_{name}"
    game = json.loads((slot / "game.ssv").read_text(encoding="utf-8"))
    data = json.loads((slot / f"{name}.sav").read_text(encoding="utf-8"))
    level = data["level"]
    if (not (slot / "server.ssv").stat().st_size or game["game"]["maxclients"] != 1
            or not game["clients"] or data["entities"]["1"]["classname"] != "player"
            or data["entities"]["1"].get("health", 0) <= 0
            or level["mapname"] != name or not level["zaero_content_active"]
            or not level["zaero_mapper_contract"] or bytes(level["zaero_entity_lump_sha256"]).hex() != digest
            or level["time"] <= 0 or level["time"] % 25):
        raise ValueError(f"{name}: invalid 40 Hz single-player save")
    image = validate_frame(stage, name)
    return dict(time_ms=level["time"], entities=len(data["entities"]), screenshot=image.relative_to(stage).as_posix())


def validate_frame(stage: Path, name: str) -> Path:
    image = stage / "screenshots" / f"{name}.png"
    with image.open("rb") as stream:
        header = stream.read(8)
        stream.seek(-12, 2)
        if header != b"\x89PNG\r\n\x1a\n" or stream.read() != b"\0\0\0\0IEND\xaeB\x60\x82":
            raise ValueError(f"{name}: incomplete PNG render")
    return image


def check_log(log: str, stage: Path, mode: str, maps: list[str], skill: int) -> dict:
    client = mode == "sp"
    runs = 2 if client else 1
    expected = [name for name in maps for _ in range(runs)]
    libraries = re.findall(r"^Loaded game library from (.+)$", log, re.M)
    if (not log.startswith("Game profile: q2re ") or not libraries
            or any(Path(p) != stage / "game_x64.dll" for p in libraries)
            or re.findall(r"^Current map: (\w+)$", log, re.M) != expected
            or log.count("==== ShutdownGame ====") != len(expected)
            or log.count("Game API version: 2023") != len(expected)):
        raise ValueError(f"{mode}: profile, DLL, lifecycle or map sequence mismatch")
    if client and ("ZAEREO_VERIFIED\n" not in log or "ZAEREO_COMPLETE\n" not in log
                   or log.index("ZAEREO_VERIFIED\n") > log.index("Loaded game library from")):
        raise ValueError("Missing verified-window handshake")
    if not client and "Opening UDP socket: 127.0.0.1:" not in log:
        raise ValueError("Missing loopback socket")
    chunks = log.split("SpawnServer: ")[1:]
    if len(chunks) != len(expected):
        raise ValueError("Unexpected number of server starts")
    results = {}
    for index, name in enumerate(maps):
        cases = chunks[index * runs:(index + 1) * runs]
        info = {"warnings": []}
        hashes = set()
        for case in cases:
            scope = re.search(rf"^Zaero map scope: map={name} content=active mapper=enabled "
                              r"reason=shipped-entity-lump entity-sha256=([0-9a-f]{64})\.$", case, re.M)
            if not case.startswith(name + "\n") or not scope or f"Current map: {name}\n" not in case:
                raise ValueError(f"Missing shipped map identity for {name}")
            hashes.add(scope.group(1))
            if client and "Going from cs_primed to cs_spawned" not in case:
                raise ValueError(f"{name}: client never spawned")
            info["warnings"] += [line for line in case.splitlines()
                                 if line.startswith(("WARNING:", "Bad mins/maxs", "Couldn't", "ERROR:"))
                                 or "is trigger spawned, but" in line]
        if len(hashes) != 1:
            raise ValueError(f"{name}: entity identity changed after load")
        info["warnings"] = sorted(set(info["warnings"]))
        info["entity_sha256"] = hashes.pop()
        settings = {"sv_fps": 40, "coop": int(mode == "coop"),
                    "deathmatch": int(mode in ("dm", "bots")), "skill": skill}
        for key, value in settings.items():
            if f'"{key}" is "{value}"' not in cases[0]:
                raise ValueError(f"{name}: expected {key} {value}")
        if client:
            if f"Game saved (check_{name})." not in cases[0] or f"DONE_{name}\n" not in cases[1]:
                raise ValueError(f"{name}: incomplete save or reload")
            info.update(validate_save(stage, name, info["entity_sha256"]))
        if mode == "bots":
            if (f"Bot navigation file (bots/navigation/{name}.nav) loaded:" not in cases[0]
                    or len(re.findall(r"^ +\d+ +-?\d+ +BOT ", cases[0], re.M)) != 2):
                raise ValueError(f"{name}: expected a packaged graph and two bot clients")
            info["bots"] = 2
        results[name] = info
    return results


SCENES = {
    "intro": ["elogo.cin", "intro.cin", "zlogo.cin", "zbase1"],
    "direct": ["zbase1"],
    "outro": ["outro.cin", "victory.pcx"],
}


def scene_commands(scene: str, skill: int) -> str:
    if scene != "outro":
        return campaign_script(skill, skip_intro=scene == "direct", verify=True)
    # fnTech2 clears pending commands when a movie starts. Wait for the
    # change to the end card before capturing it, regardless of movie length.
    return "\n".join([
        "echo ZAEREO_VERIFIED", "set vid_fullscreen 0", "set v_windowmode 0",
        "set game zaereo", "wait 30", "set deathmatch 0", "set coop 0",
        "set maxclients 1", "set sv_cinematics 1", "set sv_fps 40", "set con_notifytime 0",
        'set cl_changemapcmd "wait 125; screenshotpng zaero_victory; wait 20; echo ZAEREO_COMPLETE; quit"',
        'gamemap "outro.cin+victory.pcx"', "",
    ])


def check_scene(log: str, stage: Path, scene: str) -> dict:
    expected = SCENES[scene]
    libraries = re.findall(r"^Loaded game library from (.+)$", log, re.M)
    maps = re.findall(r"^SpawnServer: (.+)$", log, re.M)
    movies = re.findall(r"^Input #0, idcin, from '.*video/([^'/]+\.cin)':", log, re.M)
    if (not log.startswith("Game profile: q2re ") or not libraries
            or any(Path(p) != stage / "game_x64.dll" for p in libraries)
            or "ZAEREO_VERIFIED\n" not in log
            or log.index("ZAEREO_VERIFIED\n") > log.index("Loaded game library from")
            or "Game API version: 2023" not in log or "==== ShutdownGame ====" not in log
            or "invalid worldspawn" in log or maps != expected
            or movies != [s for s in expected if s.endswith(".cin")]):
        raise ValueError(f"{scene}: wrong DLL, playback sequence or game lifecycle")
    if scene == "outro":
        if "ZAEREO_COMPLETE\n" not in log:
            raise ValueError("Missing end card transition")
        shot = "zaero_victory"
    else:
        if ('"sv_fps" is "40"' not in log or "Current map: zbase1" not in log
                or "Going from cs_primed to cs_spawned" not in log):
            raise ValueError("Did not enter Outer Perimeter at 40 Hz")
        shot = "zaero_start"
    image = validate_frame(stage, shot)
    warnings = []
    for section in log.split("SpawnServer: ")[1:]:
        name = section.splitlines()[0]
        for line in section.splitlines():
            if "incomplete packet" in line:
                warnings.append(f"{name}: incomplete packet")
            elif line.startswith(("Error reading packet:", "Dropped ", "WARNING:", "ERROR:")):
                warnings.append(f"{name}: {line}")
    return dict(sequence=maps, screenshot=image.relative_to(stage).as_posix(),
                screenshot_sha256=sha256_file(image), warnings=warnings)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--bin-dir", type=Path, required=True)
    parser.add_argument("--mode", choices=["all", "sp", "coop", "dm", "bots", *SCENES], default="all")
    parser.add_argument("--skill", type=int, choices=range(4), default=1)
    parser.add_argument("--map", help="Run only this map in the selected mode")
    args = parser.parse_args()
    if args.map and (args.mode == "all" or args.mode in SCENES):
        parser.error("Choose sp, coop, dm or bots with --map")
    reports = ROOT / ".install" / "runtime-reports"
    reports.mkdir(parents=True, exist_ok=True)
    home = Path(tempfile.mkdtemp(prefix="fntech2-", dir=reports))
    stage = home / "zaereo"
    result = {"passed": False, "profile": "q2re", "skill": args.skill, "runs": {}}
    print(f"fnTech2 test home: {home}", flush=True)
    try:
        result["package"] = unpack(args.archive, home)
        if args.mode in SCENES:
            exe = args.bin_dir.resolve() / "fntech2.exe"
            info = result["runs"][args.mode] = {"engine_sha256": sha256_file(exe)}
            log = start_client(home, args.engine.resolve(), exe, scene_commands(args.mode, args.skill),
                               info, verify=True, timeout=420)
            info.update(check_scene(log, stage, args.mode))
            print(" -> ".join(info["sequence"]), flush=True)
            for warning in info["warnings"]:
                print(warning, flush=True)
            result["passed"] = True
            return
        db = json.loads((stage / "mapdb.json").read_text(encoding="utf-8"))
        all_maps = [r["bsp"] for r in db["maps"] if r.get("dm")]
        campaign = [r["bsp"] for r in db["maps"] if r.get("dm") and r.get("sp") and r.get("coop")]
        arenas = [r["bsp"] for r in db["maps"] if r.get("bot")]
        if len(set(all_maps)) != 20 or len(set(campaign)) != 14:
            raise ValueError("Incomplete Zaero map database")
        modes = {"sp": campaign, "coop": campaign, "dm": all_maps, "bots": arenas}
        if args.mode != "all":
            modes = {args.mode: modes[args.mode]}
        elif not arenas:
            del modes["bots"]
        for mode, maps in modes.items():
            if not maps or (args.map and args.map not in maps):
                raise ValueError(f"No matching maps for {mode}")
            if args.map:
                maps = [args.map]
            exe = args.bin_dir.resolve() / ("fntech2.exe" if mode == "sp" else "fntech2.ded.exe")
            info = result["runs"][mode] = {"engine_sha256": sha256_file(exe)}
            print(f"Starting {mode} ({len(maps)} maps)", flush=True)
            log = run_engine(home, args.engine.resolve(), exe, mode, maps, args.skill, info)
            info["maps"] = check_log(log, stage, mode, maps, args.skill)
            print(f"{mode}: {len(maps)} passed", flush=True)
        result["passed"] = True
    except Exception as exc:
        result["error"] = str(exc)
        raise
    finally:
        (home / "report.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
