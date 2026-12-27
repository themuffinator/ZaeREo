#!/usr/bin/env python3
"""Normalize four fnTech2 package runs for the public map ledger."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from prepare_content import ROOT
from run_fntech2 import check_log


def summarize(directories: list[Path]) -> dict:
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
    return {
        "schema_version": 1, "profile": "q2re", "api": 2023, "sv_fps": 40,
        "scope": "Single-player entry and reload, dedicated server loads and arena bot entry only",
        "engine_sha256": engines, "game_dll_sha256": archive["dll_sha256"],
        "tested_archive_sha256": archive["sha256"], "working_tree_dirty": archive["dirty"],
        "maps": maps,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reports", type=Path, nargs=4)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    args.output.write_text(json.dumps(summarize(args.reports), indent=2, sort_keys=True) + "\n",
                           encoding="utf-8", newline="\n")
