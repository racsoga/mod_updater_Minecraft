"""Hito 8 (v4): copia y exportación de la configuración (`config` y `defaultconfigs`)."""

import json
import zipfile
from pathlib import Path

import pytest

from mod_updater import i18n
from mod_updater.configpack import (
    MAX_FILE,
    ConfigPackError,
    backup_config,
    export_zip,
    import_config,
    preview_import,
    read_zip,
)

LIST = {"formato": 1, "app": "Mod Updater", "minecraft": "1.21.1", "cargador": "neoforge",
        "mods": [{"nombre": "Create", "fuente": "curseforge", "proyecto": 328085, "archivo": 1, "version": "6.0"}]}


def setup_module():
    i18n.set_language("es")


def game(tmp_path, name="juego"):
    g = tmp_path / name
    (g / "config" / "create").mkdir(parents=True)
    (g / "config" / "create" / "client.toml").write_text("zoom = 2\n", encoding="utf-8")
    (g / "config" / "jei.toml").write_text("x = 1\n", encoding="utf-8")
    (g / "defaultconfigs").mkdir()
    (g / "defaultconfigs" / "server.toml").write_text("s = 1\n", encoding="utf-8")
    (g / "mods").mkdir()
    return g


# ---------------------------------------------------------------- copias de seguridad

def test_backup_only_when_config_changed(tmp_path):
    g = game(tmp_path)
    b1, b2, b3 = (tmp_path / "b1", tmp_path / "b2", tmp_path / "b3")
    for b in (b1, b2, b3):
        b.mkdir()
    state = tmp_path / "estado.json"
    assert backup_config(g, b1, state) is True and (b1 / "config.zip").exists()
    assert backup_config(g, b2, state) is False and not (b2 / "config.zip").exists()  # no ha cambiado
    (g / "config" / "jei.toml").write_text("x = 2\n", encoding="utf-8")
    assert backup_config(g, b3, state) is True
    names = zipfile.ZipFile(b3 / "config.zip").namelist()
    assert sorted(names) == ["config/create/client.toml", "config/jei.toml", "defaultconfigs/server.toml"]


def test_backup_without_config_folder(tmp_path):
    g = tmp_path / "vacio"
    g.mkdir()
    b = tmp_path / "b"
    b.mkdir()
    assert backup_config(g, b, tmp_path / "e.json") is False


# ---------------------------------------------------------------- exportar

def test_export_zip_round_trip_relative_paths_and_big_files_out(tmp_path):
    g = game(tmp_path)
    (g / "config" / "enorme.dat").write_bytes(b"0" * (MAX_FILE + 1))
    out = tmp_path / "Principal.zip"
    excluded = export_zip(out, LIST, g)
    assert excluded == ["config/enorme.dat"]
    z = zipfile.ZipFile(out)
    names = sorted(z.namelist())
    assert names == ["config/create/client.toml", "config/jei.toml", "defaultconfigs/server.toml", "lista.modlist.json"]
    blob = b"".join(z.read(n) for n in names)
    assert str(tmp_path).encode() not in blob and b"Users" not in blob  # sin rutas del PC
    data, entries = read_zip(out)
    assert data["mods"][0]["nombre"] == "Create" and sorted(entries) == names[:-1]


def test_read_zip_rejects_dangerous_paths(tmp_path):
    bad = tmp_path / "malo.zip"
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("lista.modlist.json", json.dumps(LIST))
        z.writestr("config/../../fuera.txt", "x")
    with pytest.raises(ConfigPackError):
        read_zip(bad)
    abs_ = tmp_path / "abs.zip"
    with zipfile.ZipFile(abs_, "w") as z:
        z.writestr("lista.modlist.json", json.dumps(LIST))
        z.writestr("C:/Windows/x.txt", "x")
    with pytest.raises(ConfigPackError):
        read_zip(abs_)


