"""Escaneo de la carpeta de mods (solo lectura).

Por cada `.jar` calcula sha1, sha512 y el fingerprint CurseForge, y lee los
metadatos de `META-INF/neoforge.mods.toml` si existen. La carpeta de mods
nunca se modifica: los jar solo se abren en modo lectura.

Los hashes se guardan en una caché (fuera de la carpeta de mods) indexada por
nombre + tamaño + fecha de modificación, para no recalcular en cada ejecución.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
import re
import tomllib
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .i18n import t
from .murmur2 import curseforge_fingerprint, murmur2_chunks, normalize

CACHE_VERSION = 6  # 2: añade loader y mc_range; 3: requires y side; 4: optional; 5: incompatible y packages;
# 6: rangos de dependencias e incompatibilidades, jar-in-jar ("provides") y type por defecto "required".
# De una caché más vieja se aprovechan los hashes (lo lento) y solo se vuelven a leer los metadatos.
HASH_KEYS = ("sha1", "sha512", "cf_fingerprint")

# Dependencias que no son mods (el juego, el cargador, Java): no cuentan como "requeridas".
_PLATFORM_IDS = {"minecraft", "neoforge", "forge", "java", "fabricloader", "fabric", "quilt_loader"}


@dataclass
class ModFile:
    path: Path
    file_name: str
    size: int
    sha1: str
    sha512: str
    cf_fingerprint: int
    mod_id: str | None = None
    mod_name: str | None = None
    version: str | None = None
    extra_mod_ids: list[str] = field(default_factory=list)
    loader: str | None = None
    mc_range: str | None = None
    requires: list[str] = field(default_factory=list)  # modIds obligatorios según el propio jar
    optional: list[str] = field(default_factory=list)  # modIds que usa si están (opcionales)
    incompatible: list[str] = field(default_factory=list)  # modIds que declara incompatibles
    packages: list[str] = field(default_factory=list)  # paquetes Java del jar (para el diagnóstico)
    side: str | None = None  # "client" / "server" / "both" si el jar lo declara (Fabric)
    # Para comprobar la carpeta sin abrir el juego (health.py):
    requires_ranges: dict = field(default_factory=dict)  # modId obligatorio → rango de versiones
    incompatible_ranges: dict = field(default_factory=dict)  # modId incompatible → rango
    provides: dict = field(default_factory=dict)  # modIds que trae dentro (jar-in-jar, "provides") → versión

    @property
    def display_name(self) -> str:
        return self.mod_name or self.mod_id or self.file_name

    @property
    def disabled(self) -> bool:
        """Desactivado: `x.jar.disabled` (convención de Prism, CurseForge y Modrinth App)."""
        return self.file_name.lower().endswith(DISABLED_SUFFIX)

    @property
    def enabled_name(self) -> str:
        """Nombre del jar activo (sin `.disabled`)."""
        return self.file_name[: -len(DISABLED_SUFFIX)] if self.disabled else self.file_name


DISABLED_SUFFIX = ".disabled"


def is_mod_file(name: str) -> bool:
    """`.jar` o `.jar.disabled` (sin distinguir mayúsculas); nada de dobles sufijos."""
    low = name.lower()
    return low.endswith(".jar") or (low.endswith(".jar" + DISABLED_SUFFIX) and low.count(DISABLED_SUFFIX) == 1)


# --------------------------------------------------------------------------- hashes

HASH_CHUNK = 8 * 1024 * 1024  # los resource packs HD pesan cientos de MB: nunca enteros en memoria


def file_hashes(path: Path, chunk: int = HASH_CHUNK) -> dict:
    """Lo mismo que `compute_hashes`, leyendo el archivo por trozos (dos pasadas: sha1/sha512 y la
    longitud sin espacios; después la huella de CurseForge, que necesita esa longitud al empezar)."""
    sha1, sha512, length = hashlib.sha1(), hashlib.sha512(), 0
    with open(path, "rb") as f:
        while block := f.read(chunk):
            sha1.update(block)
            sha512.update(block)
            length += len(normalize(block))

    def normalized():
        with open(path, "rb") as f:
            while block := f.read(chunk):
                yield normalize(block)

    return {"sha1": sha1.hexdigest(), "sha512": sha512.hexdigest(),
            "cf_fingerprint": murmur2_chunks(normalized(), length, seed=1)}


def compute_hashes(data: bytes) -> dict:
    return {
        "sha1": hashlib.sha1(data).hexdigest(),
        "sha512": hashlib.sha512(data).hexdigest(),
        "cf_fingerprint": curseforge_fingerprint(data),
    }


# --------------------------------------------------------------------------- metadatos

_MANIFEST_VERSION = re.compile(r"^Implementation-Version:\s*(.+)$", re.MULTILINE)


def _fabric_range(value) -> str | None:
    """Rango de Fabric: texto o lista de alternativas (se juntan con «||»)."""
    if isinstance(value, str):
        return value
    if isinstance(value, list) and value and all(isinstance(v, str) for v in value):
        return " || ".join(value)
    return None


def _fabric_metadata(jar: zipfile.ZipFile, depth: int = 0) -> dict:
    try:
        data = json.loads(jar.read("fabric.mod.json").decode("utf-8", errors="replace"))
    except (ValueError, KeyError):
        return {"loader": "fabric"}
    if not isinstance(data, dict):
        return {"loader": "fabric"}
    depends = data.get("depends") if isinstance(data.get("depends"), dict) else {}
    breaks = data.get("breaks") if isinstance(data.get("breaks"), dict) else {}  # "conflicts" es solo un aviso
    mc = _fabric_range(depends.get("minecraft"))
    env = data.get("environment")
    provides = {p: "" for p in data.get("provides") or [] if isinstance(p, str)}
    nested = [j.get("file") for j in data.get("jars") or [] if isinstance(j, dict) and isinstance(j.get("file"), str)]
    provides.update(_nested_ids(jar, nested, depth))
    return {
        "loader": "fabric",
        "mod_id": data.get("id"),
        "mod_name": data.get("name"),
        "version": data.get("version") if isinstance(data.get("version"), str) else None,
        "mc_range": mc,
        "requires": [k for k in depends if k not in _PLATFORM_IDS],
        "optional": [k for key in ("recommends", "suggests") if isinstance(data.get(key), dict)
                     for k in data[key] if k not in _PLATFORM_IDS],
        "side": {"client": "client", "server": "server", "*": "both"}.get(env) if isinstance(env, str) else None,
        "requires_ranges": {k: r for k, v in depends.items() if k not in _PLATFORM_IDS
                            for r in [_fabric_range(v)] if r is not None},
        "incompatible": [k for k in breaks if k not in _PLATFORM_IDS],
        "incompatible_ranges": {k: r for k, v in breaks.items() for r in [_fabric_range(v)] if r is not None},
        "provides": provides,
    }


MAX_NESTED_DEPTH = 3
MAX_NESTED_BYTES = 64 * 1024 * 1024  # un jar interno más grande no se abre (solo se buscan sus modIds)


def _nested_ids(jar: zipfile.ZipFile, paths: list[str], depth: int) -> dict:
    """modIds (→ versión) de los jars que trae dentro un jar (jar-in-jar), y los de dentro de esos."""
    out: dict = {}
    if depth >= MAX_NESTED_DEPTH:
        return out
    import io
    for path in paths:
        try:
            info = jar.getinfo(path)
            if info.file_size > MAX_NESTED_BYTES:
                continue
            with zipfile.ZipFile(io.BytesIO(jar.read(path))) as inner:
                meta = read_metadata(inner, depth + 1)
        except (KeyError, zipfile.BadZipFile, OSError, ValueError, RuntimeError):
            continue  # un jar interno dañado o cifrado no impide leer el resto
        version = meta.get("version") or ""
        for m in [meta.get("mod_id"), *meta.get("extra_mod_ids", [])]:
            if m:
                out.setdefault(m, version)
        for m, v in (meta.get("provides") or {}).items():
            out.setdefault(m, v)
    return out


def _jarjar_paths(jar: zipfile.ZipFile, names: set) -> list[str]:
    """Jars internos que declara NeoForge/Forge en META-INF/jarjar/metadata.json."""
    if "META-INF/jarjar/metadata.json" not in names:
        return []
    try:
        data = json.loads(jar.read("META-INF/jarjar/metadata.json").decode("utf-8", errors="replace"))
    except (ValueError, KeyError):
        return []
    jars = data.get("jars") if isinstance(data, dict) else None
    return [j["path"] for j in jars or [] if isinstance(j, dict) and isinstance(j.get("path"), str)]


def _mc_range(data: dict, mod_id: str | None) -> str | None:
    """versionRange de la dependencia `minecraft` en un mods.toml."""
    deps = data.get("dependencies") or {}
    groups = [deps.get(mod_id)] if mod_id and isinstance(deps.get(mod_id), list) else []
    groups += [v for v in deps.values() if isinstance(v, list)]
    for group in groups:
        for d in group or []:
            if isinstance(d, dict) and d.get("modId") == "minecraft" and isinstance(d.get("versionRange"), str):
                return d["versionRange"]
    return None


def _dep_kind(d: dict, neoforge: bool) -> str | None:
    """required / optional / incompatible, o None (discouraged y lo que no se entiende).
    NeoForge: `type`, que si falta vale "required". Forge: `mandatory=true/false`."""
    if "type" in d:
        kind = str(d.get("type")).lower()
        return kind if kind in ("required", "optional", "incompatible") else None
    if d.get("mandatory") is True:
        return "required"
    if d.get("mandatory") is False:
        return "optional"
    return "required" if neoforge else None


def _toml_dep_list(data: dict, neoforge: bool):
    deps = data.get("dependencies") or {}
    for group in deps.values() if isinstance(deps, dict) else []:
        for d in group if isinstance(group, list) else []:
            if isinstance(d, dict) and isinstance(d.get("modId"), str):
                kind = _dep_kind(d, neoforge)
                if kind is not None:
                    rng = d.get("versionRange")
                    yield d["modId"], kind, rng if isinstance(rng, str) else "*", str(d.get("side", "BOTH")).upper()


def _toml_deps(data: dict, neoforge: bool = False) -> tuple[list[str], list[str]]:
    """(obligatorios, opcionales) de [[dependencies.*]]. No cuentan "incompatible" ni "discouraged"."""
    required: list[str] = []
    optional: list[str] = []
    for mod_id, kind, _, _ in _toml_dep_list(data, neoforge):
        target = required if kind == "required" else optional if kind == "optional" else None
        if target is not None and mod_id not in _PLATFORM_IDS and mod_id not in target:
            target.append(mod_id)
    return required, [m for m in optional if m not in required]


def _toml_ranges(data: dict, neoforge: bool, kind: str) -> dict:
    """modId → rango de las dependencias de ese tipo que cuentan en el juego (no las de side="SERVER")."""
    out: dict = {}
    for mod_id, k, rng, side in _toml_dep_list(data, neoforge):
        if k == kind and mod_id not in _PLATFORM_IDS and side != "SERVER":
            out.setdefault(mod_id, rng)
    return out


def _incompatible(data: dict, neoforge: bool = False) -> list[str]:
    """Solo type="incompatible" (no "discouraged", que NeoForge deja cargar con un aviso)."""
    return list(_toml_ranges(data, neoforge, "incompatible"))


MAX_PACKAGES = 40


def _packages(names) -> list[str]:
    """Paquetes Java del jar, resumidos: por cada grupo de dos primeros segmentos
    (`net.caffeinemc`), el prefijo común de sus paquetes (`net.caffeinemc.mods.sodium`).
    Sirve para saber de qué mod es una clase que sale en un crash report."""
    groups: dict[tuple, list[list[str]]] = {}
    for n in names:
        if not n.endswith(".class") or "/" not in n or n.startswith("META-INF/"):
            continue
        parts = n.split("/")[:-1]
        if len(parts) < 2:
            continue
        groups.setdefault(tuple(parts[:2]), []).append(parts)
    out = []
    for key in sorted(groups):
        pkgs = groups[key]
        common = pkgs[0]
        for p in pkgs[1:]:
            i = 0
            while i < min(len(common), len(p)) and common[i] == p[i]:
                i += 1
            common = common[:i]
        out.append(".".join(common))
    return out[:MAX_PACKAGES]


def _own_deps(data: dict, mods: list, neoforge: bool = False) -> dict:
    own = {x.get("modId") for x in mods if isinstance(x, dict)}  # un jar puede traer varios mods
    required, optional = _toml_deps(data, neoforge)
    return {"requires": [m for m in required if m not in own], "optional": [m for m in optional if m not in own],
            "requires_ranges": {m: r for m, r in _toml_ranges(data, neoforge, "required").items() if m not in own},
            "incompatible_ranges": _toml_ranges(data, neoforge, "incompatible")}


def read_metadata(jar: zipfile.ZipFile, depth: int = 0) -> dict:
    """Lee modId, nombre, versión, loader y rango de Minecraft del jar, y los modIds que trae dentro."""
    names = set(jar.namelist())
    toml_name = next(
        (n for n in ("META-INF/neoforge.mods.toml", "META-INF/mods.toml") if n in names),
        None,
    )
    if toml_name is None:
        if "fabric.mod.json" in names:
            return _fabric_metadata(jar, depth)
        nested = _nested_ids(jar, _jarjar_paths(jar, names), depth)
        return {"provides": nested} if nested else {}
    loader = "neoforge" if toml_name.startswith("META-INF/neoforge") else "forge"
    neoforge = loader == "neoforge"

    try:
        raw = jar.read(toml_name).decode("utf-8", errors="replace")
        data = tomllib.loads(raw)
    except (tomllib.TOMLDecodeError, KeyError, zipfile.BadZipFile):
        return {"loader": loader}

    mods = data.get("mods") or []
    if not isinstance(mods, list) or not mods or not isinstance(mods[0], dict):
        nested = _nested_ids(jar, _jarjar_paths(jar, names), depth)
        return {"loader": loader, "provides": nested} if nested else {"loader": loader}
    first = mods[0]
    version = first.get("version")

    # "${file.jarVersion}" se resuelve con el Implementation-Version del MANIFEST.
    if isinstance(version, str) and "${" in version:
        version = None
        if "META-INF/MANIFEST.MF" in names:
            manifest = jar.read("META-INF/MANIFEST.MF").decode("utf-8", errors="replace")
            m = _MANIFEST_VERSION.search(manifest)
            if m:
                version = m.group(1).strip()

    return {
        "loader": loader,
        "mod_id": first.get("modId"),
        "mod_name": first.get("displayName"),
        "version": version if isinstance(version, str) else None,
        "extra_mod_ids": [m.get("modId") for m in mods[1:] if isinstance(m, dict) and m.get("modId")],
        "mc_range": _mc_range(data, first.get("modId")),
        "incompatible": _incompatible(data, neoforge),
        "packages": _packages(names) if depth == 0 else [],
        "provides": _nested_ids(jar, _jarjar_paths(jar, names), depth),
        **_own_deps(data, mods, neoforge),
    }


# --------------------------------------------------------------------------- entorno

_VERSION = re.compile(r"\d+\.\d+(?:\.\d+)?")


def _lower_bound(version_range: str) -> str | None:
    """`[1.21.1,1.21.2)` → `1.21.1`; `>=1.21.1` → `1.21.1`; `~1.21` → `1.21`."""
    m = _VERSION.search(version_range or "")
    return m.group(0) if m else None


def peek_folder(mods_dir: Path) -> dict:
    """Vistazo rápido (sin hashes) para la pantalla de bienvenida: cuántos jars
    hay y qué versión de Minecraft y loader se deducen. Solo lectura."""
    if not mods_dir.is_dir():
        return {"exists": False, "jars": 0, "minecraft_version": None, "loader": None}
    infos = []
    jars = [p for p in mods_dir.iterdir() if p.is_file() and p.suffix.lower() == ".jar"]
    for path in jars:
        try:
            with zipfile.ZipFile(path) as jar:
                meta = read_metadata(jar)
        except (zipfile.BadZipFile, OSError):
            continue
        infos.append(ModFile(path=path, file_name=path.name, size=0, sha1="", sha512="", cf_fingerprint=0,
                             loader=meta.get("loader"), mc_range=meta.get("mc_range")))
    mc, loader = detect_environment(infos)
    return {"exists": True, "jars": len(jars), "minecraft_version": mc, "loader": loader}


def detect_environment(mods: list["ModFile"]) -> tuple[str | None, str | None]:
    """Deduce (versión de Minecraft, loader) a partir de los jars: el loader más
    frecuente y la cota inferior de versión más frecuente (prefiriendo x.y.z)."""
    loaders = Counter(m.loader for m in mods if m.loader)
    loader = loaders.most_common(1)[0][0] if loaders else None
    bounds = [b for b in (_lower_bound(m.mc_range) for m in mods if m.mc_range) if b]
    full = Counter(b for b in bounds if b.count(".") == 2)
    pick = full or Counter(bounds)
    return (pick.most_common(1)[0][0] if pick else None), loader


# --------------------------------------------------------------------------- caché

def _load_cache(cache_path: Path | None) -> dict:
    """Entradas de la caché. Las de una versión anterior traen solo los hashes (sin "loader" ni
    demás metadatos): `scan_folder` vuelve a leer los metadatos del jar, que es rápido."""
    if cache_path is None or not cache_path.exists():
        return {}
    try:
        data = json.loads(cache_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    entries = data.get("entries", {})
    if not isinstance(entries, dict):
        return {}
    if data.get("version") == CACHE_VERSION:
        return entries
    return {k: {h: v[h] for h in HASH_KEYS} | {"_old": True}
            for k, v in entries.items() if isinstance(v, dict) and all(h in v for h in HASH_KEYS)}


def _save_cache(cache_path: Path | None, entries: dict) -> None:
    if cache_path is None:
        return
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache_path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"version": CACHE_VERSION, "entries": entries}), encoding="utf-8")
    tmp.replace(cache_path)


# --------------------------------------------------------------------------- escaneo

def scan_file(path: Path) -> dict:
    """Calcula hashes y metadatos de un jar (o un pack). Solo lectura y sin cargarlo entero en memoria."""
    info = file_hashes(path)
    try:
        with zipfile.ZipFile(path) as jar:
            info.update(read_metadata(jar))
    except zipfile.BadZipFile:
        pass
    return info


def scan_folder(
    mods_dir: Path, cache_path: Path | None = None, progress=None, on_item=None, unreadable: list | None = None,
    accept=is_mod_file,
) -> list[ModFile]:
    """Escanea todos los .jar de `mods_dir` (no recursivo). `accept(nombre)` decide qué archivos
    cuentan (los resource packs y shaders son `.zip`: ver `packs.is_pack_file`).

    `progress`, si se pasa, es un callable(path) que se invoca antes de
    procesar cada archivo que no esté en caché. `on_item`, si se pasa, es un
    callable(índice, total, path) que se invoca para cada jar (en caché o no).

    Un jar que no se puede leer (sin permiso, bloqueado, OneDrive sin descargar...)
    no aborta el escaneo: se salta y se añade `(path, error)` a `unreadable`.
    """
    if not mods_dir.is_dir():
        raise FileNotFoundError(t("scan.no_folder", path=mods_dir))

    cache = _load_cache(cache_path)
    new_cache: dict = {}
    result: list[ModFile] = []

    jars = sorted(p for p in mods_dir.iterdir() if p.is_file() and accept(p.name))
    for i, path in enumerate(jars, 1):
        if on_item:
            on_item(i, len(jars), path)
        try:
            st = path.stat()
            # Sin ".disabled": activar o desactivar no obliga a recalcular los hashes.
            name = path.name[: -len(DISABLED_SUFFIX)] if path.name.lower().endswith(DISABLED_SUFFIX) else path.name
            key = f"{name}|{st.st_size}|{st.st_mtime_ns}"
            info = cache.get(key)
            if info is not None and info.get("_old"):
                info = {h: info[h] for h in HASH_KEYS}
                try:
                    with zipfile.ZipFile(path) as jar:
                        info.update(read_metadata(jar))
                except zipfile.BadZipFile:
                    pass
            if info is None:
                if progress:
                    progress(path)
                info = scan_file(path)
        except OSError as exc:
            if unreadable is not None:
                unreadable.append((path, exc))
            continue
        new_cache[key] = info
        result.append(
            ModFile(
                path=path,
                file_name=path.name,
                size=st.st_size,
                sha1=info["sha1"],
                sha512=info["sha512"],
                cf_fingerprint=info["cf_fingerprint"],
                mod_id=info.get("mod_id"),
                mod_name=info.get("mod_name"),
                version=info.get("version"),
                extra_mod_ids=info.get("extra_mod_ids", []),
                loader=info.get("loader"),
                mc_range=info.get("mc_range"),
                requires=info.get("requires", []),
                optional=info.get("optional", []),
                incompatible=info.get("incompatible", []),
                packages=info.get("packages", []),
                side=info.get("side"),
                requires_ranges=info.get("requires_ranges", {}),
                incompatible_ranges=info.get("incompatible_ranges", {}),
                provides=info.get("provides", {}),
            )
        )

    if new_cache != cache:
        _save_cache(cache_path, new_cache)
    return result


def to_dict(mod: ModFile) -> dict:
    d = asdict(mod)
    d["path"] = str(mod.path)
    return d
