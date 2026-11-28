"""Hito 9 (v4): resource packs y shaders junto a los mods (sin red)."""

import hashlib
import json
from pathlib import Path

import pytest

from mod_updater import packs
from mod_updater.curseforge import CurseForgeClient, latest_file_ids
from mod_updater.downloader import list_backups, prune_backups
from mod_updater.gui.api import Api
from mod_updater.modrinth import ModrinthClient, MrFile, MrVersion
from mod_updater.resolver import AL_DIA, CF, MR, Resolution
from mod_updater.scanner import ModFile, scan_folder
from test_apply_undo import FakeWindow
from test_downloader import FakeResp, FakeSession

OLD = b"shader viejo"
NEW = b"shader nuevo"
SHA_OLD = hashlib.sha1(OLD).hexdigest()


# --------------------------------------------------------------------------- escaneo

def test_scan_folder_reads_zips_and_ignores_iris_settings_and_folders(tmp_path):
    d = tmp_path / "shaderpacks"
    d.mkdir()
    (d / "BSL_v10.1.3.zip").write_bytes(OLD)
    (d / "BSL_v10.1.3.zip.txt").write_text("sunPathRotation=-40")  # ajustes de Iris
    (d / "Carpeta").mkdir()  # shader descomprimido: no se gestiona
    (d / "algo.jar").write_bytes(b"x")
    found = scan_folder(d, accept=packs.is_pack_file)
    assert [m.file_name for m in found] == ["BSL_v10.1.3.zip"]
    assert found[0].sha1 == SHA_OLD and found[0].cf_fingerprint  # se identifica igual que un mod
    assert [m.file_name for m in scan_folder(d)] == ["algo.jar"]  # por defecto, solo mods


def test_pack_folders_sit_next_to_mods(tmp_path):
    mods = tmp_path / ".minecraft" / "mods"
    assert packs.folder(mods, "mods") == mods
    assert packs.folder(mods, "shaderpacks") == tmp_path / ".minecraft" / "shaderpacks"
    assert packs.folder(mods, "resourcepacks") == tmp_path / ".minecraft" / "resourcepacks"


def _mod(mod_id, disabled=False, extra=()):
    name = f"{mod_id}.jar" + (".disabled" if disabled else "")
    return ModFile(path=Path(name), file_name=name, size=1, sha1="", sha512="", cf_fingerprint=0,
                   mod_id=mod_id, extra_mod_ids=list(extra))


def test_shader_loader_detection():
    assert packs.shader_loader([_mod("jei"), _mod("iris")]) == "Iris"
    assert packs.shader_loader([_mod("embeddium"), _mod("bundle", extra=["oculus"])]) == "Oculus"
    assert packs.shader_loader([_mod("iris", disabled=True)]) is None  # desactivado no carga
    assert packs.shader_loader([]) is None


# --------------------------------------------------------------------------- clientes

def _recording(client):
    calls = []
    client._call = lambda method, path, **kw: calls.append((method, path, kw)) or []
    return calls


def test_curseforge_uses_pack_classes_without_loader_type():
    cf = CurseForgeClient("k")  # _call sustituido: no sale a la red
    calls = _recording(cf)
    cf.search(query="", game_version="1.21.1", loader="shader", sort_field=2, index=0, page_size=20)
    cf.search(query="", game_version="1.21.1", loader="resourcepack", sort_field=2, index=0, page_size=20)
    cf.search(query="", game_version="1.21.1", loader="neoforge", sort_field=2, index=0, page_size=20)
    cf.mod_files(1, "1.21.1", "shader")
    shader, rp, mods, files = (c[2]["params"] for c in calls)
    assert shader["classId"] == 6552 and "modLoaderType" not in shader
    assert rp["classId"] == 12 and "modLoaderType" not in rp
    assert mods["classId"] == 6 and mods["modLoaderType"] == 6
    assert files == {"gameVersion": "1.21.1", "pageSize": 50}


def test_curseforge_latest_index_of_a_pack_has_no_loader():
    info = {"latestFilesIndexes": [{"gameVersion": "1.21.1", "modLoader": None, "fileId": 7},
                                   {"gameVersion": "1.20.1", "modLoader": None, "fileId": 3}]}
    assert latest_file_ids(info, "1.21.1", "shader") == [7]
    assert latest_file_ids(info, "1.21.1", "neoforge") == []


