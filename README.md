# pubgm-overlay

Play a mobile game on the computer with a keyboard and mouse. The phone stays
connected over USB, its screen is streamed to the desktop by QtScrcpy, and this
application turns that stream into a playable session: the game is driven by the
PC keyboard and mouse instead of the touchscreen, while the phone keeps rendering
and running it.

It wraps a patched build of QtScrcpy in a small Qt window: it starts and stops the
session, writes the key bindings and the mouse sensitivity into the QtScrcpy keymap,
draws a click-through overlay with a crosshair and the pressed key markers, records
the session, routes the phone audio to the PC, and shows the decoding frame rate and
the adb round trip in its status bar. It targets Linux desktops running KDE Plasma
on Wayland, with the phone connected over USB.

The application does not read the game memory and does not inject anything into the
game process. It only drives QtScrcpy (files, adb) and paints its own window.

## Requirements

Arch Linux and derivatives (tested on CachyOS):

```
sudo pacman -S --needed base-devel cmake ninja python python-pyqt6 python-evdev ffmpeg
```

`kdotool` is used to place and stack the windows; it is an AUR package:

```
paru -S kdotool
```

The mirror itself comes from the patched QtScrcpy build, which is a separate
repository (`qtscrcpy-pubgm`) and has its own requirements (Qt 6 Widgets, Network,
Multimedia, OpenGL and OpenGLWidgets, plus FFmpeg).

Global key detection reads `/dev/input` directly, so the user account must belong to
the `input` group. Log out and back in after adding it:

```
sudo usermod -aG input "$USER"
```

## Quick install

The primary path is the package. Both repositories ship a `PKGBUILD`.

1. Build and install the patched mirror:

```
git clone https://github.com/rocherj/qtscrcpy-pubgm
cd qtscrcpy-pubgm
makepkg -si
```

2. Build and install the application:

```
git clone https://github.com/rocherj/pubgm-overlay
cd pubgm-overlay
makepkg -si
```

3. Start it from the application menu ("PUBGM-Overlay") or with:

```
pubgm-overlay
```

When the package is published on the AUR, step 2 becomes `paru -S pubgm-overlay`.
Without a package manager, `./install.sh` installs the Python requirements into a
local virtual environment and writes a desktop entry; the patched mirror still has
to be built from source, which is unavoidable because the patches are part of it.

## Usage

The application keeps three things in sync with QtScrcpy: the keymap JSON, its own
`userdata.ini`, and two small files in `~/.cache/pubgm-overlay`. The patched QtScrcpy
reads those files every 300 ms (`commands`) and writes the other one (`status`), so a
binding change is applied without restarting the session.

The window has four pages:

| Session | Aim |
|---|---|
| <img src="docs/screenshot-session.png" width="420" alt="Session page: start, stop and restart the mirror, recording and phone audio"> | <img src="docs/screenshot-aim.png" width="420" alt="Aim page: mouse sensitivity and crosshair"> |

| Overlay | Controls |
|---|---|
| <img src="docs/screenshot-overlay.png" width="420" alt="Overlay page: key overlay, profile and target window"> | <img src="docs/screenshot-controls.png" width="420" alt="Controls page: modes, movement, combat and weapon bindings"> |

Build location. The application looks for the mirror in this order: `QTSRCPY_ROOT`,
then a sibling `../qtscrcpy-pubgm` checkout, then `~/Documents/qtscrcpy-pubgm`, then
`/opt/qtscrcpy-pubgm` (the package location). Both layouts are accepted: a source
checkout (`output/x64/Release/QtScrcpy`) and the packaged flat one (`QtScrcpy` at the
root of the directory).

```
QTSCRCPY_ROOT=/path/to/qtscrcpy-pubgm pubgm-overlay
```

Session. The Session page starts, stops and restarts the mirror. Stop kills the
QtScrcpy process, the scrcpy server running on the phone, the sndcpy helper and the
adb forwards; the control window stays open. The launcher of the mirror places its
window on the screen named by `MIRROR_X`, `MIRROR_Y`, `MIRROR_W`, `MIRROR_H` (see
`launch.sh`); a borderless window is used instead of real fullscreen because a
fullscreen window is promoted to a higher layer by KWin and the overlay would end up
behind it.

Configuration. Everything is stored in `~/.config/pubgm-overlay/config.json`; the
file `defaults.json` next to it is the snapshot taken on the first launch and is what
the "Default" buttons and "Reset All" restore.

Two settings are machine dependent and empty by default:

- `overlay.mirror_geometry` (`"x,y,w,h"`): forces the mirror window to that rectangle
  on every tick. Set it when the mirror or the overlay must stay clear of a panel.
- `overlay.window_name`: pattern used to find the mirror window, `^Phone-` by default.

