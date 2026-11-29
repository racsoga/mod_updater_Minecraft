"""Diagnóstico al día: un informe viejo se contrasta con la revisión actual de los mods. Lo que ya
no pasa (el mod que fallaba ya no está, la dependencia ya está instalada...) sale como «Ya no
pasa», sin acciones, y al final."""

from mod_updater import i18n
from mod_updater.diagnose import analyze, plan_cards
from mod_updater.knowledge import load_knowledge
from test_diagnose_actions import SODIUM_CASE, cards_for, inst

# Caso real (crash del 28/11): mowzies_cataclysm pedía Cataclysm; después se quitó ese mod.
CATACLYSM = ("-- Mod loading issue for: mowzies_cataclysm --\n"
             "\tFailure message: Mod mowzies_cataclysm requires cataclysm 2.13 or above\n"
             "\t\tCurrently, cataclysm is not installed\n")


def setup_module():
    i18n.set_language("es")


def plan(text, results, lookup=lambda m: None):
    return plan_cards(analyze(text), results, lookup=lookup, knowledge=load_knowledge())


def test_missing_dependency_of_a_mod_that_is_gone_is_resolved():
    cards = plan(CATACLYSM, [inst("Mowzie's Mobs", "mowziesmobs")], lookup=lambda m: 1 / 0)  # no se busca nada
    assert [c.kind for c in cards] == ["resolved"]
    assert cards[0].actions == []
    assert "mowzies_cataclysm" in cards[0].why and "ya no" in cards[0].why


def test_missing_dependency_now_installed_is_resolved():
    cards = plan(CATACLYSM, [inst("Mowzie's Cataclysm", "mowzies_cataclysm"), inst("L_Ender's Cataclysm", "cataclysm")])
    assert [c.kind for c in cards] == ["resolved"]
    assert "L_Ender's Cataclysm" in cards[0].why


def test_missing_dependency_still_missing_is_not_resolved():
    cards = plan(CATACLYSM, [inst("Mowzie's Cataclysm", "mowzies_cataclysm")])
    assert [c.kind for c in cards] == ["missing"]


def test_needer_disabled_counts_as_gone():
    cards = plan(CATACLYSM, [inst("Mowzie's Cataclysm", "mowzies_cataclysm", disabled=True)])
    assert [c.kind for c in cards] == ["resolved"]


def test_incompatibility_with_a_mod_no_longer_active_is_resolved():
    # Sodium sigue faltando (card real), pero Embeddium ya está desactivado: esa parte ya no pasa.
    case = [r for r in SODIUM_CASE if r.mod.mod_id != "embeddium"] + [inst("Embeddium", "embeddium", disabled=True)]
    cards = cards_for("fml_sodium.txt", case)
    kinds = [c.kind for c in cards]
    assert kinds[0] == "missing" and kinds[-1] == "resolved"  # lo resuelto, al final


def test_version_changed_since_the_report_is_resolved():
    text = "Mod create_addon requires create 6.0 or above\n\tCurrently, create is 0.5.1\n"
    create = inst("Create", "create")
    create.mod.version = "6.0.4"
    cards = plan(text, [inst("Addon", "create_addon"), create])
    assert [c.kind for c in cards] == ["resolved"] and "6.0.4" in cards[0].why
    create.mod.version = "0.5.1"
    assert [c.kind for c in plan(text, [inst("Addon", "create_addon"), create])] == ["version"]


def test_suspect_that_is_gone_is_resolved():
    cards = cards_for("client_mixin.txt", [inst("Create", "create")])
    assert cards and [c.kind for c in cards] == ["resolved"] * len(cards)
    assert any("irisflw" in c.why for c in cards)


def test_without_scan_nothing_is_marked_resolved():
    assert [c.kind for c in plan(CATACLYSM, [])] == ["missing"]


def test_api_head_when_everything_is_resolved(tmp_path, monkeypatch):
    from test_diagnose_api import make_api
    a, d = make_api(tmp_path, monkeypatch, mods=[("iris-1.8.14.jar", "iris", "Iris", "p3")])
    # fml_sodium: lo pedían irisflw y createbetterfps (ya no están) y Embeddium ya no está.
    out = a.diag_run(a.diag_reports()["reports"][0]["id"])
    assert out["ok"] and out["head"] == "Este informe ya no se aplica"
    assert all(c["kind"] == "resolved" and not c["actions"] for c in out["cards"])