def test_read_zip_ignores_files_outside_config_and_needs_a_list(tmp_path):
    z1 = tmp_path / "otros.zip"
    with zipfile.ZipFile(z1, "w") as z:
        z.writestr("lista.modlist.json", json.dumps(LIST))
        z.writestr("mods/virus.jar", "x")
        z.writestr("config/a.toml", "a")
    data, entries = read_zip(z1)
    assert entries == ["config/a.toml"]
    z2 = tmp_path / "sinlista.zip"
    with zipfile.ZipFile(z2, "w") as z:
        z.writestr("config/a.toml", "a")
    with pytest.raises(ConfigPackError):
        read_zip(z2)


def test_export_leaves_out_files_with_personal_paths(tmp_path):
    g = game(tmp_path)
    (g / "config" / "rutas.json").write_text(r'{"carpeta": "C:\\Users\\Ana\\Desktop"}', encoding="utf-8")  # escapada como en JSON
    (g / "config" / "jugador.txt").write_text("ultimo_usuario=AnaGamer", encoding="utf-8")
    out = tmp_path / "p.zip"
    excluded = export_zip(out, LIST, g, private=[r"C:\Users\Ana", "AnaGamer"])
    assert sorted(excluded) == ["config/jugador.txt", "config/rutas.json"]
    assert "config/rutas.json" not in zipfile.ZipFile(out).namelist()


# ---------------------------------------------------------------- importar

def test_import_over_existing_config_with_backup(tmp_path):
    src = game(tmp_path, "origen")
    (src / "config" / "jei.toml").write_text("x = 99\n", encoding="utf-8")
    (src / "config" / "nuevo.toml").write_text("n = 1\n", encoding="utf-8")
    pack = tmp_path / "p.zip"
    export_zip(pack, LIST, src)
    dst = game(tmp_path, "destino")
    data, entries = read_zip(pack)
    prev = preview_import(pack, dst)
    assert prev["overwrite"] == ["config/jei.toml"] and prev["new"] == ["config/nuevo.toml"]
    saved = import_config(pack, dst, tmp_path / "antes")
    assert (dst / "config" / "jei.toml").read_text(encoding="utf-8") == "x = 99\n"
    assert (dst / "config" / "nuevo.toml").exists()
    assert (saved / "config" / "jei.toml").read_text(encoding="utf-8") == "x = 1\n"  # copia de lo sobrescrito


# ---------------------------------------------------------------- API

def make_api(tmp_path, monkeypatch):
    from mod_updater.gui.api import Api
    from mod_updater.settings import Settings, save_settings
    from test_toggle import make_jar, res_for
    g = game(tmp_path)
    make_jar(g / "mods" / "create.jar", "create")
    f = tmp_path / "s.json"
    save_settings(Settings(mods_dir=str(g / "mods"), setup_done=True), f)
    a = Api(f, get_key=lambda: (None, None), run_async=lambda fn: fn(), cache_dir=tmp_path / "c", running=lambda d: [])
    r = res_for(g / "mods" / "create.jar")
    r.source, r.project_id, r.project_name, r.current_file_id = "curseforge", "328085", "Create", "1"
    a._results, a._rows = [r], [r]
    a._emit = lambda e, p: None
    return a, g


def test_api_update_backs_up_the_config(tmp_path, monkeypatch):
    from mod_updater import downloader
    from mod_updater.downloader import list_backups
    from mod_updater.resolver import ACTUALIZABLE
    from test_toggle import make_jar
    a, g = make_api(tmp_path, monkeypatch)
    r = a._results[0]
    r.status, r.new_file_name, r.download_url, r.new_version = ACTUALIZABLE, "create-2.jar", "https://cdn.modrinth.com/c.jar", "2"
    monkeypatch.setattr(downloader, "download_verified", lambda res, dest, sf: make_jar(dest, "create"))
    a._busy.acquire()  # como hace apply() antes de lanzar _apply
    a._apply([r], a._settings())
    assert (list_backups(g / "mods")[-1] / "config.zip").exists()


