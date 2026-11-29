# Code signing policy · Política de firma de código

*English below.*

## Español

**Estado:** los ejecutables de las Releases **aún no están firmados**. Se pidió un certificado gratuito para proyectos de código abierto y de momento no se ha concedido; se volverá a pedir más adelante.

### Cómo ejecutarlo igualmente
- **SmartScreen** ("Windows protegió tu PC"): pulsa **Más información → Ejecutar de todas formas**.
- **Microsoft Defender u otro antivirus lo bloquea**: en *Seguridad de Windows → Protección antivirus y contra amenazas → Historial de protección*, despliega el aviso de `ModUpdater.exe` y elige **Acciones → Permitir en el dispositivo**. También puedes usar la versión en carpeta (`ModUpdater-…-carpeta.zip`).
- **Antes de abrirlo, compruébalo:** el SHA-256 de tu archivo (`Get-FileHash .\ModUpdater.exe -Algorithm SHA256` en PowerShell) debe coincidir con el de las notas de la Release, que también enlazan el informe de VirusTotal de ese archivo exacto.

### Qué se firmará
- Solo los ejecutables de Mod Updater (`ModUpdater.exe` y el de la versión en carpeta) compilados por GitHub Actions (`.github/workflows/release.yml`) a partir del código de este repositorio, al crear la etiqueta `vX.Y.Z`.
- Nunca binarios compilados a mano ni de otros proyectos. Las librerías de terceros se incluyen tal como las publican sus autores.

### Equipo y funciones
| Función | Quién |
|---|---|
| Autor (puede cambiar el código sin revisión adicional) | [Oscar Gonzalez (@racsoga)](https://github.com/racsoga) |
| Revisor (todo cambio de alguien de fuera del equipo pasa por un pull request revisado) | [Oscar Gonzalez (@racsoga)](https://github.com/racsoga) |
| Aprobador (aprueba a mano cada firma) | [Oscar Gonzalez (@racsoga)](https://github.com/racsoga) |

La rama `main` está protegida: todo cambio entra por pull request y con los tests en verde. Es obligatorio que todo el equipo use autenticación en dos pasos en GitHub.

### Privacidad
Este programa solo se conecta a CurseForge y Modrinth para hacer lo que pide el usuario (enviando solo la huella de cada `.jar` o `.zip`, nunca archivos ni datos personales) y, una vez al día como mucho, a `api.github.com` para avisar de versiones nuevas; este aviso viene activado y se desactiva en *Ajustes*. Sin telemetría. Detalle en la sección [Privacidad del README](README.md#privacidad). Políticas de terceros: [CurseForge (Overwolf)](https://www.overwolf.com/legal/privacy/), [Modrinth](https://modrinth.com/legal/privacy), [GitHub](https://docs.github.com/site-policy/privacy-policies/github-general-privacy-statement).

## English

**Status:** release executables are **not signed yet**. A free open-source certificate was requested and hasn't been granted for now; it will be requested again later.

### How to run it anyway
- **SmartScreen** ("Windows protected your PC"): press **More info → Run anyway**.
- **Microsoft Defender or another antivirus blocks it**: in *Windows Security → Virus & threat protection → Protection history*, expand the `ModUpdater.exe` entry and choose **Actions → Allow on device**. You can also use the folder build (`ModUpdater-…-carpeta.zip`).
- **Check it before opening it:** your file's SHA-256 (`Get-FileHash .\ModUpdater.exe -Algorithm SHA256` in PowerShell) must match the one in the release notes, which also link the VirusTotal report for that exact file.

### What will be signed
- Only Mod Updater's own executables (`ModUpdater.exe` and the one in the folder build), built by GitHub Actions (`.github/workflows/release.yml`) from this repository's source when a `vX.Y.Z` tag is created.
- Never hand-built binaries or binaries from other projects. Third-party libraries are included as their authors publish them.

### Team and roles
| Role | Who |
|---|---|
| Author (may change the code without extra review) | [Oscar Gonzalez (@racsoga)](https://github.com/racsoga) |
| Reviewer (every change from outside the team goes through a reviewed pull request) | [Oscar Gonzalez (@racsoga)](https://github.com/racsoga) |
| Approver (manually approves every signing request) | [Oscar Gonzalez (@racsoga)](https://github.com/racsoga) |

The `main` branch is protected: every change goes through a pull request with passing tests. Multi-factor authentication on GitHub is required for every team member.

### Privacy
This program only connects to CurseForge and Modrinth to do what the user asks (sending only each `.jar` or `.zip` file's fingerprint, never files or personal data) and, at most once a day, to `api.github.com` to announce new versions; this check is on by default and can be turned off in *Settings*. No telemetry. Details in the README's [Privacy section](README.en.md#privacy). Third-party policies: [CurseForge (Overwolf)](https://www.overwolf.com/legal/privacy/), [Modrinth](https://modrinth.com/legal/privacy), [GitHub](https://docs.github.com/site-policy/privacy-policies/github-general-privacy-statement).
