# Hito 4 (v4): diagnóstico de crasheos — plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans.

**Goal:** pestaña *Diagnóstico* que lee crash reports y logs del perfil, señala el mod sospechoso con la línea que lo demuestra y ofrece acciones de un clic seguras.

**Spec:** `docs/PLAN_v4.md` §4 + OK del punto de control A (28/11) con 6 cambios: estado vacío y aviso de informe nuevo (pestaña y Mis mods); acciones fusionadas cuando una arregla varios problemas ("Cambiar Embeddium por Sodium"), sin proponer nada que cree un problema nuevo; nombrar los mods en "Desactivar…"; subtítulo "NeoForge no llegó a abrir el juego. Estos son los problemas que ha encontrado."; "Copiar resumen" como botón secundario; si no hay versión más nueva, "Actualizar X" no es la principal y se indica.

**Hechos comprobados:** el `mods.toml` de Sodium 0.8.13 declara `embeddium` como `incompatible` ("Sodium and Embeddium cannot be used together. Please remove Embeddium."). Modrinth no lo declara (Embeddium solo marca Rubidium y TexTrue's Embeddium Options).

## Global Constraints
- Solo lectura de `crash-reports/` y `logs/`; nada se sube a ningún sitio. El resumen copiado quita usuario de Windows, de Minecraft, UUID y tokens.
- Motor por reglas, sin IA. Patrones en `mod_updater/knowledge/crasheos.json`, con tests.
- Textos en es/en. Logs grandes sin congelar (leer como mucho los últimos 8 MB).

## Review Focus
1. Codificación rara (cp1252, bytes nulos) y logs enormes.
2. Un mod referido por modId que no coincide con el nombre del jar (mapeo por `mod_id`/`extra_mod_ids`).
3. Acción que rompe otra cosa: desactivar algo que otros necesitan, instalar algo incompatible con lo instalado.
4. Anonimización: rutas `C:\Users\<x>`, `/C:/Users/<x>/`, `--username`, `--uuid`, `--accessToken`, "Setting user:".
5. Sin revisión de mods hecha: diagnóstico sin acciones y aviso.

---

### Task 1: escáner — `incompatible` y paquetes de cada jar
`scanner.py`: `ModFile.incompatible: list[str]` (modIds de `type="incompatible"`) y `ModFile.packages: list[str]` (prefijos de paquete de las clases, máx. 40). `CACHE_VERSION = 5`.

### Task 2: lectura y anonimización (`diagnose.py`)
`list_reports(game_dir) -> list[dict]` (crash-reports `*.txt` más recientes primero, `logs/latest.log`, `logs/debug.log`; `kind`: `fml`/`client`/`server`/`log`), `read_text(path) -> str` (últimos 8 MB, utf-8 con reemplazo), `anonymize(text) -> str`.

### Task 3: motor de reglas
`analyze(text) -> list[Finding]`: `missing` (requires… not installed), `version` (requires… Currently X is V), `incompatible` (is incompatible with… The reason is), `mixin` (from mod X; ClassNotFoundException → paquete), `frames` (TRANSFORMER/modid@), `oom`, y patrones de `crasheos.json` (duplicados, mod de otro cargador, Java). Cada hallazgo con `evidence` (líneas exactas).

### Task 4: acciones seguras y fusión
`plan_actions(findings, results, finder, knowledge) -> list[Card]`: tarjetas con acciones `install`/`disable`/`swap`/`update`/`versions`. Instalar X solo si no choca con lo activo (`ModFile.incompatible` de lo instalado, `incompatibles` de `crasheos.json`, incompatibilidades de la API); si choca con Y sin dependientes → `swap` "Cambiar Y por X". Desactivar incluye y nombra a los dependientes. Tarjetas con la misma acción principal se fusionan. "Actualizar X" solo principal si hay versión nueva; si no, nota "No hay versión más nueva".

### Task 5: API
`diag_reports()`, `diag_run(report_id)`, `diag_copy(report_id)`, `diag_do(action_id)`, `diag_new()` (informes más nuevos que `Settings.diag_seen`, últimos 14 días) y `diag_seen` al abrir la pestaña.

### Task 6: interfaz
Pestaña tras *Mis mods*, estado vacío, aviso (punto en la pestaña + aviso en Mis mods), tarjetas como el mockup, "Copiar resumen" secundario. Simulador, capturas, Impeccable, CHANGELOG, README.
