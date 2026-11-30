#!/bin/bash
# app launcher: tofi in dmenu mode with lowercase names, fuzzy search and usage history

cache="${XDG_CACHE_HOME:-$HOME/.cache}/launcher-apps"
hist="${XDG_STATE_HOME:-$HOME/.local/state}/launcher-history"
old_hist="${XDG_STATE_HOME:-$HOME/.local/state}/tofi-drun-history"

IFS=: read -ra data_dirs <<< "${XDG_DATA_HOME:-$HOME/.local/share}:${XDG_DATA_DIRS:-/usr/local/share:/usr/share}"
dirs=()
for d in "${data_dirs[@]}"; do
    [[ -d "$d/applications" ]] && dirs+=("$d/applications")
done

# rebuild cache only when some applications dir changed
rebuild=0
[[ -s "$cache" ]] || rebuild=1
for d in "${dirs[@]}"; do
    [[ "$d" -nt "$cache" ]] && rebuild=1
done

if (( rebuild )); then
    mkdir -p "${cache%/*}"
    find "${dirs[@]}" -maxdepth 1 -name '*.desktop' -print0 2>/dev/null |
    xargs -0 awk -v desk="${XDG_CURRENT_DESKTOP:-sway}" '
        function flush() {
            if (file != "" && type == "Application" && name != "" && !skip && !(id in seen_id)) {
                seen_id[id] = 1
                n = tolower(name)
                if (!(n in seen_name)) { seen_name[n] = 1; print n "\t" id }
            }
        }
        FNR == 1 {
            flush()
            file = FILENAME; id = FILENAME; sub(".*/", "", id)
            name = ""; type = ""; skip = 0; insec = 0
        }
        /^\[/           { insec = ($0 == "[Desktop Entry]"); next }
        !insec          { next }
        /^Name=/        { if (name == "") name = substr($0, 6) }
        /^Type=/        { type = substr($0, 6) }
        /^(NoDisplay|Hidden)=true/ { skip = 1 }
        /^OnlyShowIn=/  {
            ok = 0; k = split(desk, ds, ":")
            for (i = 1; i <= k; i++) if (index(";" substr($0, 12), ";" ds[i] ";")) ok = 1
            if (!ok) skip = 1
        }
        END { flush() }
    ' > "$cache.tmp" && mv "$cache.tmp" "$cache"
fi

# carry over usage counts from tofi-drun once
if [[ ! -e "$hist" && -s "$old_hist" ]]; then
    mkdir -p "${hist%/*}"
    awk '{ c = $1; $1 = ""; sub(/^ /, ""); print c, tolower($0) }' "$old_hist" > "$hist"
fi

# start on the latin layout so typing works without switching first
swaymsg -q input type:keyboard xkb_switch_layout 0

choice=$(cut -f1 "$cache" |
    tofi --fuzzy-match true --require-match true --auto-accept-single false \
         --history true --history-file "$hist" 2>/dev/null)

[[ -z "$choice" ]] && exit 0

id=$(awk -F'\t' -v c="$choice" '$1 == c { print $2; exit }' "$cache")
[[ -n "$id" ]] && swaymsg -q exec "gtk-launch '${id%.desktop}'"
