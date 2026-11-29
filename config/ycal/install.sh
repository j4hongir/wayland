#!/usr/bin/env bash
# Install ycal into ~/.config/ycal and enable ycal.service. Safe to re-run.
#   install.sh          install or update
#   install.sh --check  check dependencies only
set -euo pipefail

src="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
dest="${XDG_CONFIG_HOME:-$HOME/.config}/ycal"
secrets="${XDG_CONFIG_HOME:-$HOME/.config}/waybar-ycal"
cache="${XDG_CACHE_HOME:-$HOME/.cache}/waybar-ycal"
unit="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/ycal.service"
files=(popup.py gcal.py theme.py toggle.sh install.sh LICENSE)

say() { printf ':: %s\n' "$*"; }

missing=()
need_py() { python3 -c "$1" >/dev/null 2>&1 || missing+=("$2"); }
if command -v python3 >/dev/null; then
    need_py 'import gi' python-gobject
    need_py 'import gi; gi.require_version("Gtk", "4.0"); from gi.repository import Gtk' gtk4
    need_py 'import gi; gi.require_version("Gtk4LayerShell", "1.0"); from gi.repository import Gtk4LayerShell' gtk4-layer-shell
    need_py 'import google.oauth2.credentials' python-google-auth
    need_py 'import google_auth_oauthlib' python-google-auth-oauthlib
    need_py 'import googleapiclient.discovery' python-google-api-python-client
else
    missing+=(python)
fi
command -v xdg-open >/dev/null || missing+=(xdg-utils)

if ((${#missing[@]})); then
    say "missing dependencies: ${missing[*]}"
    say "install with: sudo pacman -S --needed ${missing[*]}"
    exit 1
fi
# no grep -q: with pipefail it can kill fc-list with SIGPIPE
fc-list 2>/dev/null | grep -F "MartianMono NFP Cond" >/dev/null || say "font MartianMono NFP Cond not found, using fallback"
say "dependencies ok"
[[ ${1:-} == --check ]] && exit 0

if [[ $src != "$(mkdir -p "$dest" && cd "$dest" && pwd)" ]]; then
    rm -rf "$dest"
    mkdir -p "$dest"
    for f in "${files[@]}"; do
        install -m 644 "$src/$f" "$dest/$f"
    done
    say "copied to $dest"
fi
chmod 755 "$dest/popup.py" "$dest/toggle.sh" "$dest/install.sh"

mkdir -p "$secrets" "$cache"
chmod 700 "$secrets" "$cache"
for f in "$secrets/credentials.json" "$cache/token.json"; do
    [[ -e $f ]] && chmod 600 "$f"
done

if systemctl --user is-enabled waybar-ycal.service >/dev/null 2>&1 \
   || systemctl --user is-active waybar-ycal.service >/dev/null 2>&1; then
    systemctl --user disable --now waybar-ycal.service || true
    say "disabled waybar-ycal.service"
fi

unit_text="[Unit]
Description=ycal calendar popup
PartOf=graphical-session.target
After=graphical-session.target

[Service]
ExecStart=/usr/bin/python3 %h/.config/ycal/popup.py
Restart=on-failure
RestartSec=3

[Install]
WantedBy=graphical-session.target"
mkdir -p "$(dirname "$unit")"
if [[ ! -f $unit || $(cat "$unit") != "$unit_text" ]]; then
    printf '%s\n' "$unit_text" > "$unit"
    say "wrote $unit"
fi

systemctl --user daemon-reload
systemctl --user enable ycal.service >/dev/null 2>&1
if [[ -n ${WAYLAND_DISPLAY:-} ]]; then
    systemctl --user restart ycal.service
    say "restarted ycal.service"
fi

[[ -f $secrets/credentials.json ]] || say "place OAuth client credentials at $secrets/credentials.json"
say "done"
