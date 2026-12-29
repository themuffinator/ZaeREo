#!/usr/bin/env python3
"""Check the optional NAV3 overlay and prepare it for a local asset-full build."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import struct

from audit_common import parse_bsp_entity_lump

ROOT = Path(__file__).resolve().parents[1]
OVERLAY = ROOT / "content/arena-navigation"
ARENAS = tuple(f"zdm{i}" for i in range(1, 7))


def inspect_graph(raw: bytes, starts: list[tuple[float, ...]]) -> dict[str, int]:
    if len(raw) < 28:
        raise ValueError("Truncated NAV3 header")
    magic, version, nodes, links, paths, heuristic = struct.unpack_from("<4siiiif", raw)
    if magic != b"NAV3" or version != 6 or not 0 < heuristic <= 1:
        raise ValueError("Invalid NAV3 version or heuristic")
    if not (0 < nodes <= links <= 65535 and 0 <= paths <= links):
        raise ValueError("Invalid NAV3 counts")
    offset = 24

    def read(fmt: str, count: int) -> list[tuple]:
        nonlocal offset
        record = struct.Struct("<" + fmt)
        end = offset + count * record.size
        if end > len(raw):
            raise ValueError("Truncated NAV3 data")
        entries = list(record.iter_unpack(raw[offset:end]))
        offset = end
        return entries

    ranges = read("HHHH", nodes)
    positions = read("3f", nodes)
    edges = read("HBBH", links)
    traversals = read("12f", paths)
    conditions = read("HI6f", read("I", 1)[0][0])
    if offset != len(raw) or not all(math.isfinite(v) for row in positions + traversals + conditions for v in row):
        raise ValueError("Unexpected trailing bytes or non-finite coordinates")
    for index, model, *box in conditions:
        if index >= links or not model or any(lo > hi for lo, hi in zip(box, box[3:])):
            raise ValueError("Invalid dynamic NAV3 link")

    graph: list[list[int]] = []
    cursor = 0
    for source, (_, count, first, radius) in enumerate(ranges):
        if first != cursor or not 0 < count <= 12 or not radius or first + count > links:
            raise ValueError("Invalid NAV3 node range")
        graph.append([])
        cursor += count
        for dest, kind, teams, path in edges[first:cursor]:
            if dest >= nodes or dest == source or kind > 13 or teams != 3:
                raise ValueError("Invalid NAV3 link")
            if path != 65535 and path >= paths:
                raise ValueError("Invalid NAV3 traversal")
            graph[source].append(dest)
    if cursor != links or not starts:
        raise ValueError("Unclaimed links or missing deathmatch starts")

    # Require a substantial common area reachable by following directed links
    # from every spawn, including one-way drops and lifts.
    common = set(range(nodes))
    for start in starts:
        candidates = [(math.dist(p, start), i) for i, p in enumerate(positions)
                      if abs(p[2] - start[2]) <= 96]
        if not candidates or min(candidates)[0] > 128:
            raise ValueError(f"No waypoint near start {start}")
        stack = [min(candidates)[1]]
        seen = set(stack)
        while stack:
            for dest in graph[stack.pop()]:
                if dest not in seen:
                    seen.add(dest)
                    stack.append(dest)
        common.intersection_update(seen)
    if len(common) < nodes / 3:
        raise ValueError(f"Only {len(common)} of {nodes} nodes reachable from every start")
    return dict(nodes=nodes, links=links, traversals=paths, starts=len(starts), shared=len(common))


def validate(content: Path) -> dict[str, dict[str, int]]:
    expected = json.loads((OVERLAY / "manifest.json").read_text(encoding="utf-8"))
    if set(expected) != set(ARENAS):
        raise ValueError("Unexpected navigation map selection")
    results = {}
    for name in ARENAS:
        data = (OVERLAY / f"{name}.nav").read_bytes()
        if {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()} != expected[name]:
            raise ValueError(f"{name}: navigation identity mismatch. Check content/arena-navigation against manifest.json.")
        bsp = parse_bsp_entity_lump((content / "maps" / f"{name}.bsp").read_bytes())
        starts = [tuple(map(float, ent["origin"].split())) for ent in map(dict, bsp.entities)
                  if ent["classname"] == "info_player_deathmatch"]
        results[name] = inspect_graph(data, starts)
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--content", type=Path, default=ROOT / "content/zaero")
    parser.add_argument("--stage", type=Path, help="Generated project work directory")
    args = parser.parse_args()
    results = validate(args.content)
    if args.stage:
        project = args.stage.resolve()
        if not any(project.is_relative_to(ROOT / parent) for parent in (".install", "dist")):
            parser.error("The generated overlay must stay under dist or .install.")
        database = project / "mapdb.json"
        doc = json.loads(database.read_text(encoding="utf-8"))
        dest = project / "bots/navigation"
        dest.mkdir(parents=True, exist_ok=True)
        for entry in doc["maps"]:
            if entry["bsp"] in results:
                entry["bot"] = True
                name = entry["bsp"] + ".nav"
                with (dest / name).open("xb") as stream:
                    stream.write((OVERLAY / name).read_bytes())
        database.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(results, sort_keys=True))


if __name__ == "__main__":
    main()
