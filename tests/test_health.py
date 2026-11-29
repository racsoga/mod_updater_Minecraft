"""Comprobación de la carpeta de mods sin crash (Diagnóstico, «Estado actual») y lo que el escáner
lee de cada jar para ella: rangos, jar-in-jar, type por defecto... Sin falsos positivos."""

import io
import json
import zipfile

from mod_updater import i18n
from mod_updater.health import check_folder, folder_changed
from mod_updater.resolver import AL_DIA, MR, Resolution
from mod_updater.scanner import scan_folder


def setup_module():
    i18n.set_language("es")


def toml(mod_id, version="1.0", deps="", extra_mods=""):
    return (f'modLoader="javafml"\nloaderVersion="[1,)"\nlicense="MIT"\n[[mods]]\nmodId="{mod_id}"\nversion="{version}"\n'
            f'{extra_mods}{deps}')


def dep(owner, mod_id, kind="required", rng="[1,)", side=None):
    line = f'[[dependencies.{owner}]]\nmodId="{mod_id}"\n'
    if kind is not None:
        line += f'type="{kind}"\n'
    if rng is not None:
        line += f'versionRange="{rng}"\n'
    if side:
        line += f'side="{side}"\n'
    return line


def jar_bytes(files: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


def neo(path, mod_id, version="1.0", deps="", nested: dict | None = None, extra_mods=""):
    files = {"META-INF/neoforge.mods.toml": toml(mod_id, version, deps, extra_mods)}
    if nested:
        files["META-INF/jarjar/metadata.json"] = json.dumps({"jars": [{"path": f"META-INF/jarjar/{n}"} for n in nested]})
        for n, data in nested.items():
            files[f"META-INF/jarjar/{n}"] = data
    path.write_bytes(jar_bytes(files))


def check(folder, loader="neoforge", minecraft="1.21.1"):
    mods = scan_folder(folder)
    res = [Resolution(mod=m, status=AL_DIA, source=MR, project_id=m.file_name, project_name=m.mod_name or m.mod_id)
           for m in mods]
    return check_folder(res, loader=loader, minecraft=minecraft)


def kinds(findings):
    return [(f.kind, f.target) for f in findings]


def test_clean_folder_has_no_findings(tmp_path):
    neo(tmp_path / "a.jar", "a", deps=dep("a", "b", rng="[2.0,)") + dep("a", "minecraft", rng="[1.21.1,1.22)"))
    neo(tmp_path / "b.jar", "b", version="2.3.1")
    assert check(tmp_path) == []


def test_missing_required_dependency_names_who_needs_it(tmp_path):
    neo(tmp_path / "mowzies_cataclysm.jar", "mowzies_cataclysm", deps=dep("mowzies_cataclysm", "cataclysm", rng="[2.13,)"))
    neo(tmp_path / "other.jar", "other", deps=dep("other", "cataclysm"))
    found = check(tmp_path)
    assert kinds(found) == [("missing", "cataclysm")]
    assert found[0].mods == ["mowzies_cataclysm", "other"]
    assert "mowzies_cataclysm.jar declara que necesita cataclysm [2.13,)" in found[0].evidence


def test_optional_discouraged_and_server_only_dependencies_are_ignored(tmp_path):
    neo(tmp_path / "a.jar", "a", deps=dep("a", "jei", kind="optional") + dep("a", "x", kind="discouraged")
        + dep("a", "serverlib", side="SERVER"))
    assert check(tmp_path) == []


def test_neoforge_dependency_without_type_is_required(tmp_path):
    neo(tmp_path / "a.jar", "a", deps=dep("a", "lib", kind=None))
    assert kinds(check(tmp_path)) == [("missing", "lib")]


def test_jar_in_jar_and_loader_ids_count_as_present(tmp_path):
    inner = jar_bytes({"META-INF/neoforge.mods.toml": toml("mixinsquared", "0.2.0")})
    deeper = jar_bytes({"META-INF/neoforge.mods.toml": toml("innerlib", "3.0")})
    middle = jar_bytes({"META-INF/neoforge.mods.toml": toml("middle", "1.0"),
                        "META-INF/jarjar/metadata.json": json.dumps({"jars": [{"path": "META-INF/jarjar/deeper.jar"}]}),
                        "META-INF/jarjar/deeper.jar": deeper})
    neo(tmp_path / "host.jar", "host", nested={"inner.jar": inner, "middle.jar": middle})
    neo(tmp_path / "a.jar", "a", deps=dep("a", "mixinsquared", rng="[0.2,)") + dep("a", "innerlib", rng="[3,)")
        + dep("a", "neoforge", rng="[21.1,)") + dep("a", "fml") + dep("a", "java") + dep("a", "mixinextras"))
    assert check(tmp_path) == []


def test_extra_mods_of_the_same_jar_count_as_present(tmp_path):
    neo(tmp_path / "pack.jar", "core", extra_mods='[[mods]]\nmodId="addon"\nversion="1.0"\n')
    neo(tmp_path / "a.jar", "a", deps=dep("a", "addon"))
    assert check(tmp_path) == []


def test_dependency_version_out_of_range(tmp_path):
    neo(tmp_path / "a.jar", "a", deps=dep("a", "b", rng="[2.0,)"))
    neo(tmp_path / "b.jar", "b", version="1.4.2")
    found = check(tmp_path)
    assert kinds(found) == [("version", "b")] and found[0].detail["have"] == "1.4.2"


def test_unreadable_range_or_version_is_not_reported(tmp_path):
    neo(tmp_path / "a.jar", "a", deps=dep("a", "b", rng="[${b_version},)") + dep("a", "c", rng="[1.21,1.21z)"))
    neo(tmp_path / "b.jar", "b", version="0.1")
    neo(tmp_path / "c.jar", "c", version="${file.jarVersion}")  # sin MANIFEST: versión desconocida
    neo(tmp_path / "d.jar", "d", deps=dep("d", "c", rng="[5,)"))
    assert check(tmp_path) == []


def test_minecraft_range_of_the_base_version_is_accepted(tmp_path):
    # Caso real: JEI pide "[1.21, 1.21.1)" y NeoForge lo carga en la 1.21.1.
    neo(tmp_path / "jei.jar", "jei", deps=dep("jei", "minecraft", rng="[1.21, 1.21.1)"))
    assert check(tmp_path) == []
    neo(tmp_path / "old.jar", "old", deps=dep("old", "minecraft", rng="[1.20.1,1.20.2)"))
    found = check(tmp_path)
    assert kinds(found) == [("version", "minecraft")] and found[0].mods == ["old"]


def test_incompatible_only_with_type_incompatible_and_in_range(tmp_path):
    neo(tmp_path / "iris.jar", "iris", deps=dep("iris", "embeddium", kind="incompatible", rng="[0.0.1,)"))
    neo(tmp_path / "embeddium.jar", "embeddium", version="1.0.15")
    assert kinds(check(tmp_path)) == [("incompatible", "embeddium")]
    neo(tmp_path / "iris.jar", "iris", deps=dep("iris", "embeddium", kind="incompatible", rng="(,1.0]"))
    assert check(tmp_path) == []  # la versión instalada está fuera del rango incompatible
    neo(tmp_path / "iris.jar", "iris", deps=dep("iris", "embeddium", kind="discouraged", rng="*"))
    assert check(tmp_path) == []


def test_duplicate_mod_ids_and_disabled_copies(tmp_path):
    neo(tmp_path / "jei-19.20.jar", "jei", version="19.20")
    neo(tmp_path / "jei-19.21.jar", "jei", version="19.21")
    found = check(tmp_path)
    assert kinds(found) == [("duplicate", None)] and found[0].detail["files"] == ["jei-19.20.jar", "jei-19.21.jar"]
    (tmp_path / "jei-19.20.jar").rename(tmp_path / "jei-19.20.jar.disabled")
    assert check(tmp_path) == []


def test_mods_of_another_loader(tmp_path):
    (tmp_path / "sodium-fabric.jar").write_bytes(jar_bytes({"fabric.mod.json": json.dumps({"id": "sodium", "version": "0.6"})}))
    (tmp_path / "old-forge.jar").write_bytes(jar_bytes({"META-INF/mods.toml": toml("oldforge")}))
    assert sorted(f.detail["file"] for f in check(tmp_path) if f.kind == "wrong_loader") == ["old-forge.jar", "sodium-fabric.jar"]
    assert [f.kind for f in check(tmp_path, minecraft="1.20.4")] == ["wrong_loader"]  # hasta la 1.20.4 leía mods.toml
    assert check(tmp_path, loader="fabric", minecraft="1.21.1")[0].detail["file"] == "old-forge.jar"


def test_fabric_depends_breaks_and_provides(tmp_path):
    def fabric(name, data):
        (tmp_path / name).write_bytes(jar_bytes({"fabric.mod.json": json.dumps(data)}))
    fabric("api.jar", {"id": "fabric-api", "version": "0.100.0", "provides": ["fabric"]})
    fabric("a.jar", {"id": "a", "version": "1", "depends": {"fabric": "*", "fabricloader": ">=0.15", "minecraft": "~1.21"},
                     "recommends": {"modmenu": "*"}})
    assert check(tmp_path, loader="fabric") == []
    fabric("b.jar", {"id": "b", "version": "1", "breaks": {"a": "*"}, "depends": {"c": ">=2"}})
    assert sorted(kinds(check(tmp_path, loader="fabric"))) == [("incompatible", "a"), ("missing", "c")]


def test_folder_changed_sees_renames(tmp_path):
    import os
    neo(tmp_path / "a.jar", "a")
    os.utime(tmp_path / "a.jar", (1_000_000, 1_000_000))
    os.utime(tmp_path, (1_000_000, 1_000_000))
    assert folder_changed(tmp_path) == 1_000_000
    (tmp_path / "a.jar").rename(tmp_path / "a.jar.disabled")  # activar/desactivar cambia la carpeta
    assert folder_changed(tmp_path) > 1_000_000
    assert folder_changed(tmp_path / "no-existe") == 0.0


def test_old_cache_keeps_hashes_and_rereads_metadata(tmp_path, monkeypatch):
    from mod_updater import scanner
    folder = tmp_path / "mods"
    folder.mkdir()
    neo(folder / "a.jar", "a", deps=dep("a", "b"))
    cache = tmp_path / "cache.json"
    scan_folder(folder, cache)
    data = json.loads(cache.read_text(encoding="utf-8"))
    data["version"] = 5  # caché de la versión anterior: sin rangos ni jar-in-jar
    for e in data["entries"].values():
        e.pop("requires_ranges", None)
    cache.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(scanner, "file_hashes", lambda path: (_ for _ in ()).throw(AssertionError("no recalcular")))
    (mod,) = scan_folder(folder, cache)
    assert mod.requires_ranges == {"b": "[1,)"} and mod.sha1
