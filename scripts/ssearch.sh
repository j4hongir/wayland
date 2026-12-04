#!/bin/bash
set -euo pipefail

SCREENSHOT_DIR="${SCREENSHOT_DIR:-$HOME/Pictures/screens}"
export SCREENSHOT_DIR
OCR_LANG="${OCR_LANG:-rus+eng}"

die() { printf 'ss-search: %s\n' "$*" >&2; exit 1; }

if [[ "${1:-}" == "--index" ]]; then
    mapfile -t pngs < <(
        find "$SCREENSHOT_DIR" -name "screenshot-*.png" -type f | sort \
        | while IFS= read -r png; do
            [[ -f "${png%.png}.txt" ]] || echo "$png"
        done
    )
    total=${#pngs[@]}
    (( total == 0 )) && { printf 'nothing to index\n'; exit 0; }
    printf '%s\n' "${pngs[@]}" \
    | xargs -P "$(nproc)" -I{} bash -c '
        out="${1%.png}.txt"
        tesseract "$1" - -l '"$OCR_LANG"' --psm 3 2>/dev/null \
            | grep -v "^[[:space:]]*$" \
            | sed "s/[[:space:]]\+/ /g; s/^ //; s/ $//" \
            > "$out" || true
    ' _ {}
    printf 'done. indexed %d files\n' "$total"
    exit 0
fi

[[ -d "$SCREENSHOT_DIR" ]] || die "directory not found: $SCREENSHOT_DIR"
exec python3 "$(dirname -- "$0")/ssearch.py" "$@"
