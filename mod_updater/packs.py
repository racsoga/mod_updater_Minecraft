"""Resource packs y shaders (hito 9 del plan v4).

Viven junto a `mods`, en la carpeta de la partida: `resourcepacks/` y `shaderpacks/`. Son `.zip` y
se identifican igual que los mods (huella de CurseForge y sha1 de Modrinth). Lo que cambia es cómo
se piden sus versiones, porque no tienen cargador de mods:

- CurseForge: clase propia (`classId` 12 y 6552, comprobados con
  `GET /v1/categories?gameId=432&classesOnly=true`) y sin `modLoaderType`.
- Modrinth: `project_type` `resourcepack` / `shader`; como "loaders" usan `minecraft` (resource
  packs) o el programa que carga el shader (`iris`, `optifine`...).

Para no tocar toda la cadena (resolver, dependencias, descargas), cada tipo tiene un "cargador"
propio (`resourcepack`, `shader`) que los clientes de CurseForge y Modrinth traducen.
"""

from __future__ import annotations

from pathlib import Path

MODS = "mods"
RESOURCEPACKS = "resourcepacks"
SHADERPACKS = "shaderpacks"
KINDS = (MODS, RESOURCEPACKS, SHADERPACKS)  # también son los nombres de las carpetas

LOADER = {RESOURCEPACKS: "resourcepack", SHADERPACKS: "shader"}  # "cargador" de cada tipo de pack
CF_CLASS = {"resourcepack": 12, "shader": 6552}  # el resto (mods): 6
MR_TYPE = {"resourcepack": "resourcepack", "shader": "shader"}
MR_LOADERS = {"resourcepack": ["minecraft"], "shader": ["iris", "optifine", "canvas", "vanilla"]}

# Mods que cargan shaders (modId). Sin uno de ellos, los shaders no hacen nada.
SHADER_LOADER_IDS = {"iris": "Iris", "oculus": "Oculus", "optifine": "OptiFine"}


def is_pack(loader: str | None) -> bool:
    return loader in CF_CLASS


def is_pack_file(name: str) -> bool:
    """Un pack es un `.zip`. Los `.zip.txt` que deja Iris (ajustes de cada shader) y las carpetas
    sueltas no cuentan."""
    return name.lower().endswith(".zip")


def unzipped(folder_path: Path, kind: str) -> int:
    """Packs sin comprimir (una carpeta con `pack.mcmeta`, o con `shaders/` en los shaders): el juego
    los carga, pero no se pueden identificar ni actualizar. Solo se cuentan, para decirlo."""
    marker = "shaders" if kind == SHADERPACKS else "pack.mcmeta"
    try:
        return sum(1 for p in Path(folder_path).iterdir() if p.is_dir() and (p / marker).exists())
    except OSError:
        return 0


def folder(mods_dir: Path, kind: str) -> Path:
    """Carpeta de un tipo: `mods` es la del perfil; las otras están a su lado."""
    return Path(mods_dir) if kind == MODS else Path(mods_dir).parent / kind


def shader_loader(mods) -> str | None:
    """Nombre del cargador de shaders instalado y activo entre `mods` (ModFile), o None."""
    for m in mods:
        if getattr(m, "disabled", False):
            continue
        for mod_id in [m.mod_id, *(m.extra_mod_ids or [])]:
            if mod_id in SHADER_LOADER_IDS:
                return SHADER_LOADER_IDS[mod_id]
    return None
