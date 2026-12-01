#!/usr/bin/env bash
#
# recomp-guide installer (Fedora Workstation only)
# Installs OpenCode Desktop + Ghidra + REA + mcp-proxy + romdevtools natively.
#
# Repository: https://github.com/nicobm/recomp-guide
# License: MIT
#
# Usage:
#   ./run.sh                  # install / repair everything
#   ./run.sh --dry-run        # show what would be done
#   ./run.sh --yes            # do not ask for confirmation
#   ./run.sh --no-services    # do not install the systemd user services
#   ./run.sh --with-cli       # also install the OpenCode terminal CLI
#
set -Eeuo pipefail

SCRIPT_VERSION="2.3.1"
REPO_URL="https://github.com/nicobm/recomp-guide"
RAW_RUN_URL="https://raw.githubusercontent.com/nicobm/recomp-guide/main/run.sh"
OPENCODE_DESKTOP_RPM="https://opencode.ai/update/api/latest/desktop/opencode/opencode-desktop-linux-x86_64.rpm"
GHIDRA_COPR="davidgf/ghidra"
GITHUB_MCP_REPO="github/github-mcp-server"
GITHUB_MCP_TOOLSETS="repos,issues,pull_requests"
NPM_ALLOW_SCRIPTS="romdevtools,@kmamal/sdl,native-gles,@scarf/scarf,native-dawn"
MCP_REA_URL="http://127.0.0.1:8082/mcp"
MCP_ROMDEV_URL="http://127.0.0.1:7331/mcp"

ASSUME_YES=0
CONFIRM_INSTALL=0
DRY_RUN=0
INSTALL_SERVICES=1
UNINSTALL=0
TOKEN_RESET=0
INSTALL_GITHUB=1
WITH_CLI=0
MCP_VERIFY_FAILED=0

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
have() { command -v "$1" >/dev/null 2>&1; }

usage() {
  cat <<EOF
${C_BOLD}recomp-guide installer v${SCRIPT_VERSION}${C_RESET}

Installs OpenCode Desktop and the Ghidra/REA, romdev and GitHub MCP servers on Fedora Workstation.

${C_BOLD}Usage${C_RESET}
  ./run.sh [options]

${C_BOLD}Options${C_RESET}
  -y, --yes         Skip the uninstall confirmation
      --confirm     Ask before installing (default: no prompt)
      --dry-run     Print the plan and exit
      --uninstall   Stop and remove the systemd user services only
      --token-reset Remove the stored GitHub token and its OpenCode entry
      --no-services Do not install the systemd user services
      --no-github   Do not install the GitHub MCP server
      --with-cli    Also install the OpenCode terminal CLI
  -h, --help        Show this help

${C_BOLD}Requirements${C_RESET}
  Fedora Workstation (native dnf packages), a graphical session and sudo.

${C_BOLD}Repository${C_RESET}
  ${REPO_URL}
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    -y|--yes) ASSUME_YES=1; shift ;;
    --confirm) CONFIRM_INSTALL=1; shift ;;
    --dry-run) DRY_RUN=1; shift ;;
    --uninstall) UNINSTALL=1; shift ;;
    --token-reset) TOKEN_RESET=1; shift ;;
    --no-services) INSTALL_SERVICES=0; shift ;;
    --no-github) INSTALL_GITHUB=0; shift ;;
    --with-cli) WITH_CLI=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) die "Unknown option: $1 (use --help)" ;;
  esac
done

# ---------------------------------------------------------------------------
# Basic environment
# ---------------------------------------------------------------------------

[ -r /etc/os-release ] || die "Cannot read /etc/os-release"
# shellcheck disable=SC1091
. /etc/os-release
[ "${ID:-}" = "fedora" ] || die "This installer only supports Fedora (found: ${ID:-unknown})."

if [ -e /run/ostree-booted ]; then
  die "This installer requires Fedora Workstation with native dnf packages."
