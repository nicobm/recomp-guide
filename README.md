# Guía para montar un entorno de ingeniería inversa y recompilación con OpenCode y MCPs

Ghidra/REA, romdev, GitHub MCP, OpenCode Browse, rust-anything, Desktop Plus y ungoogled-chromium, todo nativo dentro de una VM de GNOME Boxes. Pi y OpenClaw son opt-in.

Guía para montar un entorno de ingeniería inversa y recompilación **todo nativo** en
**Fedora Workstation**, pensado para correr dentro de una VM de **GNOME Boxes**. **OpenCode
Desktop es el software primario** y el centro del entorno; a su alrededor se conectan los
MCPs: Ghidra/REA para binarios nativos, romdevtools para ROMs, emuladores y recompilación,
el GitHub MCP para buscar en repos de descompilación, **OpenCode Browse** para manejar el
navegador real y **rust-anything** para migrar código a Rust con paridad de comportamiento.
Desktop Plus y ungoogled-chromium son aplicaciones de apoyo. **Pi y OpenClaw son agentes
optativos**: no se instalan en una corrida normal y solo aparecen si los elegís en el menú o
pasás `--with-pi` / `--with-openclaw`.

Nada de capas intermedias: todo vive en tu `$HOME` o en paquetes del sistema, habla por
`127.0.0.1` y corre como tu usuario.

> **100% Python.** El repo contiene `run.py`, este README y un `.gitignore`. El instalador y
> todos los lanzadores que genera (`recomp-start-*`, `recomp-doctor`, `romdev-server`) son
> scripts de Python con la biblioteca estándar. No hay `index.html`, sitio estático ni GitHub
> Pages.

> **No hay toolbox.** `toolbox` es una herramienta de contenedores para sistemas inmutables;
> acá instalamos paquetes nativos. OpenCode no “entra” a un contenedor: habla por
> HTTP con procesos que corren en tu misma sesión.

```
OpenCode Desktop (GUI)
   │  HTTP → http://127.0.0.1:8082/mcp    HTTP → http://127.0.0.1:7331/mcp    stdio
   ▼                                        ▼                                  ▼
mcp-proxy (nativo)                      romdev-server (Node 24)       github-mcp-server
   │  stdio                                                                  (read-only)
   ▼
rea mcp (nativo)
   │  GHIDRA_INSTALL_DIR=/usr/lib64/ghidra
   ▼
Ghidra nativo (COPR)
```

---

## Índice

