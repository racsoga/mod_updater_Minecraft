"""Cuánta memoria (RAM) asignar a Minecraft (hito 10 del plan v4). Solo lectura.

La regla sale de estas fuentes (consultadas el 28/11/2026); las cifras no son nuestras:

- [CF] CurseForge, "How to Allocate More RAM to Minecraft for Better FPS" (Dror Haberman, 14/08/2025),
  https://blog.curseforge.com/how-to-allocate-more-ram-to-minecraft/
  - "Vanilla Minecraft: 2–4 GB", "Light modded gameplay: 4–6 GB",
    "Heavy modpacks (hundreds of mods): 6–10 GB or more".
  - "4GB RAM (...): It's not recommended to allocate more than 1–1.5 GB to Minecraft."
  - "8 GB RAM: Leave at least 2–3 GB for your system. You can safely allocate 3–4 GB to Minecraft."
  - "16 GB RAM or more: Leave 4–5 GB for other apps. You can safely allocate 6–8 GB or more."
  - "avoid giving Minecraft more than 75% of your total RAM"; "Allocating more than 12 GB to Minecraft
    usually won't help (...). In fact, too much can increase lag due to how Java handles memory."
- [EN] EnigmaticaModpacks, "Allocating memory",
  https://github.com/EnigmaticaModpacks/Docs-Main/blob/master/help-desk/guides/allocating-memory.md
  - Máximo según la RAM del PC: 4 GB → 3 GB, 8 GB → 6.5 GB, 12 GB → 8 GB, 16 GB → 8 GB (10 con shaders).
    "Assigning more than shown here is never recommend, as you may actually get worse performance."
- [MM] ModdedMC Wiki, "OutOfMemoryError: Java Heap Space", https://moddedmc.net/wiki/outofmemoryerror-heap-space
  - "Most packs: 8GB"; "Leave RAM for your OS (16GB system → ~8–10GB for Minecraft)".
- [AT] allthings.how, "Minecraft: how to allocate more RAM across Java launchers",
  https://allthings.how/minecraft-how-to-allocate-more-ram-across-java-launchers/
  - "6–10GB for heavy modpacks (100+ mods)": de aquí sale el corte de 100 mods entre "ligera" y
    "modpack grande" ([CF] solo dice "hundreds of mods").

- [MW] minecraft.wiki, «Minecraft Launcher»: el launcher de Microsoft Store guarda los perfiles en
  `launcher_profiles_microsoft_store.json`, en la misma carpeta `.minecraft`.
- [MH] Ayuda oficial de Minecraft: sin `-Xmx`, el launcher asigna 2 GB hasta la 1.21.x y 4 GB desde la
  26.1 (cambio en 26.1-snapshot-2). (Comprobado por Oscar el 28/11/2026.)

Regla (lo único nuestro es elegir, dentro de cada tramo, el valor que se recomienda):
1. Tramo por mods activos [CF]+[AT]: 0 → 2–4 GB; 1–99 → 4–6 GB; 100 o más → 6–10 GB. Se recomienda el
   valor alto de los dos primeros tramos (4 y 6) y 8 GB en el tercero, el valor de [MM] ("most packs")
   y el máximo de [EN] para 12 y 16 GB.
2. Tope según la RAM del PC [CF]: hasta 4 GB → 1,5 GB; hasta 8 GB → 4 GB; más → dejar 4 GB a Windows.
   Nunca más del 75 % de la RAM ni más de 12 GB [CF]. (El tope sigue a [CF]; [EN] es más prudente con
   16 GB, 8 GB, pero solo se usa para elegir los 8 GB recomendados de un modpack grande.)
3. Se recomienda lo menor de (1) y (2). Si el tope no llega al mínimo del tramo, se avisa.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from .scanner import is_mod_file

HEAVY_MODS = 100  # [AT] "heavy modpacks (100+ mods)"
TIERS = {  # GB [CF]: (mínimo, máximo, recomendado)
    "vanilla": (2, 4, 4),
    "light": (4, 6, 6),
    "heavy": (6, 10, 8),  # 8: [MM] "Most packs: 8GB"; [EN] máximo para 12 y 16 GB
}
MAX_USEFUL_GB = 12  # [CF] más de 12 GB no suele ayudar
MAX_SHARE = 0.75  # [CF] nunca más del 75 % de la RAM
LEAVE_FOR_WINDOWS_GB = 4  # [CF] "Leave 4–5 GB for other apps" (con 16 GB o más)

SOURCES = [
    ("CurseForge", "https://blog.curseforge.com/how-to-allocate-more-ram-to-minecraft/"),
    ("Enigmatica", "https://github.com/EnigmaticaModpacks/Docs-Main/blob/master/help-desk/guides/allocating-memory.md"),
    ("ModdedMC Wiki", "https://moddedmc.net/wiki/outofmemoryerror-heap-space"),
    ("allthings.how", "https://allthings.how/minecraft-how-to-allocate-more-ram-across-java-launchers/"),
]

# Como la JVM: -Xmx en mayúsculas, un entero y unidad opcional (sin unidad = bytes); ni dentro de otra palabra.
PROFILE_FILES = ("launcher_profiles.json", "launcher_profiles_microsoft_store.json")  # [MW]

_XMX = re.compile(r"(?<!\S)-Xmx(\d+)([tTgGmMkK]?)(?!\S)")


@dataclass
class Advice:
    mods: int
    tier: str
    tier_range: tuple[int, int]
    total_gb: int | None
    cap_gb: float | None
    recommended_gb: float
    low_ram: bool = False  # el PC no llega al mínimo del tramo
    current_gb: float | None = None
    current_is_default: bool = False  # el perfil no tiene -Xmx: es lo que le da el launcher [MH]
    warnings: list[str] = field(default_factory=list)  # códigos: too_much / over_cap / too_little / no_setting

    @property
    def arg(self) -> str:
        return xmx(self.recommended_gb)


def xmx(gb: float) -> str:
    """6 → "-Xmx6G"; 1.5 → "-Xmx1536M"."""
    return f"-Xmx{int(gb)}G" if float(gb).is_integer() else f"-Xmx{int(round(gb * 1024))}M"


def tier_for(mods: int) -> str:
    if mods <= 0:
        return "vanilla"
    return "light" if mods < HEAVY_MODS else "heavy"


def cap_for(total_gb: int | None) -> float | None:
    """Lo máximo que conviene asignar en un PC con `total_gb` de RAM [CF]."""
    if not total_gb:
        return None
    share = total_gb * MAX_SHARE
    if total_gb <= 4:
        return min(1.5, share)
    if total_gb <= 8:
        return min(4, share)
    return min(total_gb - LEAVE_FOR_WINDOWS_GB, share, MAX_USEFUL_GB)


def launcher_default_gb(minecraft_version: str) -> int:
    """Memoria que da el launcher oficial a un perfil sin -Xmx [MH]: 2 GB hasta la 1.21.x y 4 GB desde
    la 26.1 (en concreto, desde 26.1-snapshot-2)."""
    v = (minecraft_version or "").strip().lower()
    m = re.match(r"(\d+)(?:\.(\d+))?", v)
    if not m:
        return 2
    major, minor = int(m.group(1)), int(m.group(2) or 0)
    if major == 1 or (major, minor) < (26, 1):
        return 2
    if v == "26.1-snapshot-1":  # el cambio llegó en la snapshot 2
        return 2
    return 4


def advise(mods: int, total_gb: int | None, current_gb: float | None = None, has_profile: bool = False,
           default_gb: float | None = None) -> Advice:
    """`current_gb`: el -Xmx del perfil del launcher (None si no tiene o no hay perfil); `has_profile`:
    se encontró el perfil; `default_gb`: lo que el launcher le da si no tiene -Xmx [MH]."""
    is_default = current_gb is None and has_profile and default_gb is not None
    if is_default:
        current_gb = default_gb
    tier = tier_for(mods)
    low, high, rec = TIERS[tier]
    cap = cap_for(total_gb)
    recommended = min(rec, cap) if cap is not None else rec
    a = Advice(mods=max(0, mods), tier=tier, tier_range=(low, high), total_gb=total_gb, cap_gb=cap,
               recommended_gb=recommended, low_ram=cap is not None and cap < low, current_gb=current_gb,
               current_is_default=is_default)
    if current_gb is not None:
        if current_gb > MAX_USEFUL_GB:
            a.warnings.append("too_much")  # más memoria no siempre es mejor [CF]
        elif cap is not None and current_gb > cap:
            a.warnings.append("over_cap")  # deja poco a Windows
        elif current_gb < min(low, recommended):  # en un PC justo, lo recomendado ya es menos que el tramo
            a.warnings.append("too_little")
    return a


# --------------------------------------------------------------------------- datos del PC (solo lectura)

def total_ram_gb() -> int | None:
    """RAM física del PC en GB (redondeada: 15,9 → 16). None si no se puede leer (o no es Windows)."""
    if os.name != "nt":
        return None
    import ctypes

    class MemoryStatusEx(ctypes.Structure):
        _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

    st = MemoryStatusEx()
    st.dwLength = ctypes.sizeof(MemoryStatusEx)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
        return None
    return round(st.ullTotalPhys / 2**30)


def active_mods(mods_dir: Path) -> int:
    """Mods activos de la carpeta (sin los `.jar.disabled`). 0 si la carpeta no existe."""
    try:
        return sum(1 for p in Path(mods_dir).iterdir()
                   if p.is_file() and is_mod_file(p.name) and p.name.lower().endswith(".jar"))
    except OSError:
        return 0


def parse_xmx(args: str | None) -> float | None:
    """GB de `-Xmx` en unos argumentos de Java (el último manda, como en la JVM)."""
    found = _XMX.findall(args or "")
    if not found:
        return None
    value, unit = found[-1]
    n = int(value)
    return {"t": n * 1024, "g": n, "m": n / 1024, "k": n / 1024**2, "": n / 1024**3}[unit.lower()]


def launcher_profile(launcher_dir: Path, game_dir: Path, loader: str | None = None) -> dict | None:
    """Perfil del launcher oficial que usa esa carpeta de partida: {name, type, version, xmx (GB o None)}.
    Si varios la usan (en la carpeta por defecto, "Última versión" y el de NeoForge), se prefiere el del
    `loader` del perfil de la app y, después, el usado más recientemente.

    Hay dos archivos posibles [MW]: el del launcher normal y el del de Microsoft Store. Se usa el del
    launcher con el perfil usado más recientemente; si falta uno (lo normal) o está roto, el otro.
    Solo se leen; nunca se modifican."""
    files = []
    for name in PROFILE_FILES:
        try:
            data = json.loads((Path(launcher_dir) / name).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        profiles = data.get("profiles") if isinstance(data, dict) else None
        if isinstance(profiles, dict):
            items = [p for p in profiles.values() if isinstance(p, dict)]
            newest = max((p.get("lastUsed") for p in items if isinstance(p.get("lastUsed"), str)), default="")
            files.append((newest, items))
    for _, items in sorted(files, key=lambda f: f[0], reverse=True):
        found = _profile_in(items, launcher_dir, game_dir, loader)
        if found is not None:
            return found
    return None


def _profile_in(profiles: list[dict], launcher_dir: Path, game_dir: Path, loader: str | None) -> dict | None:
    target = os.path.normcase(os.path.abspath(game_dir))
    default = os.path.normcase(os.path.abspath(launcher_dir))
    found = []
    for p in profiles:
        gd = p.get("gameDir")
        where = os.path.normcase(os.path.abspath(os.path.join(launcher_dir, gd))) if isinstance(gd, str) and gd else default
        if where == target:
            found.append(p)
    if not found:
        return None
    def text(v) -> str:
        return v if isinstance(v, str) else ""

    def rank(x: dict) -> tuple:
        own = bool(loader) and loader.lower() in text(x.get("lastVersionId")).lower()
        return (own, text(x.get("lastUsed")))

    p = max(found, key=rank)
    return {"name": text(p.get("name")), "type": text(p.get("type")), "version": text(p.get("lastVersionId")),
            "xmx": parse_xmx(text(p.get("javaArgs")))}
