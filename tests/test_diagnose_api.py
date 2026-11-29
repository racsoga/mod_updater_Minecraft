"""Hito 4 (v4): diagnóstico a través de la API (pestaña Diagnóstico)."""

import os
import shutil
import time
from datetime import datetime, timedelta
from pathlib import Path

from mod_updater import i18n
from mod_updater.resolver import ACTUALIZABLE, INSTALL, MR, Resolution
from test_diagnose_actions import EMBEDDIUM_MR, SODIUM_MR, candidate
from test_toggle import files, make_jar, res_for

FIX = Path(__file__).parent / "fixtures" / "crash"


def setup_module():
    i18n.set_language("es")


def make_api(tmp_path, monkeypatch, *, reports=("fml_sodium.txt",), mods=(), scanned=True):
    from mod_updater.gui import api as api_mod
    from mod_updater.gui.api import Api
    from mod_updater.settings import Settings, save_settings
    game = tmp_path / ".minecraft"
    d = game / "mods"
    d.mkdir(parents=True)
    (game / "crash-reports").mkdir()
    for i, name in enumerate(reports):
        when = datetime.now() - timedelta(hours=1 + i)
        dst = game / "crash-reports" / f"crash-{when:%Y-%m-%d_%H.%M.%S}-{'fml' if 'fml' in name else 'client'}.txt"
        shutil.copy(FIX / name, dst)
        os.utime(dst, None)
    f = tmp_path / "s.json"
    save_settings(Settings(mods_dir=str(d), setup_done=True), f)
    a = Api(f, get_key=lambda: (None, None), run_async=lambda fn: fn(), cache_dir=tmp_path / "c", running=lambda g: [])
    results = []
    for file_name, mod_id, name, pid in mods:
        make_jar(d / file_name, mod_id)
        r = res_for(d / file_name)
        r.project_name, r.project_id, r.source, r.known_ids = name, pid, MR, {(MR, pid)}
        results.append(r)
    if scanned:
        a._results, a._rows, a._row_s = results, list(results), ["ok"] * len(results)
    old = time.time() - 2 * 86400  # último cambio de la carpeta de mods: hace 2 días
    for f in [d, *d.iterdir()]:
        os.utime(f, (old, old))

    class Finder:
        def __init__(self, *x, **k):
            pass

        def find(self, dep):
            return candidate("Sodium", SODIUM_MR) if dep.id in ("sodium", SODIUM_MR) else None

        def version_date(self, dep):
            return None

        def describe(self, dep):
            return dep.id

    monkeypatch.setattr(api_mod, "DependencyFinder", Finder)
    return a, d


def report_cards(a, index=0):
    a.diag_state()
    return a.diag_report(list(a._diag_states)[index])


SODIUM_MODS = [("iris-flywheel-compat-2.4.0.jar", "irisflw", "Iris Flywheel Compat", "p1"),
               ("createbetterfps-1.1.5.jar", "createbetterfps", "Create Better FPS", "p2"),
               ("iris-1.8.14.jar", "iris", "Iris", "p3"),
               ("embeddium-1.0.15.jar", "embeddium", "Embeddium", EMBEDDIUM_MR)]


def test_new_report_notice(tmp_path, monkeypatch):
    a, d = make_api(tmp_path, monkeypatch, mods=SODIUM_MODS)
    assert a.diag_new()["new"] is True  # crash de hoy, posterior al último cambio, sin ver
    a.diag_state()
    assert a.diag_new()["new"] is False  # abrir la pestaña lo marca como visto
    newer = d.parent / "crash-reports" / f"crash-{datetime.now():%Y-%m-%d_%H.%M.%S}-client.txt"
    shutil.copy(FIX / "client_mixin.txt", newer)
    assert a.diag_new()["new"] is True
    os.utime(d, None)  # se cambian los mods después del crash: ya no es "nuevo"
    assert a.diag_new()["new"] is False


def test_state_with_a_recent_crash_that_still_applies(tmp_path, monkeypatch):
    a, d = make_api(tmp_path, monkeypatch, mods=SODIUM_MODS)
    out = a.diag_state()
    assert out["ok"] and out["scanned"] and out["head"] == "1 problema en tus mods"
    group = out["groups"][0]
    assert group["origin"] == "report" and group["report"]["kind"] == "fml"
    card = group["cards"][0]
    assert [(x["label"], x["primary"]) for x in card["actions"]][0] == ("Cambiar Embeddium por Sodium", True)
    assert all("PC-OSCAR" not in e and "/Users/Ana/" not in e for e in card["evidence"])
    assert out["previous"] == [] and out["history"] == [] and out["last"] is None