def test_modrinth_uses_pack_types_and_loaders():
    mr = ModrinthClient("ua")
    calls = _recording(mr)
    mr.latest_from_hashes(["a"], "shader", "1.21.1")
    mr.project_versions("p", "resourcepack", "1.21.1")
    mr.search(query="", game_version="1.21.1", loader="shader", index="relevance", offset=0, limit=20)
    assert calls[0][2]["json"]["loaders"] == ["iris", "optifine", "canvas", "vanilla"]
    assert json.loads(calls[1][2]["params"]["loaders"]) == ["minecraft"]
    facets = json.loads(calls[2][2]["params"]["facets"])
    assert ["project_type:shader"] in facets and ["categories:iris", "categories:optifine", "categories:canvas",
                                                  "categories:vanilla"] in facets


# --------------------------------------------------------------------------- copias de varios tipos

def test_pruning_checks_each_backup_against_its_own_folder(tmp_path):
    game = tmp_path / ".minecraft"
    mods, shaders = game / "mods", game / "shaderpacks"
    mods.mkdir(parents=True)
    shaders.mkdir()
    (shaders / "BSL-2.zip").write_bytes(NEW)  # el shader sigue instalado (versión nueva)
    root = game / "mods_backup"
    for i, name in enumerate(["2026-11-01_1000", "2026-11-02_1000"]):
        b = root / name
        b.mkdir(parents=True)
        (b / "BSL-1.zip").write_bytes(OLD)
        (b / "cambios.json").write_text(json.dumps({"mods_dir": str(shaders), "changes": [
            {"action": "update", "ok": True, "source": "modrinth", "project_id": "bsl",
             "old_file": "BSL-1.zip", "new_file": "BSL-2.zip", "backup_file": "BSL-1.zip"}]}))
    deleted = prune_backups(mods, 1)  # la poda se hace desde la carpeta de mods del perfil
    assert [p.name for p in deleted] == ["2026-11-01_1000"]  # el shader está en su carpeta: sobra la copia vieja
    assert [p.name for p in list_backups(mods)] == ["2026-11-02_1000"]


# --------------------------------------------------------------------------- API

def _version(vid, number, sha1, filename, url):
    return MrVersion(id=vid, project_id="bsl", name=number, version_number=number, version_type="release",
                     date_published=f"2026-11-0{vid[-1]}T00:00:00Z",
                     files=[MrFile(url=url, filename=filename, sha1=sha1, sha512="", size=len(NEW), primary=True)],
                     loaders=["iris"], game_versions=["1.21.1"])


URL = "https://cdn.modrinth.com/data/bsl/BSL_v10.1.4.zip"


class PackMr:
    """Modrinth falso: conoce BSL (shader) y anota con qué cargador se le pregunta."""
    loaders: list = []
    searches: list = []

    def __init__(self, ua):
        self.session = FakeSession("mr", {URL: FakeResp(body=NEW)})

    def versions_from_hashes(self, sha1s):
        return {h: _version("v1", "10.1.3", SHA_OLD, "BSL_v10.1.3.zip", "u") for h in sha1s if h == SHA_OLD}

    def latest_from_hashes(self, sha1s, loader, game_version):
        PackMr.loaders.append(loader)
        return {h: _version("v2", "10.1.4", hashlib.sha1(NEW).hexdigest(), "BSL_v10.1.4.zip", URL)
                for h in sha1s if h == SHA_OLD}

    def project_versions(self, project_id, loader, game_version):
        PackMr.loaders.append(loader)
        return [_version("v2", "10.1.4", hashlib.sha1(NEW).hexdigest(), "BSL_v10.1.4.zip", URL)]

    def projects(self, ids):
        return {"bsl": {"id": "bsl", "title": "BSL Shaders", "slug": "bsl-shaders", "project_type": "shader"}}

    def project(self, pid):
        return {"id": "bsl", "title": "BSL Shaders", "slug": "bsl-shaders"}

    def search(self, **kw):
        PackMr.searches.append(kw)
        return [{"project_id": "bsl", "slug": "bsl-shaders", "title": "BSL Shaders", "author": "capt",
                 "description": "Shaders", "downloads": 10, "categories": ["iris", "optifine"]}]


