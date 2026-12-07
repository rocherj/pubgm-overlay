#!/usr/bin/env bash
# Install pubgm-overlay for the current user, without a package manager.
#
#   ./install.sh
#
# It creates a virtual environment next to this file, installs the Python
# requirements and writes a desktop entry that runs run.sh. On Arch based
# distributions use the PKGBUILD instead (see README).
set -eu

here="$(cd "$(dirname "$0")" && pwd)"
python=${PYTHON:-python3}

command -v "$python" >/dev/null 2>&1 || { echo "python3 not found" >&2; exit 1; }

"$python" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' \
    || { echo "python 3.10 or newer is required" >&2; exit 1; }

if [ ! -d "$here/.venv" ]; then
    "$python" -m venv "$here/.venv"
fi
"$here/.venv/bin/pip" install --upgrade pip
"$here/.venv/bin/pip" install -r "$here/requirements.txt"

data_home=${XDG_DATA_HOME:-$HOME/.local/share}
mkdir -p "$data_home/applications"
# The icon is referenced by absolute path because an uninstalled checkout does
# not place anything in the icon theme directories.
sed -e "s|@EXEC@|$here/run.sh|" -e "s|^Icon=.*|Icon=$here/pubgm_overlay/logo.png|" \
    "$here/pubgm-overlay.desktop.in" \
    > "$data_home/applications/pubgm-overlay.desktop"

cat <<MSG
Installed desktop entry: $data_home/applications/pubgm-overlay.desktop

Next steps:
  1. Build the patched QtScrcpy (see the qtscrcpy-pubgm repository) or point
     QTSCRCPY_ROOT at an existing build.
  2. Start the application:
       QTSCRCPY_ROOT=/path/to/qtscrcpy-pubgm $here/run.sh

Missing system packages on Arch based systems:
  pacman -S python-pyqt6 python-evdev ffmpeg
  kdotool is available from the AUR.
MSG
