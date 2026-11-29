# Hito 2 (v4): activar y desactivar mods — plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans. Pasos con casillas (`- [ ]`).

**Goal:** desactivar (`x.jar` → `x.jar.disabled`) y activar mods desde Mis mods, sin borrar nada, con Deshacer.

**Architecture:** el escáner lista también `*.jar.disabled` (`ModFile.disabled`). Activar/desactivar son dos `kind` nuevos de `Resolution` (`ENABLE`/`DISABLE`) que pasan por `apply_updates`, así quedan en `cambios.json` y Deshacer los revierte. `deps.dependents_of` calcula qué mods activos dejarían de cargar.

**Tech Stack:** Python 3 (pytest), pywebview, JS sin framework.

**Spec:** `docs/PLAN_v4.md`, sección 2.

## Global Constraints
- Nunca se borra un jar: solo se renombra. Se bloquea con Minecraft abierto (`apply.minecraft_open`).
- Textos en `es.json` y `en.json` con las mismas claves; plurales `_one`/`_other`.
- Tests sin red; carpeta real de mods intacta.

## Review Focus
1. `a.jar` y `a.jar.disabled` a la vez → al activar, no sobrescribir: error claro por fila.
2. Mayúsculas (`X.JAR.DISABLED`) y dobles extensiones (`x.jar.disabled.disabled`, `x.zip.disabled`): solo cuenta `.jar.disabled` exacto (sin distinguir mayúsculas).
3. Caché del escáner: desactivar no debe obligar a recalcular hashes (clave con el nombre sin `.disabled`).
4. Actualizar un desactivado → el nuevo se llama `<nuevo>.jar.disabled`; Deshacer lo devuelve.
5. Deshacer de un cambio enable/disable con el archivo movido a mano → error por fila, sin excepción.

---

### Task 1: escáner y modelo
**Files:** `mod_updater/scanner.py`, `mod_updater/resolver.py`, `tests/test_toggle.py`
- [ ] `is_mod_file(name) -> bool` (`.jar` o `.jar.disabled`, sin mayúsculas); `ModFile.disabled` (propiedad) y `ModFile.enabled_name`.
- [ ] `scan_folder` usa `is_mod_file`; clave de caché con `enabled_name`.
- [ ] `resolver.ENABLE = "enable"`, `DISABLE = "disable"`.
- [ ] Tests: escaneo con desactivados, mayúsculas, dobles extensiones, caché reutilizada tras renombrar.

### Task 2: renombrado, registro y Deshacer
**Files:** `mod_updater/downloader.py`, locales, `tests/test_toggle.py`
- [ ] `apply_one` despacha `ENABLE`/`DISABLE` a `_toggle_one(res, mods_dir, before_change)`: destino ocupado → `Outcome(False, t("dl.exists"))`.
- [ ] Actualizar un mod desactivado: destino `new_file_name + ".disabled"`.
- [ ] `Changelog._entry` acción `enable`/`disable`; `cambios.txt` con `log.enabled`/`log.disabled`.
- [ ] `undo_backup`: para enable/disable renombra `new_file` → `old_file` (conflicto → `undo.conflict`).
- [ ] Tests: ida y vuelta, destino ocupado, actualizar desactivado, Deshacer.

### Task 3: dependientes
**Files:** `mod_updater/deps.py`, `tests/test_toggle.py`
- [ ] `dependents_of(results, targets) -> list[Resolution]`: mods **activos** (no en `targets`, no desactivados) que necesitan alguno, recursivo. Reutiliza la comprobación de `keep_needed` (`_needs`).
- [ ] `plan_with_dependencies`: los desactivados no generan avisos de "roto" ni instalaciones por sus dependencias actuales.
- [ ] Tests: librería con 4 dependientes, indirectos, desactivados no cuentan.

### Task 4: API
**Files:** `mod_updater/gui/api.py`, `tests/test_toggle.py`
- [ ] Fila: `"off": bool`, `"file": str`.
- [ ] `mods_set_enabled(ids: list[int], enabled: bool, dependents: str = "ask") -> dict`: Minecraft abierto → `reason: "minecraft"`; al desactivar con dependientes y `"ask"` → `{ok: False, reason: "dependents", names, message}`; `"with"` los incluye; `"only"` ignora. Al activar, activa también las librerías desactivadas que necesitan (`also`). Ejecuta `apply_updates`, poda copias, actualiza `r.mod` en memoria y devuelve `{ok, rows: [{id, off}], also, failed, backup}`.
- [ ] Tests: Minecraft abierto, aviso de librería, con dependientes, activar con su librería, filas actualizadas.

### Task 5: Análisis y exportar
**Files:** `mod_updater/analysis.py`, `mod_updater/modlist.py`, tests existentes
- [ ] `analyze`: los desactivados fuera de las estadísticas; `totals.disabled`.
- [ ] `.mrpack` excluye desactivados; `.modlist.json` añade `"activo": false`.

### Task 6: interfaz
**Files:** `app.js`, `index.html`, `styles.css`, `dev-mock.js`, locales
- [ ] Interruptor (`role="switch"`) por fila instalada; fila desactivada atenuada con etiqueta *Desactivado*; filtro *Desactivados*.
- [ ] Modo "Activar/desactivar varios": casillas en todas las filas instaladas y barra con *Desactivar N* / *Activar N* / *Cancelar*.
- [ ] Aviso de librería en diálogo: *Desactivar también esos* / *Solo esta* / *Cancelar*.
- [ ] Simulador + capturas; CHANGELOG y README.
