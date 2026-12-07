# Maintainer: rocherj
pkgname=pubgm-overlay
pkgver=1.1.0
pkgrel=1
pkgdesc="Control window and on-screen overlay for a mirrored Android game session"
arch=('any')
url="https://github.com/rocherj/pubgm-overlay"
license=('MIT')
depends=('python' 'python-pyqt6' 'python-evdev' 'ffmpeg' 'kdotool')
optdepends=(
  'qtscrcpy-pubgm: patched QtScrcpy build that provides the keymap IPC and the profile detection'
)
source=()
sha256sums=()
options=('!strip')

# The sources are the files of this repository, so there is nothing to extract.
package() {
  install -d "$pkgdir/usr/lib/$pkgname" "$pkgdir/usr/bin" \
             "$pkgdir/usr/share/applications" "$pkgdir/usr/share/$pkgname"

  cp -r "$startdir/$pkgname" "$pkgdir/usr/lib/$pkgname/"
  install -Dm644 "$startdir/keymaps/gameforpeace.json" \
                 "$pkgdir/usr/share/$pkgname/gameforpeace.json"
  install -Dm644 "$startdir/launch.sh" "$pkgdir/usr/lib/$pkgname/launch.sh"
  install -Dm644 "$startdir/$pkgname/logo.png" \
                 "$pkgdir/usr/share/icons/hicolor/512x512/apps/$pkgname.png"

  cat > "$pkgdir/usr/bin/$pkgname" <<'WRAPPER'
#!/bin/sh
PYTHONPATH="/usr/lib/pubgm-overlay${PYTHONPATH:+:$PYTHONPATH}" \
    exec python3 -m pubgm_overlay "$@"
WRAPPER
  chmod 755 "$pkgdir/usr/bin/$pkgname"

  sed 's|@EXEC@|/usr/bin/pubgm-overlay|' "$startdir/pubgm-overlay.desktop.in" \
      > "$pkgdir/usr/share/applications/$pkgname.desktop"
  chmod 644 "$pkgdir/usr/share/applications/$pkgname.desktop"

  install -Dm644 "$startdir/LICENSE" "$pkgdir/usr/share/licenses/$pkgname/LICENSE"
  install -Dm644 "$startdir/NOTICE" "$pkgdir/usr/share/licenses/$pkgname/NOTICE"
  install -Dm644 "$startdir/README.md" "$pkgdir/usr/share/doc/$pkgname/README.md"
}
