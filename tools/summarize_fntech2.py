#!/usr/bin/env python3
"""Normalize four difficulty runs and optional cinematic checks for the map ledger."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from prepare_content import ROOT
from play_fntech2 import windowed
from run_fntech2 import SCENES, check_log, check_scene


def check_window(run: dict) -> None:
    styles = run.get("window")
    if (not styles or run.get("unsafe_window") or run.get("exit") != 0
            or not all(windowed(int(style, 16)) for style in styles)):
        raise ValueError("Missing or unsafe client window evidence")


def summarize_scenes(directories: list[Path], archive: dict, client: str) -> dict:
    scenes = {}
    package = None
    for directory in directories:
        home = directory.resolve()
        report = json.loads((home / "report.json").read_text(encoding="utf-8"))
        if not report["passed"] or report["profile"] != "q2re" or len(report["runs"]) != 1:
            raise ValueError("Expected a single passing scene check")
        name, run = next(iter(report["runs"].items()))
        if name not in SCENES or name in scenes:
            raise ValueError(f"Unexpected or repeated scene {name}")
        check_window(run)
        package = package or report["package"]
        if (report["package"] != package or run["engine_sha256"] != client
                or any(package[k] != archive[k] for k in ("dll_sha256", "commit", "dirty"))):
            raise ValueError("Scene checks must share an archive, client and game build")
        log = (home / "sp.log").read_text(encoding="utf-8", errors="replace")
        case = check_scene(log, home / "zaereo", name)
        if any(run.get(key) != value for key, value in case.items()):
            raise ValueError(f"{name}: report differs from log or screenshot")
        scenes[name] = case
    if set(scenes) != set(SCENES):
        raise ValueError("Supply intro, direct and outro checks")
    return {"tested_archive_sha256": package["sha256"], "runs": scenes}


def summarize(directories: list[Path], scenes: list[Path] | None = None) -> dict:
    reports = {}
    for path in directories:
        report = json.loads((path / "report.json").read_text(encoding="utf-8"))
        if not report["passed"] or report["profile"] != "q2re" or report["skill"] in reports:
            raise ValueError("Expected one passing q2re run per skill")
        reports[report["skill"]] = (path.resolve(), report)
    if set(reports) != set(range(4)):
        raise ValueError("Supply one run for each of skills 0 to 3")
    reference = reports[1][1]
    archive = reference["package"]
    data = json.loads((ROOT / "docs/audits/bsp-entities.json").read_text(encoding="utf-8"))
    identities = {r["map_name"]: r["entity_lump_sha256"] for r in data["maps"]}
    maps = {name: {"warnings": set()} for name in sorted(identities)}
    engines = {}
    for skill, (home, report) in sorted(reports.items()):
        if report["package"] != archive:
            raise ValueError("All runs must use the same package")
        expected = {"sp": 14}
        if skill == 1:
            expected.update(coop=14, dm=20, bots=6)
        if set(report["runs"]) != set(expected):
            raise ValueError("Run the full arena package on skill 1 and single player on the other skills")
        for mode, run in report["runs"].items():
            if run["exit"] or len(run["maps"]) != expected[mode]:
                raise ValueError(f"Incomplete {mode} run at skill {skill}")
            binary = "client" if mode == "sp" else "dedicated"
            if mode == "sp":
                check_window(run)
            if engines.setdefault(binary, run["engine_sha256"]) != run["engine_sha256"]:
                raise ValueError(f"fnTech2 {binary} changed between runs")
            log = (home / f"{mode}.log").read_text(encoding="utf-8", errors="replace")
            cases = check_log(log, home / "zaereo", mode, list(run["maps"]), skill)
            if cases != run["maps"]:
                raise ValueError(f"{mode}: report differs from log and saves")
            for name, case in cases.items():
                if identities[name] != case["entity_sha256"]:
                    raise ValueError(f"Unexpected entity data on {name}")
                row = maps[name]
                row["warnings"].update(case["warnings"])
                if mode == "sp":
                    row.setdefault("save_entity_counts_by_skill", []).append(case["entities"])
                elif mode == "bots":
                    row["bots_joined_with_nav3"] = case["bots"]
                else:
                    row[mode + "_server_loaded"] = True
    for name, row in maps.items():
        if name.startswith("zdm"):
            if row.get("bots_joined_with_nav3") != 2:
                raise ValueError(f"Missing arena check on {name}")
        elif len(row.get("save_entity_counts_by_skill", [])) != 4 or not row.get("coop_server_loaded"):
            raise ValueError(f"Missing campaign map {name}")
        row["warnings"] = sorted(row["warnings"])
    result = {
        "source_commit": archive["commit"],
        "schema_version": 1, "profile": "q2re", "api": 2023, "sv_fps": 40,
        "scope": "Single-player entry and reload, dedicated server loads and arena bot entry.",
        "engine_sha256": engines, "game_dll_sha256": archive["dll_sha256"],
        "tested_archive_sha256": archive["sha256"], "working_tree_dirty": archive["dirty"],
        "maps": maps,
    }
    if scenes is not None:
        result["scenes"] = summarize_scenes(scenes, archive, engines["client"])
        result["scope"] += " Direct startup and cinematic handoffs were tested separately."
    result["scope"] += " Campaign completion remains unverified."
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reports", type=Path, nargs=4)
    parser.add_argument("--scenes", type=Path, nargs=3, help="Run directories for intro, direct and outro")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    args.output.write_text(json.dumps(summarize(args.reports, args.scenes), indent=2, sort_keys=True) + "\n",
                           encoding="utf-8", newline="\n")