Overlay. The Overlay page shows the markers of the bound keys, with hold or toggle
behaviour for the crosshair. "Follow the game (auto)" uses the profile that the
patched QtScrcpy detects from the image (pedestrian, driver, passenger) instead of
the manual choice. The crosshair uses `crosshair.png`: the one next to the mirror build when
present, the image shipped here otherwise. It is rotated by `crosshair.rotation`
degrees and sized as a percentage of the overlay height (`crosshair.image_scale`).

Bindings and sensitivity. Both pages write into the keymap JSON of the running
session and then ask QtScrcpy to reload it, which is the same call its own "apply"
button performs. The keymap used is taken from
`~/.local/share/QtScrcpy/QtScrcpy/keymap/gameforpeace.json` when it exists, and from
the checkout otherwise. `keymaps/gameforpeace.json` in this repository is a starting
point with AZERTY bindings calibrated for a 2712x1220 phone: the normalised button
positions are valid for that aspect ratio, so recalibrate them for another device or
import a profile.

Profiles. "Export profile..." writes a JSON with the crosshair, the aim mode, the
overlay look and every binding. "Import profile..." applies such a file and reports
the fields it rejected. Machine specific values (screen geometry, recording folder,
audio device, sensitivity) are not part of a profile.

Recording. QtScrcpy's own recorder is used. "Start recording with the session" writes
the record options before the session starts, so no click and no window focus is
needed; "One timestamped folder per session" groups the files in
`~/.config/pubgm-overlay/recordings/<YYYYmmdd_HHMMSS>/`. QtScrcpy names the file with
the date and the serial.

Phone audio. "Route audio" installs and starts the sndcpy helper, forwards
`tcp:28200` and plays the stream with `ffplay`; "Mute the phone speaker" sets the
media volume to 0 with `cmd audio set-volume 3 0` and restores the previous level when
the routing stops. The helper APK must sit next to the QtScrcpy binary
(`output/x64/Release/sndcpy.apk`).

Status bar. The decoding frame rate comes from QtScrcpy through the `status` file, the
`adb` figure is the round trip of `adb shell true`, measured in a worker thread.

## Supported platforms

| Component | Supported | Notes |
|---|---|---|
| Desktop | KDE Plasma 6 on Wayland | window placement and stacking go through `kdotool` (KWin) |
| Desktop | other Wayland compositors | not supported: no window manager control |
| Desktop | X11 | not tested |
| Phone | Android 11 and newer | scrcpy server requirement |
| Phone | any resolution | the shipped keymap is calibrated for 2712x1220 |
| Phone audio | Android with the sndcpy helper installed | MIUI and HyperOS need "Install via USB" enabled |
| Global keys | any keyboard | requires the `input` group and `evdev` |

## Troubleshooting

The overlay is behind the game. The mirror must not be in fullscreen: KWin moves a
fullscreen window above the "always on top" layer. Remove the fullscreen state, or let
the application do it by setting `overlay.mirror_geometry`; the patched QtScrcpy also
drops that state every second.

The overlay is on the wrong screen or too low. Check that
`kdotool search --name '^Phone-'` finds the mirror window, then set
`overlay.mirror_geometry` to the rectangle of the game screen.

The overlay disappears on F11. F11 puts the mirror in fullscreen, which hides the
overlay. The patched build removes the fullscreen state within one second; the window
already fills the screen, so F11 is not needed.

A binding does nothing after a change. The mirror must be the patched build, and the
session must be running. Check that `~/.cache/pubgm-overlay/commands` is consumed
(the file disappears) and look for `overlay ipc: keymap applied from` in the QtScrcpy
output.

The markers are offset. The keymap positions are normalised to the video frame. If
the phone aspect ratio differs from the keymap the markers drift; recalibrate the
positions in QtScrcpy or import a profile for that device.

No sound on the PC. `ffplay` must be available (`ffmpeg` package) and the sndcpy
helper installed. `INSTALL_FAILED_USER_RESTRICTED` means the phone refuses the APK:
enable "Install via USB" in the developer options, or use Bluetooth audio with the PC
as the sink.

The phone is not detected. Check `adb devices`, the udev rules for the vendor id, and
`adb kill-server` before starting the session again.

No global key state. The account is not in the `input` group, or the session was not
restarted after adding it. The application still works with Qt focus based capture.

## Contributing

The project is maintained by rocherj only. External pull requests are not accepted.
Issues are welcome: include the distribution, the phone model, the output of
`adb devices -l` and the QtScrcpy log lines that mention `overlay ipc`.

## License

MIT. See `LICENSE`. The patched QtScrcpy and QtScrcpyCore builds it drives are
Apache License 2.0; see `NOTICE` for the attribution.

## Disclaimer

For educational purposes only. Use at your own risk. The author is not responsible for any bans or damage caused by using this software
