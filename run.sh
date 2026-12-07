#!/usr/bin/env bash
# Launch the desktop overlay app.
#
#   ./run.sh                normal start
#   QTSRCPY_ROOT=/path ./run.sh   when the QtScrcpy checkout is somewhere else
set -u
cd "$(dirname "$0")" || exit 1

if [ -f .venv/bin/activate ]; then
    # shellcheck disable=SC1091
    . .venv/bin/activate
fi

exec python3 -m pubgm_overlay "$@"