def test_crash_before_the_last_change_goes_to_previous(tmp_path, monkeypatch):
    a, d = make_api(tmp_path, monkeypatch, mods=SODIUM_MODS)
    os.utime(d, None)  # la carpeta cambió después del crash
    out = a.diag_state()
    assert out["head"] == "Tus mods están bien" and out["groups"] == []
    assert [x["kind"] for x in out["previous"]] == ["fml"] and out["last"]["state"] == "open"
    cards = a.diag_report(out["previous"][0]["id"])["cards"]
    assert cards[0]["actions"]  # en «Fallos anteriores» se puede arreglar desde ahí


def test_resolved_crash_goes_to_history_and_never_titles_the_tab(tmp_path, monkeypatch):
    a, d = make_api(tmp_path, monkeypatch, mods=[("iris-1.8.14.jar", "iris", "Iris", "p3")])
    out = a.diag_state()  # fml_sodium: lo pedían irisflw y createbetterfps, que ya no están
    assert out["head"] == "Tus mods están bien" and out["groups"] == []
    assert [x["reason"] for x in out["history"]] == ["fixed"] and out["last"]["state"] == "fixed"
    rep = a.diag_report(out["history"][0]["id"])
    assert rep["reason"] == "fixed" and all(c["actions"] == [] for c in rep["cards"])


def test_later_launch_that_reached_the_menu_moves_it_to_history(tmp_path, monkeypatch):
    a, d = make_api(tmp_path, monkeypatch, reports=("client_mixin.txt",),
                    mods=[("irisflw-2.4.jar", "irisflw", "Iris Flywheel Compat", "pi")])
    logs = d.parent / "logs"
    logs.mkdir()
    log = logs / "latest.log"
    log.write_text("[Render thread/INFO] [net.minecraft.client.renderer.texture.TextureAtlas/]: Created atlas\n", encoding="utf-8")
    assert a.diag_state()["problems"] == 1  # sin llegar al menú no cuenta
    log.write_text("[Render thread/INFO] [net.minecraft.client.sounds.SoundEngine/SOUNDS]: Sound engine started\n", encoding="utf-8")
    out = a.diag_state()
    assert out["problems"] == 0 and [x["reason"] for x in out["history"]] == ["launched"]


def test_folder_problem_and_crash_saying_the_same_are_one_card(tmp_path, monkeypatch):
    a, d = make_api(tmp_path, monkeypatch, mods=SODIUM_MODS)
    irisflw = a._results[0].mod
    irisflw.requires_ranges = {"sodium": "[0.6.9,)"}  # el jar también declara que necesita Sodium
    out = a.diag_state()
    assert [g["origin"] for g in out["groups"]][0] == "folder"
    titles = [c["title"] for g in out["groups"] for c in g["cards"]]
    assert titles.count("Falta Sodium") == 1


def test_folder_check_without_reports(tmp_path, monkeypatch):
    a, d = make_api(tmp_path, monkeypatch, reports=(), mods=[("jei.jar", "jei", "JEI", "pj")])
    assert a.diag_state()["head"] == "Tus mods están bien"
    a._results[0].mod.requires_ranges = {"mezz_config": "[1.0,)"}
    out = a.diag_state()
    assert out["head"] == "1 problema en tus mods" and out["groups"][0]["origin"] == "folder"
    assert out["groups"][0]["cards"][0]["title"] == "Falta mezz_config"


def test_swap_action_disables_and_installs(tmp_path, monkeypatch):
    from mod_updater import downloader
    a, d = make_api(tmp_path, monkeypatch, mods=SODIUM_MODS)
    out = report_cards(a)
    monkeypatch.setattr(downloader, "download_verified", lambda res, dest, sf: make_jar(dest, "sodium"))
    done = a.diag_do(out["cards"][0]["actions"][0]["id"])
    assert done["ok"] and done["rows"]
    assert "embeddium-1.0.15.jar.disabled" in files(d) and "Sodium-0.8.13.jar" in files(d)


def test_disable_action_names_and_disables_both(tmp_path, monkeypatch):
    a, d = make_api(tmp_path, monkeypatch, mods=SODIUM_MODS)
    out = report_cards(a)
    act = next(x for x in out["cards"][0]["actions"] if x["label"] == "Desactivar Iris Flywheel Compat y Create Better FPS")
    assert a.diag_do(act["id"])["ok"]
    assert {"iris-flywheel-compat-2.4.0.jar.disabled", "createbetterfps-1.1.5.jar.disabled"} <= set(files(d))


def test_without_scan_it_waits(tmp_path, monkeypatch):
    a, d = make_api(tmp_path, monkeypatch, mods=SODIUM_MODS, scanned=False)
    out = a.diag_state()
    assert out["ok"] and out["scanned"] is False and out["head"] == "Revisando tus mods…" and "groups" not in out


def test_empty_state(tmp_path, monkeypatch):
    a, d = make_api(tmp_path, monkeypatch, reports=(), mods=[("jei.jar", "jei", "JEI", "pj")])
    out = a.diag_state()
    assert out["previous"] == [] and out["history"] == [] and out["last"] is None and a.diag_new()["new"] is False


