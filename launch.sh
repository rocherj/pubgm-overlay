#!/usr/bin/env bash
# Start the patched QtScrcpy and place its mirror window on the game screen.
#
# Environment variables (all optional):
#   QTSCRCPY_ROOT  directory of the patched QtScrcpy build
#                  (default: first of $PWD, ~/Documents/qtscrcpy-pubgm)
#   MIRROR_X       top-left corner of the mirror window (default 0)
#   MIRROR_Y       default 0
#   MIRROR_W       default 2560
#   MIRROR_H       default 1440
#
# The window is borderless and sized to the screen instead of using real
# fullscreen: on Wayland a FULLSCREEN window is promoted to a higher KWin layer
# and the always-on-top overlay would be hidden behind it.
set -u

here="$(cd "$(dirname "$0")" && pwd)"

QTSCRCPY_ROOT=${QTSCRCPY_ROOT:-$here/../qtscrcpy-pubgm}
if [ ! -x "$QTSCRCPY_ROOT/output/x64/Release/QtScrcpy" ]; then
    QTSCRCPY_ROOT=${QTSCRCPY_ROOT_ALT:-$HOME/Documents/qtscrcpy-pubgm}
fi
APP="$QTSCRCPY_ROOT/output/x64/Release/QtScrcpy"
if [ ! -x "$APP" ]; then
    echo "Patched QtScrcpy not found. Set QTSCRCPY_ROOT to its directory." >&2
    exit 1
fi

MIRROR_X=${MIRROR_X:-0}
MIRROR_Y=${MIRROR_Y:-0}
MIRROR_W=${MIRROR_W:-2560}
MIRROR_H=${MIRROR_H:-1440}

if pgrep -x QtScrcpy >/dev/null 2>&1; then
    echo "QtScrcpy is already running."
    exit 0
fi

cd "$QTSCRCPY_ROOT" || exit 1
"$APP" "$@" &
APP_PID=$!

if command -v kdotool >/dev/null 2>&1; then
    # the mirror window is titled after the phone serial
    WIN=""
    for _ in $(seq 1 80); do
        WIN=$(kdotool search --name '^Phone-' 2>/dev/null | head -n 1)
        [ -n "$WIN" ] && break
        sleep 0.25
    done

    if [ -n "$WIN" ]; then
        sleep 0.4
        kdotool windowstate --add SKIP_TASKBAR "$WIN" || true
        kdotool windowmove "$WIN" "$MIRROR_X" "$MIRROR_Y" || true
        sleep 0.3
        kdotool windowsize "$WIN" "$MIRROR_W" "$MIRROR_H" || true
    fi
fi

wait "$APP_PID"