@pytest.fixture
def game(tmp_path):
    g = tmp_path / ".minecraft"
    (g / "mods").mkdir(parents=True)
    (g / "shaderpacks").mkdir()
    (g / "shaderpacks" / "BSL_v10.1.3.zip").write_bytes(OLD)
    (g / "shaderpacks" / "BSL_v10.1.3.zip.txt").write_text("x")
    return g


@pytest.fixture
def app(tmp_path, game):
    PackMr.loaders, PackMr.searches = [], []
    a = Api(tmp_path / "s.json", get_key=lambda: (None, None), mr_factory=PackMr,
            run_async=lambda fn: fn(), running=lambda d: [], cache_dir=tmp_path / "cache")
    a.save_setup({"mods_dir": str(game / "mods"), "loader": "neoforge", "minecraft_version": "1.21.1"})
    win = FakeWindow()
    a._attach(win)
    return a, win


def _results(win):
    return [p for e, p in win.events if e == "results"][-1]


def test_scan_shaders_without_touching_the_mods_review(app, game):
    a, win = app
    mod = Resolution(mod=_mod("jei"), status=AL_DIA, project_name="JEI")
    a._results, a._rows, a._row_s = [mod], [mod], ["ok"]  # revisión de mods ya hecha
    assert a.start_scan("shaderpacks") is True
    data = _results(win)
    assert data["kind"] == "shaderpacks"
    assert [(r["id"], r["name"], r["s"], r["from"], r["to"]) for r in data["rows"]] == \
        [(0, "BSL Shaders", "up", "10.1.3", "10.1.4")]
    assert PackMr.loaders == ["shader"]
    assert data["shader_loader"] is None  # no hay Iris ni Oculus entre los mods
    assert data["env"]["mods_dir"] == str(game / "shaderpacks")
    assert a._results == [mod] and a._rows == [mod]  # Diagnóstico, Análisis... siguen viendo los mods


def test_scan_of_a_missing_pack_folder_is_empty(app, game):
    a, win = app
    a.start_scan("resourcepacks")
    data = _results(win)
    assert data["kind"] == "resourcepacks" and data["rows"] == [] and data["missing_folder"] is True
    assert not (game / "resourcepacks").exists()  # revisar no crea nada


def test_scan_rejects_unknown_kind(app):
    a, win = app
    assert a.start_scan("../saves") is False


def test_shader_loader_is_found_among_the_mods(app, game):
    a, win = app
    iris = Resolution(mod=_mod("iris"), status=AL_DIA, project_name="Iris")
    a._results = [iris]
    a.start_scan("shaderpacks")
    assert _results(win)["shader_loader"] == "Iris"


def test_update_a_shader_with_backup_and_undo(app, game):
    a, win = app
    a.start_scan("shaderpacks")
    res = a.apply([0], "shaderpacks")
    assert res == {"ok": True, "total": 1}
    done = [p for e, p in win.events if e == "apply_done"][-1]
    assert done["kind"] == "shaderpacks" and done["updated"] == 1 and done["failed"] == []
    shaders = game / "shaderpacks"
    assert sorted(p.name for p in shaders.iterdir()) == ["BSL_v10.1.3.zip.txt", "BSL_v10.1.4.zip"]
    backup = list_backups(game / "mods")[-1]
    assert (backup / "BSL_v10.1.3.zip").read_bytes() == OLD  # la copia, en mods_backup como siempre
    assert a.apply([0], "shaderpacks")["ok"] is False  # hay que volver a revisar
    undo = a.undo_last()
    assert undo["ok"] and undo["restored"] == 1
    assert sorted(p.name for p in shaders.iterdir()) == ["BSL_v10.1.3.zip", "BSL_v10.1.3.zip.txt"]
    assert sorted(p.name for p in (game / "mods").iterdir()) == []  # la carpeta de mods no se toca


def test_mod_rows_are_not_reachable_from_a_pack_view(app, game):
    a, win = app
    a.start_scan("shaderpacks")
    assert a.apply([0])["ok"] is False  # sin tipo: son mods, y no hay revisión de mods
    assert a.apply([5], "shaderpacks")["ok"] is False
    assert a.apply([-1], "shaderpacks")["ok"] is False  # nada de índices negativos
    assert a.pin_set(0, True, "", "shaderpacks")["ok"] is True
    assert a._settings().pins and "modrinth:bsl" in a._settings().pins


