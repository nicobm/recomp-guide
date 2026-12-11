#!/usr/bin/env python3
"""recomp-guide installer (Fedora Workstation only).

Installs OpenCode Desktop + Ghidra/REA + romdev + GitHub MCP + OpenCode Browse +
Desktop Plus. Pi and OpenClaw are optional and stay off by default.

Repository: https://github.com/nicobm/recomp-guide
License: MIT

Usage:
    ./run.py                  # install / repair (skip current components)
    ./run.py check            # check installed/latest versions, change nothing
    ./run.py update           # update only the components that are outdated
    ./run.py reinstall        # reinstall every installed managed component
    ./run.py uninstall        # uninstall everything this script installed
    ./run.py --dry-run        # show what would be done
    ./run.py --yes            # do not ask for confirmation
    ./run.py --verbose        # show the full installation output
    ./run.py --no-services    # do not install the systemd user services
    ./run.py --with-cli       # also install the OpenCode terminal CLI
    ./run.py --with-pi        # also install the Pi coding agent (optional)
    ./run.py --with-openclaw  # also install OpenClaw from Fedora (optional)
    ./run.py --no-pi          # do not preselect Pi (off by default)
    ./run.py --no-openclaw    # do not preselect OpenClaw (off by default)
    ./run.py --no-rust-anything  # do not install the rust-anything CLI/skill
    ./run.py --uninstall-all  # remove everything this script installed
    ./run.py --uninstall opencode   # remove one component
"""

from __future__ import annotations

import argparse
import base64
import codecs
import contextlib
import getpass
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.request
import zipfile
from collections.abc import Callable
from pathlib import Path


def _preload_stdlib() -> None:
    """Carga ahora los módulos del stdlib que Python importa de forma perezosa.

    El paso "paquetes base" puede actualizar python3-libs mientras este proceso
    sigue en memoria (en Fedora 45 LXQt pasa de 3.15.0 a 3.15.2).  A partir de
    ahí, el primer import perezoso contra el árbol reemplazado falla: el códec
    ``idna`` que usan ``http.client`` y ``ssl`` para la cabecera Host devuelve
    "unknown encoding: idna", y con eso se caen todas las descargas y las
    pruebas de los MCP locales.  Importarlos antes de tocar dnf deja al proceso
    inmune a ese reemplazo.
    """
    for name in ("idna", "utf-8"):
        try:
            codecs.lookup(name)
        except LookupError:
            pass
    for module in ("gzip", "bz2", "lzma"):
        try:
            __import__(module)
        except ImportError:
            pass


_preload_stdlib()

SCRIPT_VERSION = "3.11.2"
REPO_URL = "https://github.com/nicobm/recomp-guide"
RAW_RUN_URL = "https://raw.githubusercontent.com/nicobm/recomp-guide/main/run.py"
OPENCODE_REPO = "anomalyco/opencode"
OPENCODE_DESKTOP_ASSETS = {
    "x86_64": "opencode-desktop-linux-x86_64.rpm",
    "aarch64": "opencode-desktop-linux-aarch64.rpm",
}
OPENCODE_CLI_INSTALL = "https://opencode.ai/v2/install"
ANTIGRAVITY_VERSION = "2.39.0"
ANTIGRAVITY_URL = (
    "https://storage.googleapis.com/antigravity-public/antigravity-hub/"
    "2.39.0-6460267027103744/linux-x64/Antigravity.tar.gz"
)
ANTIGRAVITY_DIR = Path.home() / ".local" / "lib" / "antigravity"
ANTIGRAVITY_CONFIG_DIR = Path.home() / ".gemini" / "antigravity"
ANTIGRAVITY_MCP_CONFIG = ANTIGRAVITY_CONFIG_DIR / "mcp_config.json"
PI_REPO = "earendil-works/pi"
PI_ASSETS = {
    "x86_64": "pi-linux-x64.tar.gz",
    "aarch64": "pi-linux-arm64.tar.gz",
}
RUST_ANYTHING_REPO = "erkamyaman/rust-anything"
RUST_ANYTHING_TRIPLES = {
    "x86_64": "x86_64-unknown-linux-gnu",
    "aarch64": "aarch64-unknown-linux-gnu",
}
GHIDRA_COPR = "davidgf/ghidra"
JDK_PACKAGES = (
    "java-25-openjdk-devel",
    "java-21-openjdk-devel",
    "java-latest-openjdk-devel",
)
GITHUB_MCP_REPO = "github/github-mcp-server"
GITHUB_MCP_TOOLSETS = "repos,issues,pull_requests"
NPM_ALLOW_SCRIPTS = "romdevtools,@kmamal/sdl,native-gles,@scarf/scarf,native-dawn"
MCP_REA_URL = "http://127.0.0.1:8082/mcp"
MCP_ROMDEV_URL = "http://127.0.0.1:7331/mcp"
BROWSE_REPO = "anomalyco/browse"
BROWSE_RELEASE_API = f"https://api.github.com/repos/{BROWSE_REPO}/releases/latest"
BROWSE_RELEASE_SERVICE = "https://anoma.ly"
BROWSE_INSTALL_URL = "https://opencode.ai/browse/install"
BROWSE_EXTENSION_URL = (
    f"{BROWSE_RELEASE_SERVICE}/release/browse/extension/dev/chromium"
)
BROWSE_EXTENSION_MANIFEST = (
    f"{BROWSE_RELEASE_SERVICE}/release/browse/extension/dev.json"
)
BROWSE_EXTENSION_ID = "afeafocngkodbmaipcngoamamfmekgfo"
BROWSE_EXTENSION_NAME = "OpenCode-Browse"
BROWSE_EXTENSION_STAGING = ".browse-extension.new"
UNGOOGLED_CHROMIUM_COPR = "wojnilowicz/ungoogled-chromium"
UNGOOGLED_CHROMIUM_DESKTOP = "ungoogled-chromium.desktop"

# El token del GitHub MCP vive en GNOME Keyring (Secret Service), nunca en un
# archivo.  El lanzador lo consulta al arrancar el servidor.
SECRET_SERVICE = "recomp-guide-github-mcp"
SECRET_ACCOUNT = "github.com"
SECRET_LABEL = "recomp-guide GitHub MCP token"
SECRET_ATTRS = ("service", SECRET_SERVICE, "account", SECRET_ACCOUNT)

HOME = Path.home()
BIN_DIR = HOME / ".local" / "bin"
CACHE_DIR = HOME / ".cache" / "recomp-guide"
CONFIG_DIR = HOME / ".config" / "recomp-guide"
OPENCODE_CONFIG = HOME / ".config" / "opencode" / "opencode.json"
OPENCODE_GUI_BINARY = Path("/opt/OpenCode/ai.opencode")
DESKTOP_PLUS_BINARY = Path("/usr/bin/desktop-plus")
CHROMIUM_BINARY = Path("/usr/bin/ungoogled-chromium")
OPENCODE_WAYLAND_LAUNCHER = BIN_DIR / "recomp-start-opencode"
DESKTOP_PLUS_WAYLAND_LAUNCHER = BIN_DIR / "recomp-start-desktop-plus"
CHROMIUM_WAYLAND_LAUNCHER = BIN_DIR / "recomp-start-chromium"
DESKTOP_APPLICATIONS_DIR = HOME / ".local" / "share" / "applications"
# Chromium pide dmabuf ABGR8888 con modificador LINEAR y miriway lo rechaza.
# Desactivar el compositing GPU deja la ventana en Wayland nativo usando
# buffers de memoria compartida; no hace falta XWayland ni el backend X11.
CHROMIUM_WAYLAND_FLAGS = ("--ozone-platform=wayland", "--disable-gpu-compositing")
CHROMIUM_DESKTOP_MARKER = "# recomp-guide: Chromium on native Wayland (LXQt/miriway)"
CHROMIUM_DESKTOP_IDS = (
    "ai.opencode.desktop.desktop",
    "opencode-desktop.desktop",
    "desktop-plus.desktop",
    UNGOOGLED_CHROMIUM_DESKTOP,
)
PI_DIR = HOME / ".local" / "lib" / "pi"
RUST_ANYTHING_DIR = HOME / ".local" / "lib" / "rust-anything"
PI_CONFIG_DIR = HOME / ".pi"
NPM_GLOBAL = HOME / ".npm-global"

# Orden de desinstalación: primero lo que depende de lo demás.
UNINSTALL_COMPONENTS = (
    "rea",
    "romdev",
    "rust-anything",
    "browse",
    "ungoogled-chromium",
    "mcp-proxy",
    "github-mcp",
    "opencode",
    "pi",
    "ghidra",
    "desktop-plus",
    "openclaw",
    "antigravity",
    "nodejs24",
    "jdk",
    "services",
)

# Filled in by main().
ASSUME_YES = False
CONFIRM_INSTALL = False
DRY_RUN = False
VERBOSE = False
UPDATE_MODE = False
REINSTALL = False
CHECK_ONLY = False
OPENCLAW_UNINSTALL_MODE = "all"
PROGRESS_ACTIVE = False
_PROGRESS_DETAIL = ""
_PROGRESS_ERRORS: list[str] = []
PROGRESS_DEPTH = 0
INSTALL_SERVICES = True
UNINSTALL_ALL = False
UNINSTALL_COMPONENT = ""
UNINSTALL_SERVICES = False
TOKEN_RESET = False
INSTALL_GITHUB = True
INSTALL_OPENCODE = True
INSTALL_PI = False
INSTALL_OPENCLAW = False
INSTALL_ANTIGRAVITY = False
INSTALL_RUST_ANYTHING = True
# install | update | uninstall | skip
GITHUB_ACTION = "skip"
WITH_CLI = False
MCP_VERIFY_FAILED = False
ARCH = os.uname().machine
GHIDRA_DIR = "/usr/lib64/ghidra"
SUDO: list[str] = ["sudo"]
LOG_FILE = CACHE_DIR / "install.log"
_TEE = None  # Tee activo, si existe; se usa para escribir solo al log.

_TTY = sys.stdout.isatty() and not os.environ.get("NO_COLOR")

C_RESET = "\033[0m" if _TTY else ""
C_BOLD = "\033[1m" if _TTY else ""
C_DIM = "\033[2m" if _TTY else ""
C_RED = "\033[1;31m" if _TTY else ""
C_GREEN = "\033[1;32m" if _TTY else ""
C_YELLOW = "\033[1;33m" if _TTY else ""
C_CYAN = "\033[1;36m" if _TTY else ""


# ---------------------------------------------------------------------------
# Output helpers
# ---------------------------------------------------------------------------


class Tee:
    """Send fd 1/2 to both the terminal and the install log."""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._saved = (os.dup(1), os.dup(2))
        self._log = open(path, "ab", buffering=0)
        read_fd, write_fd = os.pipe()
        os.dup2(write_fd, 1)
        os.dup2(write_fd, 2)
        os.close(write_fd)
        self._read_fd = read_fd
        self._thread = threading.Thread(target=self._pump, daemon=True)
        self._thread.start()

    def _pump(self) -> None:
        while True:
            try:
                chunk = os.read(self._read_fd, 65536)
            except OSError:
                break
            if not chunk:
                break
            try:
                os.write(self._saved[0], chunk)
            except OSError:
                pass
            self._log.write(chunk)

    def write(self, text: str) -> None:
        """Escribe en el archivo de log sin mostrarlo en la terminal."""
        self._log.write(text.encode("utf-8"))

    def close(self) -> None:
        for stream in (sys.stdout, sys.stderr):
            try:
                stream.flush()
            except Exception:
                pass
        os.dup2(self._saved[0], 1)
        os.dup2(self._saved[1], 2)
        self._thread.join(timeout=5)
        try:
            os.close(self._read_fd)
        except OSError:
            pass
        for fd in self._saved:
            try:
                os.close(fd)
            except OSError:
                pass
        self._log.close()


def write_log_only(message: str) -> None:
    """Guarda texto en el log sin ensuciar la terminal (modo silencioso)."""
    if _TEE is not None:
        _TEE.write(message)
    elif not VERBOSE:
        # Antes de crear el Tee (validaciones iniciales) no hay nada que mostrar.
        pass


def verbose(message: str) -> None:
    """Muestra el detalle solo con --verbose; siempre queda en el log."""
    if VERBOSE:
        print(message, flush=True)
    else:
        write_log_only(message + "\n")


def log(message: str) -> None:
    verbose(f"{C_CYAN}==>{C_RESET} {message}")


def ok(message: str) -> None:
    text = f"{C_GREEN}[ok]{C_RESET} {message}"
    if not VERBOSE and PROGRESS_ACTIVE:
        write_log_only(text + "\n")
    else:
        print(text, flush=True)


def warn(message: str) -> None:
    text = f"{C_YELLOW}[!]{C_RESET} {message}"
    if not VERBOSE and PROGRESS_ACTIVE:
        write_log_only(text + "\n")
        _PROGRESS_ERRORS.append(text)
    else:
        print(text, file=sys.stderr, flush=True)


def err(message: str) -> None:
    text = f"{C_RED}[error]{C_RESET} {message}"
    if not VERBOSE and PROGRESS_ACTIVE:
        write_log_only(text + "\n")
        _PROGRESS_ERRORS.append(text)
    else:
        print(text, file=sys.stderr, flush=True)


def die(message: str) -> None:
    err(message)
    raise SystemExit(1)


def dim(message: str) -> None:
    verbose(f"{C_DIM}{message}{C_RESET}")


def version_label(value: str) -> str:
    """'mcp-proxy 0.15.2' -> 'v0.15.2'; vacío si no hay un número de versión."""
    text = (value or "").strip()
    if not text:
        return ""
    token = text.splitlines()[0].split()[-1].strip().strip('"')
    if not token or not any(char.isdigit() for char in token):
        return ""
    return token if token[:1].lower() == "v" else f"v{token}"


@contextlib.contextmanager
def progress(
    label: str,
    *,
    verb: str | None = None,
    done: str = "instalado",
    version: str | Callable[[], str] | None = None,
) -> object:
    """Línea única con spinner en modo silencioso; detalle solo con --verbose."""
    global PROGRESS_ACTIVE, _PROGRESS_ERRORS, PROGRESS_DEPTH

    if verb is None:
        verb = "Actualizando" if UPDATE_MODE else "Instalando"

    def finished_label() -> str:
        raw = ""
        if version is not None:
            try:
                raw = version() if callable(version) else version
            except Exception:  # noqa: BLE001 - una versión no debe romper la línea
                raw = ""
        label_version = version_label(str(raw or ""))
        return f"{label} {label_version}" if label_version else label

    if VERBOSE:
        print(f"{C_CYAN}==>{C_RESET} {label}", flush=True)
        yield
        return

    if not _TTY:
        # Sin TTY no se puede reemplazar la línea: se imprimen principio y fin.
        print(f"{verb} {label}...", flush=True)
        _PROGRESS_ERRORS = []
        PROGRESS_DEPTH += 1
        PROGRESS_ACTIVE = True
        failed = False
        try:
            yield
        except BaseException:
            failed = True
            raise
        finally:
            PROGRESS_DEPTH -= 1
            PROGRESS_ACTIVE = PROGRESS_DEPTH > 0
            if failed:
                print(f"✖ {label} falló", flush=True)
            elif _PROGRESS_ERRORS:
                print(f"⚠ {finished_label()} terminó con avisos", flush=True)
                for text in _PROGRESS_ERRORS:
                    print(text, file=sys.stderr, flush=True)
            else:
                print(f"✔ {finished_label()} {done}", flush=True)
        return

    frames = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
    stop = threading.Event()
    _PROGRESS_ERRORS = []
    PROGRESS_DEPTH += 1
    PROGRESS_ACTIVE = True

    def spin() -> None:
        index = 0
        while not stop.wait(0.1):
            sys.stdout.write(
                f"\r\033[2K{frames[index % len(frames)]} {verb} {label}...{_PROGRESS_DETAIL}"
            )
            sys.stdout.flush()
            index += 1

    thread = threading.Thread(target=spin, daemon=True)
    thread.start()
    failed = False
    try:
        yield
    except BaseException:
        failed = True
        raise
    finally:
        stop.set()
        thread.join(timeout=1)
        sys.stdout.write("\r\033[2K")
        sys.stdout.flush()
        PROGRESS_DEPTH -= 1
        PROGRESS_ACTIVE = PROGRESS_DEPTH > 0
        if failed:
            print(f"{C_RED}✖{C_RESET} {label} falló", flush=True)
            for text in _PROGRESS_ERRORS:
                print(text, file=sys.stderr, flush=True)
        elif _PROGRESS_ERRORS:
            print(
                f"{C_YELLOW}⚠{C_RESET} {finished_label()} terminó con avisos",
                flush=True,
            )
            for text in _PROGRESS_ERRORS:
                print(text, file=sys.stderr, flush=True)
        else:
            print(f"{C_GREEN}✔{C_RESET} {finished_label()} {done}", flush=True)


def have(command: str) -> bool:
    return shutil.which(command) is not None


def print_bold(message: str) -> None:
    print(f"{C_BOLD}{message}{C_RESET}", flush=True)


# ---------------------------------------------------------------------------
# Command helpers
# ---------------------------------------------------------------------------


def run(
    command: list[object],
    *,
    sudo: bool = False,
    check: bool = True,
    capture: bool = False,
    env: dict[str, str] | None = None,
    input_text: str | None = None,
) -> subprocess.CompletedProcess[str]:
    argv = [str(part) for part in command]
    if sudo:
        argv = [*SUDO, *argv]
    # En modo silencioso capturamos la salida del comando y la mandamos solo
    # al log; con --verbose se hereda como antes.
    quiet_capture = not VERBOSE and not capture
    kwargs: dict[str, object] = {
        "check": False,
        "text": True,
        "env": env,
    }
    if capture or quiet_capture:
        kwargs["stdout"] = subprocess.PIPE
        kwargs["stderr"] = subprocess.PIPE
    if input_text is not None:
        kwargs["input"] = input_text
    try:
        result = subprocess.run(argv, **kwargs)  # type: ignore[arg-type]
    except FileNotFoundError:
        die(f"Missing command: {argv[0]}")
    if quiet_capture:
        for stream in (result.stdout, result.stderr):
            if stream:
                write_log_only(stream)
    if check and result.returncode != 0:
        if quiet_capture and result.stderr:
            err(result.stderr.rstrip())
        raise SystemExit(result.returncode)
    return result


def confirm(question: str, default: str = "n") -> bool:
    if ASSUME_YES:
        return True
    if not sys.stdin.isatty():
        die("Non-interactive shell. Re-run with --yes.")
    suffix = "[Y/n]" if default == "y" else "[y/N]"
    try:
        answer = input(f"{C_BOLD}{question}{C_RESET} {suffix} ").strip().lower()
    except EOFError:
        answer = ""
    if default == "y":
        return answer in ("", "y", "yes")
    return answer in ("y", "yes")


def read_os_release() -> dict[str, str]:
    data: dict[str, str] = {}
    try:
        text = Path("/etc/os-release").read_text(encoding="utf-8")
    except OSError:
        return data
    for line in text.splitlines():
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        data[key.strip()] = value.strip().strip('"').strip("'")
    return data


