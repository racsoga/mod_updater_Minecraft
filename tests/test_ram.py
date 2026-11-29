"""Hito 10 (v4): recomendación de memoria (sin red; la RAM del PC se simula)."""

import json
from pathlib import Path

import pytest

from mod_updater import ram
from mod_updater.gui.api import Api


# --------------------------------------------------------------------------- regla

@pytest.mark.parametrize("mods, tier, rec", [(0, "vanilla", 4), (1, "light", 6), (99, "light", 6),
                                             (100, "heavy", 8), (250, "heavy", 8)])
def test_tiers_by_active_mods_on_a_16gb_pc(mods, tier, rec):
    a = ram.advise(mods, 16)
    assert (a.tier, a.recommended_gb, a.low_ram) == (tier, rec, False)
    assert a.tier_range == {"vanilla": (2, 4), "light": (4, 6), "heavy": (6, 10)}[tier]


@pytest.mark.parametrize("total, cap", [(2, 1.5), (4, 1.5), (5, 3.75), (6, 4), (8, 4), (10, 6), (12, 8), (16, 12), (32, 12)])
def test_cap_by_total_ram(total, cap):
    assert ram.cap_for(total) == cap  # [CF]: 4 GB → 1,5; 8 GB → 3–4; más: dejar 4 GB; nunca >75 % ni >12


def test_low_ram_pc_gets_less_and_a_warning():
    a = ram.advise(150, 8)  # modpack grande en un PC de 8 GB
    assert a.recommended_gb == 4 and a.low_ram is True and a.arg == "-Xmx4G"
    b = ram.advise(30, 4)
    assert b.recommended_gb == 1.5 and b.arg == "-Xmx1536M" and b.low_ram is True


def test_profile_without_mods():
    a = ram.advise(0, 16)
    assert a.tier == "vanilla" and a.recommended_gb == 4 and not a.warnings


def test_unknown_total_ram_still_recommends_by_mods():
    a = ram.advise(120, None)
    assert a.recommended_gb == 8 and a.cap_gb is None and a.low_ram is False


def test_warnings_about_the_current_allocation():
    assert ram.advise(90, 32, current_gb=16).warnings == ["too_much"]  # más no siempre es mejor
    assert ram.advise(90, 8, current_gb=6).warnings == ["over_cap"]  # deja poco a Windows
    assert ram.advise(90, 16, current_gb=2).warnings == ["too_little"]
    assert ram.advise(90, 16, current_gb=6).warnings == []


def test_parse_xmx():
    assert ram.parse_xmx("-XX:+UseG1GC -Xmx2G -Xmn128M") == 2
    assert ram.parse_xmx("-Xmx4096M") == 4
    assert ram.parse_xmx("-Xmx2G -Xmx6g") == 6  # el último manda
    assert ram.parse_xmx("-Xms1G") is None and ram.parse_xmx(None) is None


def test_active_mods_ignores_disabled_and_other_files(tmp_path):
    for n in ("a.jar", "b.JAR", "c.jar.disabled", "d.zip", "notas.txt"):
        (tmp_path / n).write_bytes(b"x")
    (tmp_path / "carpeta.jar").mkdir()
    assert ram.active_mods(tmp_path) == 2
    assert ram.active_mods(tmp_path / "no-existe") == 0


# --------------------------------------------------------------------------- launcher oficial (solo lectura)

def _launcher(tmp_path, profiles):
    d = tmp_path / ".minecraft"
    d.mkdir(exist_ok=True)
    (d / "launcher_profiles.json").write_text(json.dumps({"profiles": profiles}), encoding="utf-8")
    return d


def test_launcher_profile_for_the_game_folder(tmp_path):
    other = tmp_path / "instancias" / "neo"
    d = _launcher(tmp_path, {
        "a": {"name": "Vanilla", "lastUsed": "2026-11-01T10:00:00Z", "javaArgs": "-Xmx2G"},
        "b": {"name": "NeoForge", "gameDir": str(other), "lastUsed": "2026-11-20T10:00:00Z", "javaArgs": "-Xmx10G -XX:+UseG1GC"},
        "c": {"name": "NeoForge viejo", "gameDir": str(other), "lastUsed": "2026-10-01T10:00:00Z", "javaArgs": "-Xmx3G"},
    })
    before = (d / "launcher_profiles.json").read_bytes()
    assert ram.launcher_profile(d, other)["name"] == "NeoForge"  # el usado más recientemente
    assert ram.launcher_profile(d, other)["xmx"] == 10
    assert ram.launcher_profile(d, d)["name"] == "Vanilla"  # sin gameDir: la carpeta del launcher
    assert ram.launcher_profile(d, tmp_path / "otra") is None
    assert (d / "launcher_profiles.json").read_bytes() == before  # nunca se modifica