def test_api_config_backup_can_be_turned_off(tmp_path, monkeypatch):
    from mod_updater import downloader
    from mod_updater.downloader import list_backups
    from mod_updater.resolver import ACTUALIZABLE
    from mod_updater.settings import load_settings, save_settings
    from test_toggle import make_jar
    a, g = make_api(tmp_path, monkeypatch)
    s = load_settings(a._settings_file)
    s.backup_config = False
    save_settings(s, a._settings_file)
    r = a._results[0]
    r.status, r.new_file_name, r.download_url, r.new_version = ACTUALIZABLE, "create-2.jar", "https://cdn.modrinth.com/c.jar", "2"
    monkeypatch.setattr(downloader, "download_verified", lambda res, dest, sf: make_jar(dest, "create"))
    a._busy.acquire()  # como hace apply() antes de lanzar _apply
    a._apply([r], a._settings())
    assert not (list_backups(g / "mods")[-1] / "config.zip").exists()


def test_api_export_and_import_with_config(tmp_path, monkeypatch):
    a, g = make_api(tmp_path, monkeypatch)
    out = tmp_path / "Principal.zip"
    a._file_dialog = lambda *x, **k: str(out)
    res = a.modlist_export("zip")
    assert res["ok"] and out.exists() and res["excluded"] == []
    (g / "config" / "jei.toml").write_text("x = 5\n", encoding="utf-8")  # cambia la config local
    imp = a.modlist_import()
    assert imp["ok"] and imp["config"]["overwrite"] == ["config/jei.toml"]
    go = a.modlist_import_start(False, True)
    assert (g / "config" / "jei.toml").read_text(encoding="utf-8") == "x = 1\n"
    assert go["config_saved"] and Path(go["config_saved"], "config", "jei.toml").read_text(encoding="utf-8") == "x = 5\n"


def test_api_import_zip_without_config_choice_keeps_local_config(tmp_path, monkeypatch):
    a, g = make_api(tmp_path, monkeypatch)
    out = tmp_path / "Principal.zip"
    a._file_dialog = lambda *x, **k: str(out)
    a.modlist_export("zip")
    (g / "config" / "jei.toml").write_text("x = 5\n", encoding="utf-8")
    a.modlist_import()
    a.modlist_import_start(False, False)
    assert (g / "config" / "jei.toml").read_text(encoding="utf-8") == "x = 5\n"


# ---------------------------------------------------------------- revisión final

def test_files_dated_before_1980_do_not_break_anything(tmp_path):
    import os
    g = game(tmp_path)
    os.utime(g / "config" / "jei.toml", (0, 0))  # fecha 1970, habitual tras algunos launchers
    b = tmp_path / "b"
    b.mkdir()
    assert backup_config(g, b, tmp_path / "e.json") is True
    assert export_zip(tmp_path / "p.zip", LIST, g) == []


def test_config_copy_is_made_again_if_the_backup_with_it_was_pruned(tmp_path):
    g = game(tmp_path)
    b1, b2 = tmp_path / "b1", tmp_path / "b2"
    b1.mkdir()
    b2.mkdir()
    state = tmp_path / "e.json"
    assert backup_config(g, b1, state) is True
    (b1 / "config.zip").unlink()  # la poda de copias se llevó la única copia de la configuración
    assert backup_config(g, b2, state) is True and (b2 / "config.zip").exists()


def test_common_user_names_do_not_drop_config_files(tmp_path):
    g = game(tmp_path)
    (g / "config" / "velocidad.toml").write_text("maxSpeed = 3\nmanager = 1\n", encoding="utf-8")
    (g / "config" / "ultimo.txt").write_text("usuario = max\n", encoding="utf-8")
    excluded = export_zip(tmp_path / "p.zip", LIST, g, private=[r"C:\Users\max", "max"])
    assert excluded == ["config/ultimo.txt"]  # solo donde aparece el nombre como palabra