def test_toggles_are_mods_only(app, game):
    a, win = app
    a.start_scan("shaderpacks")
    res = a.mods_set_enabled([0], False)  # el índice 0 no es una fila de mods: no se toca nada
    assert res["rows"] == [] and (game / "shaderpacks" / "BSL_v10.1.3.zip").exists()
    a._rows = list(a._packs["shaderpacks"][0])  # aunque una fila de pack acabara entre las de mods...
    assert a.mods_set_enabled([0], False)["ok"] is False  # ...no está en la carpeta de mods
    assert (game / "shaderpacks" / "BSL_v10.1.3.zip").exists()


def test_explore_by_type_and_shader_loader_warning(app, game):
    a, win = app
    (game / "shaderpacks" / "BSL_v10.1.3.zip").unlink()  # sin shaders instalados
    res = a.explore_search({"kind": "shaderpacks", "category": "magia"})
    assert res["ok"] and [c["name"] for c in res["cards"]] == ["BSL Shaders"]
    assert res["cards"][0]["installed"] is False
    assert PackMr.searches[-1]["loader"] == "shader" and PackMr.searches[-1]["categories"] is None
    assert res["cards"][0]["url"] == "https://modrinth.com/shader/bsl-shaders"
    plan = a.install_plan([{"source": MR, "id": "bsl", "name": "BSL Shaders"}], "shaderpacks")
    assert plan["ok"] and [r["name"] for r in plan["rows"]] == ["BSL Shaders"]
    assert plan["no_shader_loader"] is True  # aviso (con atajo a Iris): sin cargador no se ven


def test_installed_pack_shows_as_installed_without_reviewing_first(app, game):
    a, win = app  # BSL 10.1.3 está en shaderpacks y no se ha abierto Mis mods → Shaders
    res = a.explore_search({"kind": "shaderpacks"})
    assert [(c["name"], c["installed"]) for c in res["cards"]] == [("BSL Shaders", True)]
    assert not [e for e, _ in win.events if e in ("progress", "results")]  # revisión silenciosa
    plan = a.install_plan([{"source": MR, "id": "bsl", "name": "BSL Shaders"}], "shaderpacks")
    assert plan["rows"] == [] and plan["already"] == ["BSL Shaders"]
    assert a.install_start()["ok"] is False  # nunca dos archivos del mismo pack
    assert sorted(p.name for p in (game / "shaderpacks").iterdir()) == ["BSL_v10.1.3.zip", "BSL_v10.1.3.zip.txt"]


def test_pack_check_for_explore_waits_for_other_work(app, game):
    a, win = app
    a._busy.acquire()  # hay una actualización en marcha
    try:
        assert a.install_plan([{"source": MR, "id": "bsl", "name": "BSL"}], "shaderpacks")["ok"] is False
    finally:
        a._busy.release()


def test_install_a_shader_goes_to_shaderpacks(app, game):
    a, win = app
    (game / "shaderpacks" / "BSL_v10.1.3.zip").unlink()
    a._results = [Resolution(mod=_mod("iris"), status=AL_DIA, project_name="Iris")]
    plan = a.install_plan([{"source": MR, "id": "bsl", "name": "BSL Shaders"}], "shaderpacks")
    assert plan["no_shader_loader"] is False  # con Iris no hay aviso
    assert a.install_start()["ok"] is True
    done = [p for e, p in win.events if e == "apply_done"][-1]
    assert done["kind"] == "shaderpacks" and done["added"] == 1
    assert (game / "shaderpacks" / "BSL_v10.1.4.zip").read_bytes() == NEW
    assert list((game / "mods").iterdir()) == []
    assert len(a._results) == 1  # instalar un shader no invalida la revisión de mods


def test_mods_basket_still_needs_a_mods_review(app):
    a, win = app
    assert a.install_plan([{"source": MR, "id": "bsl", "name": "BSL"}])["ok"] is False