fi
have dnf || die "dnf is missing. This installer targets Fedora Workstation."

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
  local default="${2:-n}"
  local answer
  if [ "$default" = "y" ]; then
    printf '%s%s%s [Y/n] ' "$C_BOLD" "$1" "$C_RESET"
    read -r answer
    case "$answer" in
      ""|y|Y|yes|YES) return 0 ;;
      *) return 1 ;;
    esac
  else
    printf '%s%s%s [y/N] ' "$C_BOLD" "$1" "$C_RESET"
    read -r answer
    case "$answer" in
      y|Y|yes|YES) return 0 ;;
      *) return 1 ;;
    esac
  fi
}

pkg_available() {
  # Returns 0 if dnf can see the package.
  # stdin is /dev/null so dnf never waits for an invisible GPG-key prompt
  # (a third-party repo with a missing key can otherwise block the loop).
  dnf -q info "$1" </dev/null >/dev/null 2>&1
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

${C_BOLD}recomp-guide v${SCRIPT_VERSION}${C_RESET}
  Edition:   ${C_GREEN}workstation${C_RESET}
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

github_launcher = os.path.expanduser("~/.local/bin/recomp-start-github")
github_env = os.path.expanduser("~/.config/recomp-guide/github.env")
github_ready = os.path.exists(github_launcher)
if github_ready:
    github_ready = False
    try:
        with open(github_env, "r", encoding="utf-8", errors="ignore") as handle:
            for line in handle:
                if line.startswith("GITHUB_PERSONAL_ACCESS_TOKEN=") and line.split("=", 1)[1].strip():
                    github_ready = True
                    break
    except OSError:
        pass
if github_ready:
    servers["github"] = {
        "type": "local",
        "command": [github_launcher],
        "enabled": True,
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
  local merge_script="$HOME/.cache/recomp-guide/merge-opencode.py"
  write_merge_script "$merge_script"
  python3 "$merge_script" "$config_path"
}

npm_allow_scripts() {
  local npm_bin="$1"
  local major
  major="$("$npm_bin" --version 2>/dev/null | cut -d. -f1 || true)"
  # npm 11 blocks lifecycle scripts unless they are allow-listed.
  if [ -n "$major" ] && [ "$major" -ge 11 ] 2>/dev/null; then
    "$npm_bin" config set allow-scripts "$NPM_ALLOW_SCRIPTS" --location=user >/dev/null 2>&1 || true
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
    if systemctl --user enable recomp-mcp.service recomp-romdev.service 2>/dev/null &&
       systemctl --user restart recomp-mcp.service recomp-romdev.service 2>/dev/null; then
      ok "services enabled (recomp-mcp, recomp-romdev)"
    else
      warn "Could not enable the services automatically. Run:"
      warn "  systemctl --user enable --now recomp-mcp.service recomp-romdev.service"
    fi
  fi
}

uninstall_services() {
  local unit_dir="$HOME/.config/systemd/user"
  local units=(recomp-mcp.service recomp-romdev.service)
  local unit found=0

  if have systemctl; then
    systemctl --user disable --now "${units[@]}" 2>/dev/null || true
  fi

  for unit in "${units[@]}"; do
    if [ -f "$unit_dir/$unit" ]; then
      rm -f "$unit_dir/$unit"
      ok "removed $unit"
      found=1
    fi
    rm -f "$unit_dir/default.target.wants/$unit" 2>/dev/null || true
  done

  if [ "$found" -eq 0 ]; then
    warn "No recomp-guide service units found in $unit_dir"
  fi

  if have systemctl; then
    systemctl --user daemon-reload 2>/dev/null || true
    systemctl --user reset-failed 2>/dev/null || true
  fi
}

reset_github_token() {
  local env_file="$HOME/.config/recomp-guide/github.env"
  local config_path="$HOME/.config/opencode/opencode.json"

  if [ -f "$env_file" ]; then
    rm -f "$env_file"
    ok "removed $env_file"
  else
    warn "No stored token at $env_file"
  fi

  if [ -f "$config_path" ]; then
    if python3 - "$config_path" <<'PY'
import json
import os
import sys
import tempfile

path = sys.argv[1]
try:
    with open(path, "r", encoding="utf-8") as handle:
        data = json.load(handle)
except Exception as exc:
    print("warning: could not parse %s: %s" % (path, exc), file=sys.stderr)
    raise SystemExit(1)

servers = data.get("mcp", {}).get("servers") if isinstance(data, dict) else None
if not isinstance(servers, dict) or "github" not in servers:
    print("github entry not present in %s" % path)
    raise SystemExit(0)

del servers["github"]
directory = os.path.dirname(os.path.abspath(path))
fd, temporary = tempfile.mkstemp(prefix=".opencode-", suffix=".json", dir=directory)
try:
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    os.replace(temporary, path)
finally:
    if os.path.exists(temporary):
        os.unlink(temporary)
print("removed github entry from %s" % path)
PY
    then
      :
    else
      warn "Could not update $config_path"
    fi
  else
    warn "No OpenCode config at $config_path"
  fi

  warn "Restart OpenCode (or run /reload) to drop the running GitHub MCP."
  warn "To set a new token, run ./run.sh again."
  warn "This does not revoke the token on GitHub; delete it there if needed:"
  warn "  https://github.com/settings/personal-access-tokens"
}

write_doctor() {
  local target="$HOME/.local/bin/recomp-doctor"
  mkdir -p "$(dirname "$target")"

  cat > "$target" <<EOF
#!/usr/bin/env bash
set -uo pipefail
GHIDRA_DIR=$(printf '%q' "$GHIDRA_DIR")
echo "recomp-guide doctor · Fedora Workstation"
echo "  Ghidra: \$GHIDRA_DIR"
echo
echo "-- services --"
systemctl --user is-active recomp-mcp.service 2>/dev/null | sed 's/^/  recomp-mcp:    /'
systemctl --user is-active recomp-romdev.service 2>/dev/null | sed 's/^/  recomp-romdev: /'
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
printf "  github-mcp: "; test -x "\$HOME/.local/bin/github-mcp-server" && echo ready || echo missing
printf "  github tok: "; grep -q '^GITHUB_PERSONAL_ACCESS_TOKEN=.' "\$HOME/.config/recomp-guide/github.env" 2>/dev/null && echo configured || echo missing
echo
echo "-- HTTP --"
printf "  rea  /mcp:  "; if curl -fsS -m 5 -o /dev/null \\
  -H 'Accept: application/json, text/event-stream' \\
  -H 'Content-Type: application/json' \\
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"recomp-doctor","version":"1"}}}' \\
  http://127.0.0.1:8082/mcp 2>/dev/null; then echo "ok"; else echo "not running"; fi
