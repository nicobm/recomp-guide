#!/usr/bin/env bash
#
# recomp-guide installer
# Installs OpenCode + Ghidra + REA + mcp-proxy + romdevtools on:
#   - Fedora Silverblue (Flatpak + toolbox)
#   - Fedora Workstation (native packages + COPR, no Flatpak)
#
# Repository: https://github.com/nicobm/recomp-guide
# License: MIT
#
# Usage:
#   ./run.sh                    # auto-detect the edition
#   ./run.sh --mode silverblue  # force Silverblue path
#   ./run.sh --mode workstation # force Workstation path
#   ./run.sh --dry-run          # show what would be done
#   ./run.sh --yes              # do not ask for confirmation
#   ./run.sh --services         # also install + enable systemd user services
#
set -Eeuo pipefail

VERSION="1.0.0"
REPO_URL="https://github.com/nicobm/recomp-guide"
RAW_RUN_URL="https://raw.githubusercontent.com/nicobm/recomp-guide/main/run.sh"
FLATHUB_URL="https://flathub.org/repo/flathub.flatpakrepo"
GHIDRA_APP="org.ghidra_sre.Ghidra"
OPENCODE_APP="ai.opencode.opencode"
OPENCODE_DESKTOP_RPM="https://opencode.ai/update/api/latest/desktop/opencode/opencode-desktop-linux-x86_64.rpm"
GHIDRA_COPR="davidgf/ghidra"

MODE="auto"
ASSUME_YES=0
DRY_RUN=0
INSTALL_SERVICES=0
WITH_CLI=0
TOOLBOX_OVERRIDE=""

if [ -t 1 ]; then
  C_RESET=$'\033[0m'
  C_BOLD=$'\033[1m'
  C_DIM=$'\033[2m'
  C_RED=$'\033[1;31m'
  C_GREEN=$'\033[1;32m'
  C_YELLOW=$'\033[1;33m'
  C_BLUE=$'\033[1;34m'
  C_CYAN=$'\033[1;36m'
else
  C_RESET=""
  C_BOLD=""
  C_DIM=""
  C_RED=""
  C_GREEN=""
  C_YELLOW=""
  C_BLUE=""
  C_CYAN=""
fi

log()  { printf '%s==>%s %s\n' "$C_CYAN" "$C_RESET" "$*"; }
ok()   { printf '%s[ok]%s %s\n' "$C_GREEN" "$C_RESET" "$*"; }
warn() { printf '%s[!]%s %s\n' "$C_YELLOW" "$C_RESET" "$*" >&2; }
err()  { printf '%s[error]%s %s\n' "$C_RED" "$C_RESET" "$*" >&2; }
die()  { err "$*"; exit 1; }
dim()  { printf '%s%s%s\n' "$C_DIM" "$*" "$C_RESET"; }

usage() {
  cat <<EOF
${C_BOLD}recomp-guide installer v${VERSION}${C_RESET}

Installs OpenCode, Ghidra, REA, mcp-proxy and romdevtools on Fedora.

${C_BOLD}Usage${C_RESET}
  ./run.sh [options]

${C_BOLD}Options${C_RESET}
  -m, --mode MODE       auto | silverblue | workstation (default: auto)
      --silverblue      Shortcut for --mode silverblue
      --workstation     Shortcut for --mode workstation
  -y, --yes             Do not ask for confirmation
      --dry-run         Print the plan and exit
      --services        Install and enable systemd user services
      --with-cli        Also install the OpenCode terminal CLI on Workstation
      --toolbox NAME     Use this toolbox on Silverblue instead of the first one
  -h, --help            Show this help

${C_BOLD}Detected automatically${C_RESET}
  Silverblue: /run/ostree-booted exists or rpm-ostree is available.
  Workstation: Fedora with dnf and no ostree boot marker.

${C_BOLD}Repository${C_RESET}
  ${REPO_URL}
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    -m|--mode)
      [ $# -ge 2 ] || die "Missing value for $1"
      MODE="$2"; shift 2 ;;
    --silverblue) MODE="silverblue"; shift ;;
    --workstation) MODE="workstation"; shift ;;
    -y|--yes) ASSUME_YES=1; shift ;;
    --dry-run) DRY_RUN=1; shift ;;
    --services) INSTALL_SERVICES=1; shift ;;
    --with-cli) WITH_CLI=1; shift ;;
    --toolbox)
      [ $# -ge 2 ] || die "Missing value for $1"
      TOOLBOX_OVERRIDE="$2"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) die "Unknown option: $1 (use --help)" ;;
  esac
done

case "$MODE" in
  auto|silverblue|workstation) ;;
  *) die "Invalid mode '$MODE'. Use auto, silverblue or workstation." ;;
