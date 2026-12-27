#!/usr/bin/env python3
"""Launch the extracted ZaeREo mod in a verified, windowed fnTech2 client."""

from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
import uuid


def window_styles(pid: int) -> list[int]:
    user = ctypes.WinDLL("user32", use_last_error=True)
    result = []
    callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user.IsWindowVisible.argtypes = [wintypes.HWND]
    user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]

    @callback
    def collect(hwnd, unused):
        owner = wintypes.DWORD()
        user.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and user.IsWindowVisible(hwnd):
            result.append(user.GetWindowLongW(hwnd, -16) & 0xffffffff)
        return True

    if not user.EnumWindows(collect, 0):
        raise ctypes.WinError(ctypes.get_last_error())
    return result


def windowed(style: int) -> bool:
    return not (style & 0x80000000) and (style & 0x00c00000) == 0x00c00000


def require_idle(exe: Path) -> None:
    # One process watcher for the whole interval. Never close a user's session.
    if exe.name.lower() not in ("fntech2.exe", "fntech2.ded.exe"):
        raise ValueError("Unexpected fnTech2 executable")
    subprocess.run([
        "powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
        "$clock = [Diagnostics.Stopwatch]::StartNew()\n"
        "do {\n"
        f"  if (Get-Process -Name '{exe.stem}' -ErrorAction SilentlyContinue) "
        "{ throw 'Another fnTech2 process is already running' }\n"
        "  Start-Sleep -Milliseconds 60\n"
        "} while ($clock.Elapsed.TotalSeconds -lt 3)"
    ], check=True, timeout=45)


def start_client(home: Path, engine: Path, exe: Path, script: str, report: dict, *,
                 verify: bool, timeout: int | None) -> str:
    """Run only the instance we launch. Never send OS input or change focus."""
    if not (engine / "baseq2").is_dir() or not exe.is_file():
        raise FileNotFoundError("Check the Rerelease data root and fnTech2 x64 binary directory.")
    if home.is_relative_to(engine) or home.is_relative_to(exe.parent):
        raise ValueError("Extract the ZIP to a separate writable folder outside both game installations.")
    # fnTech2 indexes files at startup. Register a harmless fallback first.
    # This is the private home, never the original baseq2 game-data directory.
    base = home / "baseq2"
    if base.resolve() != base or (base / "pak0.pak").exists():
        raise ValueError("The mod's private home cannot point to an existing base game.")
    base.mkdir(exist_ok=True)
    cfg = base / f"probe_{uuid.uuid4().hex}.cfg"
    cfg.write_text("echo WINDOW_NOT_VERIFIED\nquit\n", encoding="ascii")
    pending = cfg.with_suffix(".tmp")
    args = [str(exe), "+set", "com_gameProfile", "q2re", "+set", "basedir", str(engine),
            "+set", "homedir", str(home), "+set", "libdir", str(home),
            "+set", "vid_fullscreen", "0", "+set", "v_windowmode", "0",
            "+set", "vid_geometry", "1280x720", "+set", "sv_fps", "40",
            "+set", "net_ip", "127.0.0.1", "+set", "net_ip6", "::1",
            "+set", "net_enable_ipv6", "0", "+set", "public", "0"]
    if verify:
        args += ["+set", "developer", "1", "+set", "logfile", "2",
                 "+set", "in_mouse", "0", "+set", "s_enable", "0",
                 "+set", "r_screenshot_async", "0", "+set", "cl_maxfps", "50"]
    args += ["+wait", "360", "+exec", cfg.name]
    out = home / ("sp.log" if verify else "play-fntech2.log")
    try:
        require_idle(exe)
        start = time.monotonic()
        with out.open("xb" if verify else "wb") as console:
            proc = subprocess.Popen(args, cwd=home, stdout=console, stderr=subprocess.STDOUT)
            report["pid"] = proc.pid
            try:
                while proc.poll() is None:
                    styles = window_styles(proc.pid)
                    if any(not windowed(s) for s in styles):
                        proc.kill()
                        report["unsafe_window"] = list(map(hex, styles))
                        raise RuntimeError("Non-windowed fnTech2 window. Stopped the launched process.")
                    if styles and "window" not in report:
                        report["window"] = list(map(hex, styles))
                        pending.write_text(script, encoding="ascii")
                        pending.replace(cfg)
                    if timeout and time.monotonic() - start > timeout:
                        raise TimeoutError("fnTech2 client timed out")
                    time.sleep(0.04)
            finally:
                if proc.poll() is None:
                    proc.kill()
                report["exit"] = proc.wait()
        if proc.returncode or "window" not in report:
            raise RuntimeError(f"fnTech2 failed to start. See {out}")
        return out.read_text(encoding="utf-8", errors="replace")
    finally:
        cfg.unlink(missing_ok=True)
        pending.unlink(missing_ok=True)


