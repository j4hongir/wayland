#!/usr/bin/env bash
set -euo pipefail

new_session() {
    if [[ -z ${TMUX:-} ]]; then
        exec tmux new-session
    fi
    local id
    id=$(tmux new-session -dP -F '#{session_id}')
    exec tmux switch-client -t "$id"
}

format=$'#{session_id}\t#{session_name}\t#{session_windows}\t#{?session_attached,attached,}'
if ! rows=$(tmux list-sessions -F "$format" 2>/dev/null); then
    new_session
fi

while [[ -n $rows ]]; do
    choice=$(FZF_DEFAULT_OPTS= FZF_DEFAULT_OPTS_FILE=/dev/null fzf --reverse --border=rounded --no-multi \
        --delimiter=$'\t' --with-nth=2.. --prompt='session > ' \
        --header='enter connect · ctrl-n new · ctrl-d delete · ctrl-r refresh' \
        --expect=ctrl-n,ctrl-d,ctrl-r \
        --preview='tmux list-windows -t {1} -F "#I  #W"' <<< "$rows") || exit 0
    key=${choice%%$'\n'*}
    row=${choice#*$'\n'}
    id=${row%%$'\t'*}
    case "$key" in
        ctrl-n) new_session ;;
        ctrl-r) ;;
        ctrl-d|'')
            [[ $id =~ ^\$[0-9]+$ ]] || exit 0
            if [[ $key == ctrl-d ]]; then
                name=${row#*$'\t'}
                printf 'delete %s? [y/N] ' "${name%%$'\t'*}" >&2
                IFS= read -r answer || exit 0
                if [[ $answer == [yY] ]]; then tmux kill-session -t "$id"; fi
            elif [[ -n ${TMUX:-} ]]; then
                exec tmux switch-client -t "$id"
            else
                exec tmux attach-session -t "$id"
            fi ;;
    esac
    rows=$(tmux list-sessions -F "$format" 2>/dev/null) || exit 0
done
