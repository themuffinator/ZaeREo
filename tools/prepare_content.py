#!/usr/bin/env python3
"""Build the portable Zaero content tree from an audited 1.1 import."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil

from import_legacy_assets import REQUIRED_LOOSE_PATHS, excluded_reason, manifest_json
from validate_runtime import ValidationError, _directory_assets, load_manifest, validate_runtime
from zaero_material_assets import WHEEL_ICONS, generate_wheel_assets, merge_generated_assets_into_manifest

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = ROOT / "content" / "zaero"
MANIFEST = BUNDLE.with_name("zaero-asset-manifest.json")
OLD_LOG = "sound/world/ws_ftp.log"


def original_assets() -> dict[str, tuple[int, str]]:
    audit = json.loads((ROOT / "docs/audits/assets.json").read_text(encoding="utf-8"))
    return {
        entry["path"]: (entry["size"], entry["sha256"])
        for entry in audit["effective_pak_entries"] + audit["loose_runtime_files"]
        if not excluded_reason(entry["path"])
    }


def runtime_manifest(manifest: dict) -> dict:
    """Drop install-specific exclusions and the FTP log in older imports."""
    clean = dict(manifest)
    clean["excluded"] = [x for x in manifest["excluded"] if x["source"] != "loose-root"]
    clean["assets"] = [x for x in manifest["assets"] if x["path"] != OLD_LOG]
    for item in manifest["assets"]:
        if item["path"] == OLD_LOG:
            clean["excluded"].append({
                "path": OLD_LOG, "size": item["size"], "source": item["source"],
                "reason": excluded_reason(OLD_LOG),
            })
    clean["excluded"].sort(key=lambda row: (row["path"].casefold(), row["source"]))
    return clean


def wheel_files(root: Path):
    names = [f"pics/{icon}.pcx" for icon in WHEEL_ICONS]
    return generate_wheel_assets({name: (root / name).read_bytes() for name in names})


def verify(root: Path, manifest_path: Path) -> dict:
    manifest = runtime_manifest(load_manifest(manifest_path))
    source = original_assets()
    assets = {a["path"]: (a["size"], a["sha256"]) for a in manifest["assets"]}
    generated = {a["path"]: (a["size"], a["sha256"]) for a in manifest["generated_assets"]}
    if tuple(manifest["required_loose_paths"]) != REQUIRED_LOOSE_PATHS:
        raise ValidationError("Loose file selection differs from Zaero 1.1")
    if any(not (name.endswith("_glow.png") or name.startswith("pics/wheel/"))
           for name in generated) or assets != source | generated:
        raise ValidationError("Content inventory differs from the audited Zaero files and generated media")
    files = _directory_assets(root)
    files.pop(OLD_LOG, None)
    validate_runtime(files, manifest=manifest, strict=True)
    upgraded = merge_generated_assets_into_manifest(manifest, wheel_files(root), kind="wheel")
    if any(name.startswith("pics/wheel/") for name in assets) or root.resolve() == BUNDLE.resolve():
        if manifest["assets"] != upgraded["assets"]:
            raise ValidationError("Wheel files do not match their source PCX tiles")
    if MANIFEST.is_file() and upgraded["assets"] != load_manifest(MANIFEST)["assets"]:
        raise ValidationError("Content differs from the checked-in Zaero manifest")
    return upgraded


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=BUNDLE)
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    parser.add_argument("--output", type=Path, help="Copy to a new or empty content root")
    args = parser.parse_args()
    try:
        manifest = verify(args.root, args.manifest)
        if args.output:
            target = args.output
            out_manifest = target.with_name(target.name + "-asset-manifest.json")
            if out_manifest.exists() or target.is_symlink() or (target.exists() and any(target.iterdir())):
                raise ValidationError("Use an empty output and a new manifest path")
            wheels = {icon.path: icon.data for icon in wheel_files(args.root)}
            for row in manifest["assets"]:
                path = target / row["path"]
                path.parent.mkdir(parents=True, exist_ok=True)
                if row["path"] in wheels:
                    with path.open("xb") as dst:
                        dst.write(wheels[row["path"]])
                    continue
                with (args.root / row["path"]).open("rb") as src, path.open("xb") as dst:
                    shutil.copyfileobj(src, dst)
            with out_manifest.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(manifest_json(manifest))
            verify(target, out_manifest)
    except (KeyError, ValueError, OSError) as exc:
        parser.error(str(exc))
    print(f"Verified {len(manifest['assets'])} Zaero assets against the source inventory and manifest.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