def test_copy_summary_is_anonymized(tmp_path, monkeypatch):
    a, d = make_api(tmp_path, monkeypatch, mods=SODIUM_MODS)
    copied = []
    a._clipboard = copied.append
    a.diag_state()
    assert a.diag_copy(list(a._diag_states)[0])["ok"]
    text = copied[0]
    assert "Falta Sodium" in text and "Mod irisflw requires sodium" in text
    assert "/Users/Ana/" not in text and "PC-OSCAR" not in text


def test_update_and_versions_actions(tmp_path, monkeypatch):
    a, d = make_api(tmp_path, monkeypatch, reports=("client_mixin.txt",),
                    mods=[("create-6.0.jar", "create", "Create", "pc"), ("irisflw-2.4.jar", "irisflw", "Iris Flywheel Compat", "pi")])
    a._results[0].mod.packages = ["com.simibubi.create"]
    out = report_cards(a)
    card = out["cards"][0]
    assert card["title"] == "Iris Flywheel Compat no encaja con tu versión de Create"
    assert card["note"] == "No hay versión más nueva de Iris Flywheel Compat."
    versions = card["actions"][0]
    assert versions["label"] == "Volver a una versión anterior de Create"
    assert a.diag_do(versions["id"]) == {"ok": True, "open_versions": 0}


# ---------------------------------------------------------------- revisión final

def test_update_action_takes_its_new_dependencies(tmp_path, monkeypatch):
    from mod_updater.deps import DepPlan
    a, d = make_api(tmp_path, monkeypatch, reports=("inventado_sospechoso.txt",),
                    mods=[("storagedrawers-13.jar", "storagedrawers", "Storage Drawers", "sd")])
    r = a._results[0]
    r.status, r.new_version, r.new_file_name, r.download_url = ACTUALIZABLE, "14.0", "storagedrawers-14.jar", "https://cdn.modrinth.com/s.jar"
    lib = candidate("Nueva Lib", "lib")
    lib.required_by = ["Storage Drawers"]
    a._plan = DepPlan(items=[r, lib])
    a._rows, a._row_s = [lib, r], ["dep", "up"]
    started = []
    a._apply = lambda chosen, s, index=None, after=None, **kw: started.append(sorted(x.name for x in chosen))
    out = report_cards(a)
    up = next(x for x in out["cards"][0]["actions"] if x["type"] == "update")
    assert a.diag_do(up["id"])["ok"] and started == [["Nueva Lib", "Storage Drawers"]]


def test_disable_recomputes_dependents_at_click_time(tmp_path, monkeypatch):
    from mod_updater.resolver import Dep
    a, d = make_api(tmp_path, monkeypatch, mods=SODIUM_MODS)
    out = report_cards(a)
    act = next(x for x in out["cards"][0]["actions"] if x["label"] == "Desactivar Iris")
    later = a._results[3]  # Embeddium pasa a depender de Iris después del diagnóstico
    later.current_deps = [Dep(MR, "p3")]
    assert a.diag_do(act["id"])["ok"]
    assert {"iris-1.8.14.jar.disabled", "embeddium-1.0.15.jar.disabled"} <= set(files(d))


def test_action_on_a_file_that_no_longer_exists_is_an_error(tmp_path, monkeypatch):
    a, d = make_api(tmp_path, monkeypatch, mods=SODIUM_MODS)
    out = report_cards(a)
    act = next(x for x in out["cards"][0]["actions"] if x["label"] == "Desactivar Iris")
    (d / "iris-1.8.14.jar").unlink()
    a._results = [r for r in a._results if r.mod.file_name != "iris-1.8.14.jar"]
    a._rows = list(a._results)
    res = a.diag_do(act["id"])
    assert res["ok"] is False and res["message"]


def test_swap_does_not_disable_if_the_install_cannot_be_prepared(tmp_path, monkeypatch):
    from mod_updater.net import ApiError
    a, d = make_api(tmp_path, monkeypatch, mods=SODIUM_MODS)
    out = report_cards(a)

    def offline(items):
        raise ApiError("x", kind="offline")

    monkeypatch.setattr(a, "install_plan", lambda items: {"ok": False, "message": "sin red"})
    res = a.diag_do(out["cards"][0]["actions"][0]["id"])
    assert res["ok"] is False and "embeddium-1.0.15.jar" in files(d)


def test_toggle_failure_has_a_message(tmp_path, monkeypatch):
    a, d = make_api(tmp_path, monkeypatch, mods=SODIUM_MODS)
    out = report_cards(a)
    act = next(x for x in out["cards"][0]["actions"] if x["label"] == "Desactivar Iris")
    make_jar(d / "iris-1.8.14.jar.disabled", "iris")  # el destino ya existe: el renombrado falla
    res = a.diag_do(act["id"])
    assert res["ok"] is False and "Iris" in res["message"]