printf "  romdev health: "; curl -s http://127.0.0.1:7331/healthz 2>/dev/null || echo "not running"; echo
EOF
  chmod +x "$target"
}

# ---------------------------------------------------------------------------
# MCP smoke test
# ---------------------------------------------------------------------------

mcp_probe() {
  curl -fsS -m 5 -o /dev/null \
    -H 'Accept: application/json, text/event-stream' \
    -H 'Content-Type: application/json' \
    -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"recomp-guide","version":"1"}}}' \
    "$1" 2>/dev/null
}

wait_for_mcp() {
  local url="$1" timeout="${2:-30}" i
  for ((i = 0; i < timeout; i++)); do
    if mcp_probe "$url"; then
      return 0
    fi
    sleep 1
  done
  return 1
}

port_open() {
  local port="$1"
  if have ss; then
    ss -ltn 2>/dev/null | awk '{ print $4 }' | grep -qE "[:.]${port}$"
  else
    (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null
  fi
}

verify_mcp_stack() {
  local names=(rea romdev)
  local urls=("$MCP_REA_URL" "$MCP_ROMDEV_URL")
  local ports=(8082 7331)
  local launchers=("$HOME/.local/bin/recomp-start-mcp" "$HOME/.local/bin/recomp-start-romdev")
  local logdir="$HOME/.cache/recomp-guide"
  local pids=("" "")
  local failed=0 i pid

  mkdir -p "$logdir"
  log "Verifying the MCP servers"

  if [ "$INSTALL_SERVICES" -eq 1 ]; then
    for i in 0 1; do
      if wait_for_mcp "${urls[$i]}" 30; then
        ok "${names[$i]} answers on ${urls[$i]}"
      else
        warn "${names[$i]} did not answer (unit recomp-${names[$i]}.service)"
        warn "  journalctl --user -u recomp-${names[$i]}.service -n 40"
        failed=1
      fi
    done
  else
    for i in 0 1; do
      if mcp_probe "${urls[$i]}"; then
        ok "${names[$i]} answers on ${urls[$i]}"
        continue
      fi
      if port_open "${ports[$i]}"; then
        warn "${names[$i]} is listening on ${ports[$i]} but did not answer the MCP probe"
        failed=1
        continue
      fi
      "${launchers[$i]}" >"$logdir/smoke-${names[$i]}.log" 2>&1 &
      pids[$i]=$!
    done

    for i in 0 1; do
      pid="${pids[$i]}"
      [ -n "$pid" ] || continue
      if wait_for_mcp "${urls[$i]}" 25; then
        ok "${names[$i]} answers on ${urls[$i]} (smoke test)"
      else
        warn "${names[$i]} did not answer; log: $logdir/smoke-${names[$i]}.log"
        failed=1
      fi
      kill "$pid" 2>/dev/null || true
      wait "$pid" 2>/dev/null || true
    done
  fi

  MCP_VERIFY_FAILED="$failed"
  return 0
}

# ---------------------------------------------------------------------------
# Workstation install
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

github_token_help() {
  cat >&2 <<EOF

GitHub MCP token (fine-grained, read-only):
  1. Open https://github.com/settings/personal-access-tokens/new
  2. Name: recomp-guide-mcp    Expiration: 90 days
  3. Repository access (you MUST pick one; empty = no access):
     - Public repositories (read-only): enough for public repos. GitHub hides
       the repository permissions because public read-only access is implicit.
     - All repositories, or Only select repositories: after selecting it,
       click "+ Add permissions" and add:
  ${C_YELLOW}${C_BOLD}       Contents, Issues, Pull requests${C_RESET}
       Set them to Read-only. Metadata is added automatically; you do not
       need to select it. "All repositories" also covers your private repos
       (read-only); "Only select" limits it.
  4. Generate the token (github_pat_...) and paste it below.
     Classic tokens also work, but they include write access.

EOF
}

setup_github_mcp() {
  [ "$INSTALL_GITHUB" -eq 1 ] || return 0
  local bin="$HOME/.local/bin/github-mcp-server"
  local launcher="$HOME/.local/bin/recomp-start-github"
  local env_file="$HOME/.config/recomp-guide/github.env"
  local arch_suffix=""

  log "Installing the GitHub MCP server"
  mkdir -p "$HOME/.local/bin"
  case "$ARCH" in
    x86_64) arch_suffix="Linux_x86_64" ;;
    aarch64) arch_suffix="Linux_arm64" ;;
    *)
      warn "GitHub MCP: unsupported architecture $ARCH; skipping"
      return 0
      ;;
  esac

  if [ -x "$bin" ]; then
    ok "github-mcp-server already installed"
  else
    local api="https://api.github.com/repos/$GITHUB_MCP_REPO/releases/latest"
    local tag version base tmp asset checksums expected actual
    if ! tag="$(curl -fsSL --max-time 30 "$api" | python3 -c 'import json,sys; print(json.load(sys.stdin)["tag_name"])' 2>/dev/null)"; then
      warn "Could not resolve the latest github-mcp-server release; skipping"
      return 0
    fi
    [ -n "$tag" ] || { warn "Empty github-mcp-server release tag; skipping"; return 0; }

    version="${tag#v}"
    asset="github-mcp-server_${arch_suffix}.tar.gz"
    checksums="github-mcp-server_${version}_checksums.txt"
    base="https://github.com/$GITHUB_MCP_REPO/releases/download/$tag"
    tmp="$(mktemp -d)"

    if ! curl -fsSL --retry 3 --max-time 180 -o "$tmp/$asset" "$base/$asset" ||
       ! curl -fsSL --retry 3 --max-time 60 -o "$tmp/$checksums" "$base/$checksums"; then
      warn "Could not download github-mcp-server $tag; skipping"
      rm -rf "$tmp"
      return 0
    fi

    expected="$(awk -v f="$asset" '{ n=$2; sub(/^\*/, "", n); if (n == f) { print $1; exit } }' "$tmp/$checksums")"
    actual="$(sha256sum "$tmp/$asset" | awk '{print $1}')"
    if [ -z "$expected" ] || [ "$expected" != "$actual" ]; then
      warn "Checksum verification failed for $asset; skipping"
      rm -rf "$tmp"
      return 0
    fi

    if ! tar -xzf "$tmp/$asset" -C "$tmp" github-mcp-server ||
       ! install -m 0755 "$tmp/github-mcp-server" "$bin"; then
      warn "Could not install github-mcp-server; skipping"
      rm -rf "$tmp"
      return 0
    fi
    rm -rf "$tmp"
    ok "github-mcp-server $tag installed at $bin"
  fi

  "$bin" --version >/dev/null 2>&1 || warn "github-mcp-server does not run; check $bin"

  mkdir -p "$(dirname "$env_file")"
  chmod 700 "$(dirname "$env_file")" 2>/dev/null || true

  local token="${GITHUB_PERSONAL_ACCESS_TOKEN:-}"
  if [ -z "$token" ] && [ -s "$env_file" ]; then
    token="$(sed -n 's/^GITHUB_PERSONAL_ACCESS_TOKEN=//p' "$env_file" | head -n1)"
  fi
  if [ -z "$token" ] && [ -t 0 ]; then
    github_token_help
    printf 'Input is hidden: paste the token with Ctrl+Shift+V and press Enter.\n' >&2
    printf 'Nothing will appear while pasting.\n\n' >&2
    printf 'GitHub token (hidden, Enter to skip): ' >&2
    IFS= read -rs token || token=""
    printf '\n' >&2
    if [ -n "$token" ]; then
      printf '[ok] Token captured: %d characters (hidden).\n' "${#token}" >&2
    fi
  fi

  if [ -n "$token" ]; then
    case "$token" in
      github_pat_*) ok "Fine-grained token detected" ;;
      ghp_*) warn "Classic token detected: it includes write access; prefer a fine-grained read-only token." ;;
    esac
    ( umask 077; printf 'GITHUB_PERSONAL_ACCESS_TOKEN=%s\n' "$token" > "$env_file" )
    chmod 600 "$env_file"
    ok "GitHub token stored in $env_file"
  else
    warn "No GitHub token configured; github MCP will not be added to OpenCode."
    warn "  Fine-grained, read-only: Contents, Issues, Pull requests (Metadata is automatic)."
    warn "  https://github.com/settings/personal-access-tokens/new"
    warn "  Then re-run ./run.sh, or write $env_file and chmod 600."
  fi
  unset token

  cat > "$launcher" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