def campaign_script(skill: int, skip_intro: bool, verify: bool) -> str:
    lines = ["echo ZAEREO_VERIFIED", "set vid_fullscreen 0", "set v_windowmode 0",
             "set game zaereo", "wait 30", f"set skill {skill}", "set sv_fps 40",
             "set deathmatch 0", "set coop 0", "set maxclients 1"]
    if verify:
        # Cinematics can replace the pending command buffer. Trigger on the
        # first gameplay frame, independent of video length or decoder speed.
        lines += ['set cl_beginmapcmd "wait 135; sv_fps; status; screenshotpng zaero_start; wait 15; quit"']
    if skip_intro:
        lines += ['set g_start_items ""', "map zbase1"]
    else:
        lines += ["set sv_cinematics 1", "exec zaerostart.cfg"]
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin-dir", default=os.getenv("FNTECH2_BIN"), help="Directory containing fntech2.exe")
    parser.add_argument("--engine", default=os.getenv("Q2RERELEASE_ENGINE_ROOT"),
                        help="Read-only Rerelease data directory containing baseq2")
    parser.add_argument("--skill", type=int, choices=range(4), default=1)
    parser.add_argument("--skip-intro", action="store_true", help="Start directly in Outer Perimeter")
    parser.add_argument("--verify", action="store_true", help="Check startup and quit in a fresh extraction")
    args = parser.parse_args()
    stage = Path(__file__).resolve().parent
    if stage.name != "zaereo" or any(not (stage / path).is_file()
                                     for path in ("pak0.pak", "pak1.pak", "game_x64.dll", "mapdb.json")):
        parser.error("Run this file inside the extracted zaereo folder with both PAKs installed.")
    if args.verify and (stage / "save").exists():
        parser.error("Run --verify on a new copy with no existing saves.")
    exe = Path(args.bin_dir) / "fntech2.exe" if args.bin_dir else shutil.which("fntech2.exe")
    if not exe or not args.engine:
        parser.error("Supply --bin-dir and --engine or set FNTECH2_BIN and Q2RERELEASE_ENGINE_ROOT.")
    report = {"passed": False}
    try:
        script = campaign_script(args.skill, args.skip_intro, args.verify)
        log = start_client(stage.parent, Path(args.engine).resolve(), Path(exe).resolve(),
                           script, report, verify=args.verify, timeout=420 if args.verify else None)
        if args.verify:
            maps = ["zbase1"] if args.skip_intro else ["elogo.cin", "intro.cin", "zlogo.cin", "zbase1"]
            if ([line.split()[-1] for line in log.splitlines() if line.startswith("SpawnServer: ")] != maps
                    or "invalid worldspawn" in log or "Current map: zbase1" not in log
                    or "Going from cs_primed to cs_spawned" not in log):
                raise RuntimeError("Campaign startup failed. Check sp.log in the extraction folder.")
            report["maps"] = maps
        report["passed"] = True
    finally:
        (stage.parent / "fntech2-window.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