def test_launcher_profile_without_java_args_or_file(tmp_path):
    d = _launcher(tmp_path, {"a": {"name": "Última versión"}})
    assert ram.launcher_profile(d, d)["xmx"] is None
    assert ram.launcher_profile(tmp_path / "no-hay", d) is None
    (d / "launcher_profiles.json").write_text("{roto", encoding="utf-8")
    assert ram.launcher_profile(d, d) is None


# --------------------------------------------------------------------------- API

@pytest.fixture
def app(tmp_path):
    game = tmp_path / ".minecraft"
    mods = game / "mods"
    mods.mkdir(parents=True)
    for i in range(120):
        (mods / f"m{i}.jar").write_bytes(b"x")
    (mods / "off.jar.disabled").write_bytes(b"x")
    a = Api(tmp_path / "s.json", get_key=lambda: (None, None), run_async=lambda fn: fn(), running=lambda d: [],
            cache_dir=tmp_path / "cache", ram_total=lambda: 16)
    a.save_setup({"mods_dir": str(mods), "loader": "neoforge", "minecraft_version": "1.21.1"})
    a._launcher_dir = game
    return a, game


def test_api_ram_info(app):
    a, game = app
    (game / "launcher_profiles.json").write_text(json.dumps({"profiles": {"x": {"name": "NeoForge 1.21.1", "javaArgs": "-Xmx2G"}}}))
    r = a.ram_info()
    assert r["ok"] and r["mods"] == 120 and r["total_gb"] == 16
    assert (r["tier"], r["range"], r["recommended_gb"], r["arg"]) == ("heavy", [6, 10], 8, "-Xmx8G")
    assert r["current_gb"] == 2 and r["profile"] == "NeoForge 1.21.1" and r["warnings"] == ["too_little"]
    assert {s["name"] for s in r["sources"]} == {"CurseForge", "Enigmatica", "ModdedMC Wiki", "allthings.how"}


def test_api_ram_info_without_launcher_or_ram(app, tmp_path):
    a, game = app
    a._ram_total = lambda: None
    r = a.ram_info()
    assert r["ok"] and r["total_gb"] is None and r["current_gb"] is None and r["profile"] is None
    assert r["recommended_gb"] == 8


def test_oom_card_links_to_the_memory_panel():
    from mod_updater import diagnose as diag
    findings = diag.analyze("java.lang.OutOfMemoryError: Java heap space\n")
    cards = diag.plan_cards(findings, [], lookup=lambda m: None, knowledge={"solapamientos": []})
    oom = next(c for c in cards if c.kind == "oom")
    assert [a.type for a in oom.actions] == ["ram"]


def test_diag_ram_action_opens_the_panel(app):
    a, game = app
    from mod_updater import diagnose as diag
    act = diag.Action("ram", "x")
    a._diag_actions = {"7": act}
    assert a.diag_do("7") == {"ok": True, "open_ram": True}



# --------------------------------------------------------------------------- revisión independiente

def test_following_the_advice_on_a_low_ram_pc_gives_no_warning():
    assert ram.advise(150, 8, current_gb=4).warnings == []  # recomienda 4: tener 4 no es "poco"
    assert ram.advise(30, 4, current_gb=1.5).warnings == []
    assert ram.advise(150, 8, current_gb=3).warnings == ["too_little"]


def test_profile_without_xmx_uses_the_launcher_default():
    a = ram.advise(120, 16, current_gb=None, has_profile=True, default_gb=2)
    assert (a.current_gb, a.current_is_default, a.warnings) == (2, True, ["too_little"])
    assert ram.advise(0, 16, None, has_profile=True, default_gb=2).warnings == []  # vanilla: 2 GB valen
    b = ram.advise(120, 16, None, has_profile=False, default_gb=2)  # sin perfil no se sabe
    assert (b.current_gb, b.warnings) == (None, [])


@pytest.mark.parametrize("version, gb", [("1.21.1", 2), ("1.20.1", 2), ("1.21.11", 2), ("26.1", 4), ("26.1.2", 4),
                                         ("26.3", 4), ("26.1-snapshot-1", 2), ("26.1-snapshot-2", 4), ("", 2)])
def test_launcher_default_memory_by_version(version, gb):
    assert ram.launcher_default_gb(version) == gb  # 2 GB hasta 1.21.x; 4 GB desde 26.1-snapshot-2