env_file="$HOME/.config/recomp-guide/github.env"
if [ -f "$env_file" ]; then
  GITHUB_PERSONAL_ACCESS_TOKEN="$(sed -n 's/^GITHUB_PERSONAL_ACCESS_TOKEN=//p' "$env_file" | head -n1)"
  export GITHUB_PERSONAL_ACCESS_TOKEN
fi
if [ -z "${GITHUB_PERSONAL_ACCESS_TOKEN:-}" ]; then
  echo "recomp-start-github: missing GITHUB_PERSONAL_ACCESS_TOKEN in $env_file" >&2
  exit 1
fi
exec "$HOME/.local/bin/github-mcp-server" stdio --read-only --toolsets repos,issues,pull_requests
EOF
  chmod +x "$launcher"
  ok "Launcher: recomp-start-github (read-only)"
}

install_workstation() {
  log "Installing base packages"
  run_sudo dnf install -y --setopt=install_weak_deps=False \
    dnf-plugins-core git curl tar unzip procps-ng python3 uv \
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
    run_sudo dnf install -y --setopt=install_weak_deps=False "$java_pkg"
    ok "JDK installed: $java_pkg"
  else
    warn "No JDK package found. Ghidra needs Java 21+."
  fi

  log "Installing Node.js 24 packages when available"
  if pkg_available nodejs24; then
    run_sudo dnf install -y --setopt=install_weak_deps=False nodejs24 nodejs24-npm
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

  log "Installing the OpenCode desktop GUI (native RPM)"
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
    uv tool install mcp-proxy || warn "mcp-proxy installation failed; retry when the network is back"
  fi

  log "Installing REA"
  npm config set prefix "$HOME/.npm-global"
  if ! npm install --global rea-agents; then
    warn "npm install rea-agents failed; keeping the existing installation"
  fi

  if [ -x "$HOME/.npm-global/bin/rea" ]; then
    log "Installing the REA agent skill"
    "$HOME/.npm-global/bin/rea" setup --yes --skill-client opencode || \
      warn "Could not install the REA skill; run: rea setup --yes --skill-client opencode"
  fi

  log "Installing romdevtools"
  local node24=""
  if have npm-24; then
    npm_allow_scripts npm-24
    npm-24 config set prefix "$HOME/.npm-global"
    if ! npm-24 install --global romdevtools; then
      warn "npm install romdevtools failed; keeping the existing installation"
    fi
    node24="/usr/bin/node-24"
  elif have node && [ "$(node -p 'process.versions.node.split(".")[0]')" -ge 24 ]; then
    npm_allow_scripts npm
    npm config set prefix "$HOME/.npm-global"
    if ! npm install --global romdevtools; then
      warn "npm install romdevtools failed; keeping the existing installation"
    fi
    node24="$(command -v node)"
  else
    warn "Node 24 is required for romdevtools and was not found."
  fi

  if [ -n "$node24" ] && [ -f "$HOME/.npm-global/lib/node_modules/romdevtools/src/mcp/server.js" ]; then
    cat > "$HOME/.local/bin/romdev-server" <<EOF
#!/bin/sh
exec "$node24" "\$HOME/.npm-global/lib/node_modules/romdevtools/src/mcp/server.js" "\$@"
EOF
    chmod +x "$HOME/.local/bin/romdev-server"
    ok "romdev-server launcher created with $node24"
  else
    warn "romdev-server launcher not created: romdevtools is missing"
  fi

  setup_github_mcp

  log "Writing OpenCode configuration"
  local config_path="$HOME/.config/opencode/opencode.json"
  merge_opencode_config "$config_path"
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
  write_doctor
  ok "Launchers: recomp-start-mcp, recomp-start-romdev, recomp-doctor"

  if [ "$INSTALL_SERVICES" -eq 1 ]; then
    write_service_units
  fi

  log "Running rea doctor (informational)"
  if [ -x "$HOME/.npm-global/bin/rea" ]; then
    GHIDRA_INSTALL_DIR="$GHIDRA_DIR" "$HOME/.npm-global/bin/rea" doctor --provider ghidra || \
      warn "rea doctor reported a problem"
  fi

  verify_mcp_stack
}

# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

mkdir -p "$HOME/.cache/recomp-guide"
LOG_FILE="$HOME/.cache/recomp-guide/install-$(date +%Y%m%d-%H%M%S).log"
exec > >(tee -a "$LOG_FILE") 2>&1

say_common
echo -e "  Repo:      ${REPO_URL}\n"

if [ "$UNINSTALL" -eq 1 ]; then
  if [ "$DRY_RUN" -eq 1 ]; then
    log "Uninstall plan (services only)"
    for unit in recomp-mcp.service recomp-romdev.service; do
      if [ -f "$HOME/.config/systemd/user/$unit" ]; then
        printf '  remove %s\n' "$unit"
      else
        printf '  missing %s\n' "$unit"
      fi
    done
    echo
    dim "Dry run: nothing was changed."
    exit 0
  fi

  confirm "Stop and remove the recomp-guide user services?" || {
    log "Cancelled."
    exit 0
  }
  uninstall_services
  exit 0
fi

if [ "$TOKEN_RESET" -eq 1 ]; then
  if [ "$DRY_RUN" -eq 1 ]; then
    log "Token reset plan"
    if [ -f "$HOME/.config/recomp-guide/github.env" ]; then
      printf '  remove %s\n' "$HOME/.config/recomp-guide/github.env"
    else
      printf '  missing %s\n' "$HOME/.config/recomp-guide/github.env"
    fi
    printf '  remove github entry from %s\n' "$HOME/.config/opencode/opencode.json"
    echo
    dim "Dry run: nothing was changed."
    exit 0
  fi

  confirm "Remove the stored GitHub token and its OpenCode entry?" || {
    log "Cancelled."
    exit 0
  }
  reset_github_token
  exit 0
