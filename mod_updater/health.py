"""Estado actual de la carpeta de mods (Diagnóstico): lo que el cargador comprobaría al abrir el
juego, sin abrirlo y sin necesidad de un crash.

- Dependencias obligatorias que faltan y versiones que no encajan (lo que declara cada jar en su
  mods.toml o fabric.mod.json; no lo que piden CurseForge o Modrinth, que no hace fallar el juego).
- Mods incompatibles entre sí (solo type="incompatible"; "discouraged" deja cargar).
- Dos jars activos con el mismo modId, mods de otro cargador y mods para otra versión de Minecraft.

Devuelve los mismos `Finding` que el análisis de un crash, para que `diagnose.plan_cards` haga las
tarjetas y sus acciones sin repetir lógica. Para evitar falsos positivos: cuentan como presentes
los mods de dentro de otros jars (jar-in-jar) y lo que trae el propio cargador, no se miran las
dependencias opcionales y, si un rango o una versión no se pueden leer, no se avisa.
"""

from __future__ import annotations

from pathlib import Path

from .diagnose import Finding
from .i18n import t
from .versionrange import compare, parse, readable

# Lo que trae el juego o el cargador: nunca "falta".
PROVIDED_BY_LOADER = {"minecraft", "neoforge", "forge", "fml", "javafml", "lowcodefml", "mclanguage", "java",
                      "mixinextras", "fabricloader", "fabric-loader", "quilt_loader"}
LOADER_LABEL = {"neoforge": "NeoForge", "forge": "Forge", "fabric": "Fabric", "quilt": "Quilt"}


def folder_changed(mods_dir: Path) -> float:
    """Último cambio de la carpeta de mods: la fecha de la propia carpeta (cambia al añadir, quitar o
    renombrar, p. ej. al activar o desactivar) o la del jar más reciente. 0 si no se puede leer."""
    mods_dir = Path(mods_dir)
    try:
        newest = mods_dir.stat().st_mtime
        for p in mods_dir.iterdir():
            try:
                newest = max(newest, p.stat().st_mtime)
            except OSError:
                continue
    except OSError:
        return 0.0
    return newest


def _loader_ok(jar_loader: str | None, loader: str | None, minecraft: str | None, active_ids: set) -> bool:
    if not jar_loader or not loader or jar_loader == loader:
        return True
    if loader == "quilt" and jar_loader == "fabric":  # Quilt carga mods de Fabric
        return True
    if loader == "neoforge" and jar_loader == "forge":
        # Hasta la 1.20.4 NeoForge leía mods.toml de Forge; desde la 1.20.5, solo neoforge.mods.toml.
        return not (minecraft and readable(minecraft) and compare(minecraft, "1.20.5") >= 0)
    if loader == "neoforge" and jar_loader == "fabric" and "connector" in active_ids:  # Sinytra Connector
        return True
    return False


def check_folder(results: list, *, loader: str | None, minecraft: str | None) -> list[Finding]:
    """Problemas de los mods activos tal como están ahora en la carpeta."""
    active = [r for r in results if getattr(r, "mod", None) is not None and not r.mod.disabled]
    provided: dict[str, list[str]] = {}  # modId → versiones de quien lo trae
    for r in active:
        for m in [r.mod.mod_id, *r.mod.extra_mod_ids]:
            if m:
                provided.setdefault(m, []).append(r.mod.version or "")
        for m, v in (r.mod.provides or {}).items():
            provided.setdefault(m, []).append(v or "")
    active_ids = set(provided)
    fabric = loader in ("fabric", "quilt")
    out: list[Finding] = []

    # Dos jars con el mismo modId: el cargador no arranca.
    by_id: dict[str, list] = {}
    for r in active:
        if r.mod.mod_id:
            by_id.setdefault(r.mod.mod_id, []).append(r)
    for mod_id, rs in by_id.items():
        if len(rs) >= 2:
            files = sorted(x.mod.file_name for x in rs)
            out.append(Finding("duplicate", [mod_id], detail={"files": files}, evidence=files))

    missing: dict[str, Finding] = {}
    for r in active:
        me = r.mod.mod_id
        if not me:
            continue
        own_fabric = r.mod.loader == "fabric"
        # Mod de otro cargador: lo demás que declara no importa (no se va a cargar).
        if not _loader_ok(r.mod.loader, loader, minecraft, active_ids):
            out.append(Finding("wrong_loader", [me], detail={"file": r.mod.file_name, "loader": LOADER_LABEL.get(r.mod.loader, r.mod.loader)},
                               evidence=[t("dg.ev_loader", file=r.mod.file_name, loader=LOADER_LABEL.get(r.mod.loader, r.mod.loader))]))
            continue
        mc = parse(r.mod.mc_range, fabric=own_fabric) if r.mod.mc_range else None
        # NeoForge deja cargar en una versión de corrección los mods de su versión base (JEI pide
        # "[1.21, 1.21.1)" y carga en la 1.21.1): solo se avisa si no encaja ninguna de las dos.
        same_line = [minecraft, ".".join(minecraft.split(".")[:2])] if minecraft else []
        if (mc is not None and mc.parts is not None and minecraft and readable(minecraft)
                and not any(mc.contains(v) for v in same_line)):
            out.append(Finding("version", [me], "minecraft", {"range": r.mod.mc_range, "have": minecraft},
                               [t("dg.ev_mc", file=r.mod.file_name, range=r.mod.mc_range, have=minecraft)]))
            continue
        for dep, rng in (r.mod.requires_ranges or {}).items():
            if dep in PROVIDED_BY_LOADER or dep == me:
                continue
            if dep not in provided:
                f = missing.setdefault(dep, Finding("missing", target=dep, detail={"range": rng}))
                if me not in f.mods:
                    f.mods.append(me)
                    f.evidence.append(t("dg.ev_requires", file=r.mod.file_name, dep=dep, range=rng))
                continue
            have = _mismatch(provided[dep], rng, own_fabric)
            if have is not None:
                out.append(Finding("version", [me], dep, {"range": rng, "have": have},
                                   [t("dg.ev_requires", file=r.mod.file_name, dep=dep, range=rng)]))
        for other, rng in (r.mod.incompatible_ranges or {}).items():
            if other == me or other not in provided:
                continue
            rg = parse(rng, fabric=own_fabric)
            if rg is None:
                continue
            versions = provided[other]
            if rg.parts is None:
                hit = versions[0]
            elif all(readable(v) for v in versions):
                hit = next((v for v in versions if rg.contains(v)), None)
            else:
                continue  # no se sabe qué versión hay: mejor no avisar
            if hit is not None:
                out.append(Finding("incompatible", [me], other, {"have": hit, "reason": ""},
                                   [t("dg.ev_incompat", file=r.mod.file_name, other=other)]))
    out[:0] = list(missing.values())  # lo que falta, primero (como en los crash reports)
    return out


def _mismatch(versions: list[str], rng: str, fabric: bool) -> str | None:
    """La versión que hay si ninguna de las que hay encaja en el rango; None si encaja alguna o si
    no se puede saber (rango o versión ilegibles)."""
    rg = parse(rng, fabric=fabric)
    if rg is None or rg.parts is None or not versions or not all(readable(v) for v in versions):
        return None
    if any(rg.contains(v) for v in versions):
        return None
    return max(versions, key=lambda v: _Key(v))


class _Key:
    def __init__(self, v: str):
        self.v = v

    def __lt__(self, other: "_Key") -> bool:
        return compare(self.v, other.v) < 0