esac

# ---------------------------------------------------------------------------
# Basic environment
# ---------------------------------------------------------------------------

[ -r /etc/os-release ] || die "Cannot read /etc/os-release"
# shellcheck disable=SC1091
. /etc/os-release
[ "${ID:-}" = "fedora" ] || die "This installer only supports Fedora (found: ${ID:-unknown})."

if [ "$MODE" = "auto" ]; then
  if [ -e /run/ostree-booted ] || command -v rpm-ostree >/dev/null 2>&1; then
    MODE="silverblue"
  elif command -v dnf >/dev/null 2>&1; then
    MODE="workstation"
  else
    die "Could not detect the edition. Use --mode silverblue or --mode workstation."
  fi
fi

ARCH="$(uname -m)"
case "$ARCH" in
  x86_64) ;;
  aarch64)
    OPENCODE_DESKTOP_RPM="https://opencode.ai/update/api/latest/desktop/opencode/opencode-desktop-linux-arm64.rpm"
    ;;
  *) warn "Untested architecture: $ARCH. Continuing anyway." ;;
esac

if [ "$(id -u)" -eq 0 ]; then
  die "Run this script as your normal user, not as root. It calls sudo when needed."
fi

SUDO=(sudo)

run_sudo() {
  if [ "${#SUDO[@]}" -eq 0 ]; then
    "$@"
  else
    "${SUDO[@]}" "$@"
  fi
}

confirm() {
  [ "$ASSUME_YES" -eq 1 ] && return 0
  if [ ! -t 0 ]; then
    die "Non-interactive shell. Re-run with --yes."
  fi
  printf '%s%s%s [y/N] ' "$C_BOLD" "$1" "$C_RESET"
  local answer
  read -r answer
  case "$answer" in
    y|Y|yes|YES) return 0 ;;
    *) return 1 ;;
  esac
}

have() { command -v "$1" >/dev/null 2>&1; }

pkg_available() {
  # Returns 0 if dnf can see the package.
  dnf -q info "$1" >/dev/null 2>&1
}

ensure_path_line() {
  local line='export PATH="$HOME/.npm-global/bin:$HOME/.local/bin:$PATH"'
  local rc="$HOME/.bashrc"
  touch "$rc"
  if ! grep -Fqx "$line" "$rc"; then
    printf '\n# recomp-guide\n%s\n' "$line" >> "$rc"
    ok "PATH updated in $rc"
  fi
}

say_common() {
  cat <<EOF

${C_BOLD}recomp-guide v${VERSION}${C_RESET}
  Edition:   ${C_GREEN}${MODE}${C_RESET}
  Fedora:    ${VERSION_ID:-unknown} (${PRETTY_NAME:-Fedora})
  Arch:      ${ARCH}
  Log file:  ${LOG_FILE}

EOF
}

# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

write_merge_script() {
  local target="$1"
  mkdir -p "$(dirname "$target")"
  cat > "$target" <<'PY'
#!/usr/bin/env python3
"""Merge rea/romdev into an OpenCode config without touching other keys."""
import json
import os
import shutil
import sys
import tempfile

path = sys.argv[1]
data = {}

if os.path.exists(path):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        if not isinstance(data, dict):
            raise ValueError("the root is not a JSON object")
    except Exception as exc:
        backup = path + ".bak"
        shutil.copy2(path, backup)
        print("warning: invalid JSON, backup written to %s (%s)" % (backup, exc))
        data = {}

data.setdefault("$schema", "https://opencode.ai/config.json")
mcp = data.setdefault("mcp", {})
if not isinstance(mcp, dict):
    mcp = {}
    data["mcp"] = mcp
servers = mcp.setdefault("servers", {})
if not isinstance(servers, dict):
    servers = {}
    mcp["servers"] = servers

servers["rea"] = {
    "type": "remote",
    "url": "http://127.0.0.1:8082/mcp",
    "oauth": False,
}
servers["romdev"] = {
    "type": "remote",
    "url": "http://127.0.0.1:7331/mcp",
    "oauth": False,
}

directory = os.path.dirname(os.path.abspath(path))
os.makedirs(directory, exist_ok=True)
fd, temporary = tempfile.mkstemp(prefix=".opencode-", suffix=".json", dir=directory)
try:
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    os.replace(temporary, path)
finally:
    if os.path.exists(temporary):
        os.unlink(temporary)
print("updated %s" % path)
PY
  chmod +x "$target"
}