fi

if [ "$DRY_RUN" -eq 1 ]; then
  cat <<EOF
Plan for Fedora Workstation:
  1. Install dnf-plugins-core, git, curl, tar, unzip, procps-ng, python3, uv,
     nodejs, npm, mesa-libEGL and mesa-libGLES (without weak dependencies).
  2. Install a JDK (25, 21 or latest).
  3. Install nodejs24 + nodejs24-npm.
  4. Enable COPR ${GHIDRA_COPR}, install ghidra (fallback: official ZIP in /opt/ghidra).
  5. Install the OpenCode desktop GUI (RPM): ${OPENCODE_DESKTOP_RPM}
  6. $( [ "$WITH_CLI" -eq 1 ] && printf 'Also install the OpenCode terminal CLI.' || printf 'Skip the terminal CLI (use --with-cli to add it).' )
  7. Install mcp-proxy (uv), rea-agents + the REA skill, romdevtools (npm-24).
  8. Create ~/.local/bin/romdev-server.
  9. $( [ "$INSTALL_GITHUB" -eq 1 ] && printf 'Install the GitHub MCP server (read-only, token in a 600 file).' || printf 'Skip the GitHub MCP server (--no-github).' )
 10. Write ~/.config/opencode/opencode.json.
 11. Create ~/.local/bin/recomp-start-mcp, recomp-start-romdev, recomp-start-github and recomp-doctor.
 12. $( [ "$INSTALL_SERVICES" -eq 1 ] && printf 'Install and start the systemd user services.' || printf 'Skip the systemd user services (--no-services).' )
 13. Smoke-test both MCP endpoints.
