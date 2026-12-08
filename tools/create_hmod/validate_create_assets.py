#!/usr/bin/env python3
"""Validate Create's blockstate -> model -> texture graph without extracting its jar.

Usage: validate_create_assets.py <create.jar> [generated-content-dir]

Files in generated-content-dir/assets override files from the jar, matching Horizon's
content overlay. Minecraft references are external and reported, not treated as missing.
Flywheel/custom partial model references are classified separately so they cannot hide a
missing ordinary Create JSON model or texture.
"""
from __future__ import annotations

import json
import pathlib
import re
import sys
import zipfile
from collections import Counter, deque

NS = "create"
ASSET = f"assets/{NS}/"
JSON_REF = re.compile(r"^[a-z0-9_.-]+:[a-z0-9_./-]+$")
CUSTOM_EXTS = (".obj", ".bbmodel")
CUSTOM_LOADERS = ("obj", "fabric:model", "neoforge:obj", "forge:obj")


def load_json(raw: bytes, name: str):
    text = raw.decode("utf-8-sig")
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{name}: invalid JSON: {exc}") from exc


def resource(value: str, folder: str, ext: str) -> tuple[str, str]:
    """Return namespace and assets path for a resource location."""
    if ":" in value:
        namespace, path = value.split(":", 1)
    else:
        namespace, path = "minecraft", value
    return namespace, f"assets/{namespace}/{folder}/{path}{ext}"


def model_refs(spec) -> list[str]:
    out = []
    for value in (spec.get("variants") or {}).values():
        choices = value if isinstance(value, list) else [value]
        for choice in choices:
            if isinstance(choice, dict) and isinstance(choice.get("model"), str):
                out.append(choice["model"])
    for part in spec.get("multipart") or []:
        if not isinstance(part, dict):
            continue
        apply = part.get("apply")
        choices = apply if isinstance(apply, list) else [apply]
        for choice in choices:
            if isinstance(choice, dict) and isinstance(choice.get("model"), str):
                out.append(choice["model"])
    return out


def texture_refs(spec) -> list[str]:
    out = []
    textures = spec.get("textures") or {}
    if isinstance(textures, dict):
        for value in textures.values():
            if isinstance(value, str) and not value.startswith("#"):
                out.append(value)
    return out


def custom_refs(node) -> list[str]:
    out = []
    if isinstance(node, dict):
        for key, value in node.items():
            if isinstance(value, str):
                low = value.lower()
                if low.startswith("flywheel:"):
                    out.append(value)
                elif key == "loader" and "flywheel" in low:
                    out.append(f"loader:{value}")
                elif key in ("model", "location", "resource", "source") and (
                    value.endswith(CUSTOM_EXTS) or any(loader in low for loader in CUSTOM_LOADERS)
                ):
                    out.append(value)
            out.extend(custom_refs(value))
    elif isinstance(node, list):
        for value in node:
            out.extend(custom_refs(value))
    return out


def main(jar_path: str, overlay_path: str | None = None) -> int:
    jar = zipfile.ZipFile(jar_path)
    jar_names = set(jar.namelist())
    overlay = pathlib.Path(overlay_path) if overlay_path else None

    def overlay_file(name: str) -> pathlib.Path | None:
        if not overlay or not name.startswith("assets/"):
            return None
        candidate = overlay / name
        return candidate if candidate.is_file() else None

    def exists(name: str) -> bool:
        return overlay_file(name) is not None or name in jar_names

    def read(name: str) -> bytes:
        local = overlay_file(name)
        return local.read_bytes() if local else jar.read(name)

    # Overlay blockstates replace jar entries, and generated-only entries are included.
    blockstates = {n for n in jar_names if re.fullmatch(r"assets/create/blockstates/.+\.json", n)}
    if overlay:
        root = overlay / "assets/create/blockstates"
        if root.is_dir():
            blockstates.update(str(p.relative_to(overlay)).replace("\\", "/") for p in root.rglob("*.json"))

    errors: list[str] = []
    external = Counter()
    custom = set()
    reached_models = set()
    queue = deque()

    for state_path in sorted(blockstates):
        try:
            spec = load_json(read(state_path), state_path)
        except Exception as exc:
            errors.append(str(exc))
            continue
        custom.update(custom_refs(spec))
        for ref in model_refs(spec):
            namespace, path = resource(ref, "models", ".json")
            if namespace == NS:
                queue.append((ref, path, state_path))
            else:
                external[f"model:{namespace}"] += 1

    while queue:
        ref, path, owner = queue.popleft()
        if path in reached_models:
            continue
        reached_models.add(path)
        if not exists(path):
            # A direct custom extension is not a JSON model and is deliberately classified.
            if ref.endswith(CUSTOM_EXTS):
                custom.add(ref)
            else:
                errors.append(f"missing model {ref} ({path}), referenced by {owner}")
            continue
        try:
            spec = load_json(read(path), path)
        except Exception as exc:
            errors.append(str(exc))
            continue
        custom.update(custom_refs(spec))
        parent = spec.get("parent")
        if isinstance(parent, str) and parent not in ("builtin/entity", "builtin/generated"):
            namespace, parent_path = resource(parent, "models", ".json")
            if namespace == NS:
                queue.append((parent, parent_path, path))
            else:
                external[f"model:{namespace}"] += 1
        for tex in texture_refs(spec):
            namespace, tex_path = resource(tex, "textures", ".png")
            if namespace == NS:
                if not exists(tex_path):
                    errors.append(f"missing texture {tex} ({tex_path}), referenced by {path}")
            else:
                external[f"texture:{namespace}"] += 1

    # Every Create .png.mcmeta must have its PNG. Other .mcmeta files (pack metadata) are parsed too.
    mcmetas = sorted(n for n in jar_names if n.startswith(ASSET) and n.endswith(".mcmeta"))
    for name in mcmetas:
        try:
            load_json(read(name), name)
        except Exception as exc:
            errors.append(str(exc))
        if name.endswith(".png.mcmeta") and not exists(name[:-7]):
            errors.append(f"orphan animation metadata {name}: missing {name[:-7]}")

    # Explicitly report Flywheel markers in asset JSON, but do not treat them as ordinary JSON refs.
    flywheel_markers = []
    for name in sorted(n for n in jar_names if n.startswith(ASSET) and n.endswith(".json") and "/lang/" not in n):
        try:
            raw = read(name)
        except KeyError:
            continue
        if b"\"flywheel:" in raw.lower():
            flywheel_markers.append(name)

    report = {
        "blockstates": len(blockstates),
        "reachable_create_models": len(reached_models),
        "create_mcmeta": len(mcmetas),
        "external_references": dict(sorted(external.items())),
        "custom_or_flywheel_partials": sorted(custom),
        "json_files_with_flywheel_markers": flywheel_markers,
        "errors": len(errors),
    }
    print(json.dumps(report, indent=2, ensure_ascii=False))
    if errors:
        print("\nAsset validation failed:", file=sys.stderr)
        for error in errors:
            print(f"- {error}", file=sys.stderr)
        return 1
    print("Create asset graph is complete: no missing create: model, texture or .mcmeta dependency.")
    return 0


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        raise SystemExit("usage: validate_create_assets.py <create.jar> [generated-content-dir]")
    raise SystemExit(main(sys.argv[1], sys.argv[2] if len(sys.argv) == 3 else None))