def test_pack_review_is_dropped_when_the_folder_changes(app, game, tmp_path):
    a, win = app
    a.start_scan("shaderpacks")
    other = tmp_path / "otra" / ".minecraft" / "mods"
    other.mkdir(parents=True)
    a.save_setup({"mods_dir": str(other), "loader": "neoforge", "minecraft_version": "1.21.1"})
    assert a.apply([0], "shaderpacks")["ok"] is False  # la revisión era de la otra partida
    assert (game / "shaderpacks" / "BSL_v10.1.3.zip").exists()


def test_pack_rows_from_another_folder_are_refused(app, game, tmp_path):
    a, win = app
    a.start_scan("shaderpacks")
    s = a._settings()
    other = tmp_path / "otra" / ".minecraft" / "mods"
    other.mkdir(parents=True)
    s.mods_dir = str(other)  # cambiado por fuera (otro perfil activo): la revisión no se ha borrado
    from mod_updater.settings import save_settings
    save_settings(s, tmp_path / "s.json")
    assert a.apply([0], "shaderpacks")["ok"] is False
    assert (game / "shaderpacks" / "BSL_v10.1.3.zip").exists()


def test_first_shader_creates_the_folder_but_never_the_game_folder(app, game, tmp_path):
    a, win = app
    import shutil
    shutil.rmtree(game / "shaderpacks")  # partida nueva: aún no hay shaderpacks
    a._results = [Resolution(mod=_mod("iris"), status=AL_DIA, project_name="Iris")]
    a.install_plan([{"source": MR, "id": "bsl", "name": "BSL Shaders"}], "shaderpacks")
    assert a.install_start()["ok"] is True
    done = [p for e, p in win.events if e == "apply_done"][-1]
    assert done["failed"] == [] and (game / "shaderpacks" / "BSL_v10.1.4.zip").read_bytes() == NEW


def test_stale_pack_view_cannot_apply_after_a_silent_rescan(app, game):
    a, win = app
    a.start_scan("shaderpacks")
    gen = _results(win)["gen"]
    a._packs = {}  # lo que hace Deshacer (desde Ajustes o al recuperar): las revisiones de packs se descartan
    a.explore_search({"kind": "shaderpacks"})  # Explorar la rehace en silencio
    assert a.apply([0], "shaderpacks", gen)["ok"] is False  # los ids de la vista vieja ya no valen
    a.start_scan("shaderpacks")
    assert a.apply([0], "shaderpacks", _results(win)["gen"])["ok"] is True


def test_file_extension_must_match_the_kind(app, game):
    a, win = app
    import mod_updater.gui.api as api_mod
    a.start_scan("shaderpacks")
    row = a._packs["shaderpacks"][0][0]
    row.new_file_name = "BSL_v10.1.4.jar"  # un pack no puede dejar un .jar en shaderpacks
    a.apply([0], "shaderpacks")
    done = [p for e, p in win.events if e == "apply_done"][-1]
    assert done["updated"] == 0 and done["failed"]
    assert not (game / "shaderpacks" / "BSL_v10.1.4.jar").exists()


def test_no_versions_note_names_the_type_not_the_internal_loader():
    from mod_updater.resolver import loader_label
    assert loader_label("shader") == "Shaders" and loader_label("resourcepack") == "Resource packs"
    assert loader_label("neoforge") == "neoforge"


def test_settings_save_drops_the_explore_basket(app, game, tmp_path):
    a, win = app
    (game / "shaderpacks" / "BSL_v10.1.3.zip").unlink()
    a.install_plan([{"source": MR, "id": "bsl", "name": "BSL Shaders"}], "shaderpacks")
    other = tmp_path / "otra" / ".minecraft" / "mods"
    other.mkdir(parents=True)
    a.save_setup({"mods_dir": str(other), "loader": "neoforge", "minecraft_version": "1.21.1"})
    assert a.install_start()["ok"] is False


# --------------------------------------------------------------------------- hito 12: lo que faltaba probar

URL_OLD = "https://cdn.modrinth.com/data/bsl/BSL_v10.1.2.zip"
OLDER = b"shader mas viejo"