def pkg_available(package: str) -> bool:
    """True if dnf can see the package.

    stdin is /dev/null so dnf never waits for an invisible GPG-key prompt
    (a third-party repo with a missing key can otherwise block the loop).
    """
    try:
        result = subprocess.run(
            ["dnf", "-q", "info", package],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    except OSError:
        return False
    return result.returncode == 0


def pkg_installed(package: str) -> bool:
    try:
        result = subprocess.run(
            ["rpm", "-q", package],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    except OSError:
        return False
    return result.returncode == 0


def first_available_package(*packages: str) -> str:
    """Devuelve el primer paquete disponible.

    Los nombres cambian entre releases de Fedora (por ejemplo
    mesa-libGLES pasó a libglvnd-gles), así que no conviene fijar uno solo.
    """
    for package in packages:
        if pkg_available(package):
            return package
    return ""


def is_lxqt_session() -> bool:
    """True si la sesión gráfica actual (o la del usuario) es LXQt.

    En Fedora 45 LXQt, XDG_CURRENT_DESKTOP puede ser "LXQt:miriway:mir".
    Si run.py se ejecuta desde una TTY o por SSH, las variables XDG pueden
    faltar; en ese caso se mira si lxqt-session está corriendo.
    """
    desktops = " ".join(
        os.environ.get(name, "")
        for name in ("XDG_CURRENT_DESKTOP", "XDG_SESSION_DESKTOP", "DESKTOP_SESSION")
    ).lower()
    if "lxqt" in desktops:
        return True
    if have("lxqt-session") and have("pgrep"):
        result = run(
            ["pgrep", "-x", "lxqt-session"],
            check=False,
            capture=True,
        )
        return result.returncode == 0
    return False


def is_wayland_session() -> bool:
    """True si la sesión gráfica del usuario es Wayland.

    Dentro de la sesión alcanza con WAYLAND_DISPLAY o XDG_SESSION_TYPE. Desde
    una TTY o por SSH esas variables pueden faltar; en LXQt Wayland se mira si
    corre miriway-shell y, como último recurso, lo que informa logind.
    """
    if os.environ.get("WAYLAND_DISPLAY"):
        return True
    if os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland":
        return True
    if "wayland" in os.environ.get("DESKTOP_SESSION", "").lower():
        return True
    if not is_lxqt_session():
        return False
    if (
        have("pgrep")
        and run(
            ["pgrep", "-x", "miriway-shell"],
            check=False,
            capture=True,
        ).returncode
        == 0
    ):
        return True
    session_id = os.environ.get("XDG_SESSION_ID", "")
    if have("loginctl") and session_id:
        result = run(
            ["loginctl", "show-session", session_id, "-p", "Type", "--value"],
            check=False,
            capture=True,
        )
        return result.returncode == 0 and (result.stdout or "").strip() == "wayland"
    return False


def ensure_path_line() -> None:
    line = 'export PATH="$HOME/.npm-global/bin:$HOME/.local/bin:$PATH"'
    rc = HOME / ".bashrc"
    rc.touch(exist_ok=True)
    try:
        existing = rc.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        existing = []
    if line not in existing:
        with rc.open("a", encoding="utf-8") as handle:
            handle.write(f"\n# recomp-guide\n{line}\n")
        ok(f"PATH updated in {rc}")


def write_file(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content.lstrip("\n"), encoding="utf-8")


def write_executable(path: Path, content: str) -> None:
    write_file(path, content)
    path.chmod(0o755)


SUDO_ASKPASS_SCRIPT = '''#!/usr/bin/env python3
"""recomp-guide sudo askpass: pide la contraseña en un diálogo gráfico."""

import shutil
import subprocess
import sys

prompt = sys.argv[1] if len(sys.argv) > 1 else "recomp-guide necesita sudo"


def unescape(data):
    out = []
    i = 0
    while i < len(data):
        if data[i] == "%" and i + 2 < len(data):
            try:
                out.append(chr(int(data[i + 1:i + 3], 16)))
                i += 3
                continue
            except ValueError:
                pass
        out.append(data[i])
        i += 1
    return "".join(out)


def assuan_escape(text):
    return text.replace("%", "%25").replace("\\n", "%0A").replace("\\r", "%0D")


def run_gui(argv, input_text=None):
    try:
        result = subprocess.run(
            argv, input=input_text, capture_output=True, text=True,
            timeout=300, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result


def ask_zenity():
    exe = shutil.which("zenity")
    if not exe:
        return None
    result = run_gui([exe, "--password", "--title=recomp-guide"])
    if result and result.returncode == 0 and result.stdout:
        return result.stdout.rstrip("\\n")
    return None


def ask_pinentry():
    exe = shutil.which("pinentry-gnome3")
    if not exe:
        return None
    commands = (
        "SETTITLE recomp-guide\\n"
        "SETDESC " + assuan_escape(prompt) + "\\n"
        "SETPROMPT Contraseña:\\n"
        "GETPIN\\n"
        "BYE\\n"
    )
    result = run_gui([exe], input_text=commands)
    if not result:
        return None
    for line in result.stdout.splitlines():
        if line.startswith("D "):
            return unescape(line[2:])
    return None


def ask_kdialog():
    exe = shutil.which("kdialog")
    if not exe:
        return None
    result = run_gui([exe, "--password", prompt])
    if result and result.returncode == 0 and result.stdout:
        return result.stdout.rstrip("\\n")
    return None


if shutil.which("zenity"):
    secret = ask_zenity()
elif shutil.which("pinentry-gnome3"):
    secret = ask_pinentry()
elif shutil.which("kdialog"):
    secret = ask_kdialog()
else:
    secret = None

if secret:
    print(secret)
    raise SystemExit(0)

print(
    "recomp-guide: no hay zenity, pinentry-gnome3 ni kdialog para "
    "pedir la contraseña.",
    file=sys.stderr,
)
raise SystemExit(1)
'''


def configure_sudo_gui() -> None:
    """Hace que sudo pida la contraseña con un diálogo gráfico."""
    global SUDO
    tools = ("zenity", "pinentry-gnome3", "kdialog")
    if not any(have(tool) for tool in tools):
        dim("No graphical password helper found; sudo will ask in the terminal")
        return
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        dim("No graphical session detected; sudo will ask in the terminal")
        return
    helper = CACHE_DIR / "sudo-askpass"
    write_executable(helper, SUDO_ASKPASS_SCRIPT)
    os.environ["SUDO_ASKPASS"] = str(helper)
    # Ni siquiera si sudo ve una TTY: la contraseña siempre va por el diálogo.
    os.environ["SUDO_ASKPASS_REQUIRE"] = "force"
    SUDO = ["sudo", "-A"]
    ok("sudo will ask for the password with a graphical dialog")


def download(
    url: str,
    destination: Path,
    *,
    timeout: int = 180,
    retries: int = 3,
    expected_sha256: str = "",
) -> None:
    """Descarga un archivo; si se da un SHA256, lo verifica mientras baja."""
    global _PROGRESS_DETAIL
    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            request = urllib.request.Request(
                url, headers={"User-Agent": f"recomp-guide/{SCRIPT_VERSION}"}
            )
            digest = hashlib.sha256()
            with urllib.request.urlopen(request, timeout=timeout) as response:
                total_header = response.headers.get("Content-Length")
                total = int(total_header) if total_header and total_header.isdigit() else 0
                downloaded = 0
                _PROGRESS_DETAIL = " 0%" if total > 0 else " 0 MB"
                with destination.open("wb") as handle:
                    while True:
                        chunk = response.read(64 * 1024)
                        if not chunk:
                            break
                        handle.write(chunk)
                        digest.update(chunk)
                        downloaded += len(chunk)
                        if total > 0:
                            pct = min(100, downloaded * 100 // total)
                            _PROGRESS_DETAIL = f" {pct}%"
                        else:
                            _PROGRESS_DETAIL = f" {downloaded // (1024 * 1024)} MB"
                        if VERBOSE and _TTY:
                            sys.stdout.write(f"\r\033[2K  downloading...{_PROGRESS_DETAIL}")
                            sys.stdout.flush()
            if VERBOSE and _TTY:
                sys.stdout.write("\n")
                sys.stdout.flush()
            _PROGRESS_DETAIL = ""
            actual = digest.hexdigest()
            if expected_sha256 and actual.lower() != expected_sha256.lower():
                raise RuntimeError(
                    f"SHA256 mismatch for {url}: expected {expected_sha256}, got {actual}"
                )
            return
        except Exception as exc:  # noqa: BLE001 - retry any network error
            last_error = exc
            if attempt < retries:
                time.sleep(1)
    raise RuntimeError(f"Could not download {url}: {last_error}")


def fetch_json(url: str, *, timeout: int = 30) -> object:
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": f"recomp-guide/{SCRIPT_VERSION}",
            "Accept": "application/vnd.github+json",
        },
    )
    last_error: Exception | None = None
    for attempt in range(2):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.load(response)
        except Exception as exc:  # noqa: BLE001 - reintentar un fallo pasajero
            last_error = exc
            if attempt == 0:
                time.sleep(1)
    raise RuntimeError(f"Could not fetch {url}: {last_error}")


def fetch_text(url: str, *, timeout: int = 30) -> str:
    request = urllib.request.Request(
        url, headers={"User-Agent": f"recomp-guide/{SCRIPT_VERSION}"}
    )
    last_error: Exception | None = None
    for attempt in range(2):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.read().decode("utf-8", "replace")
        except Exception as exc:  # noqa: BLE001 - reintentar un fallo pasajero
            last_error = exc
            if attempt == 0:
                time.sleep(1)
    raise RuntimeError(f"Could not fetch {url}: {last_error}")


def is_sha256(value: str) -> bool:
    return len(value) == 64 and all(c in "0123456789abcdefABCDEF" for c in value)


# ---------------------------------------------------------------------------
# OpenCode configuration
# ---------------------------------------------------------------------------


def secret_lookup() -> str:
    """Devuelve el token desde GNOME Keyring, o "" si no está disponible."""
    if not have("secret-tool"):
        return ""
    try:
        result = subprocess.run(
            ["secret-tool", "lookup", *SECRET_ATTRS],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def secret_store(token: str) -> bool:
    """Guarda el token en GNOME Keyring. Nunca lo escribe en un archivo."""
    if not have("secret-tool") or not token:
        return False
    try:
        result = subprocess.run(
            ["secret-tool", "store", f"--label={SECRET_LABEL}", *SECRET_ATTRS],
            input=token,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def secret_clear_attrs(attrs: tuple[str, ...]) -> bool:
    """Borra de GNOME Keyring la entrada que coincide con los atributos."""
    if not have("secret-tool") or not attrs:
        return False
    try:
        result = subprocess.run(
            ["secret-tool", "clear", *attrs],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def secret_clear() -> bool:
    """Borra la entrada del token en GNOME Keyring."""
    return secret_clear_attrs(SECRET_ATTRS)


def choose_github_action() -> str:
    """Pregunta qué hacer con el servidor MCP de GitHub."""
    print("\nGitHub MCP (servidor local de solo lectura):")
    print("  install   - instalar/activar y registrar en OpenCode")
    print("  update    - actualizar el binario y volver a registrar")
    print("  uninstall - quitar el binario, el lanzador y la entrada de OpenCode")
    print("  skip      - no tocar nada")
    while True:
        try:
            answer = input(
                "Opción [install/update/uninstall/skip] (enter = skip): "
            ).strip().lower()
        except EOFError:
            answer = ""
        if answer in ("", "skip", "s"):
            return "skip"
        if answer in ("install", "i", "y", "yes"):
            return "install"
        if answer in ("update", "u"):
            return "update"
        if answer in ("uninstall", "remove", "r", "n", "no"):
            return "uninstall"
        print("Respondé install, update, uninstall o skip.")


def atomic_write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(
        prefix=".opencode-", suffix=".json", dir=path.parent
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def merge_opencode_config(config_path: Path) -> None:
    """Merge rea/romdev into an OpenCode config without touching other keys."""
    data: dict[str, object] = {}
    if config_path.is_file():
        try:
            loaded = json.loads(config_path.read_text(encoding="utf-8"))
            if not isinstance(loaded, dict):
                raise ValueError("the root is not a JSON object")
            data = loaded
        except Exception as exc:  # noqa: BLE001 - keep going with a backup
            backup = config_path.with_name(config_path.name + ".bak")
            shutil.copy2(config_path, backup)
            warn(f"invalid JSON, backup written to {backup} ({exc})")
            data = {}

    data.setdefault("$schema", "https://opencode.ai/config.json")

    mcp = data.get("mcp")
    if not isinstance(mcp, dict):
        mcp = {}
        data["mcp"] = mcp
    servers = mcp.get("servers")
    if not isinstance(servers, dict):
        servers = {}
        mcp["servers"] = servers

    servers["rea"] = {
        "type": "remote",
        "url": MCP_REA_URL,
        "oauth": False,
    }
    servers["romdev"] = {
        "type": "remote",
        "url": MCP_ROMDEV_URL,
        "oauth": False,
    }

    github_launcher = BIN_DIR / "recomp-start-github"
    if GITHUB_ACTION in ("install", "update"):
        if github_launcher.is_file() and bool(secret_lookup()):
            servers["github"] = {
                "type": "local",
                "command": [str(github_launcher)],
                "enabled": True,
            }
        else:
            warn("GitHub MCP launcher or token is missing; not registering it.")
    elif GITHUB_ACTION == "uninstall":
        servers.pop("github", None)
    # "skip" deja la configuración exactamente como estaba.

    browse_bin = browse_binary()
    if browse_bin.is_file():
        servers.setdefault(
            "browse",
            {
                "type": "local",
                "command": [str(browse_bin), "mcp"],
                "cwd": str(HOME),
                "pool": True,
                "environment": {"OPENCODE_BROWSER_RUNTIME": "auto-update"},
            },
        )

    atomic_write_json(config_path, data)
    dim(f"updated {config_path}")


# ---------------------------------------------------------------------------
# systemd user services
# ---------------------------------------------------------------------------


def npm_allow_scripts(npm_bin: str) -> None:
    """npm 11 blocks lifecycle scripts unless they are allow-listed."""
    try:
        result = subprocess.run(
            [npm_bin, "--version"], capture_output=True, text=True, check=False
        )
        major = int(result.stdout.strip().split(".")[0])
    except (OSError, ValueError):
        major = 0  # the check itself failed (e.g. node-24 was broken)
    # Setting the key is harmless on older npm, so do it even if the version
    # check failed: otherwise romdevtools gets installed without its binaries.
    if major >= 11 or major == 0:
        run(
            [
                npm_bin,
                "config",
                "set",
                "allow-scripts",
                NPM_ALLOW_SCRIPTS,
                "--location=user",
            ],
            check=False,
            capture=True,
        )


def write_service_units() -> None:
    unit_dir = HOME / ".config" / "systemd" / "user"
    unit_dir.mkdir(parents=True, exist_ok=True)

    write_file(
        unit_dir / "recomp-mcp.service",
        """\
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
""",
    )
    write_file(
        unit_dir / "recomp-romdev.service",
        """\
[Unit]
Description=romdev MCP server (recomp-guide)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
ExecStart=%h/.local/bin/recomp-start-romdev
Restart=on-failure
RestartSec=3
Environment=PATH=%h/.local/bin:%h/.npm-global/bin:/usr/local/bin:/usr/bin:/bin

[Install]
WantedBy=default.target
""",
    )

    ok(f"systemd user units written to {unit_dir}")
    if not have("systemctl"):
        return
    run(["systemctl", "--user", "daemon-reload"], check=False)
    enabled = run(
        ["systemctl", "--user", "enable", "recomp-mcp.service", "recomp-romdev.service"],
        check=False,
        capture=True,
    )
    restarted = run(
        ["systemctl", "--user", "restart", "recomp-mcp.service", "recomp-romdev.service"],
        check=False,
        capture=True,
    )
    if enabled.returncode == 0 and restarted.returncode == 0:
        ok("services enabled (recomp-mcp, recomp-romdev)")
    else:
        warn("Could not enable the services automatically. Run:")
        warn("  systemctl --user enable --now recomp-mcp.service recomp-romdev.service")


def uninstall_services(*, silent: bool = False) -> None:
    unit_dir = HOME / ".config" / "systemd" / "user"
    units = ("recomp-mcp.service", "recomp-romdev.service")

    if have("systemctl"):
        for unit in units:
            run(
                ["systemctl", "--user", "disable", "--now", unit],
                check=False,
                capture=True,
            )

    found = False
    for unit in units:
        path = unit_dir / unit
        if path.is_file():
            path.unlink()
            ok(f"removed {unit}")
            found = True
        wants = unit_dir / "default.target.wants" / unit
        try:
            wants.unlink()
        except OSError:
            pass

    if not found and not silent:
        warn(f"No recomp-guide service units found in {unit_dir}")

    if have("systemctl"):
        run(
            ["systemctl", "--user", "daemon-reload"], check=False, capture=True
        )
        run(["systemctl", "--user", "reset-failed"], check=False, capture=True)


UNINSTALL_DESCRIPTIONS = {
    "opencode": "remove the OpenCode desktop RPM (closes OpenCode first)",
    "pi": "remove the Pi coding agent binary, its launcher and its config/sessions",
    "github-mcp": "remove github-mcp-server, its launcher, its MCP entries in all agents and the keyring token",
    "rea": "remove rea-agents and its skill files, recomp-start-mcp, recomp-mcp.service and the REA entry",
    "romdev": "remove romdevtools, romdev-server, recomp-start-romdev, recomp-romdev.service and the romdev entry",
    "rust-anything": "remove the rust-anything CLI, its MCP entry and its agent skill",
    "browse": "remove the browse CLI, relay, MCP entry and its config (the browser and unpacked extension are kept)",
    "ungoogled-chromium": "remove ungoogled-chromium and its COPR repository (the browser profile is kept)",
    "mcp-proxy": "remove mcp-proxy and its launcher symlinks",
    "ghidra": "remove ghidra and the davidgf/ghidra COPR repository",
    "desktop-plus": "remove desktop-plus and its RPM repository",
    "openclaw": "remove openclaw, its gateway service and leftover AppImage launchers",
    "antigravity": "elimina Antigravity, su enlace simbólico y sus lanzadores",
    "nodejs24": "remove nodejs24 and nodejs24-npm",
    "jdk": "remove the OpenJDK devel package used by Ghidra",
    "services": "remove both systemd user services",
}

# Directorios de configuración/estado propios de cada componente. No se tocan
# los proyectos ni las sesiones que viven fuera de estas rutas.
COMPONENT_CONFIG_PATHS = {
    "opencode": (
        HOME / ".config" / "opencode",
        HOME / ".config" / "ai.opencode.desktop",
        HOME / ".local" / "share" / "opencode",
        HOME / ".local" / "state" / "opencode",
        HOME / ".cache" / "opencode",
        HOME / ".cache" / "@opencodedesktop-updater",
        HOME / ".opencode",
    ),
    "pi": (
        PI_CONFIG_DIR,
        HOME / ".config" / "pi",
    ),
    "ghidra": (
        HOME / ".config" / "ghidra",
        HOME / ".ghidra",
    ),
    "desktop-plus": (
        HOME / ".config" / "Desktop Plus",
        HOME / ".config" / "desktop-plus",
    ),
    "openclaw": (
        HOME / ".openclaw",
        HOME / ".config" / "openclaw",
    ),
    "antigravity": (
        ANTIGRAVITY_CONFIG_DIR,
        HOME / ".config" / "Antigravity",
    ),
    "rea": (
        HOME / ".config" / "rea",
        HOME / ".rea",
    ),
    "romdev": (
        HOME / ".config" / "romdev",
        HOME / ".romdev",
    ),
    "rust-anything": (
        HOME / ".config" / "opencode" / "skills" / "rust-anything",
        RUST_ANYTHING_DIR,
    ),
    "browse": (
        HOME / ".config" / "browse",
        HOME / ".local" / "share" / "browse",
        HOME / ".local" / "state" / "browse",
        HOME / ".cache" / "browse",
    ),
}


def remove_file(path: Path, *, sudo: bool = False) -> None:
    if sudo:
        if path.exists() or path.is_symlink():
            run(["rm", "-f", str(path)], sudo=True, check=False)
            ok(f"removed {path}")
        return
    try:
        if path.is_file() or path.is_symlink():
            path.unlink()
            ok(f"removed {path}")
    except OSError as exc:
        warn(f"could not remove {path}: {exc}")


def remove_tree(path: Path, *, sudo: bool = False) -> None:
    if not path.exists() and not path.is_symlink():
        return
    if sudo:
        run(["rm", "-rf", str(path)], sudo=True, check=False)
        ok(f"removed {path}")
        return
    if path.is_symlink() or path.is_file():
        remove_file(path)
        return
    try:
        shutil.rmtree(path)
        ok(f"removed {path}")
    except OSError as exc:
        warn(f"could not remove {path}: {exc}")


def remove_component_config(name: str) -> None:
    for path in COMPONENT_CONFIG_PATHS.get(name, ()):
        remove_tree(path)


def process_cmdline(pid: int) -> str:
    try:
        raw = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return ""
    return raw.replace(b"\0", b" ").decode("utf-8", "replace")


def process_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def kill_component_processes(patterns: tuple[str, ...]) -> None:
    """Mata procesos del componente sin tocar al propio run.py ni a sus wrappers."""
    if not patterns or not have("pgrep"):
        return

    own = {os.getpid(), os.getppid()}
    pids: set[int] = set()
    for pattern in patterns:
        result = run(
            ["pgrep", "-u", str(os.getuid()), "-f", pattern],
            check=False,
            capture=True,
        )
        for line in (result.stdout or "").splitlines():
            try:
                pid = int(line.strip())
            except ValueError:
                continue
            if pid in own:
                continue
            cmdline = process_cmdline(pid)
            if "run.py" in cmdline or "recomp-guide" in cmdline:
                continue
            pids.add(pid)

    if not pids:
        return

    for pid in pids:
        try:
            os.kill(pid, 15)
        except OSError:
            pass
    time.sleep(1)

    remaining = {pid for pid in pids if process_alive(pid)}
    for pid in remaining:
        try:
            os.kill(pid, 9)
        except OSError:
            pass
    if remaining:
        time.sleep(1)
        remaining = {pid for pid in remaining if process_alive(pid)}

    if remaining:
        warn(
            "could not stop processes: "
            + ", ".join(str(pid) for pid in sorted(remaining))
        )
    else:
        ok("stopped processes: " + ", ".join(str(pid) for pid in sorted(pids)))


def remove_opencode_servers(names: tuple[str, ...]) -> None:
    if not OPENCODE_CONFIG.is_file():
        return
    try:
        data = json.loads(OPENCODE_CONFIG.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        warn(f"Could not read {OPENCODE_CONFIG}: {exc}")
        return
    if not isinstance(data, dict):
        return
    mcp = data.get("mcp")
    removed: list[str] = []
    if isinstance(mcp, dict):
        # opencode.json usa mcp.servers.<nombre>; aceptamos también
        # mcp.<nombre> por compatibilidad con configuraciones viejas.
        for container in (mcp, mcp.get("servers")):
            if not isinstance(container, dict):
                continue
            for name in names:
                if name in container:
                    del container[name]
                    if name not in removed:
                        removed.append(name)
        servers = mcp.get("servers")
        if isinstance(servers, dict) and not servers:
            mcp.pop("servers", None)
        if not mcp:
            data.pop("mcp", None)
    if removed:
        atomic_write_json(OPENCODE_CONFIG, data)
        ok("removed from opencode.json: " + ", ".join(removed))


def remove_service_unit(service: str) -> None:
    unit_dir = HOME / ".config" / "systemd" / "user"
    if have("systemctl"):
        run(
            ["systemctl", "--user", "disable", "--now", service],
            check=False,
            capture=True,
        )
    remove_file(unit_dir / service)
    try:
        (unit_dir / "default.target.wants" / service).unlink()
    except OSError:
        pass
    if have("systemctl"):
        run(["systemctl", "--user", "daemon-reload"], check=False, capture=True)
        run(["systemctl", "--user", "reset-failed"], check=False, capture=True)


def npm_uninstall(packages: tuple[str, ...]) -> None:
    npm_bin = shutil.which("npm") or shutil.which("npm-24")
    if not npm_bin:
        warn("npm is not installed; skipping npm packages")
        return
    result = run(
        [npm_bin, "uninstall", "--global", *packages],
        check=False,
        capture=True,
    )
    if result.returncode == 0:
        ok("removed npm packages: " + ", ".join(packages))
    else:
        warn("npm uninstall failed for: " + ", ".join(packages))


def remove_ghidra_repo() -> None:
    run(["dnf", "copr", "remove", "-y", GHIDRA_COPR], sudo=True, check=False)
    for repo in Path("/etc/yum.repos.d").glob("*ghidra*"):
        remove_file(repo, sudo=True)


def remove_desktop_plus_repo() -> None:
    remove_file(Path("/etc/yum.repos.d/desktop-plus.repo"), sudo=True)


def uninstall_opencode() -> None:
    close_opencode_processes()
    remove_file(BIN_DIR / "opencode")
    remove_file(HOME / ".opencode" / "bin" / "opencode")
    remove_file(OPENCODE_WAYLAND_LAUNCHER)
    if remove_chromium_desktop_overrides(
        ("ai.opencode.desktop.desktop", "opencode-desktop.desktop")
    ):
        ok("OpenCode Wayland launcher and desktop override removed")
    # El token de la cuenta y los datos de sesión viven fuera del RPM: sin esto
    # una reinstalación vuelve a aparecer con la sesión ya iniciada.
    if secret_clear_attrs(("app_id", "ai.opencode.desktop")):
        ok("OpenCode account token removed from GNOME Keyring")
    if not pkg_installed("opencode"):
        warn("opencode is not installed")
        return
    if run(["dnf", "remove", "-y", "opencode"], sudo=True, check=False).returncode == 0:
        ok("opencode removed")
    else:
        warn("could not remove opencode")


def uninstall_pi() -> None:
    stop_pi_processes()
    remove_file(BIN_DIR / "pi")
    remove_tree(PI_DIR)


def uninstall_github_mcp() -> None:
    kill_component_processes(("github-mcp-server",))
    remove_file(BIN_DIR / "github-mcp-server")
    remove_file(BIN_DIR / "recomp-start-github")
    remove_opencode_servers(("github",))
    if remove_github_from_pi_config():
        ok("removed github entry from Pi config")
    if remove_github_from_openclaw_config():
        ok("removed github entry from OpenClaw config")
    if secret_clear():
        ok("GitHub token removed from GNOME Keyring")
    else:
        warn("Could not clear the GitHub token (or secret-tool is missing)")


def uninstall_rea() -> None:
    remove_service_unit("recomp-mcp.service")
    kill_component_processes(("rea-agents", "rea mcp"))
    rea_bin = NPM_GLOBAL / "bin" / "rea"
    if rea_bin.is_file() and os.access(rea_bin, os.X_OK):
        # REA sabe borrar su propia configuración y los skill files del cliente.
        run([str(rea_bin), "uninstall", "--purge-data"], check=False)
    npm_uninstall(("rea-agents",))
    remove_file(BIN_DIR / "recomp-start-mcp")
    remove_opencode_servers(("rea",))


def uninstall_romdev() -> None:
    remove_service_unit("recomp-romdev.service")
    kill_component_processes(("romdev-server", "romdevtools"))
    npm_uninstall(("romdevtools",))
    remove_file(BIN_DIR / "romdev-server")
    remove_file(BIN_DIR / "recomp-start-romdev")
    remove_opencode_servers(("romdev",))


def uninstall_rust_anything() -> None:
    kill_component_processes(("rust-anything",))
    binary = rust_anything_binary()
    if binary.is_file() or binary.is_symlink():
        # rust-anything sabe borrar su entrada MCP y su skill de cada agente.
        run([str(binary), "setup", "--remove"], check=False)
    # Limpia una instalación vieja vía npm, si existe.
    if (NPM_GLOBAL / "lib" / "node_modules" / "rust-anything").is_dir():
        npm_uninstall(("rust-anything",))
    remove_file(BIN_DIR / "rust-anything")
    remove_tree(RUST_ANYTHING_DIR)
    remove_opencode_servers(("rust-anything",))


def uninstall_browse() -> None:
    binary = BIN_DIR / "browse"
    if binary.is_file() and os.access(binary, os.X_OK):
        result = run(
            [str(binary), "uninstall"],
            check=False,
            input_text="y\n",
        )
        if result.returncode != 0:
            warn("browse uninstall reported a problem; removing its files anyway")
    kill_component_processes(("browse serve", "browse mcp"))
    remove_file(BIN_DIR / "browse")
    remove_opencode_servers(("browse",))
    warn("browse: ungoogled-chromium and the unpacked extension were kept")


def uninstall_ungoogled_chromium() -> None:
    remove_file(CHROMIUM_WAYLAND_LAUNCHER)
    if remove_chromium_desktop_overrides((UNGOOGLED_CHROMIUM_DESKTOP,)):
        ok("ungoogled-chromium Wayland launcher and desktop override removed")
    if pkg_installed("ungoogled-chromium"):
        if (
            run(
                ["dnf", "remove", "-y", "ungoogled-chromium"],
                sudo=True,
                check=False,
            ).returncode
            == 0
        ):
            ok("ungoogled-chromium removed")
        else:
            warn("could not remove ungoogled-chromium")
    else:
        warn("ungoogled-chromium is not installed")
    run(
        ["dnf", "copr", "remove", "-y", UNGOOGLED_CHROMIUM_COPR],
        sudo=True,
        check=False,
    )


def uninstall_mcp_proxy() -> None:
    kill_component_processes(("mcp-proxy",))
    rea_dir = NPM_GLOBAL / "lib" / "node_modules" / "rea-agents"
    if rea_dir.is_dir():
        warn("REA is still installed; recomp-start-mcp will stop working without mcp-proxy")
    if have("uv"):
        if run(["uv", "tool", "uninstall", "mcp-proxy"], check=False).returncode == 0:
            ok("mcp-proxy removed")
        else:
            warn("could not remove mcp-proxy")
    else:
        warn("uv is not installed; skipping mcp-proxy")
    remove_file(BIN_DIR / "mcp-proxy")
    remove_file(BIN_DIR / "mcp-reverse-proxy")


def uninstall_ghidra() -> None:
    kill_component_processes(
        ("ghidra.GhidraRun", "/ghidra/", "analyzeHeadless")
    )
    if pkg_installed("ghidra"):
        if run(["dnf", "remove", "-y", "ghidra"], sudo=True, check=False).returncode == 0:
            ok("ghidra removed")
        else:
            warn("could not remove ghidra")
    else:
        warn("ghidra is not installed")
    remove_ghidra_repo()


def uninstall_desktop_plus() -> None:
    kill_component_processes(("desktop-plus", "Desktop Plus"))
    remove_file(DESKTOP_PLUS_WAYLAND_LAUNCHER)
    if remove_chromium_desktop_overrides(("desktop-plus.desktop",)):
        ok("Desktop Plus Wayland launcher and desktop override removed")
    if pkg_installed("desktop-plus"):
        if (
            run(
                ["dnf", "remove", "-y", "desktop-plus"],
                sudo=True,
                check=False,
            ).returncode
            == 0
        ):
            ok("desktop-plus removed")
        else:
            warn("could not remove desktop-plus")
    else:
        warn("desktop-plus is not installed")
    remove_desktop_plus_repo()


def uninstall_openclaw(mode: str = "all") -> None:
    """Baja OpenClaw según el modo elegido en el menú."""
    if mode not in ("all", "gateway", "package", "data"):
        mode = "all"

    # Siempre paramos el gateway antes de tocar archivos o el paquete.
    kill_component_processes(("openclaw",))
    if have("openclaw"):
        run(
            ["openclaw", "gateway", "stop", "--force"],
            check=False,
            capture=True,
        )
        if mode in ("all", "gateway", "package"):
            run(["openclaw", "gateway", "uninstall"], check=False, capture=True)

    # En modo "data" el servicio queda instalado; en los otros se quita.
    if mode != "data":
        remove_service_unit("openclaw-gateway.service")

    if mode in ("all", "package"):
        if pkg_installed("openclaw"):
            if (
                run(
                    ["dnf", "remove", "-y", "openclaw"],
                    sudo=True,
                    check=False,
                ).returncode
                == 0
            ):
                ok("openclaw removed")
            else:
                warn("could not remove openclaw")
        else:
            warn("openclaw is not installed")

        # Lanzadores de versiones anteriores basadas en AppImage.
        remove_file(BIN_DIR / "openclaw")
        remove_file(HOME / ".local" / "share" / "applications" / "openclaw.desktop")
        remove_file(CONFIG_DIR / "openclaw-release.json")
        for appimage in BIN_DIR.glob("OpenClaw*.AppImage"):
            remove_file(appimage)
    elif mode == "gateway":
        dim("OpenClaw package and data were kept (gateway only).")
    else:
        dim("OpenClaw package and gateway service were kept (data only).")


def uninstall_nodejs24() -> None:
    romdev_dir = NPM_GLOBAL / "lib" / "node_modules" / "romdevtools"
    if romdev_dir.is_dir():
        warn("romdevtools is still installed; it needs Node 24")
    packages = [pkg for pkg in ("nodejs24", "nodejs24-npm") if pkg_installed(pkg)]
    if not packages:
        warn("nodejs24 is not installed")
        return
    if run(["dnf", "remove", "-y", *packages], sudo=True, check=False).returncode == 0:
        ok("removed: " + ", ".join(packages))
    else:
        warn("could not remove: " + ", ".join(packages))


def uninstall_jdk() -> None:
    if pkg_installed("ghidra"):
        warn("ghidra is still installed; it needs Java")
    packages = [
        pkg
        for pkg in (
            "java-25-openjdk-devel",
            "java-21-openjdk-devel",
            "java-latest-openjdk-devel",
        )
        if pkg_installed(pkg)
    ]
    if not packages:
        warn("no OpenJDK devel package installed")
        return
    if run(["dnf", "remove", "-y", *packages], sudo=True, check=False).returncode == 0:
        ok("removed: " + ", ".join(packages))
    else:
        warn("could not remove: " + ", ".join(packages))


def uninstall_antigravity() -> None:
    """Desinstala Antigravity, su enlace en ~/.local/bin y su lanzador."""
    kill_component_processes(("antigravity",))
    remove_tree(ANTIGRAVITY_DIR)
    remove_file(BIN_DIR / "antigravity")
    remove_file(DESKTOP_APPLICATIONS_DIR / "antigravity.desktop")
    remove_file(HOME / "Desktop" / "antigravity.desktop")
    ok("Antigravity eliminado")


def uninstall_component(name: str) -> None:
    actions = {
        "opencode": uninstall_opencode,
        "pi": uninstall_pi,
        "github-mcp": uninstall_github_mcp,
        "rea": uninstall_rea,
        "romdev": uninstall_romdev,
        "rust-anything": uninstall_rust_anything,
        "browse": uninstall_browse,
        "ungoogled-chromium": uninstall_ungoogled_chromium,
        "mcp-proxy": uninstall_mcp_proxy,
        "ghidra": uninstall_ghidra,
        "desktop-plus": uninstall_desktop_plus,
        "openclaw": uninstall_openclaw,
        "antigravity": uninstall_antigravity,
        "nodejs24": uninstall_nodejs24,
        "jdk": uninstall_jdk,
        "services": uninstall_services,
    }
    if name == "romdevtools":
        name = "romdev"
    action = actions.get(name)
    if action is None:
        warn(f"Unknown component: {name}")
        return
    log(f"Uninstalling {name}")
    if name == "openclaw":
        uninstall_openclaw(OPENCLAW_UNINSTALL_MODE)
        if OPENCLAW_UNINSTALL_MODE in ("all", "data"):
            remove_component_config(name)
        return
    action()
    remove_component_config(name)


def print_uninstall_plan(component: str) -> None:
    names = UNINSTALL_COMPONENTS if component == "all" else (component,)
    print("Uninstall plan:")
    for name in names:
        print(f"  - {name}: {UNINSTALL_DESCRIPTIONS.get(name, '')}")
        for path in COMPONENT_CONFIG_PATHS.get(name, ()):
            print(f"      config: {path}")
        if name == "openclaw" and component != "all":
            print("      interactive: choose all / gateway / package / data / cancel")
    print()
    print(
        "Base packages (git, curl, python3, uv, zenity, ...) are left untouched. "
        "Config/state directories listed above are removed; project and session "
        "data outside those paths is preserved."
    )


def confirm_uninstall(component: str) -> bool:
    print_uninstall_plan(component)
    if component == "all":
        if ASSUME_YES:
            return True
        if not sys.stdin.isatty():
            warn("Non-interactive shell. Re-run with --yes to uninstall everything.")
            return False
        print()
        print_bold(
            "ATENCIÓN: esto desinstala paquetes, repos, lanzadores, servicios "
            "y configuraciones."
        )
        print("No se puede deshacer. Si querés conservar algo, cancelá ahora.")
        try:
            answer = input(
                'Escribí "uninstall" para confirmar (cualquier otra cosa cancela): '
            ).strip().lower()
        except EOFError:
            answer = ""
        return answer == "uninstall"
    return confirm(f"Uninstall {component}?")


def choose_openclaw_uninstall() -> str:
    """Menú para elegir qué parte de OpenClaw dar de baja."""
    if ASSUME_YES:
        return "all"
    if not sys.stdin.isatty():
        warn(
            "Non-interactive shell: use --yes for a full uninstall, or run with a "
            "TTY to choose what to remove."
        )
        return "cancel"

    options = (
        ("all", "Desinstalar todo: gateway, paquete RPM y ~/.openclaw"),
        ("gateway", "Solo dar de baja el gateway web (mantiene paquete y datos)"),
        ("package", "Quitar el paquete y el gateway, conservar ~/.openclaw"),
        ("data", "Borrar solo ~/.openclaw (config, MCP y memoria)"),
    )
    print()
    print_bold("¿Qué querés hacer con OpenClaw?")
    for number, (name, description) in enumerate(options, 1):
        print(f"  {number}) {name:<8} {description}")
    print('  Enter o "cancel" = no hacer nada.')
    print('  También podés escribir: all, gateway, package, data.')

    for _ in range(3):
        try:
            answer = input("Opción [cancel]: ").strip().lower()
        except EOFError:
            return "cancel"
        if not answer or answer in ("cancel", "cancelar", "n", "no"):
            return "cancel"
        if answer.isdigit():
            index = int(answer)
            if 1 <= index <= len(options):
                return options[index - 1][0]
            warn("Número fuera de rango")
            continue
        if answer in dict(options):
            return answer
        warn("Opción no reconocida: " + answer)
    return "cancel"


def uninstall_all() -> None:
    global OPENCLAW_UNINSTALL_MODE
    OPENCLAW_UNINSTALL_MODE = "all"
    log("Stopping recomp-guide user services")
    uninstall_services(silent=True)
    for name in UNINSTALL_COMPONENTS:
        if name == "services":
            continue
        uninstall_component(name)
    # Repaso final por si algún componente recreó una unidad.
    uninstall_services(silent=True)
    remove_file(BIN_DIR / "recomp-doctor")
    try:
        CONFIG_DIR.rmdir()
    except OSError:
        pass


def remove_github_from_pi_config() -> bool:
    path = PI_CONFIG_DIR / "agent" / "mcp.json"
    if not path.is_file():
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        servers = data.get("mcpServers") if isinstance(data, dict) else None
        if isinstance(servers, dict) and "github" in servers:
            del servers["github"]
            atomic_write_json(path, data)
            return True
    except (OSError, ValueError) as exc:
        warn(f"could not update {path}: {exc}")
    return False


def remove_github_from_openclaw_config() -> bool:
    if not have("openclaw"):
        return False
    result = run(
        ["openclaw", "config", "unset", "mcp.servers.github"],
        check=False,
        capture=True,
    )
    return result.returncode == 0


def reset_github_token() -> None:
    config_path = OPENCODE_CONFIG

    if secret_clear():
        ok("GitHub token removed from GNOME Keyring")
    else:
        warn("Could not clear the GNOME Keyring entry (or secret-tool is missing)")

    if config_path.is_file():
        try:
            data = json.loads(config_path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            warn(f"could not parse {config_path}: {exc}")
        else:
            servers = None
            if isinstance(data, dict) and isinstance(data.get("mcp"), dict):
                servers = data["mcp"].get("servers")
            if not isinstance(servers, dict) or "github" not in servers:
                print(f"github entry not present in {config_path}", flush=True)
            else:
                del servers["github"]
                atomic_write_json(config_path, data)
                print(f"removed github entry from {config_path}", flush=True)
    else:
        warn(f"No OpenCode config at {config_path}")

    if remove_github_from_pi_config():
        print("removed github entry from Pi config", flush=True)
    if remove_github_from_openclaw_config():
        ok("removed github entry from OpenClaw config")

    warn("Restart OpenCode, Pi or the OpenClaw gateway to drop the running GitHub MCP.")
    warn("To set a new token, run ./run.py again.")
    warn("This does not revoke the token on GitHub; delete it there if needed:")
    warn("  https://github.com/settings/personal-access-tokens")


# ---------------------------------------------------------------------------
# recomp-doctor
# ---------------------------------------------------------------------------

DOCTOR_TEMPLATE = '''#!/usr/bin/env python3
"""recomp-guide doctor: report the state of the MCP stack."""

import json
import os
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

HOME = Path.home()
GHIDRA_DIR = __GHIDRA_DIR__


def version(*argv):
    try:
        result = subprocess.run(
            argv, capture_output=True, text=True, timeout=10, check=False
        )
    except Exception:
        return "missing"
    lines = (result.stdout or result.stderr).strip().splitlines()
    if result.returncode != 0 or not lines:
        return "missing"
    return lines[0]


def active(unit):
    try:
        result = subprocess.run(
            ["systemctl", "--user", "is-active", unit],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except Exception:
        return "missing"
    return (result.stdout or result.stderr).strip() or "missing"


def browse_connection():
    exe = HOME / ".local/bin/browse"
    if not os.access(exe, os.X_OK):
        return "missing"
    try:
        result = subprocess.run(
            [str(exe), "status", "--json"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        data = json.loads(result.stdout or "{}")
    except Exception:
        return "unknown"
    extension = data.get("extension") or {}
    if extension.get("connected"):
        for browser in extension.get("browsers") or []:
            if browser.get("default"):
                return "connected (%s)" % (
                    browser.get("id") or browser.get("name") or "?"
                )
        return "connected"
    state = str(data.get("pairingState") or extension.get("pairingState") or "")
    if state.startswith("paired"):
        return "paired (browser offline)"
    return "not connected"


def listeners():
    try:
        result = subprocess.run(
            ["ss", "-ltnp"], capture_output=True, text=True, timeout=10, check=False
        )
    except Exception:
        return "(no listeners)"
    lines = [
        line
        for line in result.stdout.splitlines()
        if ":8082" in line or ":7331" in line
    ]
    return "\\n  ".join(lines) if lines else "(no listeners)"


def body(url, data=None):
    headers = {"Accept": "application/json, text/event-stream"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.read().decode("utf-8", "replace").strip()
    except Exception:
        return ""


def probe_mcp(url):
    data = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "recomp-doctor", "version": "1"},
            },
        }
    ).encode("utf-8")
    return "ok" if body(url, data) else "not running"


def main():
    print("recomp-guide doctor · Fedora Workstation")
    print("  Ghidra: %s" % GHIDRA_DIR)
    print()
    print("-- services --")
    print("  recomp-mcp:    %s" % active("recomp-mcp.service"))
    print("  recomp-romdev: %s" % active("recomp-romdev.service"))
    print()
    print("-- ports --")
    print("  %s" % listeners())
    print()
    print("-- tools --")
    print("  node:         %s" % version("node", "--version"))
    print("  npm:          %s" % version("npm", "--version"))
    print("  node-24:      %s" % version("/usr/bin/node-24", "--version"))
    java = version("java", "-version")
    print("  java:         %s" % java)
    print("  uv:           %s" % version("uv", "--version"))
    gui = (
        "ready (/opt/OpenCode/ai.opencode)"
        if os.access("/opt/OpenCode/ai.opencode", os.X_OK)
        else "missing"
    )
    print("  opencode GUI: %s" % gui)
    opencode = version("opencode", "--version")
    if opencode != "missing":
        print("  opencode CLI: %s" % opencode)
    print("  pi:           %s" % version(str(HOME / ".local/bin/pi"), "--version"))
    print("  browse:       %s" % version(str(HOME / ".local/bin/browse"), "version"))
    print("  browse link:  %s" % browse_connection())
    print("  browser:      %s" % ("ready" if shutil.which("ungoogled-chromium") else "missing"))
    print("  web default:  %s" % version("xdg-settings", "get", "default-web-browser"))
    print("  rea:          %s" % version(str(HOME / ".npm-global/bin/rea"), "--version"))
    print("  mcp-proxy:    %s" % version(str(HOME / ".local/bin/mcp-proxy"), "--version"))
    rust_anything_version = version(str(HOME / ".local/bin/rust-anything"), "--version")
    print("  rust-anything: %s" % rust_anything_version.removeprefix("rust-anything ").strip())
    romdev = HOME / ".local/bin/romdev-server"
    print("  romdev:       %s" % ("ready" if os.access(romdev, os.X_OK) else "missing"))
    openclaw = shutil.which("openclaw")
    openclaw_label = "missing"
    if openclaw:
        openclaw_label = "ready"
        try:
            rpm = subprocess.run(
                ["rpm", "-q", "--qf", "%{VERSION}", "openclaw"],
                capture_output=True, text=True, timeout=10, check=False,
            )
            if rpm.returncode == 0 and rpm.stdout.strip():
                openclaw_label += " (%s)" % rpm.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            pass
    print("  openclaw:     %s" % openclaw_label)
    github = HOME / ".local/bin/github-mcp-server"
    print("  github-mcp:   %s" % ("ready" if os.access(github, os.X_OK) else "missing"))
    secret_tool = shutil.which("secret-tool")
    configured = False
    if secret_tool:
        try:
            token = subprocess.run(
                [secret_tool, "lookup", *__SECRET_ATTRS__],
                capture_output=True, text=True, timeout=10, check=False,
            ).stdout.strip()
            configured = bool(token)
            del token
        except (OSError, subprocess.SubprocessError):
            pass
    print("  github tok:   %s" % ("configured" if configured else "missing"))
    lxqt = " ".join(
        os.environ.get(name, "")
        for name in ("XDG_CURRENT_DESKTOP", "XDG_SESSION_DESKTOP", "DESKTOP_SESSION")
    ).lower()
    if "lxqt" in lxqt:
        print(
            "  lxqt links:   %s"
            % ("ready" if shutil.which("qtxdg-mat") else "missing qtxdg-tools")
        )
    chromium_apps = (
        (
            "opencode",
            HOME / ".local" / "bin" / "recomp-start-opencode",
            Path("/opt/OpenCode/ai.opencode"),
        ),
        (
            "desktop-plus",
            HOME / ".local" / "bin" / "recomp-start-desktop-plus",
            Path("/usr/bin/desktop-plus"),
        ),
        (
            "chromium",
            HOME / ".local" / "bin" / "recomp-start-chromium",
            Path("/usr/bin/ungoogled-chromium"),
        ),
    )
    for label, launcher, binary in chromium_apps:
        if not binary.is_file():
            continue
        if launcher.is_file():
            print("  %s wl: ready" % label)
        elif "lxqt" in lxqt:
            print("  %s wl: missing (re-run ./run.py)" % label)
    print()
    print("-- HTTP --")
    print("  rea  /mcp:  %s" % probe_mcp("http://127.0.0.1:8082/mcp"))
    health = body("http://127.0.0.1:7331/healthz") or "not running"
    print("  romdev health: %s" % health)


if __name__ == "__main__":
    sys.exit(main())
'''


def write_doctor() -> None:
    write_executable(
        BIN_DIR / "recomp-doctor",
        DOCTOR_TEMPLATE.replace("__GHIDRA_DIR__", repr(GHIDRA_DIR)).replace(
            "__SECRET_ATTRS__", repr(list(SECRET_ATTRS))
        ),
    )


def write_github_launcher() -> None:
    write_executable(
        BIN_DIR / "recomp-start-github",
        f"""\
#!/usr/bin/env python3
# Start the GitHub MCP server (read-only) with the token from GNOME Keyring.

import os
import shutil
import subprocess
import sys
from pathlib import Path

ATTRS = {list(SECRET_ATTRS)!r}
tool = shutil.which("secret-tool")
token = ""
if tool:
    try:
        result = subprocess.run(
            [tool, "lookup", *ATTRS],
            capture_output=True, text=True, timeout=10, check=False,
        )
        if result.returncode == 0:
            token = result.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        token = ""
if not token:
    print(
        "recomp-start-github: no token in GNOME Keyring "
        "(service=%s, account=%s). Run python3 run.py." % (ATTRS[1], ATTRS[3]),
        file=sys.stderr,
    )
    raise SystemExit(1)
os.environ["GITHUB_PERSONAL_ACCESS_TOKEN"] = token
server = Path.home() / ".local" / "bin" / "github-mcp-server"
os.execv(
    str(server),
    [str(server), "stdio", "--read-only", "--toolsets", "repos,issues,pull_requests"],
)
""",
    )


def write_romdev_server(node24: str) -> None:
    write_executable(
        BIN_DIR / "romdev-server",
        f"""\
#!/usr/bin/env python3
# Start the romdev MCP server with Node 24.

import os
import sys
from pathlib import Path

NODE = {node24!r}
SERVER = Path.home() / ".npm-global" / "lib" / "node_modules" / "romdevtools" / "src" / "mcp" / "server.js"
if not os.access(NODE, os.X_OK):
    print("romdev-server: Node 24 not found at %s" % NODE, file=sys.stderr)
    raise SystemExit(1)
if not SERVER.is_file():
    print("romdev-server: missing %s (re-run ./run.py)" % SERVER, file=sys.stderr)
    raise SystemExit(1)
os.execv(NODE, [NODE, str(SERVER), *sys.argv[1:]])
""",
    )


def write_service_launchers() -> None:
    write_executable(
        BIN_DIR / "recomp-start-mcp",
        f"""\
#!/usr/bin/env python3
# Start the REA MCP proxy on 127.0.0.1:8082.

import os
import shutil
import sys
from pathlib import Path

HOME = Path.home()
GHIDRA_DIR = {GHIDRA_DIR!r}

java = shutil.which("java")
if java:
    java_home = Path(java).resolve().parent.parent
    os.environ["JAVA_HOME"] = str(java_home)

proxy = HOME / ".local" / "bin" / "mcp-proxy"
rea = HOME / ".npm-global" / "bin" / "rea"
for binary in (proxy, rea):
    if not binary.exists():
        print("recomp-start-mcp: missing %s (re-run ./run.py)" % binary,
              file=sys.stderr)
        raise SystemExit(1)
os.execv(
    str(proxy),
    [
        str(proxy),
        "--stateless",
        "--port",
        "8082",
        "--host",
        "127.0.0.1",
        "--pass-environment",
        "-e",
        "GHIDRA_INSTALL_DIR",
        GHIDRA_DIR,
        "-e",
        "REA_ANALYSIS_PROVIDER",
        "ghidra",
        "--",
        str(rea),
        "mcp",
    ],
)
""",
    )
    write_executable(
        BIN_DIR / "recomp-start-romdev",
        """\
#!/usr/bin/env python3
# Start the romdev MCP server.

import os
import sys
from pathlib import Path

server = Path.home() / ".local" / "bin" / "romdev-server"
if not server.is_file():
    print("recomp-start-romdev: missing %s (re-run ./run.py)" % server,
          file=sys.stderr)
    raise SystemExit(1)
os.execv(str(server), [str(server), *sys.argv[1:]])
""",
    )


# ---------------------------------------------------------------------------
# Chromium-based apps on LXQt Wayland
# ---------------------------------------------------------------------------


def desktop_exec_quote(path: str) -> str:
    """Cita una ruta para la clave Exec de un archivo .desktop."""
    specials = (" ", chr(9), '"', "`", "$")
    if not any(char in path for char in specials):
        return path
    escaped = (
        path.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("`", "\\`")
        .replace("$", "\\$")
    )
    return f'"{escaped}"'


def write_chromium_wayland_launcher(
    launcher: Path, binary: Path, label: str
) -> None:
    """Lanzador que mantiene la app en Wayland nativo, sin XWayland."""
    write_executable(
        launcher,
        f'''\
#!/usr/bin/env python3
# Launch {label} on native Wayland.

import os
import sys

BINARY = {str(binary)!r}
FLAGS = {list(CHROMIUM_WAYLAND_FLAGS)!r}
if not os.access(BINARY, os.X_OK):
    print({launcher.name!r} + ": missing %s (re-run ./run.py)" % BINARY,
          file=sys.stderr)
    raise SystemExit(1)
args = sys.argv[1:]
# Solo fuerza Wayland si hay una sesión Wayland activa; en X11 arranca normal.
flags = []
if os.environ.get("WAYLAND_DISPLAY"):
    # Los flags que ya pasó el usuario se respetan y no se duplican.
    taken = {{arg.split("=", 1)[0] for arg in args}}
    flags = [flag for flag in FLAGS if flag.split("=", 1)[0] not in taken]
os.execv(BINARY, [BINARY, *flags, *args])
''',
    )


def rewrite_desktop_entry(source: Path, name: str, exec_path: Path) -> bool:
    """Copia una entrada .desktop del sistema apuntando cada Exec al wrapper.

    Se conservan las claves, los grupos de acciones y las traducciones del
    paquete; solo cambia el comando. Se escribe en
    ~/.local/share/applications, que tiene prioridad sobre /usr/share, así que
    el menú, los handlers de URL y las acciones "nueva ventana" usan el wrapper
    sin tocar los archivos del RPM. Una actualización del paquete no lo pisa.
    """
    try:
        lines = source.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return False
    target = DESKTOP_APPLICATIONS_DIR / name
    try:
        existing = target.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        existing = ""
    if existing and not is_recomp_desktop_override(existing):
        warn(f"{target} was edited by hand; leaving it untouched")
        return False
    exec_line = desktop_exec_quote(str(exec_path))
    result: list[str] = []
    for line in lines:
        if line.startswith("Exec="):
            parts = line[len("Exec=") :].strip().split(None, 1)
            rest = (" " + parts[1]) if len(parts) > 1 else ""
            result.append("Exec=" + exec_line + rest)
        else:
            result.append(line)
            if line.strip() == "[Desktop Entry]":
                result.append(CHROMIUM_DESKTOP_MARKER)
    write_file(target, "\n".join(result) + "\n")
    return True


def is_recomp_desktop_override(text: str) -> bool:
    """True si el .desktop lo generó este script (cualquier versión)."""
    return "recomp-guide:" in text and "native Wayland" in text


def remove_chromium_desktop_overrides(
    names: tuple[str, ...] | None = None,
) -> bool:
    """Borra solo los .desktop que escribió este script. True si borró alguno."""
    removed = False
    for name in names if names is not None else CHROMIUM_DESKTOP_IDS:
        path = DESKTOP_APPLICATIONS_DIR / name
        try:
            if not is_recomp_desktop_override(
                path.read_text(encoding="utf-8", errors="ignore")
            ):
                continue
        except OSError:
            continue
        remove_file(path)
        removed = True
    return removed


def chromium_apps() -> list[tuple[str, Path, Path, tuple[str, ...]]]:
    """Apps Chromium instaladas: (nombre, lanzador, binario, entradas .desktop)."""
    apps: list[tuple[str, Path, Path, tuple[str, ...]]] = []
    if INSTALL_OPENCODE and OPENCODE_GUI_BINARY.is_file():
        apps.append(
            (
                "OpenCode",
                OPENCODE_WAYLAND_LAUNCHER,
                OPENCODE_GUI_BINARY,
                ("ai.opencode.desktop.desktop", "opencode-desktop.desktop"),
            )
        )
    desktop_plus = shutil.which("desktop-plus")
    if desktop_plus or DESKTOP_PLUS_BINARY.is_file():
        apps.append(
            (
                "Desktop Plus",
                DESKTOP_PLUS_WAYLAND_LAUNCHER,
                Path(desktop_plus or DESKTOP_PLUS_BINARY),
                ("desktop-plus.desktop",),
            )
        )
    chromium = shutil.which("ungoogled-chromium")
    if chromium or CHROMIUM_BINARY.is_file():
        apps.append(
            (
                "ungoogled-chromium",
                CHROMIUM_WAYLAND_LAUNCHER,
                Path(chromium or CHROMIUM_BINARY),
                (UNGOOGLED_CHROMIUM_DESKTOP,),
            )
        )
    return apps


def ensure_chromium_wayland_fix() -> None:
    """Hace que las apps basadas en Chromium abran en Wayland nativo en LXQt.

    En LXQt 2.5 / Fedora 45 el compositor Wayland es miriway. Chromium pide un
    buffer dmabuf ABGR8888 con modificador LINEAR y miriway lo rechaza:

        libwayland: [destroyed object]: error 4: Client requested unsupported
        format/modifier combination DRM_FORMAT_ABGR8888/NONE:LINEAR

    El proceso muere con un core dump antes de dibujar la ventana; pasa con
    Electron (OpenCode, Desktop Plus) y con ungoogled-chromium. Desactivar el
    compositing GPU (`--disable-gpu-compositing`) deja la app en Wayland nativo
    con buffers de memoria compartida: no se usa XWayland ni el backend X11.
    El lanzador y el override del menú se reescriben de forma idempotente.

    En sesiones que no son LXQt Wayland se quitan los overrides de una corrida
    anterior para que Chromium use el backend que corresponda.
    """
    apps = chromium_apps()
    if not apps:
        dim("No Chromium apps installed; skipping the LXQt Wayland launchers")
        return

    if not (is_lxqt_session() and is_wayland_session()):
        if remove_chromium_desktop_overrides():
            ok("Removed the stale LXQt Wayland overrides for Chromium apps")
        dim("Not an LXQt Wayland session; Chromium apps keep their backend")
        return

    system_dir = Path("/usr/share/applications")
    for label, launcher, binary, desktop_ids in apps:
        write_chromium_wayland_launcher(launcher, binary, label)
        for name in desktop_ids:
            if not rewrite_desktop_entry(system_dir / name, name, launcher):
                warn(f"Could not register the Wayland launcher for {name}")
    ok(
        "Native Wayland launchers ready for "
        + ", ".join(label for label, *_rest in apps)
        + " (--disable-gpu-compositing)"
    )


# ---------------------------------------------------------------------------
# MCP smoke test
# ---------------------------------------------------------------------------

def mcp_probe(url: str, timeout: int = 5) -> bool:
    payload = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "recomp-guide", "version": "1"},
            },
        }
    ).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=payload,
        headers={
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return 200 <= response.status < 300
    except Exception:  # noqa: BLE001 - any failure means "not ready"
        return False


def wait_for_mcp(url: str, timeout: int = 30) -> bool:
    for _ in range(timeout):
        if mcp_probe(url):
            return True
        time.sleep(1)
    return False


def port_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            return True
    except OSError:
        return False


def journal_tail(unit: str, lines: int = 12) -> str:
    result = run(
        ["journalctl", "--user", "-u", unit, "-n", str(lines), "--no-pager"],
        check=False,
        capture=True,
    )
    return (result.stdout or result.stderr or "").strip()


def verify_mcp_stack() -> None:
    global MCP_VERIFY_FAILED

    names = ("rea", "romdev")
    urls = (MCP_REA_URL, MCP_ROMDEV_URL)
    ports = (8082, 7331)
    units = ("recomp-mcp.service", "recomp-romdev.service")
    launchers = (BIN_DIR / "recomp-start-mcp", BIN_DIR / "recomp-start-romdev")

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    log("Verifying the MCP servers")
    failed = 0

    if INSTALL_SERVICES:
        for name, url, unit in zip(names, urls, units, strict=True):
            if wait_for_mcp(url, 30):
                ok(f"{name} answers on {url}")
            else:
                warn(f"{name} did not answer (unit {unit})")
                warn(f"  journalctl --user -u {unit} -n 40")
                for line in journal_tail(unit).splitlines():
                    warn(f"    {line}")
                failed = 1
    else:
        processes: dict[str, tuple[subprocess.Popen[bytes], object, str]] = {}
        for name, url, port, launcher in zip(
            names, urls, ports, launchers, strict=True
        ):
            if mcp_probe(url):
                ok(f"{name} answers on {url}")
                continue
            if port_open(port):
                warn(f"{name} is listening on {port} but did not answer the MCP probe")
                failed = 1
                continue
            smoke_log = CACHE_DIR / f"smoke-{name}.log"
            handle = smoke_log.open("wb")
            processes[name] = (
                subprocess.Popen(
                    [str(launcher)], stdout=handle, stderr=subprocess.STDOUT
                ),
                handle,
                url,
            )

        for name, (process, handle, url) in processes.items():
            try:
                if wait_for_mcp(url, 25):
                    ok(f"{name} answers on {url} (smoke test)")
                else:
                    warn(f"{name} did not answer; log: {CACHE_DIR}/smoke-{name}.log")
                    failed = 1
            finally:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                handle.close()

    MCP_VERIFY_FAILED = bool(failed)


# ---------------------------------------------------------------------------
# Workstation install
# ---------------------------------------------------------------------------


def github_token_help() -> None:
    text = f"""
GitHub MCP token (fine-grained, read-only):
  1. Open https://github.com/settings/personal-access-tokens/new
  2. Name: recomp-guide-mcp    Expiration: 90 days
  3. Repository access (you MUST pick one; empty = no access):
     - Public repositories (read-only): enough for public repos. GitHub hides
       the repository permissions because public read-only access is implicit.
     - All repositories, or Only select repositories: after selecting it,
       click "+ Add permissions" and add:
  {C_YELLOW}{C_BOLD}      Contents, Issues, Pull requests{C_RESET}
       Set them to Read-only. Metadata is added automatically; you do not
       need to select it. "All repositories" also covers your private repos
       (read-only); "Only select" limits it.
  4. Generate the token (github_pat_...) and paste it below.
     Classic tokens also work, but they include write access.

"""
    print(text, file=sys.stderr, end="", flush=True)


def installed_github_mcp_version(binary: Path) -> str:
    result = run([str(binary), "--version"], check=False, capture=True)
    if result.returncode != 0:
        return ""
    for line in (result.stdout or "").splitlines():
        text = line.strip()
        if text.lower().startswith("version:"):
            return text.split(":", 1)[1].strip()
    return ""


def setup_github_mcp() -> None:
    global INSTALL_GITHUB, GITHUB_ACTION

    if not INSTALL_GITHUB:
        return

    launcher = BIN_DIR / "recomp-start-github"
    binary = BIN_DIR / "github-mcp-server"

    # Esta decisión es del usuario: no activamos el MCP "porque sí".
    if REINSTALL:
        GITHUB_ACTION = "update" if binary.is_file() else "install"
    elif UPDATE_MODE:
        GITHUB_ACTION = "update" if binary.is_file() else "install"
    elif ASSUME_YES:
        GITHUB_ACTION = "install"
    elif sys.stdin.isatty():
        GITHUB_ACTION = choose_github_action()
    else:
        warn("Non-interactive shell without --yes: GitHub MCP left as-is.")
        GITHUB_ACTION = "skip"

    if GITHUB_ACTION == "skip":
        return
    if GITHUB_ACTION == "uninstall":
        for path in (launcher, binary):
            if path.is_file():
                path.unlink()
                ok(f"removed {path}")
        if remove_github_from_pi_config():
            ok("removed github entry from Pi config")
        if remove_github_from_openclaw_config():
            ok("removed github entry from OpenClaw config")
        ok("GitHub MCP uninstalled from all agents; token left in GNOME Keyring")
        return

    log("Installing the GitHub MCP server")
    BIN_DIR.mkdir(parents=True, exist_ok=True)

    suffix = {"x86_64": "Linux_x86_64", "aarch64": "Linux_arm64"}.get(ARCH)
    if suffix is None:
        warn(f"GitHub MCP: unsupported architecture {ARCH}; skipping")
        return

    tag = ""
    download_needed = True
    if binary.is_file() and os.access(binary, os.X_OK):
        installed_version = installed_github_mcp_version(binary)
        try:
            release = fetch_json(
                f"https://api.github.com/repos/{GITHUB_MCP_REPO}/releases/latest"
            )
            tag = (
                str(release.get("tag_name", "")).strip()
                if isinstance(release, dict)
                else ""
            )
        except Exception:  # noqa: BLE001
            tag = ""
        if (
            tag
            and installed_version
            and version_at_least(installed_version, tag)
            and not REINSTALL
        ):
            ok(
                f"github-mcp-server {installed_version} is up to date "
                f"(latest: {tag})"
            )
            download_needed = False
        elif tag:
            dim(
                f"Updating github-mcp-server "
                f"{installed_version or '(unknown)'} -> {tag}"
            )
        else:
            ok("github-mcp-server already installed (could not check for updates)")
            download_needed = False

    if download_needed and not tag:
        try:
            release = fetch_json(
                f"https://api.github.com/repos/{GITHUB_MCP_REPO}/releases/latest"
            )
            tag = (
                str(release.get("tag_name", "")).strip()
                if isinstance(release, dict)
                else ""
            )
        except Exception:  # noqa: BLE001
            tag = ""
        if not tag:
            if binary.is_file() and os.access(binary, os.X_OK):
                warn(
                    "Could not check github-mcp-server updates; "
                    "keeping the installed binary"
                )
                download_needed = False
            else:
                warn("Could not resolve the latest github-mcp-server release; skipping")
                return

    if download_needed:
        if not tag:
            warn("Empty github-mcp-server release tag; skipping")
            return

        version = tag.removeprefix("v")
        asset = f"github-mcp-server_{suffix}.tar.gz"
        checksums = f"github-mcp-server_{version}_checksums.txt"
        base = f"https://github.com/{GITHUB_MCP_REPO}/releases/download/{tag}"

        with tempfile.TemporaryDirectory(prefix="recomp-github-") as tmp_name:
            tmp = Path(tmp_name)
            asset_path = tmp / asset
            checksums_path = tmp / checksums
            try:
                download(f"{base}/{asset}", asset_path, timeout=180)
                download(f"{base}/{checksums}", checksums_path, timeout=60)
            except Exception:  # noqa: BLE001
                warn(f"Could not download github-mcp-server {tag}; skipping")
                return

            expected = ""
            for line in checksums_path.read_text(
                encoding="utf-8", errors="ignore"
            ).splitlines():
                parts = line.split()
                if len(parts) >= 2 and parts[1].lstrip("*") == asset:
                    expected = parts[0]
                    break

            digest = hashlib.sha256()
            with asset_path.open("rb") as handle:
                for chunk in iter(lambda: handle.read(1 << 20), b""):
                    digest.update(chunk)
            actual = digest.hexdigest()

            if not expected or expected != actual:
                warn(f"Checksum verification failed for {asset}; skipping")
                return

            try:
                with tarfile.open(asset_path, "r:gz") as archive:
                    member = archive.getmember("github-mcp-server")
                    source = archive.extractfile(member)
                    if source is None:
                        raise ValueError("missing member")
                    extracted = tmp / "github-mcp-server"
                    with source, extracted.open("wb") as target:
                        shutil.copyfileobj(source, target)
                extracted.chmod(0o755)
                shutil.move(str(extracted), binary)
            except Exception:  # noqa: BLE001
                warn("Could not install github-mcp-server; skipping")
                return

        ok(f"github-mcp-server {tag} installed at {binary}")

    check = run([str(binary), "--version"], check=False, capture=True)
    if check.returncode != 0:
        warn(f"github-mcp-server does not run; check {binary}")

    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    try:
        CONFIG_DIR.chmod(0o700)
    except OSError:
        pass

    token = os.environ.get("GITHUB_PERSONAL_ACCESS_TOKEN", "").strip()
    if not token:
        token = secret_lookup()
    if not token and sys.stdin.isatty():
        github_token_help()
        print(
            "Input is hidden: paste the token with Ctrl+Shift+V and press Enter.",
            file=sys.stderr,
            flush=True,
        )
        print("Nothing will appear while pasting.\n", file=sys.stderr, flush=True)
        try:
            token = getpass.getpass("GitHub token (hidden, Enter to skip): ").strip()
        except (EOFError, KeyboardInterrupt):
            token = ""
        print("", file=sys.stderr, flush=True)
        if token:
            print(
                f"[ok] Token captured: {len(token)} characters (hidden).",
                file=sys.stderr,
                flush=True,
            )

    if token:
        if token.startswith("github_pat_"):
            ok("Fine-grained token detected")
        elif token.startswith("ghp_"):
            warn(
                "Classic token detected: it includes write access; "
                "prefer a fine-grained read-only token."
            )
        if secret_store(token):
            ok("GitHub token stored in GNOME Keyring")
        else:
            warn("GNOME Keyring is unavailable; token was not stored.")
            warn("  Install libsecret, unlock the keyring and re-run run.py.")
    else:
        warn("No GitHub token configured; github MCP will not be added to OpenCode.")
        warn(
            "  Fine-grained, read-only: Contents, Issues, Pull requests "
            "(Metadata is automatic)."
        )
        warn("  https://github.com/settings/personal-access-tokens/new")
        warn("  Then re-run ./run.py to store it in GNOME Keyring.")
    del token

    write_github_launcher()
    ok("Launcher: recomp-start-github (read-only)")


def mcp_proxy_works() -> bool:
    """The uv tool launcher must actually run, not just exist as a symlink."""
    proxy = BIN_DIR / "mcp-proxy"
    if not proxy.exists():
        return False
    result = run([str(proxy), "--version"], check=False, capture=True)
    return result.returncode == 0


def install_mcp_proxy() -> None:
    """Install mcp-proxy and repair a tool env broken by a Python upgrade.

    uv tools keep their packages in a pythonX.Y/site-packages directory. When
    Fedora upgrades the system Python minor version, the venv interpreter can
    point at the new Python while the packages remain in the old directory,
    and the launcher dies with ModuleNotFoundError. Rebuild it in that case.
    """
    log("Installing mcp-proxy")
    tools = run(["uv", "tool", "list"], check=False, capture=True).stdout or ""
    installed = any(line.startswith("mcp-proxy") for line in tools.splitlines())

    if installed and mcp_proxy_works() and not REINSTALL:
        if not UPDATE_MODE:
            ok("mcp-proxy ready; skipping upgrade")
            return
        current = installed_mcp_proxy_version()
        latest = pypi_latest_version("mcp-proxy")
        if current and latest and version_at_least(current, latest):
            ok(f"mcp-proxy {current} is up to date (latest: {latest})")
            return

    if installed:
        if run(["uv", "tool", "upgrade", "mcp-proxy"], check=False).returncode != 0:
            warn("mcp-proxy upgrade failed; keeping the existing installation")
        if not mcp_proxy_works():
            warn("mcp-proxy is broken (uv environment out of sync); rebuilding it")
            installed = False

    if not installed:
        run(["uv", "tool", "uninstall", "mcp-proxy"], check=False, capture=True)
        if run(["uv", "tool", "install", "mcp-proxy"], check=False).returncode != 0:
            warn("mcp-proxy installation failed; retry when the network is back")

    if mcp_proxy_works():
        ok("mcp-proxy ready")
    else:
        warn(f"{BIN_DIR / 'mcp-proxy'} does not run; REA will not start")
        warn("  Repair: uv tool uninstall mcp-proxy && uv tool install mcp-proxy")


def rust_anything_binary() -> Path:
    return BIN_DIR / "rust-anything"


def installed_rust_anything_version() -> str:
    binary = rust_anything_binary()
    if not binary.is_file():
        return ""
    result = run([str(binary), "--version"], check=False, capture=True)
    if result.returncode != 0:
        return ""
    output = (result.stdout or "").strip().splitlines()
    return output[0].split()[-1] if output else ""


def rust_anything_latest_release() -> dict[str, str] | None:
    """Última release de rust-anything: tarball Linux y su SHA256 verificable."""
    triple = RUST_ANYTHING_TRIPLES.get(ARCH)
    if not triple:
        warn(f"rust-anything: unsupported architecture {ARCH}; skipping")
        return None

    try:
        data = fetch_json(
            f"https://api.github.com/repos/{RUST_ANYTHING_REPO}/releases/latest"
        )
    except Exception as exc:  # noqa: BLE001 - red, rate limit, etc.
        warn(f"Could not resolve the latest rust-anything release: {exc}")
        return None
    if not isinstance(data, dict) or "assets" not in data:
        warn("GitHub did not return rust-anything release assets")
        return None

    assets = [asset for asset in data["assets"] if isinstance(asset, dict)]
    asset = next(
        (
            item
            for item in assets
            if isinstance(item.get("name"), str)
            and item["name"].startswith("rust-anything-")
            and item["name"].endswith(f"-{triple}.tar.gz")
        ),
        None,
    )
    if not asset or not asset.get("browser_download_url"):
        warn(f"No rust-anything tarball for {triple} in the latest release")
        return None

    asset_name = str(asset["name"])
    sha256 = ""
    sums = next((item for item in assets if item.get("name") == "SHA256SUMS"), None)
    if sums and sums.get("browser_download_url"):
        try:
            for line in fetch_text(sums["browser_download_url"]).splitlines():
                fields = line.split()
                if len(fields) >= 2 and fields[1].removeprefix("*") == asset_name:
                    sha256 = fields[0].strip().lower()
                    break
        except Exception as exc:  # noqa: BLE001
            warn(f"Could not read rust-anything SHA256SUMS: {exc}")
    if not is_sha256(sha256):
        digest = str(asset.get("digest", ""))
        if digest.lower().startswith("sha256:"):
            sha256 = digest.split(":", 1)[1].strip().lower()
    if not is_sha256(sha256):
        warn(f"No trustworthy SHA256 for {asset_name}; refusing an unverified install")
        return None

    return {
        "tag": str(data.get("tag_name", "")),
        "asset": asset_name,
        "url": str(asset["browser_download_url"]),
        "sha256": sha256,
    }


def install_rust_anything() -> None:
    """Instala rust-anything desde GitHub, verificando SHA256, y lo registra."""
    log("Checking the latest rust-anything release on GitHub")
    installed = installed_rust_anything_version()
    release = rust_anything_latest_release()
    if release is None:
        if installed:
            warn(
                f"Keeping installed rust-anything {installed}: release not verified"
            )
        else:
            warn("rust-anything was not installed: release not verified")
        return

    tag = release["tag"]
    if installed and not REINSTALL and version_at_least(installed, tag):
        ok(f"rust-anything {installed} is up to date (latest: {tag})")
    else:
        if installed:
            log(
                f"Reinstalling rust-anything {installed}"
                if REINSTALL
                else f"Updating rust-anything {installed} -> {tag}"
            )
        else:
            log(f"Installing rust-anything {tag}")

        with tempfile.TemporaryDirectory(prefix="recomp-rust-anything-") as tmp_name:
            tmp = Path(tmp_name)
            tarball = tmp / release["asset"]
            try:
                download(
                    release["url"],
                    tarball,
                    timeout=300,
                    expected_sha256=release["sha256"],
                )
            except Exception as exc:  # noqa: BLE001
                err(f"rust-anything download failed: {exc}")
                warn("Nothing was installed; keeping the previous version")
                return

            extract_dir = tmp / "extract"
            try:
                with tarfile.open(tarball, "r:gz") as archive:
                    try:
                        archive.extractall(extract_dir, filter="data")
                    except TypeError:  # Python < 3.12
                        archive.extractall(extract_dir)
            except (OSError, tarfile.TarError) as exc:
                warn(f"Could not extract rust-anything: {exc}")
                return

            source = next(
                (
                    path
                    for path in extract_dir.rglob("rust-anything")
                    if path.is_file()
                ),
                None,
            )
            if source is None:
                warn("rust-anything tarball has no binary; nothing was installed")
                return

            kill_component_processes(("rust-anything",))
            staging = RUST_ANYTHING_DIR.with_name("rust-anything.new")
            remove_tree(staging)
            try:
                RUST_ANYTHING_DIR.parent.mkdir(parents=True, exist_ok=True)
                staging.mkdir(parents=True)
                shutil.copy2(source, staging / "rust-anything")
                os.chmod(staging / "rust-anything", 0o755)
                for extra in ("LICENSE-MIT", "LICENSE-APACHE", "README.md"):
                    candidate = source.parent / extra
                    if candidate.is_file():
                        shutil.copy2(candidate, staging / extra)
                remove_tree(RUST_ANYTHING_DIR)
                staging.rename(RUST_ANYTHING_DIR)
                BIN_DIR.mkdir(parents=True, exist_ok=True)
                remove_file(BIN_DIR / "rust-anything")
                (BIN_DIR / "rust-anything").symlink_to(
                    RUST_ANYTHING_DIR / "rust-anything"
                )
            except OSError as exc:
                warn(f"Could not install rust-anything: {exc}")
                return

        ok(f"rust-anything {tag} installed (SHA256 verified)")

    # Limpia la instalación vieja vía npm, si existe.
    npm_package = NPM_GLOBAL / "lib" / "node_modules" / "rust-anything"
    if npm_package.is_dir():
        npm_uninstall(("rust-anything",))

    # Registra el servidor MCP y el skill en OpenCode, que es el agente que
    # administra este instalador. Otros agentes se pueden sumar después con
    # `rust-anything setup` (Claude Code, Codex, Cursor, Gemini CLI).
    if not INSTALL_OPENCODE:
        dim("rust-anything: MCP/skill registration skipped (OpenCode not selected)")
        return
    if (
        run(
            [str(rust_anything_binary()), "setup", "--agent", "opencode"],
            check=False,
        ).returncode
        != 0
    ):
        warn("rust-anything setup failed; run: rust-anything setup")
    else:
        ok("rust-anything MCP server and skill registered")

    if not have("cargo"):
        dim(
            "rust-anything: install a Rust toolchain (rustup or "
            "dnf install rust cargo) before porting code"
        )


def node_ok(binary: str) -> bool:
    """node-24 can fail with a libuv symbol error right after a dnf install."""
    result = run([binary, "--version"], check=False, capture=True)
    return result.returncode == 0


def dnf_upgrade(packages: list[str]) -> None:
    """Actualiza solo paquetes ya instalados; no instala los que faltan."""
    installed = [package for package in packages if pkg_installed(package)]
    if not installed:
        return
    result = run(
        ["dnf", "upgrade", "-y", "--setopt=install_weak_deps=False", *installed],
        sudo=True,
        check=False,
    )
    if result.returncode != 0:
        warn("dnf upgrade failed for: " + ", ".join(installed))


def ensure_lxqt_xdg_open() -> None:
    """Deja funcionando xdg-open en LXQt para el login por navegador.

    En LXQt, xdg-utils delega en `qtxdg-mat`, que provee el paquete
    `qtxdg-tools`. Fedora no lo instala con LXQt y xdg-utils no lo declara
    como dependencia. Sin él, `xdg-open` termina con código 3; Electron
    (Desktop Plus) ignora ese código y "Continue with browser" no abre nada,
    así que el OAuth de GitHub queda cancelado sin mostrar el error.

    Es idempotente: si `qtxdg-tools` ya está instalado y `qtxdg-mat` existe,
    no ejecuta dnf ni modifica nada.
    """
    if not is_lxqt_session():
        dim("Not an LXQt session; skipping the qtxdg-tools check")
        return

    log("LXQt detected: checking qtxdg-tools for xdg-open")
    package_installed = pkg_installed("qtxdg-tools")
    backend_ready = have("qtxdg-mat")

    if package_installed and backend_ready:
        ok("qtxdg-tools is installed; xdg-open can open links")
        return
    if backend_ready:
        # qtxdg-mat works even if rpm does not know the package (manual install).
        ok("qtxdg-mat is available; xdg-open can open links")
        return

    if not pkg_available("qtxdg-tools"):
        warn(
            "LXQt needs qtxdg-tools so xdg-open can open links, but the "
            "package is not available in the enabled repositories"
        )
        return

    weak_deps = ["--setopt=install_weak_deps=False"]
    if package_installed:
        log("qtxdg-tools is installed but qtxdg-mat is missing; reinstalling")
        dnf_command = ["dnf", "reinstall", "-y", *weak_deps, "qtxdg-tools"]
    else:
        log("qtxdg-tools is not installed; installing it for xdg-open")
        dnf_command = ["dnf", "install", "-y", *weak_deps, "qtxdg-tools"]

    run(dnf_command, sudo=True, check=False)
    if have("qtxdg-mat"):
        ok("qtxdg-tools installed; Desktop Plus can open the GitHub login page")
    else:
        warn(
            "Could not install qtxdg-tools; xdg-open cannot open links in "
            "LXQt (exit 3). Install it with: sudo dnf install qtxdg-tools"
        )


def install_desktop_plus() -> None:
    """Instala o actualiza Desktop Plus, el fork de GitHub Desktop para Linux."""
    log("Installing Desktop Plus")
    if have("desktop-plus"):
        ok("Desktop Plus already installed")
        if not Path("/etc/yum.repos.d/desktop-plus.repo").is_file():
            dim("Desktop Plus repository is not configured; upgrade may be skipped")
        if UPDATE_MODE or REINSTALL:
            dnf_upgrade(["desktop-plus"])
        return

    repo_file = Path("/etc/yum.repos.d/desktop-plus.repo")
    if repo_file.is_file():
        dim(f"Repository already configured: {repo_file}")
    else:
        run(
            ["rpm", "--import", "https://gpg.desktop-plus.org/public.key"],
            sudo=True,
            check=False,
        )
        content = (
            "[desktop-plus]\n"
            "name=Desktop Plus\n"
            "baseurl=https://rpm.desktop-plus.org/\n"
            "enabled=1\n"
            "gpgcheck=1\n"
            "repo_gpgcheck=1\n"
            "gpgkey=https://gpg.desktop-plus.org/public.key\n"
        )
        run(["tee", str(repo_file)], sudo=True, input_text=content)
    run(["dnf", "install", "-y", "desktop-plus"], sudo=True)
    ok("Desktop Plus installed")


# ---------------------------------------------------------------------------
# OpenCode Browse (real browser extension)
# ---------------------------------------------------------------------------


def browse_binary() -> Path:
    candidate = BIN_DIR / "browse"
    if candidate.is_file():
        return candidate
    found = shutil.which("browse")
    return Path(found) if found else candidate


def browse_works(binary: Path) -> bool:
    if not binary.is_file() or not os.access(binary, os.X_OK):
        return False
    return (
        run([str(binary), "version"], check=False, capture=True).returncode == 0
    )


def browse_cli_version(binary: Path | None = None) -> str:
    """Versión instalada del CLI `browse` (vacío si no está instalado)."""
    binary = binary or browse_binary()
    if not binary.is_file() or not os.access(binary, os.X_OK):
        return ""
    result = run([str(binary), "version"], check=False, capture=True)
    if result.returncode != 0:
        return ""
    lines = (result.stdout or "").strip().splitlines()
    return lines[0].strip() if lines else ""


def browse_version_parts(value: str) -> tuple[int, ...] | None:
    """'v0.3.2-dev.368' y '0.3.2.368' comparan como (0, 3, 2, 368)."""
    text = value.strip()
    for channel in ("dev", "beta", "alpha", "rc"):
        text = text.replace(f"-{channel}.", ".")
    return version_parts(text)


def browse_version_at_least(installed: str, latest: str) -> bool:
    current = browse_version_parts(installed)
    candidate = browse_version_parts(latest)
    if current is None or candidate is None:
        return False
    size = max(len(current), len(candidate))
    return current + (0,) * (size - len(current)) >= candidate + (0,) * (
        size - len(candidate)
    )


def browse_latest_release() -> dict[str, object] | None:
    """Última release de GitHub: tag y hashes de la extensión y el paquete npm."""
    try:
        data = fetch_json(BROWSE_RELEASE_API)
    except Exception as exc:  # noqa: BLE001 - red, rate limit, etc.
        warn(f"Could not resolve the latest browse release: {exc}")
        return None
    if not isinstance(data, dict) or not data.get("tag_name"):
        warn("GitHub did not return a browse release tag")
        return None

    assets = [asset for asset in data.get("assets", []) if isinstance(asset, dict)]
    sums: dict[str, str] = {}
    sums_asset = next(
        (asset for asset in assets if asset.get("name") == "SHA256SUMS"),
        None,
    )
    if sums_asset and sums_asset.get("browser_download_url"):
        try:
            sums_text = fetch_text(str(sums_asset["browser_download_url"]))
            for line in sums_text.splitlines():
                fields = line.split()
                if len(fields) >= 2:
                    sums[fields[1].removeprefix("*")] = fields[0].strip().lower()
        except Exception as exc:  # noqa: BLE001
            warn(f"Could not read browse SHA256SUMS: {exc}")

    def pick(prefixes: tuple[str, ...], suffix: str) -> dict[str, object] | None:
        for asset in assets:
            name = str(asset.get("name") or "")
            if name.endswith(suffix) and name.startswith(prefixes):
                return asset
        return None

    def entry(asset: dict[str, object] | None) -> dict[str, str]:
        if not asset or not asset.get("browser_download_url"):
            return {}
        name = str(asset.get("name") or "")
        sha256 = sums.get(name, "")
        if not is_sha256(sha256):
            digest = str(asset.get("digest") or "")
            if digest.lower().startswith("sha256:"):
                sha256 = digest.split(":", 1)[1].strip().lower()
        return {
            "name": name,
            "url": str(asset["browser_download_url"]),
            "sha256": sha256 if is_sha256(sha256) else "",
        }

    tag = str(data["tag_name"])
    return {
        "tag": tag,
        "version": tag.lstrip("vV"),
        "extension": entry(
            pick(("browse-extension-", "opencode-browser-"), ".zip")
        ),
        "package": entry(pick(("opencode-browse-",), ".tgz")),
    }


def browse_latest_extension() -> dict[str, str] | None:
    """Canal dev de la extensión: versión y SHA256 del ZIP que se descomprime."""
    try:
        data = fetch_json(BROWSE_EXTENSION_MANIFEST)
    except Exception as exc:  # noqa: BLE001 - red, rate limit, etc.
        warn(f"Could not resolve the latest browse extension: {exc}")
        return None
    if not isinstance(data, dict):
        return None
    release = data.get("release")
    if not isinstance(release, dict):
        return None
    targets = release.get("targets")
    if not isinstance(targets, dict):
        return None
    chromium = targets.get("chromium")
    if not isinstance(chromium, dict):
        return None

    url = str(chromium.get("url") or "")
    version = str(release.get("version") or "")
    if not url or not version:
        warn("The browse extension manifest has no version or download URL")
        return None
    if url.startswith("/"):
        url = BROWSE_RELEASE_SERVICE + url
    sha256 = str(chromium.get("sha256") or "").strip().lower()
    return {
        "version": version,
        "url": url,
        "sha256": sha256 if is_sha256(sha256) else "",
        "name": url.rsplit("/", 1)[-1] or "browse-extension-dev.zip",
    }


def documents_directory() -> Path:
    """Devuelve la carpeta de Documentos del usuario (XDG)."""
    if have("xdg-user-dir"):
        result = run(["xdg-user-dir", "DOCUMENTS"], check=False, capture=True)
        value = (result.stdout or "").strip()
        if result.returncode == 0 and value:
            path = Path(value)
            if path.is_absolute() and path != HOME:
                return path
    for name in ("Documentos", "Documents"):
        path = HOME / name
        if path.is_dir():
            return path
    return HOME / "Documents"


def browse_extension_dirname(manifest: dict[str, object]) -> str:
    """Nombre de carpeta: nombre de la extensión + versión, sin espacios raros."""
    name = str(manifest.get("name") or BROWSE_EXTENSION_NAME).strip()
    version = str(manifest.get("version") or "dev").strip()
    slug = "-".join(name.split()) or BROWSE_EXTENSION_NAME
    safe_slug = "".join(
        char if char.isalnum() or char in "._-" else "-"
        for char in slug
    ).strip(".-_")
    safe_version = "".join(
        char if char.isalnum() or char in "._-" else "-"
        for char in version
    ).strip(".-_")
    return f"{safe_slug or BROWSE_EXTENSION_NAME}-{safe_version or 'dev'}"


def read_browse_manifest(directory: Path) -> dict[str, object] | None:
    if not directory.is_dir():
        return None
    try:
        data = json.loads(
            (directory / "manifest.json").read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def browse_extension_id(manifest: dict[str, object]) -> str:
    """Calcula el ID de Chrome a partir de la clave pública del manifest."""
    key = manifest.get("key")
    if not isinstance(key, str) or not key:
        return ""
    try:
        digest = hashlib.sha256(base64.b64decode(key)).hexdigest()[:32]
    except (TypeError, ValueError):
        return ""
    return "".join(chr(ord("a") + int(digit, 16)) for digit in digest)


def browse_extension_version(extension: Path | None) -> str:
    if extension is None:
        return ""
    manifest = read_browse_manifest(extension)
    if not manifest:
        return ""
    return str(manifest.get("version") or "")


def find_browse_extension() -> Path | None:
    """Busca la extensión ya extraída en Documentos, eligiendo la versión mayor."""
    documents = documents_directory()
    if not documents.is_dir():
        return None
    try:
        entries = list(documents.iterdir())
    except OSError:
        return None
    candidates: list[tuple[tuple[int, ...], Path]] = []
    for candidate in entries:
        if not candidate.is_dir():
            continue
        manifest = read_browse_manifest(candidate)
        if manifest and browse_extension_id(manifest) == BROWSE_EXTENSION_ID:
            version = version_parts(str(manifest.get("version") or "")) or ()
            candidates.append((version, candidate))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0], reverse=True)
    return candidates[0][1]


def ensure_browse_extension() -> Path | None:
    """Descarga el ZIP dev verificando versión y SHA256, y lo deja en Documentos."""
    existing = find_browse_extension()
    existing_version = browse_extension_version(existing)
    latest = browse_latest_extension()

    if existing and not REINSTALL:
        if latest is None:
            ok(f"browse extension already unpacked: {existing}")
            return existing
        if existing_version and browse_version_at_least(
            existing_version, latest["version"]
        ):
            ok(
                f"browse extension {existing_version} is up to date "
                f"(latest: {latest['version']})"
            )
            return existing

    if (
        existing
        and existing_version
        and latest is not None
        and not browse_version_at_least(latest["version"], existing_version)
    ):
        ok(
            f"browse extension {existing_version} is newer than the dev "
            f"channel ({latest['version']}); keeping it"
        )
        return existing

    if latest is None:
        latest = {
            "version": "",
            "url": BROWSE_EXTENSION_URL,
            "sha256": "",
            "name": "browse-extension-dev.zip",
        }
        warn(
            "Could not verify the browse extension SHA256; "
            "downloading the dev build from its fixed URL"
        )

    documents = documents_directory()
    staging = documents / BROWSE_EXTENSION_STAGING
    zip_path = CACHE_DIR / str(latest["name"])
    label = f" {latest['version']}" if latest["version"] else ""

    log(f"Downloading the OpenCode Browse extension{label} (dev build)")
    try:
        download(
            str(latest["url"]),
            zip_path,
            timeout=120,
            expected_sha256=str(latest["sha256"]),
        )
        documents.mkdir(parents=True, exist_ok=True)
        shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir(parents=True)
        with zipfile.ZipFile(zip_path) as archive:
            archive.extractall(staging)

        manifest_path = staging / "manifest.json"
        if not manifest_path.is_file():
            nested = list(staging.glob("*/manifest.json"))
            if len(nested) == 1:
                manifest_path = nested[0]
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            manifest = None
        if (
            not isinstance(manifest, dict)
            or browse_extension_id(manifest) != BROWSE_EXTENSION_ID
        ):
            warn(
                "The downloaded browse extension does not have the fixed "
                f"Chrome ID {BROWSE_EXTENSION_ID}; the relay will reject it"
            )
            shutil.rmtree(staging, ignore_errors=True)
            return existing

        target = documents / browse_extension_dirname(manifest)
        extension_root = manifest_path.parent
        shutil.rmtree(target, ignore_errors=True)
        if extension_root == staging:
            staging.rename(target)
        else:
            extension_root.rename(target)
            shutil.rmtree(staging, ignore_errors=True)
        version = str(manifest.get("version") or latest["version"] or "dev")
        verified = " (SHA256 verified)" if latest["sha256"] else ""
        ok(f"browse extension {version} unpacked at {target}{verified}")
        return target
    except (OSError, RuntimeError, ValueError, zipfile.BadZipFile) as exc:
        shutil.rmtree(staging, ignore_errors=True)
        warn(f"Could not prepare the browse extension: {exc}")
        return existing


def remove_conflicting_browsers() -> None:
    """Quita Firefox/Falkon para que ungoogled-chromium sea el navegador real."""
    packages = [
        package for package in ("falkon", "firefox") if pkg_installed(package)
    ]
    if not packages:
        dim("Firefox and Falkon are not installed")
        return
    log("Removing Firefox/Falkon so ungoogled-chromium is the only browser")
    result = run(["dnf", "remove", "-y", *packages], sudo=True, check=False)
    if result.returncode == 0:
        ok("removed: " + ", ".join(packages))
    else:
        warn("Could not remove: " + ", ".join(packages))


def install_ungoogled_chromium() -> bool:
    if pkg_installed("ungoogled-chromium"):
        ok("ungoogled-chromium is already installed")
        if UPDATE_MODE or REINSTALL:
            dnf_upgrade(["ungoogled-chromium"])
        return True
    log(f"Enabling COPR {UNGOOGLED_CHROMIUM_COPR}")
    enabled = run(
        ["dnf", "copr", "enable", "-y", UNGOOGLED_CHROMIUM_COPR],
        sudo=True,
        check=False,
    )
    if enabled.returncode != 0:
        warn(
            f"Could not enable the COPR {UNGOOGLED_CHROMIUM_COPR}; "
            "install ungoogled-chromium manually"
        )
        return False
    log("Installing ungoogled-chromium from the COPR")
    result = run(
        ["dnf", "install", "-y", "ungoogled-chromium"],
        sudo=True,
        check=False,
    )
    if result.returncode == 0 and pkg_installed("ungoogled-chromium"):
        ok("ungoogled-chromium installed")
        return True
    warn(
        "Could not install ungoogled-chromium; install it with: "
        f"sudo dnf copr enable -y {UNGOOGLED_CHROMIUM_COPR} "
        "&& sudo dnf install -y ungoogled-chromium"
    )
    return False


def set_default_browser() -> None:
    """Deja ungoogled-chromium como navegador predeterminado."""
    if not have("xdg-mime"):
        warn("xdg-mime is missing; set ungoogled-chromium as the default browser")
        return
    for mime in (
        "x-scheme-handler/http",
        "x-scheme-handler/https",
        "text/html",
    ):
        run(
            ["xdg-mime", "default", UNGOOGLED_CHROMIUM_DESKTOP, mime],
            check=False,
        )
    if have("xdg-settings"):
        run(
            ["xdg-settings", "set", "default-web-browser", UNGOOGLED_CHROMIUM_DESKTOP],
            check=False,
        )
        check = run(
            ["xdg-settings", "get", "default-web-browser"],
            check=False,
            capture=True,
        )
        current = (check.stdout or "").strip()
        if current == UNGOOGLED_CHROMIUM_DESKTOP:
            ok(f"default browser: {UNGOOGLED_CHROMIUM_DESKTOP}")
        else:
            warn(
                "Could not verify the default browser "
                f"(current: {current or 'unknown'})"
            )
    else:
        ok(f"https handler set to {UNGOOGLED_CHROMIUM_DESKTOP}")


def configure_browser() -> None:
    """Instala el Chromium nativo del COPR y lo deja como navegador default."""
    if install_ungoogled_chromium():
        # Recién cuando el reemplazo está instalado, quitamos los otros.
        remove_conflicting_browsers()
        set_default_browser()
    else:
        warn(
            "ungoogled-chromium is not installed; Firefox/Falkon were left "
            "untouched to avoid leaving the system without a browser"
        )


def opencode_has_server(name: str) -> bool:
    if not OPENCODE_CONFIG.is_file():
        return False
    try:
        data = json.loads(OPENCODE_CONFIG.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(data, dict):
        return False
    mcp = data.get("mcp")
    if not isinstance(mcp, dict):
        return False
    servers = mcp.get("servers")
    return isinstance(servers, dict) and name in servers


def register_browse_mcp(binary: Path) -> bool:
    log("Registering the browse MCP in OpenCode")
    result = run(
        [
            str(binary),
            "install",
            "-a",
            "opencode",
            "--no-open",
            "--no-wait",
            "--no-modify-path",
        ],
        check=False,
    )
    if result.returncode == 0 and opencode_has_server("browse"):
        ok("browse MCP registered in OpenCode")
        return True
    warn(
        "browse could not register its MCP in OpenCode; run: "
        f"{binary} install -a opencode"
    )
    return False


def browse_status() -> dict[str, object]:
    binary = browse_binary()
    if not browse_works(binary):
        return {}
    result = run([str(binary), "status", "--json"], check=False, capture=True)
    try:
        data = json.loads(result.stdout or "")
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def browse_extension_connected(status: dict[str, object]) -> bool:
    extension = status.get("extension")
    return isinstance(extension, dict) and bool(extension.get("connected"))


def browse_pairing_state(status: dict[str, object]) -> str:
    state = str(status.get("pairingState") or "")
    extension = status.get("extension")
    if isinstance(extension, dict):
        state = str(extension.get("pairingState") or state)
    return state


def browse_is_paired(status: dict[str, object] | None = None) -> bool:
    """True si el navegador ya fue pareado, esté conectado ahora o no."""
    if status is None:
        status = browse_status()
    state = browse_pairing_state(status)
    if state == "connected" or state.startswith("paired"):
        return True
    if state:
        return False
    # Sin relay no hay pairingState: consultamos la lista local de pareos.
    binary = browse_binary()
    if not browse_works(binary):
        return False
    result = run([str(binary), "pair", "--list"], check=False, capture=True)
    if result.returncode != 0:
        return False
    output = (result.stdout or "").strip()
    return bool(output) and not output.lower().startswith("no paired browsers")


def browse_connection(
    status: dict[str, object] | None = None,
) -> tuple[bool, str]:
    """Devuelve (conectado, id/name del navegador por defecto)."""
    status = browse_status() if status is None else status
    if not browse_extension_connected(status):
        return False, ""
    extension = status.get("extension")
    if isinstance(extension, dict):
        browsers = extension.get("browsers")
        if isinstance(browsers, list):
            for browser in browsers:
                if isinstance(browser, dict) and browser.get("default"):
                    return True, str(browser.get("id") or browser.get("name") or "")
    return True, ""


def browse_extension_hint() -> Path | None:
    return find_browse_extension()


def update_browse_cli(binary: Path, latest: str) -> None:
    """Actualiza el CLI solo si la release de GitHub es más nueva."""
    installed = browse_cli_version(binary)
    if (
        latest
        and installed
        and browse_version_at_least(installed, latest)
        and not REINSTALL
    ):
        ok(f"browse {installed} is up to date (latest: {latest})")
        return
    if not latest and not (UPDATE_MODE or REINSTALL):
        ok(f"browse already installed: {binary} ({installed or 'unknown'})")
        return

    label = f" {installed}" if installed else ""
    log(
        f"Updating browse{label} -> {latest}"
        if latest
        else f"Updating browse{label} (latest release not verified)"
    )
    result = run([str(binary), "update"], check=False)
    current = browse_cli_version(binary)
    if result.returncode != 0:
        warn(
            "browse update failed; keeping "
            f"{current or installed or 'the installed version'}"
        )
    elif latest and current and browse_version_at_least(current, latest):
        ok(f"browse {current} installed (SHA256 verified by browse)")
    elif current:
        ok(f"browse updated: {current}")
    else:
        warn("browse update finished but the version could not be read")


def install_browse() -> Path | None:
    """Instala/actualiza la extensión dev, el CLI y el MCP browse de OpenCode."""
    if not INSTALL_OPENCODE:
        dim("OpenCode Browse skipped (OpenCode not selected).")
        return None

    browser_ok = pkg_installed("ungoogled-chromium")
    log("Checking the latest browse release on GitHub")
    release = browse_latest_release()
    latest = str(release.get("tag") or "") if release else ""
    if release:
        for kind in ("extension", "package"):
            asset = release.get(kind)
            if isinstance(asset, dict) and asset.get("sha256"):
                verbose(
                    f"browse {latest} {asset.get('name')}: "
                    f"sha256 {asset.get('sha256')}"
                )
    extension = ensure_browse_extension()

    binary = browse_binary()
    if not browse_works(binary):
        log("Installing the browse CLI")
        try:
            script = fetch_text(BROWSE_INSTALL_URL, timeout=60)
            run(
                ["bash", "-s", "--", "--no-setup"],
                input_text=script,
                check=False,
            )
        except Exception as exc:  # noqa: BLE001 - report and continue
            warn(f"Could not download the browse installer: {exc}")
        binary = browse_binary()
        if not browse_works(binary):
            warn(
                "browse is not installed; install it with: "
                "curl -fsSL https://opencode.ai/browse/install | bash"
            )
            return extension
        installed = browse_cli_version(binary)
        if (
            installed
            and latest
            and not browse_version_at_least(installed, latest)
        ):
            warn(
                f"browse {installed} was installed, but the latest release "
                f"is {latest}"
            )
        else:
            ok(f"browse {installed or 'CLI'} installed: {binary}")
    else:
        update_browse_cli(binary, latest)

    if not opencode_has_server("browse"):
        register_browse_mcp(binary)
    else:
        ok("browse MCP already registered in OpenCode")

    status = browse_status()
    if browse_extension_connected(status):
        ok("browse extension is connected")
        return extension
    if browse_is_paired(status):
        ok("browse extension is already paired (browser not connected)")
        return extension

    if not browser_ok:
        warn("browse: ungoogled-chromium is not installed; the extension cannot load")
    if extension is None:
        warn("browse: the extension could not be prepared; see the install log")
    return extension


def run_interactive(command: list[object]) -> int:
    """Ejecuta un comando con la terminal del usuario (por ejemplo browse pair)."""
    try:
        result = subprocess.run([str(part) for part in command], check=False)
    except OSError as exc:
        warn(f"Could not run {command[0]}: {exc}")
        return 1
    return result.returncode


def guide_browse_setup(extension: Path) -> None:
    """Guía la carga/pareo manual de la extensión y ejecuta browse pair."""
    status = browse_status()
    if browse_extension_connected(status):
        return
    binary = browse_binary()
    if not browse_works(binary):
        return
    if browse_is_paired(status):
        ok("browse extension is already paired; open the browser to reconnect")
        return

    if not sys.stdin.isatty() or ASSUME_YES:
        warn("browse: manual step pending (load and pair the extension)")
        warn(f"  extension: {extension}")
        warn("  chrome://extensions -> Developer mode -> Load unpacked")
        warn("  ~/.local/bin/browse pair")
        return

    if not confirm("¿Cargar y parear la extensión de OpenCode Browse ahora?", "n"):
        ok("browse: pareo omitido; ejecutá ~/.local/bin/browse pair cuando quieras")
        return

    print()
    print_bold("OpenCode Browse: paso manual")
    print("  En ungoogled-chromium:")
    print("    chrome://extensions -> Developer mode -> Load unpacked")
    print(f"    {extension}")
    print("  La extensión va descomprimida; no necesitás Chrome Web Store para Browse.")
    print(
        "  Si quedó un pareo viejo: "
        '~/.local/bin/browse pair --revoke "Chromium on fedora"'
    )
    print()
    try:
        input("  Presioná Enter cuando la extensión esté cargada... ")
    except EOFError:
        return

    print()
    print("  Ejecutando `browse pair`; el código se muestra abajo.")
    print("  En Chromium: detalles de la extensión -> Opciones -> Pair with a code.")
    print()
    result = run_interactive([str(binary), "pair"])
    if browse_extension_connected(browse_status()):
        ok("browse extension is connected")
        return
    warn(
        "browse: todavía no está conectado. Repetí `~/.local/bin/browse pair` "
        "cuando la extensión esté cargada"
    )
    if result != 0:
        warn(f"  browse pair salió con código {result}")


def version_parts(value: str) -> tuple[int, ...] | None:
    """'v2.4.5-1' -> (2, 4, 5); None si no hay números."""
    value = value.strip().lstrip("vV").split("-", 1)[0]
    parts: list[int] = []
    for part in value.split("."):
        digits = ""
        for char in part:
            if not char.isdigit():
                break
            digits += char
        if not digits:
            return None
        parts.append(int(digits))
    return tuple(parts) if parts else None


def version_at_least(installed: str, latest: str) -> bool:
    current = version_parts(installed)
    candidate = version_parts(latest)
    if current is None or candidate is None:
        return False
    size = max(len(current), len(candidate))
    return current + (0,) * (size - len(current)) >= candidate + (0,) * (
        size - len(candidate)
    )


def rpm_version(package: str) -> str:
    if not have("rpm"):
        return ""
    result = run(
        ["rpm", "-q", "--qf", "%{VERSION}", package],
        check=False,
        capture=True,
    )
    if result.returncode != 0:
        return ""
    output = (result.stdout or "").strip()
    return output.splitlines()[0] if output else ""


def installed_opencode_version() -> str:
    return rpm_version("opencode")


def dnf_latest_version(package: str) -> str:
    """Versión más nueva en los metadatos ya cacheados; no toca la red."""
    if not have("dnf"):
        return ""
    result = run(
        [
            "dnf",
            "-q",
            "--cacheonly",
            "repoquery",
            "--latest-limit",
            "1",
            "--qf",
            "%{version}",
            package,
        ],
        check=False,
        capture=True,
    )
    if result.returncode != 0:
        return ""
    output = (result.stdout or "").strip()
    return output.splitlines()[0] if output else ""


def npm_package_version(directory: Path) -> str:
    try:
        data = json.loads(
            (directory / "package.json").read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        return ""
    if not isinstance(data, dict):
        return ""
    return str(data.get("version") or "")


def fetch_json_quiet(url: str, *, timeout: int = 8) -> object | None:
    """Consulta JSON opcional: sin reintentos ni avisos si no hay red."""
    request = urllib.request.Request(
        url, headers={"User-Agent": f"recomp-guide/{SCRIPT_VERSION}"}
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.load(response)
    except Exception:  # noqa: BLE001 - la comprobación es best-effort
        return None


def npm_latest_version(package: str) -> str:
    data = fetch_json_quiet(f"https://registry.npmjs.org/{package}/latest")
    if not isinstance(data, dict):
        return ""
    return str(data.get("version") or "")


def pypi_latest_version(package: str) -> str:
    data = fetch_json_quiet(f"https://pypi.org/pypi/{package}/json")
    if not isinstance(data, dict):
        return ""
    info = data.get("info")
    if not isinstance(info, dict):
        return ""
    return str(info.get("version") or "")


def installed_command_version(binary: Path, *args: str) -> str:
    if not binary.is_file() or not os.access(binary, os.X_OK):
        return ""
    result = run([str(binary), *args], check=False, capture=True)
    if result.returncode != 0:
        return ""
    output = (result.stdout or result.stderr or "").strip()
    return output.splitlines()[0] if output else ""


def installed_desktop_plus_version() -> str:
    return rpm_version("desktop-plus")


def installed_ungoogled_chromium_version() -> str:
    return rpm_version("ungoogled-chromium")


def installed_jdk_package() -> tuple[str, str]:
    for package in JDK_PACKAGES:
        value = rpm_version(package)
        if value:
            return package, value
    return "", ""


def installed_jdk_version() -> str:
    return installed_jdk_package()[1]


def installed_node24_version() -> str:
    return rpm_version("nodejs24")


def installed_ghidra_version() -> str:
    value = rpm_version("ghidra")
    if value:
        return value
    properties = Path(GHIDRA_DIR) / "Ghidra" / "application.properties"
    try:
        for line in properties.read_text(encoding="utf-8").splitlines():
            if line.startswith("application.version="):
                return line.split("=", 1)[1].strip()
    except OSError:
        pass
    return ""


def installed_openclaw_version() -> str:
    return rpm_version("openclaw")


def installed_mcp_proxy_version() -> str:
    output = installed_command_version(BIN_DIR / "mcp-proxy", "--version")
    return output.split()[-1] if output else ""


def installed_rea_version() -> str:
    package = NPM_GLOBAL / "lib" / "node_modules" / "rea-agents"
    return npm_package_version(package) or installed_command_version(
        NPM_GLOBAL / "bin" / "rea", "--version"
    )


def installed_romdev_version() -> str:
    package = NPM_GLOBAL / "lib" / "node_modules" / "romdevtools"
    return npm_package_version(package)


def github_latest_tag(repo: str) -> str:
    data = fetch_json_quiet(
        f"https://api.github.com/repos/{repo}/releases/latest"
    )
    if not isinstance(data, dict):
        return ""
    return str(data.get("tag_name") or "")


def collect_version_rows(
    *,
    include_github: bool = False,
    include_dnf: bool = True,
) -> list[tuple[str, str, str]]:
    """(componente, versión instalada, última disponible) de lo instalado."""
    rows: list[tuple[str, str, str]] = []

    def add(
        label: str,
        installed: str,
        latest: Callable[[], str],
    ) -> None:
        if installed:
            rows.append((label, installed, latest()))

    if include_dnf:
        add(
            "Desktop Plus",
            installed_desktop_plus_version(),
            lambda: dnf_latest_version("desktop-plus"),
        )
        add(
            "Ungoogled Chromium",
            installed_ungoogled_chromium_version(),
            lambda: dnf_latest_version("ungoogled-chromium"),
        )
        jdk_package, jdk_version = installed_jdk_package()
        if jdk_package:
            add("JDK", jdk_version, lambda: dnf_latest_version(jdk_package))
        add(
            "Node 24",
            installed_node24_version(),
            lambda: dnf_latest_version("nodejs24"),
        )
        add(
            "Ghidra",
            installed_ghidra_version(),
            lambda: dnf_latest_version("ghidra"),
        )
        add(
            "OpenClaw",
            installed_openclaw_version(),
            lambda: dnf_latest_version("openclaw"),
        )

    add(
        "mcp-proxy",
        installed_mcp_proxy_version(),
        lambda: pypi_latest_version("mcp-proxy"),
    )
    add(
        "REA",
        installed_rea_version(),
        lambda: npm_latest_version("rea-agents"),
    )
    add(
        "romdev",
        installed_romdev_version(),
        lambda: npm_latest_version("romdevtools"),
    )

    if include_github:
        add(
            "OpenCode",
            installed_opencode_version(),
            lambda: github_latest_tag(OPENCODE_REPO),
        )
        add(
            "OpenCode Browse",
            browse_cli_version(),
            lambda: github_latest_tag(BROWSE_REPO),
        )
        extension = find_browse_extension()
        if extension:
            latest_extension = browse_latest_extension()
            add(
                "Browse extension",
                browse_extension_version(extension),
                lambda: (
                    str(latest_extension["version"])
                    if latest_extension
                    else ""
                ),
            )
        add(
            "rust-anything",
            installed_rust_anything_version(),
            lambda: github_latest_tag(RUST_ANYTHING_REPO),
        )
        add(
            "Pi",
            installed_pi_version(),
            lambda: github_latest_tag(PI_REPO),
        )
        github_binary = BIN_DIR / "github-mcp-server"
        add(
            "GitHub MCP",
            (
                installed_github_mcp_version(github_binary)
                if github_binary.is_file()
                else ""
            ),
            lambda: github_latest_tag(GITHUB_MCP_REPO),
        )
    return rows


def version_status(label: str, installed: str, latest: str) -> str:
    if not latest:
        return "unknown"
    if label == "REA" and version_at_least(latest, "7.0.0"):
        ghidra = installed_ghidra_version()
        if ghidra and not version_at_least(ghidra, "12.2"):
            return "blocked"
    return (
        "up to date"
        if browse_version_at_least(installed, latest)
        else "update available"
    )


def report_updates() -> None:
    """Muestra versiones instaladas y disponibles sin modificar nada."""
    print_bold("Update check")
    print(
        "  dnf uses cached repository metadata; nothing is refreshed.",
        flush=True,
    )
    print(flush=True)
    rows = collect_version_rows(include_github=True, include_dnf=True)
    if not rows:
        warn("No managed components are installed.")
        return

    print(
        f"  {'Component':<21} {'Installed':<18} {'Latest':<18} Status",
        flush=True,
    )
    print(
        f"  {'-' * 21} {'-' * 18} {'-' * 18} {'-' * 16}",
        flush=True,
    )
    outdated: list[tuple[str, str, str]] = []
    unknown: list[str] = []
    blocked: list[str] = []
    for label, installed, latest in rows:
        status = version_status(label, installed, latest)
        print(
            f"  {label:<21} {installed:<18} "
            f"{(latest or '?'):<18} {status}",
            flush=True,
        )
        if status == "update available":
            outdated.append((label, installed, latest))
        elif status == "unknown":
            unknown.append(label)
        elif status == "blocked":
            blocked.append(label)

    print(flush=True)
    if outdated:
        warn("Updates available:")
        for label, installed, latest in outdated:
            warn(f"  {label}: {installed} -> {latest}")
        print("  Run ./run.py --update to apply them.", flush=True)
    elif blocked:
        ok("No automatic updates available.")
    else:
        ok("Installed components are up to date.")
    if blocked:
        warn("Blocked by a version requirement:")
        if "REA" in blocked:
            warn(
                "  REA requires Ghidra >= 12.2; installed: "
                f"{installed_ghidra_version() or 'unknown'}"
            )
    if unknown:
        warn("Could not check: " + ", ".join(unknown))


def check_outdated_components() -> None:
    """Avisa si un componente quedó atrás respecto de repos, npm o PyPI."""
    rows = collect_version_rows(
        include_github=False,
        include_dnf=not (UPDATE_MODE or REINSTALL),
    )
    outdated = [
        (label, installed, latest)
        for label, installed, latest in rows
        if version_status(label, installed, latest) == "update available"
    ]
    if not outdated:
        return
    if UPDATE_MODE or REINSTALL:
        warn("Some components are still outdated after the update:")
    else:
        warn("Some components are outdated; run ./run.py --update:")
    for label, current, latest in outdated:
        warn(f"  {label}: {current} -> {latest}")


def opencode_latest_release() -> dict[str, str] | None:
    """Última release de OpenCode: URL del RPM y su SHA256 verificable."""
    asset_name = OPENCODE_DESKTOP_ASSETS.get(ARCH)
    if not asset_name:
        warn(f"OpenCode: unsupported architecture {ARCH}; skipping")
        return None

    try:
        data = fetch_json(
            f"https://api.github.com/repos/{OPENCODE_REPO}/releases/latest"
        )
    except Exception as exc:  # noqa: BLE001 - red, rate limit, etc.
        warn(f"Could not resolve the latest OpenCode release: {exc}")
        return None
    if not isinstance(data, dict) or "assets" not in data:
        warn("GitHub did not return OpenCode release assets")
        return None

    assets = [asset for asset in data["assets"] if isinstance(asset, dict)]
    asset = next((item for item in assets if item.get("name") == asset_name), None)
    if not asset or not asset.get("browser_download_url"):
        warn(f"No {asset_name} in the latest OpenCode release")
        return None

    sha256 = ""
    sums = next((item for item in assets if item.get("name") == "SHA256SUMS"), None)
    if sums and sums.get("browser_download_url"):
        try:
            for line in fetch_text(sums["browser_download_url"]).splitlines():
                fields = line.split()
                if len(fields) >= 2 and fields[1].removeprefix("*") == asset_name:
                    sha256 = fields[0].strip().lower()
                    break
        except Exception as exc:  # noqa: BLE001
            warn(f"Could not read OpenCode SHA256SUMS: {exc}")

    if not is_sha256(sha256):
        digest = str(asset.get("digest", ""))
        if digest.lower().startswith("sha256:"):
            sha256 = digest.split(":", 1)[1].strip().lower()
    if not is_sha256(sha256):
        warn(f"No trustworthy SHA256 for {asset_name}; refusing an unverified install")
        return None

    return {
        "tag": str(data.get("tag_name", "")),
        "asset": asset_name,
        "url": str(asset["browser_download_url"]),
        "sha256": sha256,
    }


def opencode_is_running() -> bool:
    if not have("pgrep"):
        return False
    return (
        run(
            ["pgrep", "-u", str(os.getuid()), "opencode"],
            check=False,
            capture=True,
        ).returncode
        == 0
    )


def close_opencode_processes() -> None:
    """Cierra la GUI y los procesos de OpenCode antes de reemplazar el RPM."""
    if not have("pkill") or not have("pgrep"):
        return
    if not opencode_is_running():
        dim("No running OpenCode processes to close")
        return

    run(["pkill", "-u", str(os.getuid()), "opencode"], check=False)
    time.sleep(2)
    if opencode_is_running():
        warn("OpenCode did not exit with SIGTERM; forcing it to close")
        run(["pkill", "-u", str(os.getuid()), "-KILL", "opencode"], check=False)
        time.sleep(1)
    if opencode_is_running():
        warn("OpenCode is still running; close it manually")
    else:
        ok("Closed running OpenCode processes")


def confirm_opencode_update(installed: str, latest: str) -> bool:
    """Actualiza solo; pregunta únicamente si hay que cerrar OpenCode."""
    if not opencode_is_running():
        return True
    if ASSUME_YES:
        return True
    if not sys.stdin.isatty():
        warn(
            f"OpenCode is running and the shell is non-interactive: "
            f"skipping the update to {latest}."
        )
        return False
    try:
        answer = input(
            f"OpenCode está corriendo. ¿Cerrarlo y actualizar {installed} -> "
            f"{latest}? [y/N] "
        ).strip().lower()
    except EOFError:
        answer = ""
    return answer in ("y", "yes", "s", "si", "sí")


def install_opencode_desktop() -> None:
    """Busca la última release, verifica SHA256 y actualiza el RPM si hace falta."""
    log("Checking the latest OpenCode desktop release on GitHub")
    installed = installed_opencode_version()
    release = opencode_latest_release()
    if release is None:
        if installed:
            warn(f"Keeping installed OpenCode {installed}: release not verified")
        else:
            warn("OpenCode desktop was not installed: release not verified")
        return

    tag = release["tag"]
    if installed and not REINSTALL and version_at_least(installed, tag):
        ok(f"OpenCode {installed} is up to date (latest: {tag})")
        return

    if installed:
        if not confirm_opencode_update(installed, tag):
            dim(f"OpenCode update to {tag} skipped")
            return
        log(
            f"Reinstalling OpenCode {installed}"
            if REINSTALL
            else f"Updating OpenCode {installed} -> {tag}"
        )
    else:
        log(f"Installing OpenCode {tag}")

    with tempfile.TemporaryDirectory(prefix="recomp-opencode-") as tmp_name:
        rpm_path = Path(tmp_name) / release["asset"]
        try:
            download(
                release["url"],
                rpm_path,
                timeout=300,
                expected_sha256=release["sha256"],
            )
        except Exception as exc:  # noqa: BLE001
            err(f"OpenCode download failed: {exc}")
            warn("Nothing was installed; keeping the previous version")
            return
        close_opencode_processes()
        run(["dnf", "install", "-y", str(rpm_path)], sudo=True)

    if Path("/opt/OpenCode/ai.opencode").is_file():
        ok(f"OpenCode {tag} installed (SHA256 verified)")
    else:
        warn("dnf finished but /opt/OpenCode/ai.opencode is missing")


def installed_pi_version() -> str:
    binary = PI_DIR / "pi"
    if not binary.is_file():
        return ""
    result = run([str(binary), "--version"], check=False, capture=True)
    output = (result.stdout or result.stderr or "").strip()
    if not output:
        return ""
    return output.splitlines()[0].split()[-1]


def pi_latest_release() -> dict[str, str] | None:
    """Última release de Pi: tarball Linux y su SHA256 verificable."""
    asset_name = PI_ASSETS.get(ARCH)
    if not asset_name:
        warn(f"Pi: unsupported architecture {ARCH}; skipping")
        return None

    try:
        data = fetch_json(f"https://api.github.com/repos/{PI_REPO}/releases/latest")
    except Exception as exc:  # noqa: BLE001 - red, rate limit, etc.
        warn(f"Could not resolve the latest Pi release: {exc}")
        return None
    if not isinstance(data, dict) or "assets" not in data:
        warn("GitHub did not return Pi release assets")
        return None

    assets = [asset for asset in data["assets"] if isinstance(asset, dict)]
    asset = next((item for item in assets if item.get("name") == asset_name), None)
    if not asset or not asset.get("browser_download_url"):
        warn(f"No {asset_name} in the latest Pi release")
        return None

    sha256 = ""
    sums = next((item for item in assets if item.get("name") == "SHA256SUMS"), None)
    if sums and sums.get("browser_download_url"):
        try:
            for line in fetch_text(sums["browser_download_url"]).splitlines():
                fields = line.split()
                if len(fields) >= 2 and fields[1].removeprefix("*") == asset_name:
                    sha256 = fields[0].strip().lower()
                    break
        except Exception as exc:  # noqa: BLE001
            warn(f"Could not read Pi SHA256SUMS: {exc}")
    if not is_sha256(sha256):
        digest = str(asset.get("digest", ""))
        if digest.lower().startswith("sha256:"):
            sha256 = digest.split(":", 1)[1].strip().lower()
    if not is_sha256(sha256):
        warn(f"No trustworthy SHA256 for {asset_name}; refusing an unverified install")
        return None

    return {
        "tag": str(data.get("tag_name", "")),
        "asset": asset_name,
        "url": str(asset["browser_download_url"]),
        "sha256": sha256,
    }


def pi_is_running() -> bool:
    if not have("pgrep"):
        return False
    return (
        run(
            ["pgrep", "-u", str(os.getuid()), "-x", "pi"],
            check=False,
            capture=True,
        ).returncode
        == 0
    )


def stop_pi_processes() -> None:
    if pi_is_running() and have("pkill"):
        run(["pkill", "-u", str(os.getuid()), "-x", "pi"], check=False)


def confirm_pi_update(installed: str, latest: str) -> bool:
    if not pi_is_running():
        return True
    if ASSUME_YES:
        return True
    if not sys.stdin.isatty():
        warn(
            f"Pi is running and the shell is non-interactive: "
            f"skipping the update to {latest}."
        )
        return False
    try:
        answer = input(
            f"Pi está corriendo. ¿Cerrarlo y actualizar {installed} -> {latest}? [y/N] "
        ).strip().lower()
    except EOFError:
        answer = ""
    return answer in ("y", "yes", "s", "si", "sí")


def install_pi() -> None:
    """Busca la última release de Pi, verifica SHA256 e instala el binario."""
    if not INSTALL_PI:
        dim("Pi skipped (optional; use --with-pi or select it in the menu).")
        return

    log("Checking the latest Pi release on GitHub")
    installed = installed_pi_version()
    release = pi_latest_release()
    if release is None:
        if installed:
            warn(f"Keeping installed Pi {installed}: release not verified")
        else:
            warn("Pi was not installed: release not verified")
        return

    tag = release["tag"]
    if installed and not REINSTALL and version_at_least(installed, tag):
        ok(f"Pi {installed} is up to date (latest: {tag})")
        return
    if installed:
        if not confirm_pi_update(installed, tag):
            dim(f"Pi update to {tag} skipped")
            return
        log(
            f"Reinstalling Pi {installed}"
            if REINSTALL
            else f"Updating Pi {installed} -> {tag}"
        )
    else:
        log(f"Installing Pi {tag}")

    with tempfile.TemporaryDirectory(prefix="recomp-pi-") as tmp_name:
        tmp = Path(tmp_name)
        tarball = tmp / release["asset"]
        try:
            download(
                release["url"],
                tarball,
                timeout=300,
                expected_sha256=release["sha256"],
            )
        except Exception as exc:  # noqa: BLE001
            err(f"Pi download failed: {exc}")
            warn("Nothing was installed; keeping the previous version")
            return

        extract_dir = tmp / "extract"
        try:
            with tarfile.open(tarball, "r:gz") as archive:
                try:
                    archive.extractall(extract_dir, filter="data")
                except TypeError:  # Python < 3.12
                    archive.extractall(extract_dir)
        except (OSError, tarfile.TarError) as exc:
            warn(f"Could not extract Pi: {exc}")
            return

        source = extract_dir / "pi"
        binary = source / "pi"
        if not binary.is_file():
            warn("Pi tarball has no `pi/pi` executable; nothing was installed")
            return

        stop_pi_processes()
        staging = PI_DIR.parent / "pi.new"
        remove_tree(staging)
        try:
            PI_DIR.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(source, staging)
            remove_tree(PI_DIR)
            staging.rename(PI_DIR)
            BIN_DIR.mkdir(parents=True, exist_ok=True)
            remove_file(BIN_DIR / "pi")
            (BIN_DIR / "pi").symlink_to(PI_DIR / "pi")
        except OSError as exc:
            warn(f"Could not install Pi: {exc}")
            return

    ok(f"Pi {tag} installed (SHA256 verified)")


def write_pi_mcp_config() -> None:
    """Conecta Pi con los mismos servidores MCP que OpenCode."""
    if not INSTALL_PI:
        return
    agent_dir = PI_CONFIG_DIR / "agent"
    agent_dir.mkdir(parents=True, exist_ok=True)
    servers: dict[str, dict[str, str]] = {
        "rea": {
            "url": MCP_REA_URL,
            "description": "Reverse engineering of native binaries with Ghidra.",
        },
        "romdev": {
            "url": MCP_ROMDEV_URL,
            "description": "ROM analysis, emulation and static recompilation.",
        },
    }
    github_launcher = BIN_DIR / "recomp-start-github"
    if INSTALL_GITHUB and github_launcher.is_file():
        servers["github"] = {
            "command": str(github_launcher),
            "args": [],
            "description": "Read-only GitHub code, issues and pull requests.",
        }
    path = agent_dir / "mcp.json"
    atomic_write_json(
        path,
        {"$schema": "https://pi.dev/schemas/mcp.schema.json", "mcpServers": servers},
    )
    ok(f"Pi MCP config: {path}")


def write_openclaw_mcp_config() -> None:
    """Registra los mismos MCP en la config de OpenClaw sin borrar la del usuario."""
    if not INSTALL_OPENCLAW:
        return
    if not have("openclaw"):
        warn("openclaw is not installed; skipping its MCP config")
        return

    log("Configuring MCP servers in OpenClaw")
    settings: tuple[tuple[str, str], ...] = (
        ("mcp.servers.rea.url", MCP_REA_URL),
        ("mcp.servers.rea.transport", "streamable-http"),
        ("mcp.servers.romdev.url", MCP_ROMDEV_URL),
        ("mcp.servers.romdev.transport", "streamable-http"),
    )
    github_launcher = BIN_DIR / "recomp-start-github"
    if INSTALL_GITHUB and github_launcher.is_file():
        settings += (
            ("mcp.servers.github.command", str(github_launcher)),
            ("mcp.servers.github.args", "[]"),
        )

    # `openclaw config set` arranca Node cada vez (~1.5 s por llamada). Si los
    # valores ya están, no lo invocamos: en una segunda corrida no cuesta nada.
    config_path = HOME / ".openclaw" / "openclaw.json"
    try:
        data = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}

    def current_value(dotted: str) -> object:
        value: object = data
        for part in dotted.split("."):
            if not isinstance(value, dict) or part not in value:
                return None
            value = value[part]
        return value

    pending: list[tuple[str, str]] = []
    for key, value in settings:
        existing = current_value(key)
        if key.endswith(".args"):
            try:
                expected: object = json.loads(value)
            except ValueError:
                expected = value
            if existing == expected:
                continue
        elif str(existing) == value:
            continue
        pending.append((key, value))

    if not pending:
        ok("OpenClaw MCP config already up to date")
        return

    failed = False
    for key, value in pending:
        result = run(
            ["openclaw", "config", "set", key, value],
            check=False,
            capture=True,
        )
        if result.returncode != 0:
            warn(f"Could not set {key} in OpenClaw config")
            failed = True
    if not failed:
        ok("OpenClaw MCP config: ~/.openclaw/openclaw.json (restart the gateway)")
    else:
        warn("Some OpenClaw MCP entries could not be written")


def installed_antigravity_version() -> str:
    """Devuelve la versión instalada de Antigravity si existe."""
    marker = ANTIGRAVITY_DIR / ".recomp-version"
    if marker.is_file():
        return marker.read_text(encoding="utf-8").strip()
    return ""


def write_antigravity_mcp_config() -> None:
    """Escribe ~/.gemini/antigravity/mcp_config.json con rea, romdev y github."""
    if not (
        INSTALL_ANTIGRAVITY
        or ANTIGRAVITY_DIR.is_dir()
        or (BIN_DIR / "antigravity").is_file()
        or have("antigravity")
        or ANTIGRAVITY_MCP_CONFIG.parent.is_dir()
    ):
        return

    data: dict[str, object] = {}
    if ANTIGRAVITY_MCP_CONFIG.is_file():
        try:
            loaded = json.loads(ANTIGRAVITY_MCP_CONFIG.read_text(encoding="utf-8"))
            if not isinstance(loaded, dict):
                raise ValueError("the root is not a JSON object")
            data = loaded
        except Exception as exc:  # noqa: BLE001
            backup = ANTIGRAVITY_MCP_CONFIG.with_name(
                ANTIGRAVITY_MCP_CONFIG.name + ".bak"
            )
            shutil.copy2(ANTIGRAVITY_MCP_CONFIG, backup)
            warn(f"invalid Antigravity MCP JSON, backup written to {backup} ({exc})")
            data = {}

    servers = data.get("mcpServers")
    if not isinstance(servers, dict):
        servers = {}
        data["mcpServers"] = servers

    servers["rea"] = {"serverUrl": MCP_REA_URL}
    servers["romdev"] = {"serverUrl": MCP_ROMDEV_URL}

    github_launcher = BIN_DIR / "recomp-start-github"
    if GITHUB_ACTION in ("install", "update"):
        if github_launcher.is_file() and bool(secret_lookup()):
            servers["github"] = {
                "command": str(github_launcher),
                "args": [],
            }
        else:
            warn("Falta el lanzador o token de GitHub MCP; no se registra en Antigravity.")
    elif GITHUB_ACTION == "uninstall":
        servers.pop("github", None)

    atomic_write_json(ANTIGRAVITY_MCP_CONFIG, data)
    ok(f"Configuración MCP de Antigravity: {ANTIGRAVITY_MCP_CONFIG}")


def confirm_antigravity_nonfree() -> bool:
    """Pide doble confirmación antes de descargar e instalar software nonfree."""
    installed = installed_antigravity_version()
    if installed == ANTIGRAVITY_VERSION and not REINSTALL and (BIN_DIR / "antigravity").is_file():
        return True
    if not confirm(
        "Antigravity es software privativo (nonfree) de Google. ¿Querés descargarlo e instalarlo?",
        default="n",
    ):
        dim("Instalación de Antigravity cancelada (confirmación nonfree rechazada).")
        return False
    if not confirm(
        "¿Estás seguro de que querés descargar e instalar software nonfree (Antigravity)?",
        default="n",
    ):
        dim("Instalación de Antigravity cancelada (segunda confirmación nonfree rechazada).")
        return False
    return True


def install_antigravity() -> None:
    """Descarga e instala Antigravity (nonfree)."""
    if not INSTALL_ANTIGRAVITY:
        dim("Antigravity omitido (opcional; usá --with-antigravity o seleccionalo en el menú).")
        return

    if ARCH != "x86_64":
        warn(f"El tarball de Antigravity solo está disponible para x86_64 (detectado: {ARCH})")
        return

    installed = installed_antigravity_version()
    if installed == ANTIGRAVITY_VERSION and not REINSTALL and (BIN_DIR / "antigravity").is_file():
        ok(f"Antigravity {installed} ya está actualizado")
        return

    log(f"Instalando Antigravity {ANTIGRAVITY_VERSION}")
    with tempfile.TemporaryDirectory(prefix="recomp-antigravity-") as tmp_name:
        tmp = Path(tmp_name)
        tarball = tmp / "Antigravity.tar.gz"
        try:
            download(ANTIGRAVITY_URL, tarball, timeout=600)
        except Exception as exc:  # noqa: BLE001
            err(f"Falló la descarga de Antigravity: {exc}")
            warn("No se instaló nada; se mantiene la versión anterior")
            return

        extract_dir = tmp / "extract"
        try:
            with tarfile.open(tarball, "r:gz") as archive:
                try:
                    archive.extractall(extract_dir, filter="data")
                except TypeError:  # Python < 3.12
                    archive.extractall(extract_dir)
        except (OSError, tarfile.TarError) as exc:
            warn(f"No se pudo extraer Antigravity: {exc}")
            return

        entries = list(extract_dir.iterdir())
        source = entries[0] if len(entries) == 1 and entries[0].is_dir() else extract_dir
        binary = source / "antigravity"
        if not binary.is_file():
            binary = source / "bin" / "antigravity"
        if not binary.is_file():
            warn("El tarball de Antigravity no tiene ejecutable `antigravity`; no se instaló nada")
            return

        kill_component_processes(("antigravity",))
        staging = ANTIGRAVITY_DIR.parent / "antigravity.new"
        remove_tree(staging)
        try:
            ANTIGRAVITY_DIR.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(source, staging)
            (staging / ".recomp-version").write_text(
                ANTIGRAVITY_VERSION + "\n", encoding="utf-8"
            )
            remove_tree(ANTIGRAVITY_DIR)
            staging.rename(ANTIGRAVITY_DIR)
            BIN_DIR.mkdir(parents=True, exist_ok=True)
            remove_file(BIN_DIR / "antigravity")
            rel_bin = binary.relative_to(source)
            (BIN_DIR / "antigravity").symlink_to(ANTIGRAVITY_DIR / rel_bin)
            DESKTOP_APPLICATIONS_DIR.mkdir(parents=True, exist_ok=True)
            desktop_entry = (
                "[Desktop Entry]\n"
                "Type=Application\n"
                "Name=Antigravity\n"
                f"Exec={BIN_DIR / 'antigravity'} %U\n"
                "Terminal=false\n"
                "Categories=Development;IDE;\n"
            )
            desktop_file = DESKTOP_APPLICATIONS_DIR / "antigravity.desktop"
            write_file(desktop_file, desktop_entry)
            desktop_dir = HOME / "Desktop"
            if desktop_dir.is_dir():
                user_desktop_file = desktop_dir / "antigravity.desktop"
                write_file(user_desktop_file, desktop_entry)
                user_desktop_file.chmod(0o755)
        except OSError as exc:
            warn(f"Could not install Antigravity: {exc}")
            return

    ok(f"Antigravity {ANTIGRAVITY_VERSION} installed")


def install_openclaw() -> None:
    """Instala OpenClaw desde los repositorios de Fedora (paquete `openclaw`)."""
    if not INSTALL_OPENCLAW:
        dim("OpenClaw skipped (optional; use --with-openclaw or select it in the menu).")
        return

    log("Installing OpenClaw from Fedora repositories")
    if have("openclaw"):
        ok("OpenClaw already installed")
        if UPDATE_MODE or REINSTALL:
            dnf_upgrade(["openclaw"])
        return
    if not pkg_available("openclaw"):
        warn("OpenClaw is not available in the enabled Fedora repositories")
        return
    run(
        ["dnf", "install", "-y", "--setopt=install_weak_deps=False", "openclaw"],
        sudo=True,
    )
    if have("openclaw"):
        ok("OpenClaw installed")
    else:
        warn("dnf finished but `openclaw` is not in PATH")


def activate_openclaw_control_ui() -> None:
    """Activa el gateway local y deja la Control UI escuchando en :18789."""
    if not INSTALL_OPENCLAW:
        return
    if not have("openclaw"):
        warn("openclaw is not installed; skipping its Control UI")
        return

    with progress("Control UI de OpenClaw", verb="Preparando", done="lista"):
        status = run(
            ["openclaw", "gateway", "status"],
            check=False,
            capture=True,
        )
        output = ((status.stdout or "") + (status.stderr or "")).strip()
        if "Runtime: running" in output and "Connectivity probe: ok" in output:
            ok("OpenClaw Control UI already running: http://127.0.0.1:18789/")
            return
        configured = run(
            ["openclaw", "config", "set", "gateway.mode", "local"],
            check=False,
            capture=True,
        )
        if configured.returncode != 0:
            warn("Could not set gateway.mode=local in OpenClaw config")
            return
        installed = run(
            ["openclaw", "gateway", "install"],
            check=False,
            capture=True,
        )
        started = run(
            ["openclaw", "gateway", "start"],
            check=False,
            capture=True,
        )
        if installed.returncode != 0 or started.returncode != 0:
            warn("Could not install/start the OpenClaw gateway service")
            return
        # El gateway tarda en abrir :18789 después de `start` (más de 10 s en
        # una instalación nueva). Consultamos el estado hasta 45 s antes de
        # darlo por fallido: un arranque lento no es un error.
        output = ""
        deadline = time.monotonic() + 45
        while True:
            status = run(
                ["openclaw", "gateway", "status"],
                check=False,
                capture=True,
            )
            output = ((status.stdout or "") + (status.stderr or "")).strip()
            if "Runtime: running" in output and "Connectivity probe: ok" in output:
                ok("OpenClaw Control UI: http://127.0.0.1:18789/")
                return
            if time.monotonic() >= deadline:
                break
            time.sleep(2)
        warn("OpenClaw gateway did not pass its readiness check")
        for line in output.splitlines()[-6:]:
            warn(f"  {line}")


def install_workstation() -> None:
    global GHIDRA_DIR

    with progress("paquetes base"):
        log("Checking base packages")
        base_packages = [
            "dnf-plugins-core",
            "git",
            "curl",
            "tar",
            "unzip",
            "procps-ng",
            "python3",
            "uv",
            "xdg-utils",
            "xdg-user-dirs",
            "libsecret",
            "gnome-keyring",
            "zenity",
            "pinentry-gnome3",
        ]
        # Solo resolvemos un proveedor GL si falta: en una segunda corrida no
        # consultamos repositorios ni descargamos metadatos.
        if not (pkg_installed("mesa-libEGL") or pkg_installed("libglvnd-egl")):
            egl_package = first_available_package("mesa-libEGL", "libglvnd-egl")
            if egl_package:
                base_packages.append(egl_package)
            else:
                warn("No EGL provider found; OpenCode may not render correctly")
        if not (pkg_installed("mesa-libGLES") or pkg_installed("libglvnd-gles")):
            gles_package = first_available_package("mesa-libGLES", "libglvnd-gles")
            if gles_package:
                base_packages.append(gles_package)
            else:
                warn("No GLES provider found; OpenCode may not render correctly")
        if have("node") and have("npm"):
            dim("Node.js and npm are already installed; skipping dnf Node packages")
        elif pkg_installed("nodejs22") and pkg_installed("nodejs22-npm"):
            dim("nodejs22 is already installed; skipping dnf Node packages")
        elif pkg_available("nodejs22") and pkg_available("nodejs22-npm"):
            # En Fedora reciente el metapaquete `nodejs` puede chocar con
            # nodejs22-bin, que ya provee los symlinks node/npm sin versión.
            base_packages.extend(["nodejs22", "nodejs22-npm"])
        else:
            base_packages.extend(["nodejs", "npm"])

        # Por defecto solo instalamos lo que falta; --update/--reinstall sí
        # refrescan metadatos y actualizan. Una segunda corrida no toca dnf.
        force = UPDATE_MODE or REINSTALL
        candidates = (
            base_packages
            if force
            else [package for package in base_packages if not pkg_installed(package)]
        )
        if not candidates:
            dim("Base packages already installed; skipping dnf")
        else:
            if force:
                log("Refreshing Fedora metadata")
                run(
                    ["dnf", "check-update", "--refresh", "-y"],
                    sudo=True,
                    check=False,
                )
            # Un paquete renombrado o ausente en la release de turno no debe
            # abortar toda la instalación: se omite con un aviso y se sigue.
            available: list[str] = []
            unavailable: list[str] = []
            for package in candidates:
                (available if pkg_available(package) else unavailable).append(package)
            if unavailable:
                warn(
                    "Not available in this Fedora release, skipping: "
                    + ", ".join(unavailable)
                )
            if available:
                run(
                    [
                        "dnf",
                        "install",
                        "-y",
                        "--setopt=install_weak_deps=False",
                        *available,
                    ],
                    sudo=True,
                )
                if force:
                    dnf_upgrade(available)

        # Si zenity/pinentry se acaban de instalar, desde acá sudo ya usa el diálogo.
        configure_sudo_gui()

    with progress("Desktop Plus", version=installed_desktop_plus_version):
        ensure_lxqt_xdg_open()
        install_desktop_plus()
    with progress(
        "Ungoogled Chromium",
        version=installed_ungoogled_chromium_version,
    ):
        configure_browser()
    if INSTALL_OPENCLAW:
        with progress("OpenClaw", version=installed_openclaw_version):
            install_openclaw()
    else:
        dim("OpenClaw skipped (optional; use --with-openclaw or select it in the menu).")

    if INSTALL_ANTIGRAVITY:
        if confirm_antigravity_nonfree():
            with progress("Antigravity", version=installed_antigravity_version):
                install_antigravity()
    else:
        dim("Antigravity skipped (optional; use --with-antigravity or select it in the menu).")
    if INSTALL_PI:
        with progress("Pi", version=installed_pi_version):
            install_pi()
    else:
        dim("Pi skipped (optional; use --with-pi or select it in the menu).")

    with progress("JDK", version=installed_jdk_version):
        if have("javac") and not (UPDATE_MODE or REINSTALL):
            ok("JDK already installed; skipping")
        else:
            log("Selecting a JDK")
            java_pkg = ""
            for candidate in (
                "java-25-openjdk-devel",
                "java-21-openjdk-devel",
                "java-latest-openjdk-devel",
            ):
                if pkg_available(candidate):
                    java_pkg = candidate
                    break
            if java_pkg:
                run(
                    [
                        "dnf",
                        "install",
                        "-y",
                        "--setopt=install_weak_deps=False",
                        java_pkg,
                    ],
                    sudo=True,
                )
                ok(f"JDK installed: {java_pkg}")
                if UPDATE_MODE or REINSTALL:
                    dnf_upgrade([java_pkg])
            else:
                warn("No JDK package found. Ghidra needs Java 21+.")

    with progress("Node 24", version=installed_node24_version):
        if (
            pkg_installed("nodejs24")
            and node_ok("/usr/bin/node-24")
            and not (UPDATE_MODE or REINSTALL)
        ):
            ok("Node 24 already installed; skipping")
        else:
            log("Installing Node.js 24 packages when available")
            if pkg_available("nodejs24"):
                run(
                    [
                        "dnf",
                        "install",
                        "-y",
                        "--setopt=install_weak_deps=False",
                        "nodejs24",
                        "nodejs24-npm",
                    ],
                    sudo=True,
                )
                if UPDATE_MODE or REINSTALL:
                    dnf_upgrade(["nodejs24", "nodejs24-npm"])
            else:
                warn(
                    "nodejs24 is not available in this Fedora release; "
                    "romdevtools needs Node 24."
                )

    with progress("Ghidra", version=installed_ghidra_version):
        log(f"Installing Ghidra from COPR {GHIDRA_COPR}")
        if pkg_installed("ghidra"):
            ok("Ghidra is already installed")
            if UPDATE_MODE or REINSTALL:
                if not pkg_available("ghidra"):
                    run(
                        ["dnf", "copr", "enable", "-y", GHIDRA_COPR],
                        sudo=True,
                        check=False,
                    )
                dnf_upgrade(["ghidra"])
        elif (
            Path("/usr/lib64/ghidra/support/analyzeHeadless").is_file()
            or have("ghidra-analyzeHeadless")
        ):
            ok("Ghidra is already installed")
        else:
            enabled = run(
                ["dnf", "copr", "enable", "-y", GHIDRA_COPR],
                sudo=True,
                check=False,
            )
            installed = False
            if enabled.returncode == 0:
                installed = (
                    run(
                        ["dnf", "install", "-y", "ghidra"],
                        sudo=True,
                        check=False,
                    ).returncode
                    == 0
                )
            if installed:
                ok("Ghidra installed from COPR")
            else:
                warn(
                    f"Could not install Ghidra from COPR {GHIDRA_COPR}; "
                    "install it manually and re-run"
                )

        if Path("/usr/lib64/ghidra/support/analyzeHeadless").is_file():
            GHIDRA_DIR = "/usr/lib64/ghidra"
        elif Path("/usr/local/bin/ghidra-analyzeHeadless").is_file():
            GHIDRA_DIR = "/opt/ghidra"
        elif Path("/opt/ghidra/support/analyzeHeadless").is_file():
            GHIDRA_DIR = "/opt/ghidra"
        else:
            GHIDRA_DIR = "/usr/lib64/ghidra"
            warn(f"Could not verify the Ghidra path; assuming {GHIDRA_DIR}")
        ok(f"Ghidra directory: {GHIDRA_DIR}")

    if INSTALL_OPENCODE:
        with progress("OpenCode", version=installed_opencode_version):
            install_opencode_desktop()
            if WITH_CLI:
                log("Installing the OpenCode terminal CLI")
                if (
                    have("opencode")
                    or Path("~/.opencode/bin/opencode").expanduser().is_file()
                ):
                    ok("OpenCode CLI is already installed")
                else:
                    request = urllib.request.Request(
                        OPENCODE_CLI_INSTALL,
                        headers={"User-Agent": f"recomp-guide/{SCRIPT_VERSION}"},
                    )
                    with urllib.request.urlopen(request, timeout=60) as response:
                        script = response.read().decode("utf-8", "replace")
                    run(["bash"], input_text=script)
                    ok("OpenCode CLI installed")
        with progress("OpenCode Browse", version=browse_cli_version):
            install_browse()
    else:
        dim("OpenCode Desktop skipped (--no-opencode or deselected).")
    ensure_path_line()

    with progress("mcp-proxy", version=installed_mcp_proxy_version):
        install_mcp_proxy()

    if INSTALL_RUST_ANYTHING:
        with progress(
            "rust-anything",
            version=installed_rust_anything_version,
        ):
            install_rust_anything()
    else:
        dim("rust-anything skipped (--no-rust-anything or deselected).")

    rea_bin = NPM_GLOBAL / "bin" / "rea"
    rea_package = NPM_GLOBAL / "lib" / "node_modules" / "rea-agents"
    with progress("REA", version=installed_rea_version):
        rea_current = installed_rea_version()
        rea_present = rea_bin.is_file() and rea_package.is_dir()
        rea_latest = (
            npm_latest_version("rea-agents")
            if UPDATE_MODE or REINSTALL or not rea_present
            else ""
        )
        ghidra_current = installed_ghidra_version()
        rea_needs_newer_ghidra = (
            bool(rea_latest)
            and version_at_least(rea_latest, "7.0.0")
            and bool(ghidra_current)
            and not version_at_least(ghidra_current, "12.2")
        )
        rea_up_to_date = (
            rea_present
            and rea_current
            and rea_latest
            and version_at_least(rea_current, rea_latest)
        )
        if rea_present and (
            rea_needs_newer_ghidra
            or (
                not REINSTALL
                and (not UPDATE_MODE or rea_up_to_date or not rea_latest)
            )
        ):
            if rea_needs_newer_ghidra:
                warn(
                    f"REA {rea_latest} requires Ghidra >= 12.2; "
                    f"keeping {rea_current} with Ghidra {ghidra_current}"
                )
            elif UPDATE_MODE and rea_latest and rea_current:
                ok(f"REA {rea_current} is up to date (latest: {rea_latest})")
            else:
                ok("REA already installed; skipping npm")
        else:
            log("Installing REA")
            if rea_needs_newer_ghidra:
                warn(
                    f"REA {rea_latest} requires Ghidra >= 12.2; "
                    "installing 6.7.0"
                )
            run(["npm", "config", "set", "prefix", str(NPM_GLOBAL)], check=False)
            install_rea = (
                "rea-agents@6.7.0"
                if rea_needs_newer_ghidra
                else "rea-agents"
            )
            if (
                run(
                    ["npm", "install", "--global", install_rea],
                    check=False,
                ).returncode
                != 0
            ):
                warn(
                    "npm install rea-agents failed; keeping the existing installation"
                )

    if rea_bin.is_file() and INSTALL_OPENCODE:
        with progress("REA skill"):
            log("Installing the REA agent skill")
            if (
                run(
                    [str(rea_bin), "setup", "--yes", "--skill-client", "opencode"],
                    check=False,
                ).returncode
                != 0
            ):
                warn(
                    "Could not install the REA skill; run: "
                    "rea setup --yes --skill-client opencode"
                )
    elif not INSTALL_OPENCODE:
        dim("REA skill for OpenCode skipped (OpenCode not selected).")

    if rea_bin.is_file():
        with progress("REA Antigravity MCP"):
            log("Configuring REA MCP and skill for Antigravity")
            if (
                run(
                    [str(rea_bin), "setup", "--client", "antigravity", "--yes"],
                    check=False,
                ).returncode
                != 0
            ):
                warn(
                    "Could not configure REA for Antigravity; run: "
                    "rea setup --client antigravity --yes"
                )

    with progress("romdev", version=installed_romdev_version):
        log("Installing romdevtools")
        romdev_package = NPM_GLOBAL / "lib" / "node_modules" / "romdevtools"
        romdev_installed = installed_romdev_version()
        romdev_latest = (
            npm_latest_version("romdevtools")
            if UPDATE_MODE or REINSTALL
            else ""
        )
        romdev_current = (
            romdev_package.is_dir()
            and romdev_installed
            and romdev_latest
            and version_at_least(romdev_installed, romdev_latest)
        )
        skip_npm = (
            romdev_package.is_dir()
            and not REINSTALL
            and (not UPDATE_MODE or romdev_current or not romdev_latest)
        )
        if skip_npm:
            if UPDATE_MODE and romdev_latest and romdev_installed:
                ok(
                    f"romdevtools {romdev_installed} is up to date "
                    f"(latest: {romdev_latest})"
                )
            else:
                ok("romdevtools already installed; skipping npm")
        node24 = ""
        if have("npm-24"):
            node24 = "/usr/bin/node-24"
            if not node_ok(node24):
                # Just after dnf installs nodejs24, ldconfig may still resolve an
                # older libuv (undefined symbol uv_tcp_keepalive_ex).
                run(["ldconfig"], sudo=True, check=False)
            if not node_ok(node24):
                warn(f"{node24} is broken; trying to upgrade Node 24 and libuv")
                run(
                    [
                        "dnf",
                        "upgrade",
                        "-y",
                        "nodejs24",
                        "nodejs24-libs",
                        "libuv",
                    ],
                    sudo=True,
                    check=False,
                )
            if not node_ok(node24):
                warn("node-24 is still broken; romdevtools cannot be installed")
                node24 = ""
            else:
                npm_allow_scripts("npm-24")
                run(
                    ["npm-24", "config", "set", "prefix", str(NPM_GLOBAL)],
                    check=False,
                )
                if not skip_npm and (
                    run(
                        ["npm-24", "install", "--global", "romdevtools"],
                        check=False,
                    ).returncode
                    != 0
                ):
                    warn(
                        "npm install romdevtools failed; keeping the existing installation"
                    )
        elif have("node") and node_major("node") >= 24:
            npm_allow_scripts("npm")
            run(["npm", "config", "set", "prefix", str(NPM_GLOBAL)], check=False)
            if not skip_npm and (
                run(
                    ["npm", "install", "--global", "romdevtools"], check=False
                ).returncode
                != 0
            ):
                warn("npm install romdevtools failed; keeping the existing installation")
            node24 = shutil.which("node") or ""
        else:
            warn("Node 24 is required for romdevtools and was not found.")

        server_js = (
            NPM_GLOBAL
            / "lib"
            / "node_modules"
            / "romdevtools"
            / "src"
            / "mcp"
            / "server.js"
        )
        if node24 and server_js.is_file():
            write_romdev_server(node24)
            ok(f"romdev-server launcher created with {node24}")
        else:
            warn("romdev-server launcher not created: romdevtools is missing")

    setup_github_mcp()

    with progress("configuración y verificación", verb="Preparando", done="lista"):
        if INSTALL_OPENCODE:
            log("Writing OpenCode configuration")
            merge_opencode_config(OPENCODE_CONFIG)
            ok(f"OpenCode config: {OPENCODE_CONFIG}")
        else:
            dim("OpenCode configuration skipped (OpenCode not selected).")

        write_pi_mcp_config()
        write_openclaw_mcp_config()
        write_antigravity_mcp_config()
        activate_openclaw_control_ui()

        log("Writing launchers")
        write_service_launchers()
        ok("Launchers: recomp-start-mcp, recomp-start-romdev, recomp-doctor")

        write_doctor()
        ensure_chromium_wayland_fix()

        if INSTALL_SERVICES:
            write_service_units()

        log("Running rea doctor (informational)")
        if rea_bin.is_file():
            env = dict(os.environ)
            env["GHIDRA_INSTALL_DIR"] = GHIDRA_DIR
            if (
                run(
                    [str(rea_bin), "doctor", "--provider", "ghidra"],
                    check=False,
                    env=env,
                ).returncode
                != 0
            ):
                warn("rea doctor reported a problem")

        verify_mcp_stack()

    check_outdated_components()

    if INSTALL_OPENCODE:
        browse_extension = find_browse_extension()
        if browse_extension:
            guide_browse_setup(browse_extension)


def node_major(binary: str) -> int:
    try:
        result = subprocess.run(
            [binary, "-p", "process.versions.node.split('.')[0]"],
            capture_output=True,
            text=True,
            check=False,
        )
        return int(result.stdout.strip())
    except (OSError, ValueError):
        return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="./run.py",
        description=(
            "Installs OpenCode Desktop, Pi, OpenClaw, Desktop Plus and the "
            "Ghidra/REA, romdev and GitHub MCP servers on Fedora Workstation."
        ),
        epilog=f"Repository: {REPO_URL}",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "command",
        nargs="?",
        default="install",
        choices=("install", "update", "reinstall", "check", "uninstall"),
        help=(
            "what to do: install (default), update, reinstall, check or uninstall"
        ),
    )
    parser.add_argument(
        "target",
        nargs="?",
        default=None,
        help=(
            "component for the uninstall command (omit for everything)"
        ),
    )
    parser.add_argument(
        "-y", "--yes", action="store_true", help="skip confirmations"
    )
    parser.add_argument(
        "--confirm",
        action="store_true",
        help="ask before installing (default: no prompt)",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="print the plan and exit"
    )
    parser.add_argument(
        "--check",
        "-check",
        action="store_true",
        help="check for updates without installing or changing anything",
    )
    parser.add_argument(
        "--update",
        "-update",
        action="store_true",
        help="update all managed components without the interactive app menu",
    )
    parser.add_argument(
        "--reinstall",
        "-reinstall",
        action="store_true",
        help="reinstall/overwrite every managed component even if it is current",
    )
    parser.add_argument(
        "-v",
        "-verbose",
        "--verbose",
        action="store_true",
        help="show the full installer output (default: quiet; everything goes to the log)",
    )
    parser.add_argument(
        "--uninstall-all",
        action="store_true",
        help="remove every component installed by this script",
    )
    parser.add_argument(
        "--uninstall",
        metavar="COMPONENT",
        choices=(*UNINSTALL_COMPONENTS, "romdevtools"),
        help=(
            "remove one component: "
            + ", ".join((*UNINSTALL_COMPONENTS, "romdevtools"))
        ),
    )
    parser.add_argument(
        "--uninstall-services",
        action="store_true",
        help="stop and remove only the systemd user services (legacy)",
    )
    parser.add_argument(
        "--token-reset",
        action="store_true",
        help="remove the stored GitHub token and its OpenCode entry",
    )
    parser.add_argument(
        "--no-services",
        action="store_true",
        help="do not install the systemd user services",
    )
    parser.add_argument(
        "--no-github",
        action="store_true",
        help="do not install the GitHub MCP server",
    )
    parser.add_argument(
        "--with-cli",
        action="store_true",
        help="also install the OpenCode terminal CLI",
    )
    parser.add_argument(
        "--with-pi",
        action="store_true",
        help="also install the optional Pi coding agent",
    )
    parser.add_argument(
        "--with-openclaw",
        action="store_true",
        help="also install the optional OpenClaw assistant from Fedora",
    )
    parser.add_argument(
        "--with-antigravity",
        action="store_true",
        help="also install the optional Antigravity IDE (nonfree)",
    )
    parser.add_argument(
        "--no-opencode",
        action="store_true",
        help="do not install OpenCode Desktop (interactive runs ask instead)",
    )
    parser.add_argument(
        "--no-pi",
        action="store_true",
        help="do not preselect Pi (off by default; the interactive menu can still choose it)",
    )
    parser.add_argument(
        "--no-openclaw",
        action="store_true",
        help="do not preselect OpenClaw (off by default; the interactive menu can still choose it)",
    )
    parser.add_argument(
        "--no-antigravity",
        action="store_true",
        help="do not preselect Antigravity (off by default; the interactive menu can still choose it)",
    )
    parser.add_argument(
        "--no-rust-anything",
        action="store_true",
        help="do not install the rust-anything CLI and its MCP/skill",
    )
    parser.add_argument(
        "--version", action="version", version=f"recomp-guide {SCRIPT_VERSION}"
    )
    args = parser.parse_args(argv)
    if args.target and args.command != "uninstall":
        parser.error("only the uninstall command accepts a component")
    return args


APP_CHOICES = {
    "opencode": "OpenCode Desktop (GUI agent)",
    "pi": "Pi coding agent (CLI, optional)",
    "openclaw": "OpenClaw personal assistant (optional)",
    "antigravity": "Antigravity IDE (nonfree, optional)",
    "rust-anything": "Rust migration harness (MCP + skill)",
}


def selected_apps() -> list[str]:
    return [
        name
        for name, enabled in (
            ("opencode", INSTALL_OPENCODE),
            ("pi", INSTALL_PI),
            ("openclaw", INSTALL_OPENCLAW),
            ("antigravity", INSTALL_ANTIGRAVITY),
            ("rust-anything", INSTALL_RUST_ANYTHING),
        )
        if enabled
    ]


def choose_apps() -> None:
    """En una sesión interactiva, pregunta qué agentes quiere instalar.

    Por defecto quedan seleccionados OpenCode y rust-anything. Pi y OpenClaw
    son optativos: no se instalan si el usuario acepta el default.
    """
    global INSTALL_OPENCODE, INSTALL_PI, INSTALL_OPENCLAW, INSTALL_ANTIGRAVITY, INSTALL_RUST_ANYTHING

    if ASSUME_YES or not sys.stdin.isatty():
        return

    enabled = {
        "opencode": INSTALL_OPENCODE,
        "pi": INSTALL_PI,
        "openclaw": INSTALL_OPENCLAW,
        "antigravity": INSTALL_ANTIGRAVITY,
        "rust-anything": INSTALL_RUST_ANYTHING,
    }
    default_names = [name for name in APP_CHOICES if enabled[name]]
    default_label = ",".join(default_names) or "none"

    print()
    print_bold("Select the agents/apps to install")
    for number, (name, description) in enumerate(APP_CHOICES.items(), 1):
        print(f"  {number}) {name:<14} {description}")
    print(f'  Enter = {default_label}; "all" = all four; "none" = none.')
    print('  You can also type numbers or names, e.g. "1,3" or "pi openclaw".')

    chosen: set[str] | None = None
    for _ in range(3):
        try:
            answer = input(f"Apps [{default_label}]: ").strip().lower()
        except EOFError:
            answer = ""
        if not answer:
            chosen = set(default_names)
            break
        if answer in ("all", "todos", "*"):
            chosen = set(APP_CHOICES)
            break
        if answer in ("none", "ninguno", "n"):
            chosen = set()
            break

        tokens = answer.replace(",", " ").split()
        parsed: set[str] = set()
        unknown: list[str] = []
        for token in tokens:
            if token.isdigit():
                index = int(token)
                if 1 <= index <= len(APP_CHOICES):
                    parsed.add(list(APP_CHOICES)[index - 1])
                else:
                    unknown.append(token)
            elif token in APP_CHOICES:
                parsed.add(token)
            elif token.startswith("-") and token[1:] in APP_CHOICES:
                parsed.discard(token[1:])
            else:
                unknown.append(token)
        if unknown:
            warn("Unrecognized selection: " + ", ".join(unknown))
            continue
        chosen = parsed
        break

    if chosen is None:
        warn("Could not read the selection; keeping the default selection")
        chosen = set(default_names)

    INSTALL_OPENCODE = "opencode" in chosen
    INSTALL_PI = "pi" in chosen
    INSTALL_OPENCLAW = "openclaw" in chosen
    INSTALL_ANTIGRAVITY = "antigravity" in chosen
    INSTALL_RUST_ANYTHING = "rust-anything" in chosen
    dim("Selected: " + (", ".join(selected_apps()) or "none"))


def say_common(os_release: dict[str, str]) -> None:
    print()
    print_bold(f"recomp-guide v{SCRIPT_VERSION}")
    print(f"  Edition:   {C_GREEN}workstation{C_RESET}")
    if CHECK_ONLY:
        print(f"  Mode:      {C_GREEN}check{C_RESET}")
    if UPDATE_MODE:
        print(f"  Mode:      {C_GREEN}update{C_RESET}")
    if REINSTALL:
        print(f"  Mode:      {C_GREEN}reinstall{C_RESET}")
    print(
        f"  Fedora:    {os_release.get('VERSION_ID', 'unknown')} "
        f"({os_release.get('PRETTY_NAME', 'Fedora')})"
    )
    print(f"  Arch:      {ARCH}")
    print(f"  Log file:  {LOG_FILE}")
    print()


def dry_run_plan() -> None:
    print("Plan for Fedora Workstation:")
    print("  Apps: " + (", ".join(selected_apps()) or "none"))
    if UPDATE_MODE or REINSTALL:
        mode_label = "update" if UPDATE_MODE else "reinstall"
        print(f"  All managed components are processed (mode: {mode_label}).")
    else:
        print(
            "  Components already installed and current are skipped; "
            "use --reinstall to force."
        )
    print(
        "  1. Install dnf-plugins-core, git, curl, tar, unzip, procps-ng, "
        "python3, uv,\n     xdg-utils, xdg-user-dirs, libsecret, gnome-keyring, zenity, "
        "Node 22 (nodejs22 + nodejs22-npm when available),\n     "
        "and the EGL/GLES provider available in this release:\n     "
        "mesa-libEGL/libglvnd-egl and mesa-libGLES/libglvnd-gles\n     "
        "(without weak dependencies)."
    )
    print("  2. Install a JDK (25, 21 or latest).")
    print("  3. Install nodejs24 + nodejs24-npm.")
    print(
        f"  4. Enable COPR {GHIDRA_COPR} and install ghidra from there "
        "(Fedora does not ship it in the base repositories)."
    )
    print(
        "  5. "
        + (
            f"Check the latest OpenCode release on GitHub ({OPENCODE_REPO}), "
            "verify its SHA256SUMS and install/update the desktop RPM."
            if INSTALL_OPENCODE
            else "Skip OpenCode Desktop (--no-opencode or deselected)."
        )
    )
    print(
        "  6. "
        + (
            "Also install the OpenCode terminal CLI."
            if INSTALL_OPENCODE and WITH_CLI
            else "Skip the terminal CLI (use --with-cli to add it)."
        )
    )
    print(
        "  7. Install mcp-proxy (uv), rea-agents "
        + ("+ the REA skill " if INSTALL_OPENCODE else "(skill skipped) ")
        + "and romdevtools (npm-24)."
    )
    print(
        "  8. "
        + (
            "Install rust-anything from its latest GitHub release "
            "(SHA256 verified) and register its MCP server and skill in OpenCode."
            if INSTALL_RUST_ANYTHING
            else "Skip rust-anything (--no-rust-anything or deselected)."
        )
    )
    print("  9. Create ~/.local/bin/romdev-server.")
    print(
        " 10. "
        + (
            "Ask install/update/uninstall/skip for the GitHub MCP server "
            "(--yes installs, --no-github skips)."
            if INSTALL_GITHUB
            else "Skip the GitHub MCP server (--no-github)."
        )
    )
    print(
        " 11. "
        + (
            "Write ~/.config/opencode/opencode.json."
            if INSTALL_OPENCODE
            else "Skip ~/.config/opencode/opencode.json (OpenCode not selected)."
        )
    )
    print(
        " 12. Create ~/.local/bin/recomp-start-mcp, recomp-start-romdev, "
        "recomp-start-github and recomp-doctor."
    )
    print(
        " 13. "
        + (
            "Install and start the systemd user services."
            if INSTALL_SERVICES
            else "Skip the systemd user services (--no-services)."
        )
    )
    print(" 14. Smoke-test both MCP endpoints.")
    print(" 15. Install Desktop Plus from rpm.desktop-plus.org.")
    print(
        " 16. "
        + (
            f"Check the latest Pi release on GitHub ({PI_REPO}), verify its "
            "SHA256SUMS and install/update ~/.local/bin/pi."
            if INSTALL_PI
            else "Skip Pi (optional; use --with-pi or select it in the menu)."
        )
    )
    print(
        " 17. "
        + (
            "Install OpenClaw from the Fedora repositories (dnf install openclaw), "
            "register rea, romdev and github, and start its Control UI gateway."
            if INSTALL_OPENCLAW
            else "Skip OpenClaw (optional; use --with-openclaw or select it in the menu)."
        )
    )
    print(
        " 18. On LXQt, install qtxdg-tools when missing so Desktop Plus can "
        "open the GitHub login page in the browser."
    )
    print(
        " 19. On LXQt Wayland (miriway), write recomp-start-opencode, "
        "recomp-start-desktop-plus and recomp-start-chromium so Chromium-based "
        "apps open in native Wayland with --disable-gpu-compositing "
        "(no XWayland fallback)."
    )
    print(
        " 20. Install ungoogled-chromium from the COPR "
        f"{UNGOOGLED_CHROMIUM_COPR}, remove Firefox/Falkon and set it as the "
        "default browser."
    )
    print(
        " 21. Install the OpenCode Browse dev extension and register the "
        "browse MCP in OpenCode."
    )


def main(argv: list[str] | None = None) -> int:
    global ASSUME_YES, CONFIRM_INSTALL, DRY_RUN, INSTALL_SERVICES
    global UNINSTALL_ALL, UNINSTALL_COMPONENT, UNINSTALL_SERVICES, VERBOSE, UPDATE_MODE
    global REINSTALL, CHECK_ONLY
    global _TEE
    global TOKEN_RESET, INSTALL_GITHUB, WITH_CLI, ARCH, LOG_FILE
    global INSTALL_OPENCODE, INSTALL_PI, INSTALL_OPENCLAW, INSTALL_ANTIGRAVITY, INSTALL_RUST_ANYTHING

    if sys.version_info < (3, 10):
        print("recomp-guide requires Python 3.10 or newer.", file=sys.stderr)
        return 1

    args = parse_args(argv)
    command = args.command
    ASSUME_YES = args.yes
    CONFIRM_INSTALL = args.confirm
    DRY_RUN = args.dry_run
    VERBOSE = args.verbose
    UPDATE_MODE = args.update or command == "update"
    REINSTALL = args.reinstall or command == "reinstall"
    CHECK_ONLY = args.check or command == "check"
    INSTALL_SERVICES = not args.no_services
    UNINSTALL_ALL = args.uninstall_all or command == "uninstall"
    UNINSTALL_COMPONENT = args.target or args.uninstall or ""
    if args.target == "all":
        UNINSTALL_ALL = True
        UNINSTALL_COMPONENT = ""
    UNINSTALL_SERVICES = args.uninstall_services
    TOKEN_RESET = args.token_reset
    INSTALL_GITHUB = not args.no_github
    INSTALL_OPENCODE = not args.no_opencode
    # Pi y OpenClaw son optativos: no se instalan en una corrida normal. En
    # update/reinstall solo se incluyen si ya están presentes, salvo que se
    # pidan explícitamente con --with-pi / --with-openclaw.
    installed_pi = (BIN_DIR / "pi").is_file() or have("pi")
    installed_openclaw = have("openclaw")
    installed_antigravity = (BIN_DIR / "antigravity").is_file() or have("antigravity")
    INSTALL_PI = (
        args.with_pi or ((UPDATE_MODE or REINSTALL) and installed_pi)
    ) and not args.no_pi
    INSTALL_OPENCLAW = (
        args.with_openclaw or ((UPDATE_MODE or REINSTALL) and installed_openclaw)
    ) and not args.no_openclaw
    INSTALL_ANTIGRAVITY = (
        args.with_antigravity or ((UPDATE_MODE or REINSTALL) and installed_antigravity)
    ) and not args.no_antigravity
    INSTALL_RUST_ANYTHING = not args.no_rust_anything
    WITH_CLI = args.with_cli

    # ------------------------------------------------------------------
    # Basic environment
    # ------------------------------------------------------------------
    os_release = read_os_release()
    if not Path("/etc/os-release").is_file():
        die("Cannot read /etc/os-release")
    if os_release.get("ID") != "fedora":
        die(
            "This installer only supports Fedora "
            f"(found: {os_release.get('ID', 'unknown')})."
        )
    if Path("/run/ostree-booted").exists():
        die("This installer requires Fedora Workstation with native dnf packages.")
    if not have("dnf"):
        die("dnf is missing. This installer targets Fedora Workstation.")

    ARCH = os.uname().machine
    if ARCH not in OPENCODE_DESKTOP_ASSETS:
        warn(f"Untested architecture: {ARCH}. Continuing anyway.")

    if os.geteuid() == 0:
        die("Run this script as your normal user, not as root. It calls sudo when needed.")

    # ------------------------------------------------------------------
    # Logging
    # ------------------------------------------------------------------
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    LOG_FILE = CACHE_DIR / time.strftime("install-%Y%m%d-%H%M%S.log")
    tee = Tee(LOG_FILE)
    _TEE = tee
    try:
        if not DRY_RUN and not CHECK_ONLY:
            configure_sudo_gui()
        return _main(os_release)
    except KeyboardInterrupt:
        print()
        warn("Cancelled.")
        return 130
    except Exception as exc:  # noqa: BLE001 - report failures without a traceback
        err(str(exc))
        warn(f"Full log: {LOG_FILE}")
        return 1
    finally:
        tee.close()
        _TEE = None


def _main(os_release: dict[str, str]) -> int:
    global OPENCLAW_UNINSTALL_MODE
    say_common(os_release)
    print(f"  Repo:      {REPO_URL}\n", flush=True)

    if CHECK_ONLY:
        report_updates()
        return 0

    if UNINSTALL_SERVICES:
        if DRY_RUN:
            log("Uninstall plan (services only)")
            for unit in ("recomp-mcp.service", "recomp-romdev.service"):
                path = HOME / ".config" / "systemd" / "user" / unit
                if path.is_file():
                    print(f"  remove {unit}")
                else:
                    print(f"  missing {unit}")
            print()
            dim("Dry run: nothing was changed.")
            return 0
        if not confirm("Stop and remove the recomp-guide user services?"):
            log("Cancelled.")
            return 0
        uninstall_services()
        return 0

    if UNINSTALL_ALL or UNINSTALL_COMPONENT:
        component = UNINSTALL_COMPONENT or "all"
        if component == "romdevtools":
            component = "romdev"
        if DRY_RUN:
            print_uninstall_plan(component)
            print()
            dim("Dry run: nothing was changed.")
            return 0
        if component == "openclaw":
            OPENCLAW_UNINSTALL_MODE = choose_openclaw_uninstall()
            if OPENCLAW_UNINSTALL_MODE == "cancel":
                log("Cancelled.")
                return 0
        elif not confirm_uninstall(component):
            log("Cancelled.")
            return 0
        if component == "all":
            uninstall_all()
        else:
            uninstall_component(component)
        print()
        ok("Uninstall finished.")
        return 0

    if TOKEN_RESET:
        if DRY_RUN:
            log("Token reset plan")
            print(f"  clear GitHub token from GNOME Keyring ({SECRET_SERVICE})")
            print(f"  remove github entry from {OPENCODE_CONFIG}")
            print(f"  remove github entry from {PI_CONFIG_DIR / 'agent' / 'mcp.json'}")
            print("  remove github entry from ~/.openclaw/openclaw.json")
            print()
            dim("Dry run: nothing was changed.")
            return 0
        if not confirm("Remove the stored GitHub token and its entries in all agents?"):
            log("Cancelled.")
            return 0
        reset_github_token()
        return 0

    if UPDATE_MODE or REINSTALL:
        mode = "Update" if UPDATE_MODE else "Reinstall"
        dim(
            f"{mode} mode: keeping the selected agents "
            "(use --with-pi/--with-openclaw to add optional ones, --no-* to exclude)."
        )
    else:
        choose_apps()

    if DRY_RUN:
        dry_run_plan()
        print()
        dim("Dry run: nothing was changed.")
        return 0

    if CONFIRM_INSTALL:
        if not confirm("Install and configure the Fedora Workstation environment?", "y"):
            log("Cancelled.")
            return 0

    install_workstation()

    print()
    if not MCP_VERIFY_FAILED:
        ok("Done. The MCP servers answered the smoke test.")
    else:
        warn("Done, but at least one MCP server did not answer the smoke test.")
    print()
    print_bold("Next steps")
    print("  1. Check the MCP services (the installer leaves them running):")
    print("       systemctl --user status recomp-mcp recomp-romdev")
    print("       # or in two terminals:")
    print("       ~/.local/bin/recomp-start-mcp")
    print("       ~/.local/bin/recomp-start-romdev")
    print()
    print("  2. Check the environment:")
    print("       ~/.local/bin/recomp-doctor")
    print()
    browse_status_data = browse_status() if INSTALL_OPENCODE else {}
    browse_connected, browse_browser = browse_connection(browse_status_data)
    browse_paired = (
        browse_is_paired(browse_status_data) if INSTALL_OPENCODE else False
    )
    if INSTALL_OPENCODE:
        print("  3. Open the OpenCode desktop app (menu → OpenCode) and run /reload, then /mcp.")
        print("     If the app was already open before the servers started, opencode caches the")
        print("     failure: restart the app (or run /reload) with the servers already running.")
        print("     On Workstation the GUI binary is /opt/OpenCode/ai.opencode.")
    if INSTALL_PI:
        print("  3b. Start Pi with `pi`; it already has rea, romdev and github as MCP servers.")
    if INSTALL_OPENCLAW:
        print("  3c. OpenClaw Control UI: http://127.0.0.1:18789/ (`openclaw dashboard`).")
        print("      It has the same MCPs in ~/.openclaw/openclaw.json.")
    if INSTALL_RUST_ANYTHING:
        print("  3d. rust-anything: `rust-anything analyze .` or `rust-anything go -- <workload>`.")
        print("      The MCP server and the skill are already registered in OpenCode.")
        print("      Porting needs a Rust toolchain: rustup or `dnf install rust cargo`.")
    if INSTALL_OPENCODE and browse_binary().is_file():
        if browse_connected:
            suffix = f" ({browse_browser})" if browse_browser else ""
            print(f"  3e. OpenCode Browse: Extension connected{suffix}.")
        elif browse_paired:
            print("  3e. OpenCode Browse: extension paired; open ungoogled-chromium")
            print("      so the extension reconnects.")
        else:
            print("  3e. OpenCode Browse: extension not connected yet.")
            print("      Load the unpacked extension in ungoogled-chromium:")
            extension = browse_extension_hint()
            if extension:
                print(f"        {extension}")
            print("      chrome://extensions -> Developer mode -> Load unpacked.")
            print("      Then run `~/.local/bin/browse pair` and enter the code in the extension.")
    print()
    print("  4. Smoke test:")
    print('       "Use rea to open /usr/bin/ls and show me the binary_overview."')
    print()
    print_bold("Config")
    if INSTALL_OPENCODE:
        print(f"  {OPENCODE_CONFIG}")
    if INSTALL_PI:
        print(f"  {PI_CONFIG_DIR / 'agent' / 'mcp.json'}")
    if INSTALL_OPENCLAW:
        print("  ~/.openclaw/openclaw.json")
    if INSTALL_RUST_ANYTHING:
        print("  ~/.config/opencode/skills/rust-anything/SKILL.md")
    print()
    print_bold("Docs")
    print(f"  {REPO_URL}")
    print(f"  {RAW_RUN_URL}")
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
