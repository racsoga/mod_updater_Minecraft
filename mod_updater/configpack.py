"""Configuración de los mods en las copias y en las listas compartidas (hito 8 del plan v4).

- `backup_config`: guarda `config` y `defaultconfigs` de la partida en la copia de seguridad, como
  `config.zip`, solo si han cambiado desde la última vez (se compara una huella) o si ya no queda
  ninguna copia (la poda de copias pudo borrarla).
- `export_zip`: un `.zip` con la lista de mods (`lista.modlist.json`) y la configuración, con rutas
  relativas, sin archivos de más de 5 MB ni archivos con datos personales (se dice cuáles se quedan
  fuera).
- `read_zip` / `preview_import` / `import_config`: abrir uno de esos `.zip` sin fiarse de él (nada
  fuera de `config/` y `defaultconfigs/`, ni rutas que salgan de la carpeta, ni nombres reservados de
  Windows, ni tamaños desmesurados), decir qué archivos se sobrescribirían y, al importar, guardar
  antes los que se van a sobrescribir. Si algo falla a mitad, se deja todo como estaba.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import zipfile
import zlib
from pathlib import Path, PurePosixPath

from . import modlist as modlist_mod

FOLDERS = ("config", "defaultconfigs")
MAX_FILE = 5 * 1024 * 1024  # archivos más grandes no se exportan
MAX_ENTRY = 4 * MAX_FILE  # ni se importan (con margen)
MAX_TOTAL = 200 * 1024 * 1024  # un zip que se descomprime en más que esto no se importa
LIST_NAME = "lista.modlist.json"
RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}


class ConfigPackError(Exception):
    pass


def _files(game_dir: Path) -> list[tuple[str, Path]]:
    """(ruta relativa con /, ruta real) de los archivos de config y defaultconfigs."""
    out = []
    for folder in FOLDERS:
        base = Path(game_dir) / folder
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*")):
            if p.is_file() and not p.is_symlink():
                out.append((PurePosixPath(folder, *p.relative_to(base).parts).as_posix(), p))
    return out


def _fingerprint(files: list[tuple[str, Path]]) -> str:
    h = hashlib.sha1()
    for rel, p in files:
        st = p.stat()
        h.update(f"{rel}|{st.st_size}|{st.st_mtime_ns}\n".encode())
    return h.hexdigest()


def _zip(path: Path):
    # strict_timestamps=False: archivos con fecha anterior a 1980 (frecuente tras algunos launchers).
    return zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, strict_timestamps=False)


def backup_config(game_dir: Path, backup_dir: Path, state_file: Path) -> bool:
    """Guarda la configuración en `backup_dir/config.zip` si ha cambiado o si la última copia ya no
    existe. True si se guardó."""
    files = _files(game_dir)
    if not files:
        return False
    fp = _fingerprint(files)
    try:
        data = json.loads(Path(state_file).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    last = data.get(str(game_dir))
    if isinstance(last, dict) and last.get("fp") == fp and Path(last.get("zip", "")).is_file():
        return False
    target = Path(backup_dir) / "config.zip"
    with _zip(target) as z:
        for rel, p in files:
            try:
                z.write(p, rel)
            except OSError:
                continue  # un archivo bloqueado no impide guardar el resto
    data[str(game_dir)] = {"fp": fp, "zip": str(target)}
    Path(state_file).parent.mkdir(parents=True, exist_ok=True)
    Path(state_file).write_text(json.dumps(data), encoding="utf-8")
    return True


def _patterns(private: list[str]) -> list[re.Pattern]:
    """Rutas: como texto (también escapadas con \\\\ o con /). Nombres sueltos: como palabra, para que
    un usuario "max" no deje fuera "maxSpeed"."""
    out = []
    for item in private:
        if not item or len(item) < 3:
            continue
        if "\\" in item or "/" in item:
            for v in {item, item.replace("\\", "\\\\"), item.replace("\\", "/")}:
                out.append(re.compile(re.escape(v), re.IGNORECASE))
        else:
            out.append(re.compile(rf"(?<![\w]){re.escape(item)}(?![\w])", re.IGNORECASE))
    return out


def _has_private(p: Path, patterns: list[re.Pattern]) -> bool:
    if not patterns:
        return False
    try:
        raw = p.read_bytes()
    except OSError:
        return True  # si no se puede leer, mejor no exportarlo
    texts = [raw.decode("utf-8", errors="ignore")]
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        texts.append(raw.decode("utf-16", errors="ignore"))
    return any(pat.search(text) for text in texts for pat in patterns)


def export_zip(path: Path, modlist_data: dict, game_dir: Path, private: list[str] | None = None) -> list[str]:
    """Escribe el .zip. Devuelve los archivos que se quedan fuera: los de más de 5 MB, los que no se
    pueden leer y los que contienen datos personales (`private`: carpeta y nombre de usuario...)."""
    excluded = []
    patterns = _patterns(list(private or []))
    path = Path(path)
    with _zip(path) as z:
        z.writestr(LIST_NAME, modlist_mod.dumps(modlist_data))
        for rel, p in _files(game_dir):
            if p.resolve() == path.resolve():
                continue  # el propio zip, si se guardó dentro de config
            if p.stat().st_size > MAX_FILE or _has_private(p, patterns):
                excluded.append(rel)
                continue
            try:
                z.write(p, rel)
            except OSError:
                excluded.append(rel)
    return excluded


def _safe(name: str) -> str | None:
    """Ruta relativa segura bajo config/ o defaultconfigs/; None si hay que ignorarla.
    Lanza ConfigPackError si la ruta intenta salir de la carpeta o usa nombres reservados."""
    if name.endswith("/"):
        return None
    if name.startswith(("/", "\\")) or ":" in name or "\\" in name:
        raise ConfigPackError("path")
    parts = PurePosixPath(name).parts
    if ".." in parts:
        raise ConfigPackError("path")
    if any(part.split(".")[0].lower() in RESERVED or part.endswith((".", " ")) for part in parts):
        raise ConfigPackError("path")
    if not parts or parts[0] not in FOLDERS or len(parts) < 2:
        return None  # lo que no es configuración no se importa
    return PurePosixPath(*parts).as_posix()


def read_zip(path: Path) -> tuple[dict, list[str]]:
    """(lista de mods, archivos de configuración que trae). Valida el zip entero."""
    try:
        with zipfile.ZipFile(path) as z:
            infos = z.infolist()
            if sum(i.file_size for i in infos) > MAX_TOTAL:
                raise ConfigPackError("size")
            entries = []
            for i in infos:
                if i.filename == LIST_NAME:
                    continue
                rel = _safe(i.filename)
                if rel:
                    if i.file_size > MAX_ENTRY:
                        raise ConfigPackError("size")
                    entries.append(rel)
            entries = sorted(set(entries))
            # Un archivo y una carpeta con el mismo nombre no pueden existir a la vez.
            folders = {PurePosixPath(e).parents[k].as_posix() for e in entries for k in range(len(PurePosixPath(e).parts) - 1)}
            if folders & set(entries):
                raise ConfigPackError("conflict")
            if LIST_NAME not in z.namelist():
                raise ConfigPackError("list")
            data = modlist_mod.parse(z.read(LIST_NAME).decode("utf-8"))
    except (zipfile.BadZipFile, OSError, UnicodeDecodeError, modlist_mod.ModlistError) as exc:
        raise ConfigPackError("zip") from exc
    return data, entries


def preview_import(path: Path, game_dir: Path) -> dict:
    """Qué archivos de configuración se sobrescribirían y cuáles son nuevos."""
    _, entries = read_zip(path)
    overwrite, new = [], []
    try:
        with zipfile.ZipFile(path) as z:
            for rel in entries:
                data = z.read(rel)  # se leen todos: un archivo dañado se detecta aquí, antes de importar
                target = Path(game_dir) / rel
                if target.is_file():
                    if target.stat().st_size != len(data) or target.read_bytes() != data:
                        overwrite.append(rel)
                else:
                    new.append(rel)
    except (zipfile.BadZipFile, zlib.error, EOFError) as exc:
        raise ConfigPackError("zip") from exc
    return {"overwrite": overwrite, "new": new, "total": len(entries)}


def import_config(path: Path, game_dir: Path, backup_dir: Path) -> Path | None:
    """Escribe la configuración del zip en la partida. Antes guarda en `backup_dir` los archivos que
    se van a sobrescribir. Si algo falla a mitad, deshace lo escrito y vuelve a lanzar el error.
    Devuelve `backup_dir`, o None si no se sobrescribió nada."""
    _, entries = read_zip(path)
    game_dir, backup_dir = Path(game_dir), Path(backup_dir)
    saved: list[tuple[Path, Path]] = []  # (copia, destino)
    created: list[Path] = []
    try:
        with zipfile.ZipFile(path) as z:
            for rel in entries:
                target = game_dir / rel
                data = z.read(rel)
                if target.is_file():
                    if target.read_bytes() == data:
                        continue
                    copy = backup_dir / rel
                    copy.parent.mkdir(parents=True, exist_ok=True)
                    copy.write_bytes(target.read_bytes())
                    saved.append((copy, target))
                else:
                    created.append(target)
                target.parent.mkdir(parents=True, exist_ok=True)
                tmp = target.with_name(target.name + ".mu-tmp")
                tmp.write_bytes(data)
                os.replace(tmp, target)
    except (OSError, zipfile.BadZipFile, zlib.error, EOFError) as exc:
        # Un archivo dañado dentro del zip (CRC mal) no es OSError: también hay que deshacer.
        for target in created:  # lo nuevo fuera; lo sobrescrito vuelve a estar como antes
            target.with_name(target.name + ".mu-tmp").unlink(missing_ok=True)
            target.unlink(missing_ok=True)
        for copy, target in saved:
            target.with_name(target.name + ".mu-tmp").unlink(missing_ok=True)
            target.write_bytes(copy.read_bytes())
        if isinstance(exc, OSError):
            raise
        raise ConfigPackError("zip") from exc
    return backup_dir if saved else None