EOF
  echo
  dim "Dry run: nothing was changed."
  exit 0
fi

if [ "$CONFIRM_INSTALL" -eq 1 ]; then
  confirm "Install and configure the Fedora Workstation environment?" y || {
    log "Cancelled."
    exit 0
  }
fi

install_workstation

echo
if [ "$MCP_VERIFY_FAILED" -eq 0 ]; then
  ok "Done. The MCP servers answered the smoke test."
else
  warn "Done, but at least one MCP server did not answer the smoke test."
fi
cat <<EOF

${C_BOLD}Next steps${C_RESET}
  1. Check the MCP services (the installer leaves them running):
       systemctl --user status recomp-mcp recomp-romdev
       # or in two terminals:
       ~/.local/bin/recomp-start-mcp
       ~/.local/bin/recomp-start-romdev

  2. Check the environment:
       ~/.local/bin/recomp-doctor

  3. Open the OpenCode desktop app (menu → OpenCode) and run /reload, then /mcp.
     If the app was already open before the servers started, opencode caches the
     failure: restart the app (or run /reload) with the servers already running.
     On Workstation the GUI binary is /opt/OpenCode/ai.opencode.

  4. Smoke test:
       "Use rea to open /usr/bin/ls and show me the binary_overview."

${C_BOLD}Config${C_RESET}
  $HOME/.config/opencode/opencode.json

${C_BOLD}Docs${C_RESET}
  ${REPO_URL}
  ${RAW_RUN_URL}

EOF