def test_store_launcher_profiles_are_read_too(tmp_path):
    d = _launcher(tmp_path, {"a": {"name": "Viejo", "lastUsed": "2026-01-01T10:00:00Z", "javaArgs": "-Xmx3G"}})
    (d / "launcher_profiles_microsoft_store.json").write_text(json.dumps({"profiles": {
        "b": {"name": "Store", "lastUsed": "2026-11-27T10:00:00Z", "javaArgs": "-Xmx7G"}}}))
    assert ram.launcher_profile(d, d)["name"] == "Store"  # el launcher usado más recientemente
    (d / "launcher_profiles.json").write_text(json.dumps({"profiles": {
        "a": {"name": "Nuevo", "lastUsed": "2026-11-28T10:00:00Z", "javaArgs": "-Xmx5G"}}}))
    assert ram.launcher_profile(d, d)["name"] == "Nuevo"
    (d / "launcher_profiles.json").unlink()  # solo el de Store
    assert ram.launcher_profile(d, d)["xmx"] == 7
    (d / "launcher_profiles_microsoft_store.json").unlink()
    assert ram.launcher_profile(d, d) is None


def test_store_file_missing_or_broken_does_not_fail(tmp_path):
    d = _launcher(tmp_path, {"a": {"name": "Normal", "javaArgs": "-Xmx4G"}})
    assert ram.launcher_profile(d, d)["name"] == "Normal"  # sin _microsoft_store
    (d / "launcher_profiles_microsoft_store.json").write_text("{roto")
    assert ram.launcher_profile(d, d)["name"] == "Normal"


def test_api_profile_without_xmx_reports_the_default(app):
    a, game = app
    (game / "launcher_profiles.json").write_text(json.dumps({"profiles": {"x": {"name": "NeoForge", "lastVersionId": "neoforge-21.1.1"}}}))
    r = a.ram_info()
    assert (r["current_gb"], r["current_default"], r["warnings"]) == (2, True, ["too_little"])  # perfil 1.21.1


def test_profile_of_the_configured_loader_wins_over_the_last_used_vanilla(tmp_path):
    d = _launcher(tmp_path, {
        "v": {"name": "", "type": "latest-release", "lastVersionId": "latest-release", "lastUsed": "2026-11-27T10:00:00Z"},
        "n": {"name": "NeoForge", "type": "custom", "lastVersionId": "neoforge-21.1.200", "lastUsed": "2026-11-20T10:00:00Z",
              "javaArgs": "-Xmx10G"},
    })
    assert ram.launcher_profile(d, d, loader="neoforge")["name"] == "NeoForge"
    assert ram.launcher_profile(d, d)["type"] == "latest-release"  # sin cargador: el último usado


def test_unnamed_launcher_profiles_get_a_readable_name(app):
    a, game = app
    (game / "launcher_profiles.json").write_text(json.dumps({"profiles": {
        "v": {"name": "", "type": "latest-release", "lastVersionId": "latest-release", "javaArgs": "-Xmx2G"}}}))
    assert a.ram_info()["profile"] == "Última versión"


def test_launcher_file_quirks(tmp_path):
    d = tmp_path / ".minecraft"
    d.mkdir()
    rel = {"profiles": {"r": {"name": "Rel", "gameDir": "instancias/neo/", "javaArgs": "-Xmx6G"},
                        "bad": {"name": {"x": 1}, "gameDir": str(tmp_path / "otra"), "javaArgs": ["-Xmx4G"]}}}
    (d / "launcher_profiles.json").write_text(json.dumps(rel), encoding="utf-8-sig")  # con BOM
    assert ram.launcher_profile(d, d / "instancias" / "neo")["xmx"] == 6  # relativo a la carpeta del launcher
    p = ram.launcher_profile(d, tmp_path / "otra")  # mal formado: sin romper nada
    assert p["xmx"] is None and p["name"] == ""


@pytest.mark.parametrize("args, gb", [("-Xmx4096", 4096 / 1024**3), ("-Xmx1T", 1024), ("-Dx=a-Xmx9G", None),
                                      ("-Xmx1.5G", None), ("-xmx4G", None), ("-Xmx8g -Xms2G", 8)])
def test_parse_xmx_edge_cases(args, gb):
    assert ram.parse_xmx(args) == gb


def test_total_ram_is_unknown_off_windows(monkeypatch):
    monkeypatch.setattr(ram.os, "name", "posix")
    assert ram.total_ram_gb() is None


def test_broken_launcher_data_never_breaks_the_panel(app, monkeypatch):
    a, game = app
    monkeypatch.setattr(ram, "launcher_profile", lambda *x, **k: 1 / 0)
    r = a.ram_info()
    assert r["ok"] and r["profile"] is None
