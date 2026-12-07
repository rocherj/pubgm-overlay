"""Desktop overlay app for a QtScrcpy driven phone session.

Only overlay / UI / device-control features live here: no memory reading, no
game process hooking, no aim assistance. The overlay section is modelled after
pymew's overlay API surface (open / loop / draw) re-implemented with Qt so it can
coexist with a real Qt application window.
"""

from pathlib import Path

AUTHOR = "rocherj"
APP_NAME = "pubgm-overlay"
APP_TITLE = "PUBGM-Overlay"
__version__ = "1.1.0"

# Window and taskbar icon. It ships inside the package so an installed copy
# keeps the same icon as a source checkout.
LOGO_PATH = Path(__file__).resolve().parent / "logo.png"
