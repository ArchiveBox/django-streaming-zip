#!/usr/bin/env bash
set -euo pipefail
url=$1
out=$2
mkdir -p "$out"
cat > bashrc <<'RC'
PS1='\[\e[1;36m\]downloads \[\e[1;32m\]$\[\e[0m\] '
RC

capture() {
    local name=$1 args=$2
    # Capture the real terminal after curl has received every header.
    xterm -u8 +lc -fa 'DejaVu Sans Mono' -fs 11 -geometry 94x12 -b 20 \
        -fg '#e2e8f0' -bg '#101923' -xrm 'XTerm*color10: #75d8a6' \
        -xrm 'XTerm*color14: #63d7ed' -e script -qefc 'bash --rcfile bashrc -i' "$name.log" &
    local term=$! window
    window=$(xdotool search --sync --onlyvisible --pid "$term" | head -1)
    xdotool windowfocus "$window"
    xdotool type --delay 2 "$args"
    xdotool key Return
    until [[ $(grep -ac "downloads " "$name.log") -eq 2 ]]; do
        kill -0 "$term"
        sleep 0.05
    done
    import -window "$window" "$out/$name.png"
    xdotool type --delay 2 'exit'
    xdotool key Return
    wait "$term"
}
capture headers "curl -fsSI $url"
grep -aq 'application/zip' headers.log
capture download "curl -fsS -D - -o earthquakes.zip $url"
grep -aq "application/zip" download.log
capture unzip "unzip -t earthquakes.zip"
grep -aq "No errors detected" unzip.log