def test_read_zip_rejects_file_and_folder_with_the_same_name_and_reserved_names(tmp_path):
    for n, entries in enumerate((["config/a", "config/a/b"], ["config/CON.toml"], ["config/x/aux"])):
        bad = tmp_path / f"z{n}.zip"
        with zipfile.ZipFile(bad, "w") as z:
            z.writestr("lista.modlist.json", json.dumps(LIST))
            for e in entries:
                z.writestr(e, "x")
        with pytest.raises(ConfigPackError):
            read_zip(bad)


def test_failed_import_restores_what_it_had_written(tmp_path, monkeypatch):
    import os
    from mod_updater import configpack
    src = game(tmp_path, "origen")
    (src / "config" / "jei.toml").write_text("x = 99\n", encoding="utf-8")
    (src / "config" / "nuevo.toml").write_text("n = 1\n", encoding="utf-8")
    pack = tmp_path / "p.zip"
    export_zip(pack, LIST, src)
    dst = game(tmp_path, "destino")
    real = os.replace
    calls = []

    def flaky(a, b):
        calls.append(b)
        if len(calls) == 2:  # falla al escribir el segundo archivo (nuevo.toml)
            raise OSError(28, "No space left on device")
        return real(a, b)

    monkeypatch.setattr(configpack.os, "replace", flaky)
    with pytest.raises(OSError):
        import_config(pack, dst, tmp_path / "antes")
    monkeypatch.setattr(configpack.os, "replace", real)
    assert (dst / "config" / "jei.toml").read_text(encoding="utf-8") == "x = 1\n"
    assert not (dst / "config" / "nuevo.toml").exists()


def test_import_without_overwrites_returns_no_backup(tmp_path):
    src = game(tmp_path, "origen")
    pack = tmp_path / "p.zip"
    export_zip(pack, LIST, src)
    dst = tmp_path / "vacio"
    dst.mkdir()
    assert import_config(pack, dst, tmp_path / "antes") is None
    assert (dst / "config" / "jei.toml").exists()


def test_api_config_is_not_written_while_busy(tmp_path, monkeypatch):
    a, g = make_api(tmp_path, monkeypatch)
    out = tmp_path / "Principal.zip"
    a._file_dialog = lambda *x, **k: str(out)
    a.modlist_export("zip")
    (g / "config" / "jei.toml").write_text("x = 5\n", encoding="utf-8")
    a.modlist_import()
    a._busy.acquire()  # otra operación en marcha
    try:
        res = a.modlist_import_start(False, True)
    finally:
        a._busy.release()
    assert not res["ok"] and (g / "config" / "jei.toml").read_text(encoding="utf-8") == "x = 5\n"


def _damaged_zip(tmp_path) -> Path:
    """Zip con config/a.toml bien y config/b.toml dañado (contenido cambiado, CRC sin tocar)."""
    pack = tmp_path / "danado.zip"
    with zipfile.ZipFile(pack, "w", zipfile.ZIP_STORED) as z:
        z.writestr("lista.modlist.json", json.dumps(LIST))
        z.writestr("config/a.toml", "nuevo")
        z.writestr("config/b.toml", "SEGUNDO-CONTENIDO")
    data = bytearray(pack.read_bytes())
    data[data.index(b"SEGUNDO-CONTENIDO")] = ord("X")
    pack.write_bytes(bytes(data))
    return pack


def test_import_damaged_entry_leaves_everything_as_it_was(tmp_path):
    dst = tmp_path / "partida"
    (dst / "config").mkdir(parents=True)
    (dst / "config" / "a.toml").write_text("original", encoding="utf-8")
    with pytest.raises(ConfigPackError):
        import_config(_damaged_zip(tmp_path), dst, tmp_path / "antes")
    assert (dst / "config" / "a.toml").read_text(encoding="utf-8") == "original"
    assert not (dst / "config" / "b.toml").exists()


def test_preview_rejects_damaged_entry(tmp_path):
    dst = tmp_path / "partida"
    dst.mkdir()
    with pytest.raises(ConfigPackError):
        preview_import(_damaged_zip(tmp_path), dst)