merge_opencode_config() {
  local config_path="$1"
  local where="$2" # "host" or "toolbox"
  local merge_script="$HOME/.cache/recomp-guide/merge-opencode.py"
  write_merge_script "$merge_script"

  if [ "$where" = "toolbox" ]; then
    toolbox run --container "$TOOLBOX_NAME" python3 "$merge_script" "$config_path"
  else
    python3 "$merge_script" "$config_path"
  fi
}

write_service_units() {
  local unit_dir="$HOME/.config/systemd/user"
  mkdir -p "$unit_dir"

  cat > "$unit_dir/recomp-mcp.service" <<'EOF'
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
EOF

  cat > "$unit_dir/recomp-romdev.service" <<'EOF'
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
EOF

  ok "systemd user units written to $unit_dir"
  if have systemctl; then
    systemctl --user daemon-reload || true
    if systemctl --user enable --now recomp-mcp.service recomp-romdev.service; then
      ok "services enabled (recomp-mcp, recomp-romdev)"
    else
      warn "Could not enable the services automatically. Run:"
      warn "  systemctl --user enable --now recomp-mcp.service recomp-romdev.service"
    fi
  fi
}

write_doctor() {
  local where="$1"
  local target="$HOME/.local/bin/recomp-doctor"
  mkdir -p "$(dirname "$target")"

  if [ "$where" = "toolbox" ]; then
    cat > "$target" <<EOF
#!/usr/bin/env bash
set -uo pipefail
TB=$(printf '%q' "$TOOLBOX_NAME")
GHIDRA_FLATPAK=$(printf '%q' "$TOOLBOX_GHIDRA")
echo "recomp-guide doctor · Silverblue"
echo "  toolbox: \$TB"
echo "  Ghidra:  \$GHIDRA_FLATPAK"
echo
echo "-- host ports --"
ss -ltnp 2>/dev/null | grep -E ':(8082|7331)\b' || echo "  (no listeners)"
echo
echo "-- toolbox tools --"
toolbox run --container "\$TB" bash -lc '
  set +e
  printf "  node:       "; node --version 2>/dev/null || echo missing
  printf "  npm:        "; npm --version 2>/dev/null || echo missing
  printf "  node-24:    "; /usr/bin/node-24 --version 2>/dev/null || echo missing
  printf "  java:       "; java -version 2>&1 | head -1 || echo missing
  printf "  uv:         "; uv --version 2>/dev/null || echo missing
  printf "  rea:        "; "\$HOME/.npm-global/bin/rea" --version 2>/dev/null || echo missing
  printf "  mcp-proxy:  "; "\$HOME/.local/bin/mcp-proxy" --version 2>/dev/null || echo missing
  printf "  romdev:     "; test -x "\$HOME/.local/bin/romdev-server" && echo ready || echo missing
  printf "  launch.properties: "; test -f /var/config/ghidra.properties && echo ready || echo missing
'
echo
echo "-- HTTP --"
printf "  rea  /mcp:  "; curl -s -o /dev/null -w '%{http_code}\\n' http://127.0.0.1:8082/mcp 2>/dev/null || echo "not running"
printf "  romdev health: "; curl -s http://127.0.0.1:7331/healthz 2>/dev/null || echo "not running"; echo
EOF
  else
    cat > "$target" <<EOF
#!/usr/bin/env bash
set -uo pipefail
GHIDRA_DIR=$(printf '%q' "$GHIDRA_DIR")
echo "recomp-guide doctor · Workstation"
echo "  Ghidra: \$GHIDRA_DIR"
echo
echo "-- ports --"
ss -ltnp 2>/dev/null | grep -E ':(8082|7331)\b' || echo "  (no listeners)"
echo
echo "-- tools --"
printf "  node:       "; node --version 2>/dev/null || echo missing
printf "  npm:        "; npm --version 2>/dev/null || echo missing
printf "  node-24:    "; /usr/bin/node-24 --version 2>/dev/null || echo missing
printf "  java:       "; java -version 2>&1 | head -1 || echo missing
printf "  uv:         "; uv --version 2>/dev/null || echo missing
printf "  opencode GUI: "; test -x /opt/OpenCode/ai.opencode && echo "ready (/opt/OpenCode/ai.opencode)" || echo missing
if command -v opencode >/dev/null 2>&1; then printf "  opencode CLI: "; opencode --version 2>/dev/null; fi
printf "  rea:        "; "\$HOME/.npm-global/bin/rea" --version 2>/dev/null || echo missing
printf "  mcp-proxy:  "; "\$HOME/.local/bin/mcp-proxy" --version 2>/dev/null || echo missing
printf "  romdev:     "; test -x "\$HOME/.local/bin/romdev-server" && echo ready || echo missing
echo
echo "-- HTTP --"
printf "  rea  /mcp:  "; curl -s -o /dev/null -w '%{http_code}\\n' http://127.0.0.1:8082/mcp 2>/dev/null || echo "not running"
printf "  romdev health: "; curl -s http://127.0.0.1:7331/healthz 2>/dev/null || echo "not running"; echo
EOF
  fi
  chmod +x "$target"
}