- [Parte 1 — Guía detallada](#parte-1--guía-detallada)
  1. [Qué vas a montar](#1-qué-vas-a-montar)
  2. [Quién es quién](#2-quién-es-quién)
     - [MCPs instalados y cómo se conectan](#21-mcps-instalados-y-cómo-se-conectan)
  3. [Por qué Workstation en una VM de GNOME Boxes](#3-por-qué-workstation-en-una-vm-de-gnome-boxes)
  4. [Requisitos](#4-requisitos)
  5. [Instalación automática con run.py](#5-instalación-automática-con-runpy)
  6. [Instalación manual paso a paso](#6-instalación-manual-paso-a-paso)
  7. [Verificación](#7-verificación)
  8. [Uso diario](#8-uso-diario)
  9. [Problemas frecuentes](#9-problemas-frecuentes)
  10. [Seguridad](#10-seguridad)
  11. [Permisos: el agente no necesita root](#11-permisos-el-agente-no-necesita-root)
  12. [Mantenimiento](#12-mantenimiento)
- [Parte 2 — romdevtools: ROMs y recompilación](#parte-2--romdevtools-roms-y-recompilación)
- [Parte 3 — Comandos directos (TL;DR)](#parte-3--comandos-directos-tldr)

---

## Parte 1 — Guía detallada

### 1. Qué vas a montar

Los MCP principales, todos nativos:

- **REA** (`rea-agents`) escucha en `127.0.0.1:8082` a través de `mcp-proxy`, que traduce
  HTTP a stdio. REA lanza Ghidra en modo headless para analizar binarios, pero también puede
  usar Hopper, IDA, JADX o Kuna si los configurás.
- **romdev** (`romdevtools`) escucha en `127.0.0.1:7331` y trae compiladores, emuladores y
  motores de análisis (Rizin y Ghidra) compilados a WASM. No toca el Ghidra del sistema.
- **GitHub MCP** (`github-mcp-server`) corre por **stdio** y le da al agente búsqueda de
  código, issues y pull requests. Es **read-only** y usa un token propio.
- **OpenCode Browse** (`browse`) corre por **stdio** y maneja tu navegador real mediante una
  extensión de Chromium. No es un navegador headless: usa tu perfil, tus sesiones y tus
  logins, y deja los handoffs (2FA, pagos) en tus manos.

OpenCode Desktop consume REA y romdev como servidores `remote` por loopback, y lanza el
GitHub MCP, Browse y rust-anything como procesos locales. Ninguno necesita permisos especiales.

**OpenCode Desktop es el agente principal.** El menú inicial selecciona por defecto
**OpenCode + rust-anything**; **Pi y OpenClaw son optativos** y no se instalan si aceptás el
default (tampoco con `--yes`, salvo que pases `--with-pi` o `--with-openclaw`). El mismo menú
ofrece **rust-anything**, que no es un agente sino un arnés de migración a Rust (CLI + MCP +
skill) para que el agente portee código. También instala dos aplicaciones de apoyo, Desktop
Plus (no usa MCP) y ungoogled-chromium (lo usa Browse):

- **Pi** (`pi`, optativo): agente de código minimalista y extensible en terminal, instalado
  desde la última release verificada de GitHub. Registra rea, romdev y github en
  `~/.pi/agent/mcp.json`.
- **OpenClaw** (`openclaw`, optativo): asistente personal de IA, instalado desde los
  repositorios de Fedora. Queda disponible como comando y en el menú de aplicaciones; ve los
  mismos MCP desde `~/.openclaw/openclaw.json` y se actualiza con `dnf upgrade`.
- **Antigravity** (`antigravity`, optativo, *nonfree*): IDE de IA de Google (`2.39.0`),
  descargado desde Google Cloud Storage (`Antigravity.tar.gz`) tras **doble confirmación** por
  tratarse de software privativo. Se instala en `~/.local/lib/antigravity` con symlink en
  `~/.local/bin/antigravity` y registra `rea`, `romdev` y `github` en
  `~/.gemini/antigravity/mcp_config.json`. Se puede activar con `--with-antigravity`.
- **rust-anything** (`rust-anything`): CLI + servidor MCP + skill para migrar código a Rust
  pieza por pieza, verificando que el port mantenga el comportamiento del original. Se instala
  desde la última release de GitHub `erkamyaman/rust-anything`, con el tarball verificado
  contra su `SHA256SUMS`; el binario queda en `~/.local/lib/rust-anything` y el symlink en
  `~/.local/bin/rust-anything`. `rust-anything setup` registra su MCP y su skill en OpenCode.
  Para portar código hace falta además un toolchain de Rust (`rustup` o los paquetes
  `rust`/`cargo`).
- **Desktop Plus** (`desktop-plus`): fork open source de GitHub Desktop con soporte Linux,
  para clonar, ver diffs, commitear, pushear y abrir PRs sin manejar tokens a mano. No consume
  MCP.
- **ungoogled-chromium** (`ungoogled-chromium`): navegador Chromium sin servicios Google,
  instalado de forma nativa desde el COPR `wojnilowicz/ungoogled-chromium`. Queda como
  navegador predeterminado y es el que usa la extensión de OpenCode Browse.

**En LXQt Wayland (miriway), las tres apps basadas en Chromium** (OpenCode, Desktop Plus y
ungoogled-chromium) mueren al arrancar con `libwayland: ... Client requested unsupported
format/modifier combination DRM_FORMAT_ABGR8888/NONE:LINEAR`. `run.py` escribe lanzadores
`recomp-start-*` y entradas de menú en `~/.local/share/applications/` que agregan
`--ozone-platform=wayland --disable-gpu-compositing`: siguen siendo Wayland nativo (no usan
XWayland), conservan tu perfil y no tocan los archivos del RPM. La composición de la ventana
va por buffers de memoria compartida: es el precio de quedarse en Wayland mientras miriway y
Chromium no negocien el `dmabuf`. Si el mismo error aparece en otra sesión Wayland, agregá
esos dos flags al comando.

**La idea central:** todo corre con tu usuario, en el mismo sistema de archivos y la misma
red. No hay que sincronizar un host inmutable con un contenedor. El costo es que no hay
aislamiento: por eso la guía asume una VM.

---

### 2. Quién es quién

| Pieza | Qué es | Origen | Dónde vive | Para qué sirve |
| --- | --- | --- | --- | --- |
| **Ghidra** | Suite de ingeniería inversa de la NSA | COPR `davidgf/ghidra` (`dnf`) | `/usr/lib64/ghidra` | Desensamblar, descompilar, analizar |
| **Ghidra headless** | Ghidra sin interfaz, lanzado por REA | Mismo paquete del COPR | `/usr/lib64/ghidra/support/analyzeHeadless` | Análisis automático |
| **OpenCode Desktop** | El agente (GUI) | Release de GitHub `anomalyco/opencode` (RPM verificado con SHA256) | `/opt/OpenCode/ai.opencode` | Consume rea, romdev, browse, rust-anything y github si hay token |
| **Pi** (optativo) | Agente de código (CLI/TUI) | Release de GitHub `earendil-works/pi` (tarball verificado con SHA256) | `~/.local/bin/pi` → `~/.local/lib/pi/pi` | Consume los MCP desde `~/.pi/agent/mcp.json` |
| **REA** (`rea-agents`) | CLI + servidor MCP en Node | npm global (`npm install -g rea-agents`) | `~/.npm-global/` | Habla con Ghidra y expone las herramientas MCP |
| **mcp-proxy** | Puente stdio ⇄ HTTP para MCP | PyPI, instalado con `uv tool install` | `~/.local/bin/mcp-proxy` | Expone `rea mcp` en `:8082` |
| **romdevtools** | Servidor MCP + HTTP para consolas retro | npm global con Node 24 (`npm-24`) | `~/.npm-global/` + `node-24` | Compila, ejecuta, analiza y recompila ROMs |
| **rust-anything** | CLI + MCP + skill para migrar a Rust con paridad de comportamiento | Release de GitHub `erkamyaman/rust-anything` (tarball verificado con SHA256) | `~/.local/lib/rust-anything` + `~/.local/bin/rust-anything` | Analiza, graba el comportamiento original y verifica el port (`analyze`, `go`, `gate`) |
| **GitHub MCP** (`github-mcp-server`) | Servidor MCP read-only | Release de GitHub `github/github-mcp-server` | `~/.local/bin/github-mcp-server` y `recomp-start-github` | Búsqueda de código, issues y pull requests |
| **uv** | Gestor de paquetes Python | Repositorios base de Fedora (`dnf`) | `/usr/bin/uv` | Instala `mcp-proxy` aislado |
| **JDK** | Java Development Kit | Repositorios de Fedora (`dnf`): 25, 21 o latest | `java-25-openjdk-devel` (o equivalente) | Lo usa Ghidra headless |
| **Node 22** | Runtime del sistema para REA | Repositorios de Fedora (`dnf`) | `nodejs22` / `nodejs22-npm` | Ejecuta REA |
| **Node 24** | Runtime para romdev | Repositorios de Fedora (`dnf`) | `nodejs24` / `node-24` | romdevtools exige Node ≥ 24 |
| **OpenClaw** (optativo) | Asistente personal de IA | Repositorios base de Fedora (`dnf`) | `/usr/bin/openclaw` + `~/.openclaw/` | Consume los MCP desde `~/.openclaw/openclaw.json` |
| **Antigravity** (optativo, nonfree) | IDE de IA de Google (`2.39.0`) | Tarball oficial de Google (`Antigravity.tar.gz`, doble confirmación) | `~/.local/lib/antigravity` + `~/.local/bin/antigravity` | Consume `rea`, `romdev` y `github` desde `~/.gemini/antigravity/mcp_config.json` |
| **Desktop Plus** | Cliente Git gráfico (fork de GitHub Desktop) | Repo RPM `rpm.desktop-plus.org` | `/usr/bin/desktop-plus` | Clonar, diffs, commits, push y PRs |
| **ungoogled-chromium** | Navegador real sin servicios Google | COPR `wojnilowicz/ungoogled-chromium` (`dnf`) | `/usr/bin/ungoogled-chromium` | Sesiones y logins reales para Browse |
| **OpenCode Browse** | CLI + extensión Chromium + MCP | `opencode.ai/browse` + ZIP dev verificado con SHA256; versión desde `anomalyco/browse` releases | `~/.local/bin/browse` y `OpenCode-Browse-<versión>` en Documentos | Navegar y automatizar el navegador real |
| **Paquetes base** | git, curl, zenity, libsecret, etc. | Repositorios base de Fedora (`dnf`) | Rutas del sistema | Soporte del instalador y del keyring |

**Cómo leer la columna Origen:** lo que dice `dnf` viene de los repos de Fedora (o del COPR
indicado); lo que dice GitHub se descarga de la release última y se verifica con SHA256; lo que
dice npm/uv se instala en tu `$HOME` con el gestor correspondiente; Desktop Plus tiene su propio
repo RPM.

REA y romdev son procesos separados y pueden convivir. OpenCode siempre ve `rea` y `romdev`;
`github` aparece si hay token. Pi, OpenClaw y Antigravity comparten esos mismos MCP **solo si los instalás**.
`browse` y `rust-anything` son propios de OpenCode. Cada agente guarda su registro en un archivo
distinto (`opencode.json`, `~/.pi/agent/mcp.json`, `~/.openclaw/openclaw.json` y `~/.gemini/antigravity/mcp_config.json`). Desktop Plus y
ungoogled-chromium son aplicaciones aparte: Desktop Plus no consume MCP y el navegador solo lo
usa Browse.

#### 2.1 MCPs instalados y cómo se conectan

**OpenCode Desktop y OpenCode Browse son dos cosas distintas.** OpenCode Desktop
(`opencode`, RPM en `/opt/OpenCode/ai.opencode`) es el agente que consume MCPs. OpenCode
Browse (`browse`, `~/.local/bin/browse`) es un servidor MCP + extensión de Chromium que le
da a OpenCode control del navegador real. No son el mismo binario ni el mismo paquete.

| MCP | Tipo | Endpoint / comando | Lo instala | Configurado en |
| --- | --- | --- | --- | --- |
| **REA** (`rea`) | HTTP local (vía `mcp-proxy`) | `http://127.0.0.1:8082/mcp` | `rea-agents` + `mcp-proxy` | OpenCode; Pi/OpenClaw si están instalados |
| **romdev** | HTTP local | `http://127.0.0.1:7331/mcp` | `romdevtools` + Node 24 | OpenCode; Pi/OpenClaw si están instalados |
| **GitHub MCP** (`github`) | stdio local | `~/.local/bin/recomp-start-github` | `github-mcp-server` (release de GitHub) | OpenCode; Pi/OpenClaw si están instalados y hay token |
| **OpenCode Browse** (`browse`) | stdio local | `~/.local/bin/browse mcp` | CLI `browse` + extensión dev (versión y SHA256 del canal dev) | OpenCode |
| **rust-anything** | stdio local | `~/.local/lib/rust-anything/rust-anything mcp` | `rust-anything` + su skill | OpenCode |

`mcp-proxy` no es un MCP: es el puente stdio ⇄ HTTP que expone `rea mcp` en `:8082`.

**Quién ve qué:**

| MCP | OpenCode Desktop | Pi (optativo) | OpenClaw (optativo) |
| --- | --- | --- | --- |
| `rea` | Sí | Sí | Sí |
| `romdev` | Sí | Sí | Sí |
| `github` | Sí, si hay token | Sí, si hay token | Sí, si hay token |
| `browse` | Sí | No por defecto | No por defecto |
| `rust-anything` | Sí | No | No |

**Detalle de cada uno:**

- **REA**: `recomp-start-mcp` levanta `mcp-proxy` en `127.0.0.1:8082`, que ejecuta
  `rea mcp` con `GHIDRA_INSTALL_DIR=/usr/lib64/ghidra`. Necesita el JDK y Ghidra del COPR.
  Es el MCP para análisis de binarios nativos con Ghidra headless y, si están configurados,
  Hopper, IDA, JADX o Kuna.
- **romdev**: `recomp-start-romdev` ejecuta `romdev-server`, que usa `/usr/bin/node-24` y
  escucha en `127.0.0.1:7331`. Expone 38 herramientas con forma de verbo (`memory`, `disasm`,
  `build`, `frame`, `sprites`, `state`, ...) para compilar, emular, analizar y recompilar ROMs
  sin tocar el Ghidra del sistema.
- **GitHub MCP**: `recomp-start-github` lee el token de GNOME Keyring y ejecuta
  `github-mcp-server stdio --read-only --toolsets repos,issues,pull_requests`. Es de solo
  lectura, no abre puertos y da búsqueda de código, issues y PRs. Si no hay token, `run.py` no
  lo registra.
- **OpenCode Browse**: el CLI `browse` corre el relay en `127.0.0.1:19988` y el MCP por
  stdio. Expone herramientas como `navigate`, `snapshot`, `click`, `fill`, `tabs`, `handoff` y
  `status`. La extensión se carga desde `$(xdg-user-dir DOCUMENTS)/OpenCode-Browse-<versión>` en
  ungoogled-chromium; no es un navegador headless. Usa tu perfil y tus sesiones reales, y
  deriva login/2FA/pagos a un `handoff` que confirmás vos.
- **rust-anything**: servidor MCP + skill para migrar código a Rust con paridad de
  comportamiento (`analyze`, `go`, `diff`, `gate`). Se registra en OpenCode con
  `rust-anything setup`; no está en Pi ni en OpenClaw.

**Archivos y puertos:**

| Qué | Dónde |
| --- | --- |
| Config MCP de OpenCode | `~/.config/opencode/opencode.json` (`mcp.servers.*`) |
| Config MCP de Pi | `~/.pi/agent/mcp.json` (`mcpServers.*`), solo si Pi está instalado |
| Config MCP de OpenClaw | `~/.openclaw/openclaw.json`, solo si OpenClaw está instalado |
| Relay de Browse | `http://127.0.0.1:19988` |
| Token del relay de Browse | `~/.local/share/browse/relay-token` |
| Logs de Browse | `~/.local/state/browse/logs/` |
| Skill de rust-anything | `~/.config/opencode/skills/rust-anything/SKILL.md` |
| Servicios | `recomp-mcp.service`, `recomp-romdev.service` (systemd --user) |

**Verificación:**

```bash
systemctl --user status recomp-mcp recomp-romdev
~/.local/bin/recomp-doctor
~/.local/bin/browse status          # Extension: connected
curl -s http://127.0.0.1:7331/healthz
```

En OpenCode, `/mcp` debe listar `rea`, `romdev`, `browse`, `rust-anything` y `github` (si
hay token). Pi y OpenClaw ven `rea`, `romdev` y `github` cuando están instalados.

**Seguridad:** REA, romdev y el relay de Browse escuchan solo en loopback. El token de
GitHub vive en GNOME Keyring y el MCP es read-only. La extensión de Browse pide permisos de
`debugger` y acceso a todos los sitios: es lo que le permite leer y pulsar en el navegador
real. No dejes sesiones sensibles abiertas en ese perfil si no querés que el agente las lea.

**Optativos:** Pi y OpenClaw están apagados por defecto. Se instalan eligiéndolos en el menú
interactivo o con `--with-pi` / `--with-openclaw`; con `--yes` no se agregan solos. `browse` y
`rust-anything` se instalan con OpenCode.

---

### 3. Por qué Workstation en una VM de GNOME Boxes

Los agentes que manejan Ghidra, compiladores y emuladores necesitan acceso directo a
archivos, procesos y bibliotecas. Eso es exactamente lo que una VM contiene:

- Si algo sale mal, rompés el invitado, no tu equipo.
- Podés snapshotear antes de analizar un binario desconocido y volver atrás.
- Podés clonar la VM y tener un entorno descartable por proyecto.
- GNOME Boxes usa KVM/QEMU y virtio; el rendimiento es más que suficiente para Ghidra y
  romdev.

Sugerencia de recursos: **4 vCPU, 8 GB de RAM (16 GB para emuladores 3D) y 40 GB de disco**.
Activá la aceleración 3D de Boxes si vas a usar `playtest` o la GUI de Ghidra.

---

### 4. Requisitos

- Fedora Workstation. No hay una versión de Fedora fijada en el código: el instalador lee
  `/etc/os-release` y detecta qué paquetes ofrece tu release.
- Python 3.10 o superior. El instalador es **100% Python** y solo usa la biblioteca estándar.
- `x86_64`. En `aarch64` cambia el asset del RPM de OpenCode; el resto debería funcionar igual.
- 8 GB de RAM y 15 GB libres. Ghidra (~750 MB) y OpenCode (~790 MB) son los más grandes;
  Pi (~200 MB) y OpenClaw (~260 MB) solo si los instalás.
- `sudo`, conexión a internet y los puertos `8082`, `7331` y `19988` libres.
- Una sesión gráfica Wayland/X11 para OpenCode Desktop y la GUI de Ghidra.

Comprobación rápida:

```bash
cat /etc/fedora-release
dnf --version
ss -ltn | grep -E ':(8082|7331)\b' || echo "puertos libres"
```

---

### 5. Instalación automática con run.py

El repo es **100% Python**: el instalador y los lanzadores que genera son scripts de Python
(biblioteca estándar, sin dependencias). No hay `index.html`, sitio estático ni GitHub Pages:
la guía es este README y el instalador es `run.py`. El antiguo `run.sh` ya no existe.

El instalador hace todo lo de la Parte 1 y deja el entorno funcionando:

```bash
curl -fsSL https://raw.githubusercontent.com/nicobm/recomp-guide/main/run.py -o run.py
python3 run.py
```

`run.py` tiene cinco comandos:

```bash
python3 run.py            # instala lo que falta (o: python3 run.py install)
python3 run.py check      # solo consulta versiones, sin cambiar nada
python3 run.py update     # actualiza solo lo que está atrasado
python3 run.py reinstall  # reinstala/sobrescribe todo
python3 run.py uninstall  # desinstala todo (o: uninstall <componente>)
```

También podés darle permisos de ejecución y lanzarlo directamente:

```bash
chmod +x run.py
./run.py
```

Por defecto `run.py` corre **en silencio**: en la terminal solo aparece una línea por paso,
con un spinner mientras se instala y un `✔` cuando termina:

```text
⠹ Instalando OpenCode...
✔ OpenCode v2.4.5 instalado
```

La versión instalada aparece junto al `✔` para Desktop Plus, Ungoogled Chromium, JDK,
Node 24, Ghidra, OpenCode, OpenCode Browse, mcp-proxy, REA, romdev y rust-anything.

Todo el detalle (salida de `dnf`, `npm`, avisos, etc.) se guarda igual en
`~/.cache/recomp-guide/install-*.log`. Si querés verlo en vivo, pasá `--verbose`, `-verbose` o
`-v`.

En una sesión interactiva, `run.py` **siempre muestra un menú** para elegir qué agentes
instalar: `opencode`, `pi`, `openclaw` y `rust-anything`. **Por defecto quedan seleccionados
OpenCode y rust-anything**; `all` agrega también Pi y OpenClaw, y `none`, números (`1,3`) o
nombres (`pi openclaw`) también funcionan. Desktop Plus y el resto del entorno (MCP, Ghidra,
Node, navegador, etc.) se instalan igual. Con `--yes` o sin TTY no hay menú: se instalan
OpenCode y rust-anything, y Pi/OpenClaw quedan afuera salvo que pases `--with-pi` /
`--with-openclaw`.

Aparte del menú, las preguntas son las mismas de siempre: con el GitHub MCP, en una sesión
interactiva **siempre preguntá qué hacer** (`install`, `update`, `uninstall` o `skip`;
Enter = `skip`), y OpenCode/Pi solo preguntan si están corriendo, para cerrarlos antes de
actualizar. Con `--yes` no pregunta nada y con `--no-github` ni siquiera toca el GitHub MCP.

`run.py` acepta cinco comandos:

| Comando | Qué hace |
| --- | --- |
| `python3 run.py` o `python3 run.py install` | Instala lo que falta. Si un componente ya está instalado y su versión coincide, lo saltea: una segunda corrida es rápida. |
| `python3 run.py update` | Actualiza solo los componentes que tienen una versión nueva; no reinstala los que ya están al día. Pi y OpenClaw solo se actualizan si ya están instalados, salvo `--with-pi`/`--with-openclaw`. |
| `python3 run.py reinstall` | Reinstala/sobrescribe los componentes instalados aunque ya estén al día. Pi y OpenClaw solo si ya existen o se piden con `--with-*`. Sirve para reparar. |
| `python3 run.py check` | Solo consulta versiones instaladas y disponibles. No instala, no actualiza, no pide `sudo` y no modifica nada. Usa los metadatos cacheados de `dnf`, npm, PyPI y las releases de GitHub. |
| `python3 run.py uninstall [componente]` | Desinstala todo lo que instaló `run.py` (pide confirmación). Si indicás un componente, desinstala solo ese. |

Las flags `--check`, `--update`, `--reinstall` y `--uninstall-all` siguen existiendo como
alias de esos comandos.

| Opción | Qué hace |
| --- | --- |
| `--dry-run` | Muestra el plan y no cambia nada. |
| `--check`, `-check` | Alias de `run.py check`: muestra una tabla con versión instalada, última disponible y estado, sin instalar ni modificar nada. |
| `--update`, `-update` | Alias de `run.py update`: refresca metadatos, actualiza lo que `run.py` administra y omite el menú de agentes. Pi/OpenClaw solo si ya están instalados o con `--with-*`. También trata al GitHub MCP como `update`. |
| `--reinstall`, `-reinstall` | Alias de `run.py reinstall`: reinstala/sobrescribe los componentes instalados, incluso si ya están al día. Pi/OpenClaw solo si ya existen o con `--with-*`. No es un `dnf upgrade` global. |
| `--verbose`, `-verbose`, `-v` | Muestra toda la salida de la instalación en la terminal. Por defecto solo se ven las líneas de progreso; el detalle siempre queda en el log. |
| `--confirm` | Pide confirmación antes de instalar. En interactivo ya aparece el menú; por defecto no pide esta confirmación adicional. |
| `--yes` | No pregunta nada: omite el menú e instala OpenCode + rust-anything. Pi/OpenClaw requieren `--with-pi`/`--with-openclaw`. Para GitHub MCP equivale a `install` y aplica actualizaciones sin preguntar, incluido el cierre de OpenCode o Pi. |
| `--no-services` | No instala los servicios systemd; arrancás los lanzadores a mano. |
| `--no-github` | No instala el GitHub MCP server. |
| `--uninstall COMPONENT` | Desinstala un componente: `opencode`, `pi`, `github-mcp`, `ghidra`, `desktop-plus`, `openclaw`, `rust-anything`, `browse`, `ungoogled-chromium`, `rea`, `romdev`, `mcp-proxy`, `nodejs24`, `jdk` o `services`. |
| `--uninstall-all` | Alias de `run.py uninstall`: desinstala todo lo que agregó `run.py`: paquetes, repos RPM, lanzadores, servicios, entradas MCP de los agentes, token y directorios de configuración. Deja intactos los paquetes base y los proyectos/sesiones fuera de esos directorios. |
| `--uninstall-services` | Detiene y elimina solo los servicios de usuario (comportamiento anterior de `--uninstall`). |
| `--token-reset` | Borra el token del GNOME Keyring y la entrada `github` de OpenCode, Pi y OpenClaw. |
| `--with-cli` | Además de la GUI, instala el CLI de OpenCode (si OpenCode está seleccionado). |
| `--with-pi` | Instala también Pi, que está apagado por defecto. |
| `--with-openclaw` | Instala también OpenClaw desde Fedora, que está apagado por defecto. |
| `--no-opencode` | No instala OpenCode Desktop ni escribe su configuración (en interactivo el menú manda). |
| `--no-pi` | No preselecciona Pi; en el menú interactivo todavía podés elegirlo. |
| `--no-openclaw` | No preselecciona OpenClaw; en el menú interactivo todavía podés elegirlo. |
| `--no-rust-anything` | No instala el CLI de rust-anything ni registra su MCP/skill (en interactivo el menú manda). |
| `--version` | Muestra la versión del instalador. |

**Qué instala y configura:**

1. Paquetes base con `dnf` (sin dependencias débiles): `dnf-plugins-core`, `git`, `curl`,
   `tar`, `unzip`, `procps-ng`, `python3`, `uv`, `xdg-utils`, `xdg-user-dirs`, `libsecret`,
   `gnome-keyring`, `zenity`, `pinentry-gnome3`, `nodejs22`, `nodejs22-npm` (si están
   disponibles; si no, `nodejs` y `npm`), y el proveedor EGL/GLES que ofrezca tu release
   (`mesa-libEGL`/`libglvnd-egl`, `mesa-libGLES`/`libglvnd-gles`). Si un paquete no existe
   en tu release, se omite con un aviso en vez de abortar la instalación.
2. JDK 25 (o 21 si tu release no tiene 25).
3. `nodejs24` + `nodejs24-npm`.
4. Ghidra desde COPR `davidgf/ghidra` (Fedora no lo empaqueta en los repositorios base).
5. OpenCode Desktop desde la última release de GitHub `anomalyco/opencode`, verificando el
   `SHA256SUMS` de esa release antes de instalar o actualizar el RPM (tampoco está en los
   repos base de Fedora).
6. `mcp-proxy`, `rea-agents` + el skill de REA, y `romdevtools`.
7. `rust-anything` (CLI + MCP + skill) desde la última release de GitHub
   `erkamyaman/rust-anything`: tarball Linux verificado con el `SHA256SUMS`, binario en
   `~/.local/lib/rust-anything` y symlink en `~/.local/bin/rust-anything`. Después,
   `rust-anything setup --agent opencode` registra su MCP y su skill. Para portar código hace
   falta además un toolchain de Rust (`rustup` o los paquetes `rust`/`cargo`).
8. `github-mcp-server` en modo read-only y el lanzador `recomp-start-github`.
9. `~/.config/opencode/opencode.json` con rea, romdev, rust-anything, browse y github (este
   último solo si hay token).
10. Lanzadores Python `recomp-start-mcp`, `recomp-start-romdev`, `recomp-start-github` y
    `recomp-doctor` (más `romdev-server`).
11. Servicios de usuario `recomp-mcp` y `recomp-romdev`, habilitados y arrancados.
12. Un smoke test real de los endpoints de REA y romdev.
13. Desktop Plus (el fork de GitHub Desktop con soporte Linux) desde
    `rpm.desktop-plus.org`, con su repositorio y clave GPG.
14. **Optativo:** Pi desde la última release de GitHub `earendil-works/pi`: tarball Linux
    verificado con el `SHA256SUMS` de esa release, binario en `~/.local/lib/pi` y symlink
    `~/.local/bin/pi`. Escribí `~/.pi/agent/mcp.json` con rea, romdev y github.
15. **Optativo:** OpenClaw desde el repositorio de Fedora (`dnf install openclaw`), con la
    versión que mantiene tu release. No se baja nada de GitHub. Con `openclaw config set`
    registra los mismos
    MCP en `~/.openclaw/openclaw.json`, preservando el resto de tu configuración.
16. Navegador: instala ungoogled-chromium nativo desde el COPR
    `wojnilowicz/ungoogled-chromium`, después quita Firefox y Falkon, lo deja como
    navegador predeterminado y prepara la extensión dev de OpenCode Browse (con versión y
    SHA256 del canal dev) en `~/Documentos/OpenCode-Browse-<versión>`.

**COPR: qué se instala y qué NO se instala desde COPR.** `run.py` habilita exactamente
**dos COPRs**. Todo lo demás viene de los repositorios oficiales de Fedora, de una release de
GitHub, de npm/uv o del repo propio de Desktop Plus. Los únicos `dnf copr enable` que ejecuta
son:

```bash
sudo dnf copr enable -y davidgf/ghidra
sudo dnf copr enable -y wojnilowicz/ungoogled-chromium
```

| Origen | Qué se instala | ¿Usa COPR? |
| --- | --- | --- |
| COPR `davidgf/ghidra` | `ghidra` (Ghidra + headless) | **Sí** |
| COPR `wojnilowicz/ungoogled-chromium` | `ungoogled-chromium` nativo (navegador predeterminado) | **Sí** |
| Repositorios oficiales de Fedora | Paquetes base, Node 22/24 + npm, JDK, OpenClaw, `xdg-utils`, `xdg-user-dirs`, EGL/GLES | No |
| Releases de GitHub | OpenCode Desktop (RPM), Pi, rust-anything, `github-mcp-server` (todos con SHA256 verificado) | No |
| `rpm.desktop-plus.org` | Desktop Plus (repo RPM propio con clave GPG) | No |
| npm / uv | `rea-agents`, `romdevtools`, `mcp-proxy` | No |
| `opencode.ai/browse` + `anoma.ly` | CLI `browse` y extensión dev de OpenCode Browse; la versión se contrasta con [releases de `anomalyco/browse`](https://github.com/anomalyco/browse/releases) y el ZIP dev se verifica con el SHA256 del canal | No |
| Eliminados a propósito | `firefox` y `falkon` (no se instalan: se quitan con `dnf remove`) | No |
| Flatpak / Flathub | **Nada**: no se instala ningún Flatpak ni se agrega un remote de Flathub | No |

En otras palabras: si un paquete no es `ghidra` o `ungoogled-chromium`, **no sale de un
COPR**. El navegador se instala como RPM nativo, no como Flatpak, y `run.py` no toca los
remotes de Flatpak (ni system ni user). Además, `run.py` **quita** `firefox` y `falkon` con
`sudo dnf remove falkon firefox` para dejar un solo navegador real.

Los COPRs quedan habilitados para que `dnf upgrade` mantenga Ghidra y ungoogled-chromium al
día. Para auditar lo que quedó configurado:

```bash
dnf repolist --enabled | grep -E 'ghidra|ungoogled'
dnf list installed ghidra ungoogled-chromium
python3 run.py --dry-run    # muestra el plan sin cambiar nada
```

OpenCode y rust-anything se instalan por defecto; si los deseleccionás en el menú, `run.py`
no los instala ni escribe su configuración. **Pi y OpenClaw no se instalan por defecto**: hay
que elegirlos en el menú o pasar `--with-pi` / `--with-openclaw`. El navegador y la extensión
de Browse se instalan igual; el CLI y el MCP `browse` solo se registran si OpenCode está
seleccionado.

El log completo queda en `~/.cache/recomp-guide/install-*.log`.

**Re-ejecución rápida.** Si volvés a correr `python3 run.py` después de una instalación
exitosa, el instalador verifica la versión de cada componente y **no reinstala lo que ya está
al día**: se saltea `dnf` si los paquetes base están presentes, y lo mismo con JDK, Node 24,
Ghidra, Desktop Plus, ungoogled-chromium, mcp-proxy, REA, romdevtools, OpenCode,
Browse, rust-anything y el GitHub MCP. Pi y OpenClaw solo se tocan si ya están instalados y
corrés `update`/`reinstall` (o si pasás `--with-pi`/`--with-openclaw`). Una segunda corrida
tarda segundos, no minutos.

- `run.py update` (o `--update`) refresca metadatos de `dnf` y actualiza solo lo que está
  atrasado. No reinstala componentes que ya están en la última versión, incluido el GitHub
  MCP, `mcp-proxy`, REA y romdev.
- `run.py reinstall` (o `--reinstall`) reinstala/sobrescribe todo lo administrado aunque ya
  esté al día; sirve para reparar.
- Ninguno de los dos es un `dnf upgrade` global del sistema: solo tocan lo que `run.py`
  administra.

**Aviso de versiones viejas.** Al terminar, `run.py` contrasta lo instalado con lo disponible
en los metadatos de `dnf` (sin refrescar la red), en npm (`rea-agents`, `romdevtools`), en
PyPI (`mcp-proxy`) y en las releases de GitHub que ya consulta. Si encuentra una versión más
nueva, muestra un bloque como:

```text
[!] Some components are outdated; run ./run.py --update:
[!]   REA: 6.7.0 -> 7.0.0
```

Ese chequeo es informativo: no actualiza nada por sí solo. `run.py update` es el que refresca
los metadatos y aplica las actualizaciones. Si una versión nueva no es compatible con lo
instalado, aparece como `blocked` y no se intenta: por ejemplo, REA 7 requiere Ghidra >= 12.2,
así que con Ghidra 12.1.4 se conserva REA 6.7.0.

Cuando el instalador necesita `sudo`, pide la contraseña con un **diálogo gráfico de GNOME**
(`zenity`; si todavía no está, usa `pinentry-gnome3`, que suele venir instalado). La
contraseña no se guarda en ningún archivo: solo la usa `sudo` durante la instalación y la
desinstalación. Si no hay sesión gráfica, cae al prompt de la terminal.

---

### 6. Instalación manual paso a paso

Si preferís entender o repetir cada paso, esto es lo que hace `run.py`.

#### 6.1 Ghidra y Java

```bash
sudo dnf install -y dnf-plugins-core
sudo dnf copr enable -y davidgf/ghidra
sudo dnf install -y ghidra java-25-openjdk-devel

rpm -q ghidra
ls /usr/lib64/ghidra/support/analyzeHeadless
```

Ghidra **no está en los repositorios base de Fedora**: el único origen automático es el COPR
`davidgf/ghidra`. Si el COPR no tiene una compilación para tu release, `run.py` avisa y sigue;
no hay fallback a un ZIP. En ese caso instalalo a mano y volvé a correr el instalador.

#### 6.2 Node 24, uv y bibliotecas

```bash
sudo dnf install -y --setopt=install_weak_deps=False \
  uv nodejs22 nodejs22-npm procps-ng git curl unzip tar mesa-libEGL libglvnd-gles
sudo dnf install -y --setopt=install_weak_deps=False nodejs24 nodejs24-npm

node --version        # v22.x (el del sistema)
node-24 --version     # v24.x (el que usa romdev)
uv --version
```

Fedora instala Node 22 como `node` y Node 24 como `node-24`, a propósito. REA funciona con
el 22; romdev necesita el 24 y lo invocamos por ruta absoluta. En Fedora reciente pedir el
metapaquete `nodejs` choca con `nodejs22-bin` (ambos proveen `alternative-for(nodejs-bin)`):
instalá `nodejs22` + `nodejs22-npm`, o simplemente no pidas nada si `node` y `npm` ya
existen. `run.py` decide esto solo.

#### 6.3 OpenCode Desktop (GUI)

OpenCode **no está empaquetado en los repositorios de Fedora** (ni `fedora` ni `updates`).
`run.py` consulta la última release de
[`anomalyco/opencode`](https://github.com/anomalyco/opencode/releases), elige el asset según
la arquitectura (`opencode-desktop-linux-x86_64.rpm` o `...-aarch64.rpm`), baja el
`SHA256SUMS` de esa misma release y verifica el hash antes de instalar o actualizar:

```bash
TAG=$(curl -fsSL https://api.github.com/repos/anomalyco/opencode/releases/latest \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["tag_name"])')
ASSET=opencode-desktop-linux-x86_64.rpm
BASE=https://github.com/anomalyco/opencode/releases/download/$TAG

curl -fLO "$BASE/$ASSET"
curl -fLO "$BASE/SHA256SUMS"
sha256sum -c SHA256SUMS --ignore-missing
sudo dnf install -y "./$ASSET"

# Abrila desde el menú (OpenCode) o directamente:
/opt/OpenCode/ai.opencode
```

Si ya hay una versión instalada, `run.py` compara `rpm -q --qf '%{VERSION}' opencode` con el
tag de la release. Cuando hay una versión nueva, **actualiza automáticamente**. Solo pregunta
si OpenCode está corriendo, porque hay que cerrarlo antes de reemplazar el RPM:

```text
OpenCode está corriendo. ¿Cerrarlo y actualizar 2.4.4 -> v2.4.5? [y/N]
```

Si no está corriendo, no pregunta: descarga, verifica el SHA256 e instala. Si está corriendo y
respondés que sí, además ejecuta `pkill opencode`, espera a que la GUI y sus procesos terminen
(si hace falta, fuerza el cierre) y recién ahí hace `dnf install`. Con `--yes` cierra y
actualiza sin preguntar; en una shell no interactiva, si está corriendo, omite la actualización
para no cortar nada.

> **GUI, no CLI:** `https://opencode.ai/v2/install` instala el CLI/TUI. La aplicación de
> escritorio es el RPM. Si querés los dos, usá `python3 run.py --with-cli`.

**En LXQt Wayland (miriway), `run.py` deja un lanzador que mantiene OpenCode en Wayland
nativo.** Chromium pide un buffer `dmabuf` con formato `DRM_FORMAT_ABGR8888` y modificador
`LINEAR`, y miriway lo rechaza con `Client requested unsupported format/modifier
combination`; el proceso muere con un core dump antes de dibujar la ventana. El instalador
escribe `~/.local/bin/recomp-start-opencode` y una copia de la entrada del menú en
`~/.local/share/applications/` que agrega
`--ozone-platform=wayland --disable-gpu-compositing`. Sigue siendo Wayland nativo: no usa
XWayland ni el backend X11. Para probarlo a mano:

```bash
/opt/OpenCode/ai.opencode --ozone-platform=wayland --disable-gpu-compositing
```

#### 6.4 REA, mcp-proxy y el skill

```bash
mkdir -p ~/.npm-global ~/.local/bin

npm config set prefix "$HOME/.npm-global"
npm install --global rea-agents

uv tool install mcp-proxy

# Instala el skill de REA para que el agente sepa usar las herramientas.
~/.npm-global/bin/rea setup --yes --skill-client opencode

echo 'export PATH="$HOME/.npm-global/bin:$HOME/.local/bin:$PATH"' >> ~/.bashrc
source ~/.bashrc
```

El skill queda en `~/.agents/skills/reverse-engineer-anything` y lo comparten los clientes
compatibles. `run.py` solo ejecuta `rea setup --skill-client opencode` si elegiste OpenCode en
el menú; Pi y OpenClaw acceden a REA por MCP, no necesitan ese skill.

#### 6.5 romdevtools y su lanzador

```bash
npm-24 config set prefix "$HOME/.npm-global"

# npm 11 bloquea los lifecycle scripts salvo que los permitas.
npm-24 config set allow-scripts \
  romdevtools,@kmamal/sdl,native-gles,@scarf/scarf,native-dawn --location=user

npm-24 install --global romdevtools

cat > "$HOME/.local/bin/romdev-server" <<'PY'
#!/usr/bin/env python3
import os
import sys
from pathlib import Path

node = "/usr/bin/node-24"
server = Path.home() / ".npm-global/lib/node_modules/romdevtools/src/mcp/server.js"
os.execv(node, [node, str(server), *sys.argv[1:]])
PY
chmod +x "$HOME/.local/bin/romdev-server"
```

El lanzador evita que el shebang `#!/usr/bin/env node` resuelva al Node 22.

#### 6.6 Lanzador de REA

```bash
cat > "$HOME/.local/bin/recomp-start-mcp" <<'PY'
#!/usr/bin/env python3
import os
import shutil
from pathlib import Path

ghidra_dir = "/usr/lib64/ghidra"
java = shutil.which("java")
if java:
    os.environ["JAVA_HOME"] = str(Path(java).resolve().parent.parent)

proxy = Path.home() / ".local/bin/mcp-proxy"
rea = Path.home() / ".npm-global/bin/rea"
os.execv(str(proxy), [
    str(proxy),
    "--stateless", "--port", "8082", "--host", "127.0.0.1",
    "--pass-environment",
    "-e", "GHIDRA_INSTALL_DIR", ghidra_dir,
    "-e", "REA_ANALYSIS_PROVIDER", "ghidra",
    "--", str(rea), "mcp",
])
PY
chmod +x "$HOME/.local/bin/recomp-start-mcp"
```

#### 6.7 Configurar OpenCode

Guardá esto en `~/.config/opencode/opencode.json`:

```json
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "servers": {
      "rea": {
        "type": "remote",
        "url": "http://127.0.0.1:8082/mcp",
        "oauth": false
      },
      "romdev": {
        "type": "remote",
        "url": "http://127.0.0.1:7331/mcp",
        "oauth": false
      },
      "github": {
        "type": "local",
        "command": ["/home/vm/.local/bin/recomp-start-github"],
        "enabled": true
      }
    }
  }
}
```

OpenCode 2.x usa el formato `mcp.servers` con `type: "remote"` para HTTP y `type: "local"`
para el lanzador stdio. La entrada `github` solo se escribe si el token está configurado.

#### 6.8 GitHub MCP (recomendado)

Agrega búsqueda de código, issues y pull requests de GitHub. Es el complemento natural de
romdev para proyectos de descompilación por coincidencia: el agente puede leer cómo otro
proyecto resolvió una función sin que vos copies y pegues.

`run.py` instala el binario oficial en `~/.local/bin/github-mcp-server` y crea el lanzador
`recomp-start-github`, que corre en modo **read-only** y con los toolsets mínimos:

```bash
github-mcp-server stdio --read-only --toolsets repos,issues,pull_requests
```

El token **no** va en `opencode.json` ni en un archivo de texto. Se guarda en el
**GNOME Keyring** (Secret Service) con la entrada `service=recomp-guide-github-mcp`,
`account=github.com`. El lanzador `recomp-start-github` lo consulta al arrancar.

Si lo hacés a mano (lo normal es que lo haga `python3 run.py` con entrada oculta):

```bash
read -rsp "GitHub token: " GH_TOKEN; echo
printf '%s' "$GH_TOKEN" | secret-tool store \
  --label="recomp-guide GitHub MCP token" \
  service recomp-guide-github-mcp account github.com
unset GH_TOKEN
```

El token vive **solo en GNOME Keyring**: nunca se escribe en un archivo de texto.

Si querés los permisos explícitos, podés abrir esta URL con los permisos ya precargados:

```text
https://github.com/settings/personal-access-tokens/new?name=recomp-guide-mcp&description=Read-only+GitHub+MCP&expires_in=90&contents=read&issues=read&pull_requests=read
```

Elegí una opción en **Repository access** (si queda vacío, el token no puede leer nada):

- **Public repositories (read-only):** alcanza para repos públicos. GitHub oculta la lista de
  permisos porque el acceso read-only a públicos ya viene incluido.
- **All repositories** o **Only select repositories:** al seleccionarla aparece **+ Add
  permissions** con Contents, Issues y Pull requests. Ponelos en **Read-only**. Metadata se
  agrega solo; no hace falta seleccionarlo. All repositories también cubre tus repos privados
  en read-only; Only select
  repositories te deja elegir exactamente cuáles.

Si elegís **All repositories** u **Only select repositories**, usá el botón **+ Add permissions**
que aparece en esa misma sección y agregá Contents, Issues y Pull requests en **Read-only**.
Metadata se agrega solo. Si elegís **Public repositories**, ese botón no muestra permisos de
repositorio: es normal, el acceso read-only a públicos ya está incluido. En **Account
permissions** no agregues nada.

No le des permisos de escritura: el servidor ya corre en `--read-only`.

Después volvé a correr `python3 run.py`. En una sesión interactiva el instalador pregunta
`install / update / uninstall / skip`:

- `install`: instala el binario, guarda el token en el keyring y registra `github` en
  OpenCode y, si están instalados, en Pi y OpenClaw.
- `update`: vuelve a bajar el binario y reescribe lanzador y configuración, conservando el token.
- `uninstall`: borra binario y lanzador y quita `github` de OpenCode, Pi y OpenClaw; el token
  queda en el keyring para una futura reinstallación.
- `skip`: no toca nada (es lo que hace Enter).

Si elegís `install` o `update`, te pide el token con entrada oculta: **no se ve nada al pegar**,
y después de Enter confirma cuántos caracteres capturó.
Verificá con `/mcp`: debe aparecer `github` conectado.

Para borrar el token guardado y la entrada `github` de los agentes instalados:
`python3 run.py --token-reset`. Limpia el keyring y las configuraciones que existan; no busca ni
escribe archivos de token. Tampoco borra el binario ni el lanzador, así que podés volver a correr
`python3 run.py` para cargar otro token. Después, reiniciá OpenCode/Pi o el gateway de OpenClaw.
Esto **no revoca** el token en GitHub: si querés invalidarlo, borralo en
<https://github.com/settings/personal-access-tokens>. `recomp-doctor` muestra
`github-mcp: ready` y `github tok: configured`.

Si no querés el servidor, usá `python3 run.py --no-github`.

#### 6.9 Desktop Plus (cliente GitHub GUI)

`run.py` también instala **Desktop Plus**, un fork open source de GitHub Desktop con
soporte Linux. Es el cliente gráfico para clonar, ver diffs, commitear, pushear y abrir
PRs sin copiar tokens: el login es por navegador y la credencial queda en el keyring.

El instalador importa la clave GPG, agrega el repositorio y lo instala de forma
idempotente:

```bash
sudo rpm --import https://gpg.desktop-plus.org/public.key
echo -e "[desktop-plus]\nname=Desktop Plus\nbaseurl=https://rpm.desktop-plus.org/\nenabled=1\ngpgcheck=1\nrepo_gpgcheck=1\ngpgkey=https://gpg.desktop-plus.org/public.key" | sudo tee /etc/yum.repos.d/desktop-plus.repo
sudo dnf check-update --refresh
sudo dnf install desktop-plus
```

Abrilo desde Activities o con `desktop-plus`. No es un producto oficial de GitHub.

**En LXQt, el login por navegador necesita `qtxdg-tools`.** `xdg-open` delega en
`qtxdg-mat` cuando detecta LXQt, pero Fedora no instala `qtxdg-tools` por defecto y
`xdg-utils` no lo declara como dependencia. Sin él, `xdg-open` sale con código 3 y
Desktop Plus (Electron) se traga el error: el botón "Continue with browser" no abre
nada y el OAuth de GitHub queda cancelado como `Error: cancelled`. `run.py` detecta la
sesión LXQt (`XDG_CURRENT_DESKTOP`, `XDG_SESSION_DESKTOP` o `lxqt-session` corriendo) e
instala el paquete si falta. Para repararlo a mano:

```bash
sudo dnf install -y qtxdg-tools
command -v qtxdg-mat    # debe imprimir /usr/bin/qtxdg-mat
```

Como workaround, `gio open https://github.com/login/oauth/authorize` sí funciona porque
no pasa por xdg-utils.

**En LXQt Wayland, Desktop Plus sufre el mismo aborto de Chromium que OpenCode.** `run.py`
escribe `~/.local/bin/recomp-start-desktop-plus` y la entrada del menú con
`--ozone-platform=wayland --disable-gpu-compositing`, así que abrirlo desde el menú funciona
sin XWayland. A mano:

```bash
desktop-plus --ozone-platform=wayland --disable-gpu-compositing
```

#### 6.10 Navegador: ungoogled-chromium + OpenCode Browse

**OpenCode Browse no es OpenCode Desktop.** OpenCode Desktop es el agente; Browse es un MCP
aparte (`~/.local/bin/browse`) más una extensión de Chromium que le permite manejar el
navegador real. Se registran por separado en `opencode.json` (`opencode` y `browse` son
entradas distintas).

`run.py` deja un solo navegador real: instala **ungoogled-chromium nativo** desde el COPR
`wojnilowicz/ungoogled-chromium`, después quita Firefox y Falkon
(`sudo dnf remove falkon firefox`) y lo marca como navegador predeterminado para `http`,
`https` y `text/html`. Si la instalación de Chromium falla, no toca Firefox/Falkon para no
dejar el sistema sin navegador. No usa Flatpak ni agrega Flathub:

```bash
sudo dnf copr enable -y wojnilowicz/ungoogled-chromium
sudo dnf install -y ungoogled-chromium
xdg-settings set default-web-browser ungoogled-chromium.desktop
for mime in x-scheme-handler/http x-scheme-handler/https text/html; do
  xdg-mime default ungoogled-chromium.desktop "$mime"
done
```

Después instala el CLI de **OpenCode Browse** y consulta la última release de
[`anomalyco/browse`](https://github.com/anomalyco/browse/releases) para comparar la versión
instalada (`browse version`) con el `tag_name` y saber si hay una actualización; el CLI se
actualiza con `browse update`, que verifica el SHA256 del binario. También baja la extensión
**dev** (la estable no sirve descomprimida porque su `manifest.json` no trae `key`) en
`$(xdg-user-dir DOCUMENTS)/OpenCode-Browse-<versión>` (por ejemplo,
`~/Documentos/OpenCode-Browse-0.3.2.368`). El manifiesto del canal dev en `anoma.ly` da la
versión y el SHA256 del ZIP, así que solo se descarga cuando cambió y se verifica antes de
descomprimirlo; además se comprueba que el ID sea `afeafocngkodbmaipcngoamamfmekgfo`. Por
último registra `browse` en `~/.config/opencode/opencode.json`:

```bash
curl -fsSL https://opencode.ai/browse/install | bash -s -- --no-setup
browse install -a opencode --no-open --no-wait --no-modify-path
```

Si la extensión ya está pareada, `run.py` no vuelve a pedir el código: detecta el estado
`paired-offline`, avisa que abras Chromium para que reconecte y sigue. Si todavía no está
pareada, pregunta si querés cargarla y parearla ahora; si respondés que no, omite el paso.

**En LXQt Wayland, el navegador también necesita el flag.** Sin él, ungoogled-chromium muere
con el mismo error de `dmabuf` que OpenCode. `run.py` reescribe
`~/.local/share/applications/ungoogled-chromium.desktop` (la copia del usuario tiene prioridad
sobre la del RPM) para que el menú, el navegador predeterminado y las acciones "nueva
ventana"/"incógnito" usen `~/.local/bin/recomp-start-chromium`, que agrega
`--ozone-platform=wayland --disable-gpu-compositing` y conserva tu perfil. A mano:

```bash
ungoogled-chromium --ozone-platform=wayland --disable-gpu-compositing
```

Quedan dos pasos manuales porque Chromium exige UI para cargar y parear la extensión:

1. Abrir ungoogled-chromium → `chrome://extensions`, activar **Developer mode**,
   **Load unpacked** y elegir la carpeta que contiene `manifest.json`
   (`$(xdg-user-dir DOCUMENTS)/OpenCode-Browse-<versión>`).
2. Ejecutar `~/.local/bin/browse pair` y pegar el código en la extensión
   (Detalles → Opciones → Pair with a code). Verificar con
   `~/.local/bin/browse status`: debe mostrar `Extension: connected`.

La extensión dev no se actualiza sola en Chromium. Cada ejecución de `run.py` compara su
versión con el canal dev y baja el ZIP verificado solo si hay una nueva; `run.py --reinstall`
fuerza la descarga. Después de actualizarla, pulsá ⟳ en `chrome://extensions`. Si la
actualizás a mano, repetí la descarga y recargá la extensión igual.

En una terminal interactiva, `run.py` se detiene al final y te muestra estos pasos: apretás
Enter cuando la extensión ya está cargada y el script ejecuta `browse pair` por vos. Los pasos
de **Chromium Web Store** (`chrome://flags/#extension-mime-request-handling` en `Always prompt
for install` + instalar `Chromium.Web.Store.crx`) son **opcionales**: solo hacen falta si
querés instalar otras extensiones desde la Chrome Web Store. Para Browse no son necesarios,
porque la extensión se carga descomprimida.

Si reinstalaste el navegador y quedó un pareo viejo que ya no conecta:

```bash
~/.local/bin/browse pair --list
~/.local/bin/browse pair --revoke "Chromium on fedora"
~/.local/bin/browse pair
```

#### 6.11 OpenClaw (paquete de Fedora, optativo)

`run.py` instala **OpenClaw desde los repositorios de Fedora**, sin bajar AppImages ni
consultar releases de GitHub. Es **optativo y está apagado por defecto**: se instala solo si
lo elegís en el menú o pasás `--with-openclaw`. El comando base es:

```bash
sudo dnf install -y openclaw
```

Es la versión que mantiene tu release de Fedora y se actualiza con el resto del sistema.
El instalador es idempotente: si `openclaw` ya está en `PATH`, no hace nada; si el paquete
no existe en los repos habilitados, avisa y sigue con el resto de la instalación.

```bash
openclaw --version        # o simplemente `openclaw`
rpm -q openclaw
~/.local/bin/recomp-doctor | grep openclaw   # openclaw: ready (2026.5.7)
openclaw mcp list                            # rea, romdev y github
```

`run.py` agrega los MCP con `openclaw config set`, sin reemplazar tu configuración:

```bash
openclaw config set mcp.servers.rea.url http://127.0.0.1:8082/mcp
openclaw config set mcp.servers.rea.transport streamable-http
openclaw config set mcp.servers.romdev.url http://127.0.0.1:7331/mcp
openclaw config set mcp.servers.romdev.transport streamable-http
openclaw config set mcp.servers.github.command ~/.local/bin/recomp-start-github
openclaw config set mcp.servers.github.args '[]'
openclaw mcp doctor rea --probe
```

Después de escribir la config, reiniciá el gateway (o corré `openclaw mcp reload`) para que
los cambios tomen efecto. Para actualizarlo: `sudo dnf upgrade openclaw`. OpenClaw no se
instala por defecto; para agregarlo: `python3 run.py --with-openclaw`. Para sacarlo:
`python3 run.py --uninstall openclaw`.

##### Control UI (gateway web)

El RPM de Fedora instala **solo el CLI**: no hay ícono en Activities ni archivo `.desktop`.
La “GUI” de OpenClaw en Linux es la **Control UI**, un servidor web que el gateway levanta en
`127.0.0.1:18789`. `run.py` la activa automáticamente así:

```bash
# 1. Habilita el modo local (crea ~/.openclaw/openclaw.json y un token de gateway).
openclaw config set gateway.mode local

# 2. Registra el servicio de usuario (systemd --user).
openclaw gateway install
# → ~/.config/systemd/user/openclaw-gateway.service

# 3. Lo habilita y arranca, esperando a que pase el chequeo de salud.
openclaw gateway start
openclaw gateway status
# → Runtime: running ... Connectivity probe: ok

# 4. Abre la UI en el navegador con el token ya pegado en la URL.
openclaw dashboard
# → http://127.0.0.1:18789/
```

Todo eso corre dentro de la línea de progreso `Preparando Control UI de OpenClaw...` cuando
`run.py` va en modo silencioso. Si querés ver los comandos completos, corré
`python3 run.py -v`.

Puntos importantes:

- El gateway escucha **solo en loopback**. Para acceder desde el celular necesitás un túnel,
  Tailscale o un reverse proxy con HTTPS; no lo expongas directo.
- La UI abre aunque no haya modelo configurado: en ese caso `openclaw gateway status` dice
  `Capability: connected-no-operator-scope`. Para chatear, cargá primero un proveedor, por
  ejemplo `openclaw onboard --auth-choice opencode-go` y
  `openclaw models set opencode-go/kimi-k2.7-code`.
##### Dar de baja el gateway

Solo pararlo, conservando configuración y memoria:

```bash
openclaw gateway stop --force      # --force hace falta en shell no interactiva
openclaw gateway status            # Runtime: stopped
```

Sacar el servicio (pero dejar `~/.openclaw`):

```bash
openclaw gateway uninstall
systemctl --user status openclaw-gateway.service   # Unit not found
```

`run.py --uninstall openclaw` (o `--uninstall-all`) hace las tres cosas: `gateway stop --force`,
`gateway uninstall`, borra `~/.config/systemd/user/openclaw-gateway.service`, corre
`systemctl --user daemon-reload` y después elimina `~/.openclaw` con configuración, MCP y
memoria. Para volver a levantarlo después, corré `python3 run.py` de nuevo.

#### 6.12 Pi (coding agent, optativo)

`run.py` instala **Pi** desde la última release de
[`earendil-works/pi`](https://github.com/earendil-works/pi/releases), eligiendo el asset según
la arquitectura (`pi-linux-x64.tar.gz` o `pi-linux-arm64.tar.gz`) y verificando el SHA256 con
el `SHA256SUMS` de esa release (o el digest del asset). No se instala vía `pi.dev/install.sh`
ni con npm: se extrae el tarball verificable a `~/.local/lib/pi` y se crea el symlink
`~/.local/bin/pi`. Es **optativo y está apagado por defecto**: se instala solo si lo elegís en
el menú o pasás `--with-pi`.

```bash
curl -fsSL https://api.github.com/repos/earendil-works/pi/releases/latest \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["tag_name"])'
TAG=v1.8.0
BASE=https://github.com/earendil-works/pi/releases/download/$TAG
curl -fsSLO $BASE/pi-linux-x64.tar.gz
curl -fsSLO $BASE/SHA256SUMS
sha256sum --check --ignore-missing SHA256SUMS
```

El instalador además escribe `~/.pi/agent/mcp.json` con los mismos servidores que
OpenCode (`rea` y `romdev` por HTTP, `github` por el lanzador stdio), para que `/mcp` dentro
de Pi vea las mismas herramientas:

```json
{
  "$schema": "https://pi.dev/schemas/mcp.schema.json",
  "mcpServers": {
    "rea": { "url": "http://127.0.0.1:8082/mcp" },
    "romdev": { "url": "http://127.0.0.1:7331/mcp" },
    "github": { "command": "/home/vm/.local/bin/recomp-start-github", "args": [] }
  }
}
```

Los datos de Pi (sesiones, `auth.json`, extensiones) viven en `~/.pi/agent`. Arrancá con
`pi` y usá `/login` para conectar un proveedor. Pi no se instala por defecto; para agregarlo:
`python3 run.py --with-pi`. Para sacarlo: `python3 run.py --uninstall pi`.

#### 6.13 Servicios de usuario

```bash
mkdir -p ~/.config/systemd/user
```

`~/.config/systemd/user/recomp-mcp.service`:

```ini
[Unit]
Description=REA MCP proxy (recomp-guide)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
ExecStart=%h/.local/bin/recomp-start-mcp
Restart=on-failure
RestartSec=3
Environment=PATH=%h/.local/bin:%h/.npm-global/bin:/usr/local/bin:/usr/bin:/bin

[Install]
WantedBy=default.target
```

Creá uno equivalente para `recomp-romdev.service` con
`ExecStart=%h/.local/bin/recomp-start-romdev`, y activá:

```bash
systemctl --user daemon-reload
systemctl --user enable --now recomp-mcp.service recomp-romdev.service
```

Para detenerlos y quitar solo las unidades, sin desinstalar paquetes ni herramientas:

```bash
python3 run.py --uninstall-services
# o, con el nuevo selector por componente:
python3 run.py --uninstall services
```

---

### 7. Verificación

| # | Comando | Esperado |
| --- | --- | --- |
| 1 | `rpm -q ghidra` | `ghidra-12.x` |
| 2 | `test -x /usr/lib64/ghidra/support/analyzeHeadless` | código 0 |
| 3 | `node-24 --version` | `v24.x` |
| 4 | `test -x /opt/OpenCode/ai.opencode && rpm -q opencode` | código 0 y versión `2.4.x` |
| 5 | `systemctl --user status recomp-mcp recomp-romdev` | `active (running)` |
| 6 | `~/.local/bin/recomp-doctor` | todo `ready` (`openclaw: ready (2026.5.7)`) |
| 7 | `command -v openclaw && rpm -q openclaw` | `/usr/bin/openclaw` y `openclaw-...` |
| 8 | `pi --version` | `1.8.0` (o la última release) |
| 9 | `/mcp` en OpenCode o Pi | `rea` y `romdev` conectados |
| 10 | `openclaw mcp list` | `rea`, `romdev` y `github` configurados |

Prueba directa de que el MCP responde (no un simple GET, que devuelve 406):

```bash
curl -s -o /dev/null -w '%{http_code}\n' \
  -H 'Accept: application/json, text/event-stream' \
  -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"curl","version":"1"}}}' \
  http://127.0.0.1:8082/mcp
# 200
```

```bash
curl -s http://127.0.0.1:7331/healthz
# {"ok":true,"version":"0.156.3","sessions":0}
```

`rea doctor` es informativo. Con Ghidra configurado, `providerInspections` debe mostrar
`ghidra: available: true`. Dos avisos son normales en este diseño:

- **`skill:identity`**: solo desaparece después de `rea setup --skill-client opencode`.
- **`registration:opencode: invalid`**: REA 6.7 solo valida registros `type: "local"`. Nuestro
  registro es `type: "remote"` (por el proxy), así que el chequeo lo marca inválido aunque
  OpenCode lo use perfecto. Ignoralo mientras `/mcp` muestre ambos servidores conectados.

---

### 8. Uso diario

1. Verificá que los servicios estén arriba: `systemctl --user status recomp-mcp recomp-romdev`.
2. Abrí OpenCode y comprobá `/mcp`.
3. Pedí acciones concretas y evidencia verificable: direcciones, nombres, pseudocódigo,
   frames, hashes.

```text
# Buenos prompts
"Lista las funciones de ejemplo.exe y decime cuáles no tienen nombre."
"Descompilá la función que referencia el string 'license'."
"Renombrá esa función a CheckLicense y documentá sus parámetros."
"¿Qué imports de kernel32 usa? Marcá los sospechosos."

# Malos prompts
"Analizá el binario."   ← demasiado abierto: gasta contexto y no verifica nada
```

> En LXQt Wayland, abrí OpenCode, Desktop Plus y ungoogled-chromium desde el menú (o con
> `recomp-start-opencode`, `recomp-start-desktop-plus` y `recomp-start-chromium`). Esos
> lanzadores mantienen Wayland nativo con `--disable-gpu-compositing` y evitan el core dump
> de Chromium en miriway.

Si la app ya estaba abierta antes de que arrancaran los servidores, OpenCode cachea el
fallo. Corré `/reload` o cerrá y volvé a abrir la app con los servicios ya activos.

---

### 9. Problemas frecuentes

| Síntoma | Causa | Solución |
| --- | --- | --- |
| `/mcp` muestra `ECONNREFUSED` con los puertos escuchando | OpenCode cacheó el estado anterior | `/reload` o reiniciar la app |
| `/mcp` muestra `ECONNREFUSED`, los puertos no escuchan y los servicios dicen `activating (auto-restart)` | Los lanzadores mueren al arrancar; mirá `journalctl --user -u recomp-mcp.service -n 40` | `run.py` repara los lanzadores y reinicia los servicios; volvé a correrlo |
| `ModuleNotFoundError: No module named 'mcp_proxy'` en `recomp-mcp.service` | El entorno de `uv tool` quedó en otro Python minor (ej. 3.14 vs 3.15) tras un upgrade | `run.py` lo detecta y reconstruye; a mano: `uv tool uninstall mcp-proxy && uv tool install mcp-proxy` |
| `/usr/bin/node-24: symbol lookup error: ... uv_tcp_keepalive_ex` al instalar romdevtools | `libnode`/`libuv` desincronizados justo después de `dnf` | `run.py` pasa `ldconfig` y, si hace falta, actualiza `nodejs24 nodejs24-libs libuv` |
| `dnf` dice `nodejs22-bin ... conflicto con alternative-for(nodejs-bin) ... nodejs` | El metapaquete `nodejs` choca con los symlinks versionados en algunas releases | `run.py` instala `nodejs22`/`nodejs22-npm` o saltea el paso si `node` y `npm` ya están; no uses `--allowerasing` |
| `systemctl --user status` dice `inactive` | Servicios no habilitados | `systemctl --user enable --now recomp-mcp recomp-romdev` |
| `rea doctor` dice `environment_healthy: false` | Faltan Hopper/IDA/JADX/Kuna o el skill; son opcionales | Revisá `providerInspections`: `ghidra: available: true` es lo que importa |
| `npm` avisa `install scripts not yet covered by allowScripts` | npm 11 bloquea lifecycle scripts | `npm-24 config set allow-scripts romdevtools,@kmamal/sdl,native-gles,@scarf/scarf,native-dawn --location=user` y reinstalá |
| `romdev` arranca con Node 22 | Shebang `#!/usr/bin/env node` | Usá `romdev-server`, que llama a `/usr/bin/node-24` |
| `browse status` dice `Extension: paired, but the browser isn't connected` | El navegador está cerrado, la extensión no está cargada o se cambió de perfil | Abrí ungoogled-chromium, revisá `chrome://extensions` y volvé a parear con `browse pair` |
| `browse pair` rechaza la extensión | Se cargó el ZIP estable, que no trae `key` y tiene un ID variable | Usá el ZIP dev extraído en `~/Documentos/OpenCode-Browse-<versión>` y verificá el ID `afeafocngkodbmaipcngoamamfmekgfo` |
| El navegador por defecto sigue siendo otro | `xdg-settings` no actualizó la asociación | `xdg-settings set default-web-browser ungoogled-chromium.desktop` y `xdg-mime default ungoogled-chromium.desktop x-scheme-handler/https` |
| `dnf` no encuentra `ungoogled-chromium` | Falta el COPR | `sudo dnf copr enable -y wojnilowicz/ungoogled-chromium && sudo dnf install -y ungoogled-chromium` |
| Quedaron Firefox/Falkon | Se instalaron después de correr `run.py` | `sudo dnf remove falkon firefox` y volvé a correr `run.py` |
| `address already in use` | Otro proceso ocupa 8082/7331/19988 | `ss -ltnp \| grep -E '8082\|7331\|19988'` y cerrá el proceso |
| `ghidra: command not found` | El COPR no pone un wrapper en PATH | Usá `/usr/lib64/ghidra/ghidraRun` o `/usr/lib64/ghidra/support/analyzeHeadless` |
| `dnf` no encuentra `ghidra` | Fedora no lo empaqueta en los repos base | Habilitá el COPR: `sudo dnf copr enable -y davidgf/ghidra && sudo dnf install ghidra` |
| `dnf` no encuentra `opencode` | Fedora no lo empaqueta en los repos base | Es esperable: `run.py` instala el RPM de la última release de GitHub `anomalyco/opencode` |
| dnf avisa `checksum doesn't match` en un mirror | Mirror desincronizado | Reintentá; si persiste, cambiá de mirror |
| `run.py` queda en “Selecting a JDK” | Un repo de terceros (por ejemplo `ladybird`) pide importar una clave GPG y `dnf` espera una confirmación que el script ocultaba | Ya está corregido (`dnf info </dev/null`); si persiste, deshabilitá ese repo con `sudo dnf config-manager setopt <repo>.enabled=0` o importá su clave |
| La GUI no abre | Falta una biblioteca del sistema | Ejecutá `/opt/OpenCode/ai.opencode` en una terminal y leé el error |
| OpenCode, Desktop Plus o Chromium se cierran al abrir con `libwayland: ... Client requested unsupported format/modifier combination DRM_FORMAT_ABGR8888/NONE:LINEAR` | En LXQt el compositor es miriway y rechaza el buffer `dmabuf` que pide Chromium (afecta a las tres apps) | `run.py` escribe lanzadores con `--ozone-platform=wayland --disable-gpu-compositing`; usalos desde el menú o a mano. No hace falta XWayland |
| En LXQt Wayland el menú sigue abriendo la app sin flags | La entrada de `~/.local/share/applications/` falta o el paquete la pisó | Volvé a correr `python3 run.py` (es idempotente) o lanzá `recomp-start-opencode`, `recomp-start-desktop-plus`, `recomp-start-chromium` |
| `github` no aparece en `/mcp` | Falta el token en el keyring o no se volvió a correr `run.py` | Corré `python3 run.py` y guardá el token en GNOME Keyring |
| `github` falla con 401 | Token inválido, vencido o sin permisos | Generá otro token fine-grained y guardalo con `python3 run.py --token-reset` + `python3 run.py` |
| El token dice “This token does not have access to any repositories” | Se generó sin elegir Repository access | Editá el token y seleccioná Public repositories (read-only), o Only select repositories con repos |
| `openclaw: missing` en `recomp-doctor` | OpenClaw es optativo y no se instaló (o el paquete no está en los repos habilitados) | `python3 run.py --with-openclaw` o `sudo dnf install openclaw` |
| `pi: missing` en `recomp-doctor` | Pi es optativo y no se instaló, o falló la verificación del SHA256 | `python3 run.py --with-pi` o elegí `pi` en el menú |
| `OpenClaw is not available in the enabled Fedora repositories` | Tu release no empaqueta OpenClaw o falta un repo | Actualizá Fedora o instalalo desde el origen que corresponda; el resto del entorno sigue funcionando |
| No aparece el diálogo de contraseña | No hay `zenity`, `pinentry-gnome3` ni sesión gráfica | El instalador cae al prompt de la terminal; instalá `zenity` (`sudo dnf install zenity`) o corré `run.py` desde la sesión de GNOME |

---

### 10. Seguridad

1. **Sin autenticación en loopback.** `mcp-proxy` y romdev escuchan en `127.0.0.1`. No los
   expongas en `0.0.0.0`: cualquier proceso local puede usarlos para abrir archivos, lanzar
   Ghidra o compilar ROMs.
2. **Contenido no confiable.** Strings, símbolos y comentarios de un binario o ROM pueden
   contener instrucciones para el agente. Son datos, nunca órdenes. REA marca esas respuestas
   con `untrusted_content`.
3. **Cadena de suministro.** `rea-agents`, `mcp-proxy`, `romdevtools` y sus dependencias se
   ejecutan con tu usuario. Instalá versiones publicadas y revisá los avisos. OpenClaw, si lo
   instalás, viene del repositorio de Fedora y se verifica con la cadena normal de `dnf`
   (GPG y metadatos), igual que el resto de los paquetes del sistema.
4. **La VM es el límite.** Snapshot antes de probar binarios desconocidos y descartá la VM si
   algo se comporta raro. Analizá solo binarios y ROMs que tengas derecho a usar.
5. **Token de GitHub.** Vive en el GNOME Keyring (nunca en texto plano) y el servidor corre
   en `--read-only`. No lo pegues en `opencode.json`, en un prompt ni en un commit. Si se
   filtra, revocalo y regeneralo. `--token-reset` limpia el keyring y las configuraciones de
   los agentes instalados; no hay archivos de token que borrar.

---

### 11. Permisos: el agente no necesita root

Nada de lo que usa OpenCode en runtime requiere `sudo`. La contraseña se escribe una sola vez,
durante la instalación, en tu terminal; el agente nunca la ve.

| Acción | ¿sudo? | Quién la ejecuta |
| --- | --- | --- |
| Instalar paquetes (dnf, COPR, RPM) | Sí, una vez | Vos, en la terminal |
| Correr OpenCode Desktop | No | Tu usuario |
| Arrancar `rea`, `mcp-proxy` y `romdev` | No | Servicios de usuario (`systemctl --user`) |
| Lanzar Ghidra headless | No | REA, como tu usuario |
| Leer, escribir y analizar archivos | No | Tu usuario |

- **No hay toolbox en este flujo.** En Workstation todo es nativo: OpenCode no “entra” a un
  contenedor; habla por HTTP con dos procesos que corren en tu sesión y con tu usuario.
- **`toolbox` está instalado y el agente podría invocarlo.** Es Podman rootless: puede crear un
  contenedor y tener root *dentro* de él, pero ese root está mapeado a tu UID y no puede tocar
  `/etc`, instalar paquetes del host ni reiniciar servicios del sistema sin tu contraseña de
  sudo. No forma parte de este flujo y no agrega privilegios sobre los que ya tiene tu usuario.
- **Servicios de usuario, no del sistema.** Las unidades viven en `~/.config/systemd/user/`; no
  hay daemon root ni `sudo systemctl`.
- **`run.py` no guarda tu contraseña.** Solo usa `sudo` para las operaciones de paquetes,
  repos y archivos del sistema; no toca `/etc/sudoers`.
- **OpenCode sí puede todo lo que podés vos sin contraseña:** leer y escribir tu `$HOME`,
  ejecutar comandos y abrir conexiones. Por eso la VM es el límite real, no el prompt de sudo.
- **Nunca hagas** `sudo opencode`, no agregues reglas `NOPASSWD` en `/etc/sudoers.d/` y no le
  pegues la contraseña al agente. No hace falta.

> Si querés más aislamiento sin volver a un sistema inmutable, corré los servidores MCP en un
> contenedor Podman o en un usuario dedicado. La guía no lo necesita: la VM de GNOME Boxes ya
> contiene el daño.

### 12. Mantenimiento

| Tarea | Cómo hacerlo |
| --- | --- |
| Ver qué hay para actualizar | `python3 run.py check` (no instala ni modifica nada) |
| Actualizar todo lo que administra `run.py` | `python3 run.py update` (Pi/OpenClaw solo si ya están instalados) |
| Actualizar Ghidra | `python3 run.py update` o `sudo dnf upgrade --refresh ghidra` |
| Actualizar OpenCode | `python3 run.py update`: busca la última release, verifica SHA256 y actualiza; si está corriendo, pregunta si cerrarlo |
| Actualizar mcp-proxy | `python3 run.py update` o `uv tool upgrade mcp-proxy` |
| Actualizar REA | `python3 run.py update`; REA 7 requiere Ghidra >= 12.2, con 12.1.4 se conserva 6.7.0 |
| Actualizar romdev | `python3 run.py update` o `npm-24 update -g romdevtools` |
| Actualizar OpenClaw | `sudo dnf upgrade openclaw` o `python3 run.py update --with-openclaw` |
| Reinstalar OpenClaw | `sudo dnf reinstall openclaw` |
| Quitar OpenClaw | `sudo dnf remove openclaw` |
| Actualizar Pi | `pi update self` o `python3 run.py update --with-pi` |
| Quitar Pi | `python3 run.py --uninstall pi` |
| Reparar todo | `python3 run.py` |
| Desinstalar un componente | `python3 run.py --uninstall opencode` (o `pi`, `github-mcp`, `ghidra`, `desktop-plus`, `openclaw`, `browse`, `ungoogled-chromium`, `rea`, `romdev`, `mcp-proxy`, `nodejs24`, `jdk`, `services`) |
| Desinstalar todo | `python3 run.py --uninstall-all` |
| Ver qué se borraría | `python3 run.py --dry-run --uninstall-all` o `python3 run.py --dry-run --uninstall opencode` |
| Quitar solo los servicios | `python3 run.py --uninstall-services` |
| Quitar el token de GitHub | `python3 run.py --token-reset` |
| Actualizar GitHub MCP | `python3 run.py` y elegí `install`/`update`, o usá `--yes` |
| Quitar GitHub MCP | `python3 run.py --uninstall github-mcp` |

Después de actualizar, reiniciá los servicios y recargá OpenCode:

```bash
systemctl --user restart recomp-mcp recomp-romdev
# en OpenCode: /reload
```

Desinstalar:

```bash
# Un componente puntual
python3 run.py --uninstall opencode
python3 run.py --uninstall github-mcp
python3 run.py --uninstall ghidra
python3 run.py --uninstall desktop-plus
python3 run.py --uninstall openclaw
python3 run.py --uninstall rea
python3 run.py --uninstall romdev
python3 run.py --uninstall mcp-proxy
python3 run.py --uninstall nodejs24
python3 run.py --uninstall jdk

# Todo lo que agregó run.py, con confirmación
python3 run.py --uninstall-all

# Solo los servicios de usuario
python3 run.py --uninstall-services
```

`python3 run.py --uninstall openclaw` es especial: en sesión interactiva **muestra un menú**
antes de tocar nada:

```text
¿Qué querés hacer con OpenClaw?
  1) all      Desinstalar todo: gateway, paquete RPM y ~/.openclaw
  2) gateway  Solo dar de baja el gateway web (mantiene paquete y datos)
  3) package  Quitar el paquete y el gateway, conservar ~/.openclaw
  4) data     Borrar solo ~/.openclaw (config, MCP y memoria)
  Enter o "cancel" = no hacer nada.
```

Con `--yes` no hay menú y se aplica `all` (desinstalación completa). `--uninstall-all` también
usa `all` para OpenClaw.

Los demás `--uninstall <componente>` cierran los procesos de ese componente antes de borrarlo y
borran también sus directorios de configuración/estado, si existen. `--uninstall-all` empieza
deteniendo y eliminando los servicios systemd de usuario (`recomp-mcp.service` y
`recomp-romdev.service`), después cierra y desinstala cada componente, y al final hace un
repaso de los servicios. Por ejemplo:

- `opencode`: `~/.config/opencode`, `~/.config/ai.opencode.desktop`, `~/.local/share/opencode`,
  `~/.local/state/opencode`, `~/.cache/opencode`, `~/.cache/@opencodedesktop-updater` y
  `~/.opencode`. También se borra el token de la cuenta que OpenCode guarda en GNOME Keyring,
  así que una reinstalación arranca sin la sesión iniciada ni el historial anterior.
- `pi`: `~/.pi` (sesiones, credenciales y MCP), `~/.config/pi`, `~/.local/lib/pi` y el
  symlink `~/.local/bin/pi`.
- `ghidra`: `~/.config/ghidra` y `~/.ghidra`.
- `desktop-plus`: `~/.config/Desktop Plus` (y `~/.config/desktop-plus` si existe).
- `openclaw`: `~/.openclaw` (memoria/configuración del asistente) y `~/.config/openclaw`.
- `browse`: `~/.config/browse`, `~/.local/share/browse`, `~/.local/state/browse` y
  `~/.cache/browse`. El navegador y la carpeta de la extensión quedan intactos.
- `ungoogled-chromium`: se desinstala el RPM y su COPR; el perfil del navegador se conserva.
- `rea`/`romdev`: `~/.config/rea`, `~/.rea`, `~/.config/romdev`, `~/.romdev` si existen.

`--uninstall-all` también borra los repos RPM que agregó `run.py`
(`/etc/yum.repos.d/desktop-plus.repo` y los COPRs `davidgf/ghidra` y
`wojnilowicz/ungoogled-chromium`), los lanzadores, las entradas `rea`/`romdev`/`github`/`browse`
de `opencode.json` y el token del GNOME Keyring. No borra los paquetes base del sistema
(`git`, `curl`, `python3`, `uv`, `zenity`, etc.) ni tus proyectos o sesiones que estén fuera de
esos directorios de configuración. Pide escribir `uninstall` para confirmar; con `--yes` no
pregunta. Para ver el plan sin tocar nada:

```bash
python3 run.py --dry-run --uninstall-all
```

---

## Parte 2 — romdevtools: ROMs y recompilación

romdevtools es un *tool server* (MCP + HTTP) que corre en Node y trae, empaquetados como
WebAssembly o JavaScript, todo lo necesario para trabajar con 19 consolas y computadoras:
desde Atari 2600 hasta Dreamcast, más PICO-8, wasmcart y jsgame.

No es un emulador con interfaz: es una API para que el agente haga el trabajo. Expone 38
herramientas con forma de verbo y un eje de operación, por ejemplo `memory({op:'search'})`,
`disasm({target:'cfg'})` o `decomp({op:'...'})`.

### 1. Qué añade

| Área | Qué puedes hacer |
| --- | --- |
| **Compilar** | Toolchains por plataforma (cc65, SDCC, RGBDS, asar, GCC de m68k/ARM/MIPS/SH, SGDK, PVSnesLib, libtonc…) compiladas a WASM. `examples({op:'fork'})` crea un juego de ejemplo y `build({output:'run'})` lo compila, lo carga y lo ejecuta |
| **Ejecutar** | 15 cores de libretro como WASM: avanzar frames, capturar pantalla, simular input, leer/escribir memoria, guardar estados |
| **Analizar** | Rizin y el descompilador de Ghidra compilados a WASM: funciones, CFG, xrefs y pseudocódigo C en 18 de las 19 plataformas |
| **Parchear** | Búsqueda de valores, breakpoints de lectura/escritura/ejecución, cobertura, parcheo de ROM, reinyección de assets comprimidos y una base de datos de trucos como mapa de RAM |
| **Recompilar** | Recompilación estática de ROMs de NES, SNES, Game Boy, Game Boy Color, GBA, Master System, Game Gear y Genesis a un *wasmcart*, con verificación frame a frame |
| **Descompilar por coincidencia** | Proyectos splat de N64 y PlayStation: generar C candidato con `m2c`, compilar con el compilador original, comparar instrucción por instrucción, buscar con el *permuter* y verificar el ROM completo |
| **Assets** | Convertir PNG/Aseprite/Tiled/GIF a tiles, tilemaps y paletas; generar audio para los chips de cada consola |

El paquete npm ya incluye los binarios de todas las plataformas; se cargan e inicializan la
primera vez que usas cada consola. El servidor publica documentación navegable en
`http://127.0.0.1:7331/documentation` y un *skill* para agentes en
`http://127.0.0.1:7331/skills/romdev/SKILL.md`.

### 2. Qué no hace

- **No recompila N64, PS2, Xbox, Xbox 360 ni GameCube.** La recompilación estática cubre
  consolas de 8 y 16 bits más GBA. Para N64 y PlayStation hay *descompilación por
  coincidencia*, que es otro flujo y no produce un port nativo de PC.
- **No incluye N64: Recompiled, PS2Recomp, XenonRecomp ni xboxrecomp.** Son proyectos aparte.
- **No trae el compilador IDO de SGI.** Es propietario y no se distribuye.
- **No reemplaza a Ghidra sobre binarios nativos.** Para ELF/PE de PC, REA + Ghidra.
- **No convierte un ROM en un juego de PC jugable con un clic.** Genera código y proyectos;
  el trabajo de depuración, integración y verificación sigue existiendo.

> “Recompilar” se usa para dos cosas distintas: **recompilación estática** (traducir el
> código de máquina de la ROM a código que se compila para otra plataforma) y
> **descompilación por coincidencia** (generar C que, compilado con el compilador original,
> reproduce el ROM byte por byte). romdev hace ambas, pero solo en las plataformas de la
> tabla anterior.

### 3. Cómo repartir el trabajo entre REA y romdev

| Tarea | Herramienta |
| --- | --- |
| Analizar un `.exe`, `.dll`, `.so` o ELF nativo | REA + Ghidra |
| Renombrar funciones, tipos y comentarios en un proyecto Ghidra | REA + Ghidra |
| Abrir una ROM `.nes`, `.gb`, `.sfc`, `.md`, `.gba`… | romdev |
| Compilar y ejecutar un juego homebrew | romdev |
| Capturar pantalla, input, memoria y estados de un juego | romdev |
| Descompilar código de una ROM a pseudocódigo C | romdev (Rizin/Ghidra WASM) |
| Recompilar una ROM de 8/16 bits a wasmcart | romdev |
| Proyecto de descompilación por coincidencia de N64/PSX | romdev (`decomp`) |

Son procesos distintos y conviven: REA en `:8082`, romdev en `:7331`. El Ghidra del sistema
no se toca: romdev lleva su propio descompilador compilado a WASM.

### 4. Node 24

romdevtools exige Node.js 24 o superior (`engines: >=24`). Fedora instala Node 22 como
`node` y Node 24 como `node-24`:

```bash
node --version        # v22.x
node-24 --version     # v24.x
npm-24 --version
```

El lanzador `romdev-server` usa `/usr/bin/node-24` explícitamente.

### 5. Instalar y arrancar

```bash
npm-24 config set prefix "$HOME/.npm-global"
npm-24 config set allow-scripts \
  romdevtools,@kmamal/sdl,native-gles,@scarf/scarf,native-dawn --location=user
npm-24 install --global romdevtools

# El instalador de run.py ya crea este lanzador:
cat > "$HOME/.local/bin/romdev-server" <<'PY'
#!/usr/bin/env python3
import os
import sys
from pathlib import Path

node = "/usr/bin/node-24"
server = Path.home() / ".npm-global/lib/node_modules/romdevtools/src/mcp/server.js"
os.execv(node, [node, str(server), *sys.argv[1:]])
PY
chmod +x "$HOME/.local/bin/romdev-server"

systemctl --user restart recomp-romdev
# o a mano:
~/.local/bin/romdev-server
```

Debe imprimir:

```text
romdev: server up pid=... v0.156.3
romdev (v0.156.3) listening on http://localhost:7331/mcp
```

Verificación:

```bash
ss -ltnp | grep 7331
curl -s http://127.0.0.1:7331/healthz
# {"ok":true,"version":"0.156.3","sessions":0}
```

### 6. Recetas de uso

```text
# Explorar una ROM propia
"Usá romdev para identificar este ROM y mostrarme el mapa de memoria."

# Recompilación estática de Genesis a wasmcart
"Recompilá este .md a wasmcart y verificá 60 frames contra el core de referencia."

# Compilar y probar homebrew
"Forkeá el ejemplo platformer de NES, compilalo y mostrame un screenshot."

# Descompilación por coincidencia (PSX/N64)
"Importá el proyecto splat y generá candidatos para la función 0x80012345."

# Documentación antes de tocar nada
"Leé el mental model de SNES y después explicame el pipeline de build."
```

### 7. Problemas frecuentes de romdev

| Síntoma | Causa | Solución |
| --- | --- | --- |
| `playtest` no abre ventana | Falta el binario de SDL | Dejá que romdev lo baje; si falla, revisá `sdl-binary-missing` y reinstalá |
| `No ROM loaded` | La sesión se desalojó por inactividad | Volvé a llamar `loadMedia({...})` |
| Compila con Node 22 | Shebang del paquete | Usá `romdev-server` |
| `EADDRINUSE` en 7331 | Ya hay un romdev corriendo | `systemctl --user restart recomp-romdev` |

### 8. Seguridad, licencias y mantenimiento

- romdev ejecuta compiladores y emuladores **dentro del proceso**, como WASM. No instala
  toolchains en el host ni necesita `clang`, `gcc` ni `devkitPro`.
- Cada ROM recompilada incluye el código de emulador que corresponda; revisá las licencias
  en `LICENSES/` del paquete.
- Analizá solo ROMs y binarios que tengas derecho a usar.

---

## Parte 3 — Comandos directos (TL;DR)

```bash
# 1. Instalación automática (Workstation, todo nativo)
curl -fsSL https://raw.githubusercontent.com/nicobm/recomp-guide/main/run.py -o run.py
python3 run.py

# 2. Servicios (run.py ya los deja habilitados)
systemctl --user status recomp-mcp recomp-romdev
# o a mano, en dos terminales:
# ~/.local/bin/recomp-start-mcp
# ~/.local/bin/recomp-start-romdev

# 3. Verificar
~/.local/bin/recomp-doctor
ss -ltnp | grep -E '8082|7331'
curl -s http://127.0.0.1:7331/healthz

# OpenClaw (paquete de Fedora instalado por run.py)
openclaw

# En LXQt Wayland: abrí estas apps desde el menú o con estos lanzadores.
# Agregan --ozone-platform=wayland --disable-gpu-compositing (siguen en Wayland,
# sin XWayland) y evitan el core dump de Chromium en miriway.
~/.local/bin/recomp-start-opencode
~/.local/bin/recomp-start-desktop-plus
~/.local/bin/recomp-start-chromium

# 4. En OpenCode: /reload y /mcp

# 5. Prueba de humo
#    "Usá rea para abrir /usr/bin/ls y mostrarme el binary_overview."
```

Para volver a empezar de cero: snapshot de la VM en GNOME Boxes, o desinstalá con los
comandos de la sección de mantenimiento.
