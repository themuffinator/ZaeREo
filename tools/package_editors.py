#!/usr/bin/env python3
"""Build the three independent editor add-ons and the level design ZIP."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
import tempfile
import xml.etree.ElementTree as ET

from generate_editor_defs import DEFAULT_SCHEMA, ROOT, load_schema, render_fgd
from make_release_zip import build_release_zip

EDITORS = ("netradiant-custom", "trenchbroom", "viberadiant")
EDITOR = ROOT / "editor"


def put(root: Path, name: str, text: str) -> None:
    target = root / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text.replace("\r\n", "\n"), encoding="utf-8", newline="\n")


def read(name: str) -> str:
    return (EDITOR / name).read_text(encoding="utf-8")


# Source-owned Quake II definitions keep the three add-ons independent of
# any particular editor installation. Preserve flag positions, including gaps.
QUAKED = re.compile(
    r"/\*QUAKED\s+(\w+) +\(([\d. -]+)\)\s*(?:\?|(\([\d. -]+\)\s*\([\d. -]+\)))([^\n]*)"
)


def base_fgd() -> str:
    audit = json.loads((ROOT / "docs/audits/bsp-entities.json").read_text(encoding="utf-8"))
    known = set(audit["rerelease_registry"]["all_classnames"])
    keys = audit["global"]["classname_key_counts"]
    definitions = {}
    for source in sorted((ROOT / "src").rglob("*.cpp")):
        for name, color, box, flags in QUAKED.findall(source.read_text(encoding="utf-8", errors="replace")):
            if name not in known:
                continue
            rgb = " ".join(str(round(float(v) * 255)) for v in color.split())
            bounds = " ".join(re.findall(r"-?[\d.]+", box))
            kind = f"@PointClass size({bounds})" if box else "@SolidClass"
            title = name.replace("_", " ").capitalize()
            lines = [f'{kind} color({rgb}) = {name} : "{title}"', "["]
            for key in sorted(set(keys.get(name, {})) - {"classname", "origin", "model", "spawnflags"}):
                if key == "targetname":
                    field = "target_source"
                elif key in {"target", "killtarget", "pathtarget", "deathtarget", "combattarget", "mirrortarget"}:
                    field = "target_destination"
                elif key in {"count", "dmg", "health", "sounds", "style", "spawnflags2"}:
                    field = "integer"
                elif key in {"angles", "mins", "maxs", "skyaxis"}:
                    field = "vector"
                else:
                    field = "string"
                lines.append(f'    {key}({field}) : "{key}"')
            options = []
            for bit, label in enumerate(flags.split()):
                if label.lower() in ("-", "x") or label.lower().startswith("reserved"):
                    continue
                options.append(f'        {1 << bit} : "{label}" : 0')
            if options:
                lines.extend(["    spawnflags(flags) =", "    [", *options, "    ]"])
            elif "spawnflags" in keys.get(name, {}):
                lines.append('    spawnflags(integer) : "Spawn flags"')
            definitions[name] = "\n".join([*lines, "]", ""])
    custom = {e.classname for e in load_schema(DEFAULT_SCHEMA)}
    missing = set(keys) - definitions.keys() - custom
    if missing or custom.intersection(definitions):
        raise ValueError(f"Check base and Zaero class coverage. Missing {sorted(missing)}")
    header = "// Quake II Rerelease (GPL-2.0), derived from src QUAKED annotations and the Zaero BSP key audit.\n"
    return header + "\n".join(definitions[name] for name in sorted(definitions))


def package(output: Path) -> str:
    stock = base_fgd()
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)
        kit = work / "leveldesign"
        put(kit, "README.md", read("README.md"))
        for editor in EDITORS:
            stage = work / editor
            put(stage, "README.md", read(f"{editor}/README.md"))
            put(stage, "LICENSE.txt", (ROOT / "LICENSE").read_text(encoding="utf-8"))
            fgd = read(f"{editor}/ZaeREo.fgd")
            if fgd != render_fgd(load_schema(DEFAULT_SCHEMA)):
                raise ValueError(f"{editor} definitions are stale. Run tools/generate_editor_defs.py.")
            if editor == "trenchbroom":
                config = read(f"{editor}/GameConfig.cfg")
                if json.loads(config)["entities"]["definitions"] != ["ZaeREo.fgd"]:
                    raise ValueError("Incorrect TrenchBroom definitions")
                put(stage, "games/ZaeREo/GameConfig.cfg", config)
                put(stage, "games/ZaeREo/ZaeREo.fgd", stock + "\n" + fgd)
            else:
                descriptor = read(f"{editor}/zaereo.game")
                root = ET.fromstring(descriptor)
                if root.get("knowngame", root.get("knownMods")) != "zaereo":
                    raise ValueError(f"Incorrect {editor} mod directory")
                put(stage, "gamepacks/games/zaereo.game", descriptor)
                put(stage, "gamepacks/zaereo.game/baseq2/Quake2.fgd", stock)
                put(stage, "gamepacks/zaereo.game/zaereo/ZaeREo.fgd", fgd)
            build_release_zip(stage, kit / f"zaereo-{editor}.zip")
        return build_release_zip(kit, output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "dist/zaereo-leveldesign.zip")
    args = parser.parse_args()
    print(f"{package(args.output)}  {args.output.name}")