def test_rollback_of_a_shader_stays_in_its_folder_with_backup_and_pin(app, game, monkeypatch):
    a, win = app
    older = MrVersion(id="v0", project_id="bsl", name="10.1.2", version_number="10.1.2", version_type="release",
                      date_published="2026-10-01T00:00:00Z",
                      files=[MrFile(url=URL_OLD, filename="BSL_v10.1.2.zip", sha1=hashlib.sha1(OLDER).hexdigest(),
                                    sha512="", size=len(OLDER), primary=True)], game_versions=["1.21.1"])
    newer = PackMr.project_versions

    def versions(self, project_id, loader, game_version):
        assert loader == "shader"
        return newer(self, project_id, loader, game_version) + [older]

    monkeypatch.setattr(PackMr, "project_versions", versions)
    monkeypatch.setattr(PackMr, "__init__", lambda self, ua: setattr(self, "session", FakeSession("mr", {
        URL: FakeResp(body=NEW), URL_OLD: FakeResp(body=OLDER)})))
    a.start_scan("shaderpacks")
    listed = a.versions_for(0, "shaderpacks")
    assert [v["version"] for v in listed["versions"]] == ["10.1.4", "10.1.2"]
    res = a.rollback(0, "v0", "shaderpacks")
    assert res["ok"] is True
    done = [p for e, p in win.events if e == "apply_done"][-1]
    assert done["kind"] == "shaderpacks" and done["updated"] == 1 and done["failed"] == []
    shaders = game / "shaderpacks"
    assert sorted(p.name for p in shaders.iterdir()) == ["BSL_v10.1.2.zip", "BSL_v10.1.3.zip.txt"]
    assert list((game / "mods").iterdir()) == []  # nada en mods
    backup = list_backups(game / "mods")[-1]
    assert (backup / "BSL_v10.1.3.zip").read_bytes() == OLD
    pin = a._settings().pins["modrinth:bsl"]
    assert pin["version"] == "10.1.2"  # queda fijado
    assert a.undo_last()["ok"]  # y Deshacer lo devuelve todo, también la fijación
    assert sorted(p.name for p in shaders.iterdir()) == ["BSL_v10.1.3.zip", "BSL_v10.1.3.zip.txt"]
    assert "modrinth:bsl" not in (a._settings().pins or {})


def test_interrupted_shader_update_is_restored_into_shaderpacks(app, game):
    a, win = app
    a.start_scan("shaderpacks")
    a.apply([0], "shaderpacks")
    backup = list_backups(game / "mods")[-1]
    data = json.loads((backup / "cambios.json").read_text(encoding="utf-8"))
    assert data["mods_dir"] == str(game / "shaderpacks")
    data["complete"] = False  # como si la app se hubiera cerrado a mitad de la actualización
    data["changes"][0].update(state="pending", ok=False)
    (backup / "cambios.json").write_text(json.dumps(data), encoding="utf-8")
    info = a.interrupted()
    assert info is not None and info["path"] == str(backup)
    res = a.restore_interrupted()
    assert res["ok"] and res["restored"] == 1
    assert sorted(p.name for p in (game / "shaderpacks").iterdir()) == ["BSL_v10.1.3.zip", "BSL_v10.1.3.zip.txt"]
    assert (game / "shaderpacks" / "BSL_v10.1.3.zip").read_bytes() == OLD
    assert list((game / "mods").iterdir()) == []
    assert a.interrupted() is None


# --------------------------------------------------------------------------- pasada de QA (hito 12)

def test_unzipped_packs_are_counted_not_hidden(app, game):
    a, win = app
    rp = game / "resourcepacks"
    (rp / "MiPack").mkdir(parents=True)
    (rp / "MiPack" / "pack.mcmeta").write_text("{}")
    (rp / "otra-carpeta").mkdir()  # sin pack.mcmeta: no es un pack
    a.start_scan("resourcepacks")
    assert _results(win)["folders"] == 1
    sh = game / "shaderpacks" / "MiShader"
    (sh / "shaders").mkdir(parents=True)
    a.start_scan("shaderpacks")
    assert _results(win)["folders"] == 1


def test_a_bisect_does_not_block_pack_updates(app, game):
    a, win = app
    a.start_scan("shaderpacks")
    a._bisect_active = lambda: True  # solo renombra mods: los shaders no le afectan
    assert a.apply([0], "shaderpacks")["ok"] is True
    assert (game / "shaderpacks" / "BSL_v10.1.4.zip").exists()