# ---------------------------------------------------------------------------
# Silverblue path
# ---------------------------------------------------------------------------

flatpak_ghidra_host_path() {
  local location candidate
  location="$(flatpak info --show-location "$GHIDRA_APP" 2>/dev/null || true)"
  if [ -n "$location" ]; then
    for candidate in "$location/files/lib/ghidra" "$location/lib/ghidra"; do
      if [ -d "$candidate" ]; then
        printf '%s\n' "$candidate"
        return 0
      fi
    done
  fi
  for candidate in \
    "/var/lib/flatpak/app/$GHIDRA_APP/current/active/files/lib/ghidra" \
    "$HOME/.local/share/flatpak/app/$GHIDRA_APP/current/active/files/lib/ghidra"; do
    if [ -d "$candidate" ]; then
      printf '%s\n' "$candidate"
      return 0
    fi
  done
  return 1
}

host_to_toolbox_path() {
  local path="$1"
  case "$path" in
    "$HOME"/*) printf '/run/host/var/home/%s/%s\n' "$USER" "${path#"$HOME"/}" ;;
    *) printf '/run/host%s\n' "$path" ;;
  esac
}

discover_toolbox() {
  local name
  name="$(toolbox list --containers 2>/dev/null | awk 'NR > 1 && $2 != "" { print $2; exit }')"
  if [ -n "$name" ]; then
    printf '%s\n' "$name"
    return 0
  fi
  return 1
}

silverblue_plan() {
  local tb="${1:-<create one>}"
  cat <<EOF
Plan for Fedora Silverblue:
  1. Ensure Flathub, install ${GHIDRA_APP} and ${OPENCODE_APP} (system Flatpak).
  2. Create/reuse toolbox: ${tb}
  3. Inside the toolbox install: Java, Node, npm, nodejs24, uv, git, curl, tar, unzip, procps-ng.
  4. Install mcp-proxy (uv), rea-agents (npm), romdevtools (npm-24).
  5. Create ~/.local/bin/romdev-server.
  6. Fix /var/config/ghidra.properties for headless Ghidra.
  7. Write ~/.var/app/${OPENCODE_APP}/config/opencode/opencode.json.
  8. Create ~/.local/bin/recomp-start-mcp, recomp-start-romdev and recomp-doctor.
EOF
}

install_silverblue() {
  have flatpak || die "flatpak is missing. On Silverblue it should be preinstalled."
  have toolbox || die "toolbox is missing. Install it with: sudo rpm-ostree install toolbox (then reboot)."

  log "Checking Flathub"
  if ! flatpak remotes --columns=name 2>/dev/null | grep -Fqx 'flathub'; then
    run_sudo flatpak remote-add --if-not-exists --system flathub "$FLATHUB_URL"
  else
    ok "Flathub already configured"
  fi

  log "Installing Flatpak applications"
  local app
  for app in "$GHIDRA_APP" "$OPENCODE_APP"; do
    if flatpak list --app --columns=application 2>/dev/null | grep -Fqx "$app"; then
      ok "$app already installed"
    else
      run_sudo flatpak install --system -y flathub "$app"
    fi
  done

  HOST_GHIDRA="$(flatpak_ghidra_host_path || true)"
  [ -n "$HOST_GHIDRA" ] || die "Could not locate the Ghidra Flatpak. Open it once and re-run the installer."

  if [ -n "$TOOLBOX_OVERRIDE" ]; then
    TOOLBOX_NAME="$TOOLBOX_OVERRIDE"
    if ! toolbox list --containers 2>/dev/null | awk 'NR > 1 { print $2 }' | grep -Fqx "$TOOLBOX_NAME"; then
      die "Toolbox '$TOOLBOX_NAME' does not exist. Check: toolbox list"
    fi
  else
    TOOLBOX_NAME="$(discover_toolbox || true)"
    if [ -z "$TOOLBOX_NAME" ]; then
      log "Creating a toolbox (this can take a few minutes)"
      toolbox create
      TOOLBOX_NAME="$(discover_toolbox || true)"
      [ -n "$TOOLBOX_NAME" ] || die "Could not create or find a toolbox."
    fi
  fi
  ok "Using toolbox: $TOOLBOX_NAME"

  TOOLBOX_GHIDRA="$(host_to_toolbox_path "$HOST_GHIDRA")"
  local alternative="/run/host/home/$USER/${HOST_GHIDRA#"$HOME"/}"
  if ! toolbox run --container "$TOOLBOX_NAME" test -d "$TOOLBOX_GHIDRA" 2>/dev/null; then
    if toolbox run --container "$TOOLBOX_NAME" test -d "$alternative" 2>/dev/null; then
      TOOLBOX_GHIDRA="$alternative"
    else
      warn "Ghidra is not visible at $TOOLBOX_GHIDRA inside the toolbox."
      warn "The installer will continue, but REA may not find Ghidra."
    fi
  fi
  ok "Ghidra inside toolbox: $TOOLBOX_GHIDRA"

  local toolbox_script="$HOME/.cache/recomp-guide/toolbox-install.sh"
  mkdir -p "$(dirname "$toolbox_script")"
  cat > "$toolbox_script" <<'INNER'
#!/usr/bin/env bash
set -Eeuo pipefail
export PATH="$HOME/.npm-global/bin:$HOME/.local/bin:$PATH"

say()  { printf '\033[1;36m[toolbox]==>\033[0m %s\n' "$*"; }
ok()   { printf '\033[1;32m[toolbox][ok]\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[toolbox][!]\033[0m %s\n' "$*" >&2; }

mkdir -p "$HOME/.npm-global" "$HOME/.local/bin" "$HOME/.cache/recomp-guide"

say "Installing base packages"
sudo dnf install -y git curl tar unzip procps-ng python3 nodejs npm uv || \
  warn "Some base packages failed to install; check the output above."

say "Selecting a JDK"
JAVA_PKG=""
for candidate in java-25-openjdk-devel java-21-openjdk-devel java-latest-openjdk-devel; do
  if dnf -q info "$candidate" >/dev/null 2>&1; then
    JAVA_PKG="$candidate"
    break
  fi
done
if [ -n "$JAVA_PKG" ]; then
  sudo dnf install -y "$JAVA_PKG"
  ok "JDK installed: $JAVA_PKG"
else
  warn "No JDK package found. Install a JDK manually (Ghidra needs Java 21+)."
fi

say "Installing Node.js 24 packages when available"
if dnf -q info nodejs24 >/dev/null 2>&1; then
  sudo dnf install -y nodejs24 nodejs24-npm || warn "nodejs24 installation failed"
else
  warn "nodejs24 is not available in this Fedora release."
fi

say "Installing mcp-proxy"
if uv tool list 2>/dev/null | grep -q '^mcp-proxy'; then
  uv tool upgrade mcp-proxy || warn "mcp-proxy upgrade failed"
else
  uv tool install mcp-proxy
fi

say "Installing REA"
npm config set prefix "$HOME/.npm-global"
npm install --global rea-agents

say "Installing romdevtools"
NODE24=""
if command -v npm-24 >/dev/null 2>&1; then
  npm-24 config set prefix "$HOME/.npm-global"
  npm-24 install --global romdevtools
  NODE24="/usr/bin/node-24"
elif command -v node >/dev/null 2>&1 && [ "$(node -p 'process.versions.node.split(".")[0]')" -ge 24 ]; then
  npm config set prefix "$HOME/.npm-global"
  npm install --global romdevtools
  NODE24="$(command -v node)"
else
  warn "Node 24 is required for romdevtools and was not found."
fi

if [ -n "$NODE24" ]; then
  cat > "$HOME/.local/bin/romdev-server" <<EOF
#!/bin/sh
exec "$NODE24" "\$HOME/.npm-global/lib/node_modules/romdevtools/src/mcp/server.js" "\$@"
EOF
  chmod +x "$HOME/.local/bin/romdev-server"
  ok "romdev-server launcher created with $NODE24"
fi

say "Preparing Ghidra headless"
if [ -n "${GHIDRA_FLATPAK:-}" ] && [ -d "$GHIDRA_FLATPAK" ]; then
  sudo mkdir -p /var/config
  if [ -f "$GHIDRA_FLATPAK/support/launch.properties.orig" ]; then
    sudo install -m 0644 "$GHIDRA_FLATPAK/support/launch.properties.orig" /var/config/ghidra.properties
    ok "launch.properties copied"
  elif [ -f "$GHIDRA_FLATPAK/support/launch.properties" ]; then
    sudo install -m 0644 "$GHIDRA_FLATPAK/support/launch.properties" /var/config/ghidra.properties
    ok "launch.properties copied"
  else
    warn "launch.properties not found under $GHIDRA_FLATPAK/support"
  fi
else
  warn "GHIDRA_FLATPAK is not set or not visible."
fi

say "Running rea doctor (informational)"
if [ -x "$HOME/.npm-global/bin/rea" ] && [ -n "${GHIDRA_FLATPAK:-}" ]; then
  JAVA_BIN="$(command -v java || true)"
  if [ -n "$JAVA_BIN" ]; then
    export JAVA_HOME="$(dirname "$(dirname "$(readlink -f "$JAVA_BIN")")")"
  fi
  GHIDRA_INSTALL_DIR="$GHIDRA_FLATPAK" \
    "$HOME/.npm-global/bin/rea" doctor --provider ghidra || warn "rea doctor reported a problem"
fi

ok "Toolbox setup finished"
INNER
  chmod +x "$toolbox_script"

  log "Installing dependencies inside toolbox $TOOLBOX_NAME"
  if ! toolbox run --container "$TOOLBOX_NAME" env GHIDRA_FLATPAK="$TOOLBOX_GHIDRA" bash "$toolbox_script"; then
    warn "The toolbox setup failed. You can inspect/re-run it with:"
    warn "  toolbox run --container $TOOLBOX_NAME env GHIDRA_FLATPAK=$TOOLBOX_GHIDRA bash $toolbox_script"
    exit 1
  fi

  ensure_path_line

  log "Writing OpenCode configuration"
  local config_dir="$HOME/.var/app/$OPENCODE_APP/config/opencode"
  local config_path="$config_dir/opencode.json"
  mkdir -p "$config_dir"
  merge_opencode_config "$config_path" "toolbox"
  ok "OpenCode config: $config_path"

  log "Writing launchers"
  mkdir -p "$HOME/.local/bin"
  cat > "$HOME/.local/bin/recomp-start-mcp" <<EOF
#!/usr/bin/env bash
set -euo pipefail
TB=$(printf '%q' "$TOOLBOX_NAME")
GHIDRA_FLATPAK=$(printf '%q' "$TOOLBOX_GHIDRA")
exec toolbox run --container "\$TB" "\$HOME/.local/bin/mcp-proxy" \\
  --stateless --port 8082 --host 127.0.0.1 \\
  --pass-environment \\
  -e GHIDRA_INSTALL_DIR "\$GHIDRA_FLATPAK" \\
  -e REA_ANALYSIS_PROVIDER ghidra \\
  -- "\$HOME/.npm-global/bin/rea" mcp
EOF
  cat > "$HOME/.local/bin/recomp-start-romdev" <<EOF
#!/usr/bin/env bash
set -euo pipefail
TB=$(printf '%q' "$TOOLBOX_NAME")
exec toolbox run --container "\$TB" "\$HOME/.local/bin/romdev-server" "\$@"
EOF
  chmod +x "$HOME/.local/bin/recomp-start-mcp" "$HOME/.local/bin/recomp-start-romdev"
  write_doctor "toolbox"
  ok "Launchers: recomp-start-mcp, recomp-start-romdev, recomp-doctor"

  if [ "$INSTALL_SERVICES" -eq 1 ]; then
    write_service_units
  fi
}

# ---------------------------------------------------------------------------
# Workstation path
# ---------------------------------------------------------------------------

install_ghidra_tarball() {
  log "Falling back to the official Ghidra release"
  have curl || die "curl is required."
  have unzip || run_sudo dnf install -y unzip

  local api="https://api.github.com/repos/NationalSecurityAgency/ghidra/releases/latest"
  local url
  url="$(curl -fsSL "$api" | grep -o 'https://[^"]*ghidra_[^"]*_PUBLIC[^"]*\.zip' | head -n1 || true)"
  [ -n "$url" ] || die "Could not find a Ghidra release ZIP. Install Ghidra manually and re-run."

  local tmp
  tmp="$(mktemp -d)"
  log "Downloading $url"
  curl -fL --retry 3 --output "$tmp/ghidra.zip" "$url"
  unzip -q "$tmp/ghidra.zip" -d "$tmp"

  local extracted
  extracted="$(find "$tmp" -maxdepth 1 -type d -name 'ghidra_*' | head -n1)"
  [ -n "$extracted" ] || die "The Ghidra ZIP did not contain the expected directory."

  run_sudo rm -rf /opt/ghidra
  run_sudo mv "$extracted" /opt/ghidra
  run_sudo ln -sf /opt/ghidra/ghidraRun /usr/local/bin/ghidra
  run_sudo ln -sf /opt/ghidra/support/analyzeHeadless /usr/local/bin/ghidra-analyzeHeadless
  run_sudo chmod +x /opt/ghidra/ghidraRun /opt/ghidra/support/analyzeHeadless
  rm -rf "$tmp"
  ok "Ghidra installed in /opt/ghidra"
}

install_workstation() {
  have dnf || die "dnf is missing. This is not a Fedora Workstation system."

  log "Installing base packages"
  run_sudo dnf install -y dnf-plugins-core git curl tar unzip procps-ng python3 uv \
    nodejs npm mesa-libEGL mesa-libGLES

  log "Selecting a JDK"
  local java_pkg=""
  local candidate
  for candidate in java-25-openjdk-devel java-21-openjdk-devel java-latest-openjdk-devel; do
    if pkg_available "$candidate"; then
      java_pkg="$candidate"
      break
    fi
  done
  if [ -n "$java_pkg" ]; then
    run_sudo dnf install -y "$java_pkg"
    ok "JDK installed: $java_pkg"
  else
    warn "No JDK package found. Ghidra needs Java 21+."
  fi

  log "Installing Node.js 24 packages when available"
  if pkg_available nodejs24; then
    run_sudo dnf install -y nodejs24 nodejs24-npm
  else
    warn "nodejs24 is not available in this Fedora release; romdevtools needs Node 24."
  fi

  log "Installing Ghidra from COPR $GHIDRA_COPR"
  if [ -x /usr/lib64/ghidra/support/analyzeHeadless ] || have ghidra-analyzeHeadless; then
    ok "Ghidra is already installed"
  elif run_sudo dnf copr enable -y "$GHIDRA_COPR" && run_sudo dnf install -y ghidra; then
    ok "Ghidra installed from COPR"
  else
    warn "COPR installation failed; trying the official Ghidra ZIP"
    install_ghidra_tarball
  fi

  if [ -x /usr/lib64/ghidra/support/analyzeHeadless ]; then
    GHIDRA_DIR="/usr/lib64/ghidra"
  elif [ -x /usr/local/bin/ghidra-analyzeHeadless ]; then
    GHIDRA_DIR="/opt/ghidra"
  elif [ -x /opt/ghidra/support/analyzeHeadless ]; then
    GHIDRA_DIR="/opt/ghidra"
  else
    GHIDRA_DIR="/usr/lib64/ghidra"
    warn "Could not verify the Ghidra path; assuming $GHIDRA_DIR"
  fi
  ok "Ghidra directory: $GHIDRA_DIR"

  log "Installing the OpenCode desktop GUI (native, no Flatpak)"
  if [ -x /opt/OpenCode/ai.opencode ]; then
    ok "OpenCode desktop is already installed"
  else
    run_sudo dnf install -y "$OPENCODE_DESKTOP_RPM"
    ok "OpenCode desktop installed at /opt/OpenCode/ai.opencode"
  fi

  if [ "$WITH_CLI" -eq 1 ]; then
    log "Installing the OpenCode terminal CLI"
    if have opencode || [ -x "$HOME/.opencode/bin/opencode" ]; then
      ok "OpenCode CLI is already installed"
    else
      curl -fsSL https://opencode.ai/v2/install | bash
      ok "OpenCode CLI installed"
    fi
  fi
  ensure_path_line

  log "Installing mcp-proxy"
  if uv tool list 2>/dev/null | grep -q '^mcp-proxy'; then
    uv tool upgrade mcp-proxy || warn "mcp-proxy upgrade failed"
  else
    uv tool install mcp-proxy
  fi

  log "Installing REA"
  npm config set prefix "$HOME/.npm-global"
  npm install --global rea-agents

  log "Installing romdevtools"
  local node24=""
  if have npm-24; then
    npm-24 config set prefix "$HOME/.npm-global"
    npm-24 install --global romdevtools
    node24="/usr/bin/node-24"
  elif have node && [ "$(node -p 'process.versions.node.split(".")[0]')" -ge 24 ]; then
    npm config set prefix "$HOME/.npm-global"
    npm install --global romdevtools
    node24="$(command -v node)"
  else
    warn "Node 24 is required for romdevtools and was not found."
  fi

  if [ -n "$node24" ]; then
    cat > "$HOME/.local/bin/romdev-server" <<EOF
#!/bin/sh
exec "$node24" "\$HOME/.npm-global/lib/node_modules/romdevtools/src/mcp/server.js" "\$@"
EOF
    chmod +x "$HOME/.local/bin/romdev-server"
    ok "romdev-server launcher created with $node24"
  fi

  log "Writing OpenCode configuration"
  local config_path="$HOME/.config/opencode/opencode.json"
  merge_opencode_config "$config_path" "host"
  ok "OpenCode config: $config_path"

  log "Writing launchers"
  mkdir -p "$HOME/.local/bin"
  cat > "$HOME/.local/bin/recomp-start-mcp" <<EOF
#!/usr/bin/env bash
set -euo pipefail
GHIDRA_DIR=$(printf '%q' "$GHIDRA_DIR")
if command -v java >/dev/null 2>&1; then
  JAVA_HOME="\$(dirname "\$(dirname "\$(readlink -f "\$(command -v java)")")")"
  export JAVA_HOME
fi
exec "\$HOME/.local/bin/mcp-proxy" \\
  --stateless --port 8082 --host 127.0.0.1 \\
  --pass-environment \\
  -e GHIDRA_INSTALL_DIR "\$GHIDRA_DIR" \\
  -e REA_ANALYSIS_PROVIDER ghidra \\
  -- "\$HOME/.npm-global/bin/rea" mcp
EOF
  cat > "$HOME/.local/bin/recomp-start-romdev" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
exec "$HOME/.local/bin/romdev-server" "$@"
EOF
  chmod +x "$HOME/.local/bin/recomp-start-mcp" "$HOME/.local/bin/recomp-start-romdev"
  write_doctor "host"
  ok "Launchers: recomp-start-mcp, recomp-start-romdev, recomp-doctor"

  log "Running rea doctor (informational)"
  if [ -x "$HOME/.npm-global/bin/rea" ]; then
    GHIDRA_INSTALL_DIR="$GHIDRA_DIR" "$HOME/.npm-global/bin/rea" doctor --provider ghidra || \
      warn "rea doctor reported a problem"
  fi

  if [ "$INSTALL_SERVICES" -eq 1 ]; then
    write_service_units
  fi
}

# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

mkdir -p "$HOME/.cache/recomp-guide"
LOG_FILE="$HOME/.cache/recomp-guide/install-$(date +%Y%m%d-%H%M%S).log"
exec > >(tee -a "$LOG_FILE") 2>&1

say_common
echo -e "  Repo:      ${REPO_URL}\n"

if [ "$DRY_RUN" -eq 1 ]; then
  if [ "$MODE" = "silverblue" ]; then
    TB="${TOOLBOX_OVERRIDE:-$(discover_toolbox || true)}"
    silverblue_plan "${TB:-<create one>}"
  else
    cat <<EOF
Plan for Fedora Workstation:
  1. Install dnf-plugins-core, git, curl, tar, unzip, procps-ng, python3, uv, nodejs, npm.
  2. Install a JDK (25, 21 or latest).
  3. Install nodejs24 + nodejs24-npm.
  4. Enable COPR ${GHIDRA_COPR}, install ghidra (fallback: official ZIP in /opt/ghidra).
  5. Install the OpenCode desktop GUI (RPM): ${OPENCODE_DESKTOP_RPM}
  6. $( [ "$WITH_CLI" -eq 1 ] && printf 'Also install the OpenCode terminal CLI.' || printf 'Skip the terminal CLI (use --with-cli to add it).' )
  7. Install mcp-proxy (uv), rea-agents (npm), romdevtools (npm-24).
  8. Create ~/.local/bin/romdev-server.
  9. Write ~/.config/opencode/opencode.json.
 10. Create ~/.local/bin/recomp-start-mcp, recomp-start-romdev and recomp-doctor.
EOF
  fi
  echo
  dim "Dry run: nothing was changed."
  exit 0
fi

if [ "$ASSUME_YES" -eq 0 ]; then
  confirm "Install and configure the ${MODE} environment?" || {
    log "Cancelled."
    exit 0
  }
fi

if [ "$MODE" = "silverblue" ]; then
  install_silverblue
else
  install_workstation
fi

echo
ok "Done."
cat <<EOF

${C_BOLD}Next steps${C_RESET}
  1. Start the MCP servers (two terminals, or use systemd):
       ~/.local/bin/recomp-start-mcp
       ~/.local/bin/recomp-start-romdev

  2. Check the environment:
       ~/.local/bin/recomp-doctor

  3. Open the OpenCode desktop app (menu → OpenCode) and run /reload, then /mcps.
     You should see ${C_GREEN}rea${C_RESET} and ${C_GREEN}romdev${C_RESET} connected.
     On Workstation the GUI binary is /opt/OpenCode/ai.opencode.

  4. Smoke test:
       "Use rea to open /usr/bin/ls and show me the binary_overview."

${C_BOLD}Config${C_RESET}
  $( [ "$MODE" = "silverblue" ] && printf '%s' "$HOME/.var/app/$OPENCODE_APP/config/opencode/opencode.json" || printf '%s' "$HOME/.config/opencode/opencode.json" )

${C_BOLD}Docs${C_RESET}
  ${REPO_URL}
  ${RAW_RUN_URL}

EOF
