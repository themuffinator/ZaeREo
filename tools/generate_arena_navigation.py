#!/usr/bin/env python3
"""Regenerate the optional Zaero arena overlay with a local REBLIVION generator."""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "content/arena-navigation"
ARENAS = tuple(f"zdm{i}" for i in range(1, 7))

# Coordinates are the center of the ladder brush, the floor below it and
# the direction from the player to the wall. Both landings are checked below.
LADDERS = {"zdm2": (-192, 763.5, -384, 1), "zdm5": (-2112, 3332.5, -512, -1)}


def connect_ladder(nav, graph, world, x, y, floor, direction):
    if not any(
        lo[0] <= x <= hi[0] and lo[1] <= y <= hi[1] and lo[2] == floor and hi[2] >= -256
        for lo, hi, _planes in world.ladder_boxes
    ):
        raise ValueError("Missing authored ladder")
    bottom = (x, y - 26.5 * direction, floor + 0.53125)
    landing = (x, y + 32.5 * direction, -255.46875)
    # Both brushes have a four-unit cap at the lip.
    crest = (x, bottom[1], landing[2] + 4)
    exit_point = (x, landing[1], crest[2])

    def clear(a, b):
        start = (*a[:2], a[2] + 24)
        end = (*b[:2], b[2] + 24)
        trace = world.box_trace(start, end, mins=nav.PLAYER_MINS, maxs=nav.PLAYER_MAXS_STAND,
                                mask=nav.MASK_PLAYERSOLID, include_static_models=True)
        return not trace.startsolid and trace.fraction == 1

    for point in (bottom, landing):
        ground = world.drop_player_to_floor(*point[:2], point[2] + 64, max_drop=72, allow_crouch=False)
        if ground is None or abs(ground[0] + 0.5 - point[2]) > 0.1:
            raise ValueError("No standing room at ladder")
    if not clear(bottom, crest) or not clear(crest, exit_point):
        raise ValueError("Blocked ladder")

    def approach(point):
        candidates = sorted((math.dist(n.origin, point), i) for i, n in enumerate(graph.nodes))
        for distance, i in candidates:
            if distance > 64:
                break
            if abs(graph.nodes[i].origin[2] - point[2]) < 8 and clear(graph.nodes[i].origin, point):
                if sum(link.src == i for link in graph.links) < 12:
                    return i
        raise ValueError("No valid approach to ladder")

    entry_node, exit_node = approach(bottom), approach(exit_point)
    base = graph.add_node(bottom, nav.NF_LADDER, radius=4)
    top = graph.add_node(landing, radius=16)
    for a, b in ((entry_node, base), (top, exit_node)):
        graph.add_link(nav.NavLink(a, b))
        graph.add_link(nav.NavLink(b, a))
    start = (nav.NAV3_NO_FUNNEL,) * 3
    graph.add_link(nav.NavLink(base, top, nav.LT_LADDER,
                               traversal=(start, bottom, landing, (0, direction, 0))))
    graph.add_link(nav.NavLink(top, base, nav.LT_WALK_OFF_LEDGE,
                               traversal=(start, landing, bottom, (0, 0, 0))))


def generate(nav, name: str) -> bytes:
    path = ROOT / "content/zaero/maps" / f"{name}.bsp"
    graph, _report = nav.generate_nav_for_bsp(path)
    if name in LADDERS:
        connect_ladder(nav, graph, nav.Q2BSPWorld(path), *LADDERS[name])
    return graph.to_bytes()


def load_generator(script: Path):
    spec = importlib.util.spec_from_file_location("reblivion_navigation", script)
    nav = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = nav
    spec.loader.exec_module(nav)

    class ArenaWorld(nav.Q2BSPWorld):
        def __init__(self, path):
            super().__init__(path)
            # SP_func_plat computes travel from brush size minus lip when
            # the mapper wrote height 0 (zdm2 *1). Omission asks for that default.
            for ent in self.entities:
                if ent.get("classname") == "func_plat" and not float(ent.get("height", 0)):
                    ent.pop("height", None)
                    if not float(ent.get("lip", 0)):
                        ent.pop("lip", None)

    nav.Q2BSPWorld = ArenaWorld
    return nav


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--generator", type=Path, required=True, help="Trusted generate_q2re_nav.py")
    args = parser.parse_args()
    nav = load_generator(args.generator)
    maps = {}
    OUTPUT.mkdir(parents=True, exist_ok=True)
    for name in ARENAS:
        data = generate(nav, name)
        (OUTPUT / f"{name}.nav").write_bytes(data)
        maps[name] = {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
        print(f"{name}: {len(data)} bytes", flush=True)
    (OUTPUT / "manifest.json").write_text(json.dumps(maps, indent=2) + "\n",
                                         encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
