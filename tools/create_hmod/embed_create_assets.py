#!/usr/bin/env python3
"""Copia assets/create/** del jar de Create dentro de la carpeta del mod de contenido.

Uso: embed_create_assets.py <create.jar> <carpeta_mod>

Horizon no descarga assets en el dispositivo (horizon-mod.toml no tiene [assets.fetch]),
asi que el .hmod los lleva dentro. Los archivos que gen_create.py ya genero (blockstates
de shaft/cogwheel, rotores, modelo vacio) NO se pisan. Se omiten las rutas que
horizon_mods::content::check_path rechaza (mayusculas, espacios) y los assets de render
de Flywheel/shaders que Horizon no usa.
"""
import os, re, sys, zipfile

OK = re.compile(r"^[a-z0-9_.\-/]+$")
SKIP_EXT = (".vert", ".frag", ".glsl", ".vsh", ".fsh", ".md", ".donotload")
MAX_FILE = 16 << 20


def main(jar, out):
    z = zipfile.ZipFile(jar)
    copied = kept = skipped = 0
    for info in z.infolist():
        name = info.filename
        if info.is_dir() or not name.startswith("assets/create/"):
            continue
        if not OK.match(name) or name.endswith(SKIP_EXT) or "/shaders/" in name or "/flywheel/" in name:
            skipped += 1
            continue
        if info.file_size > MAX_FILE:
            raise SystemExit(f"{name}: mas de 16 MiB")
        dest = os.path.join(out, name)
        if os.path.exists(dest):
            kept += 1
            continue
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "wb") as f:
            f.write(z.read(name))
        copied += 1
    print(f"copiados={copied} conservados_generados={kept} omitidos={skipped}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
