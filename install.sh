#!/usr/bin/env bash
# Installs Steam Art Fix (app + steam-art-fix terminal command) for your user only.
# Works on Arch/CachyOS (uses the system PySide6 package) and on immutable systems like
# Bazzite/SteamOS/Fedora Atomic (puts PySide6 in the app's own folder — no system changes).
set -e
SRC="$(cd "$(dirname "$0")" && pwd)"
DEST="$HOME/.local/share/steam-art-fix-app"
PY=python3
ask() { local a; read -r -p "$1 [Y/n] " a; [[ -z "$a" || "$a" =~ ^[Yy] ]]; }

command -v python3 >/dev/null || { echo "python3 is required."; exit 1; }

# Keep an existing private PySide6 between updates
KEEP_VENV=""
[ -x "$DEST/venv/bin/python3" ] && "$DEST/venv/bin/python3" -c 'import PySide6' 2>/dev/null && KEEP_VENV=1

if [ -n "$KEEP_VENV" ]; then
  MODE=venv
elif python3 -c 'import PySide6' 2>/dev/null; then
  MODE=system
elif command -v pacman >/dev/null && [ ! -e /run/ostree-booted ] && ! grep -q '^ID=steamos' /etc/os-release 2>/dev/null; then
  echo "Steam Art Fix needs PySide6 (Qt for Python)."
  if ask "Install pyside6 and qt6-imageformats with pacman (asks for your password)?"; then
    sudo pacman -S --needed pyside6 qt6-imageformats
    MODE=system
  else
    MODE=venv
  fi
else
  MODE=venv
fi

# Keep the venv aside while the app folder is replaced
[ -n "$KEEP_VENV" ] && mv "$DEST/venv" "/tmp/steam-art-fix-venv.$$"
rm -rf "$DEST"
mkdir -p "$DEST" "$HOME/.local/bin" "$HOME/.local/share/applications" "$HOME/.local/share/icons/hicolor/scalable/apps"
[ -n "$KEEP_VENV" ] && mv "/tmp/steam-art-fix-venv.$$" "$DEST/venv"

if [ "$MODE" = venv ] && [ -z "$KEEP_VENV" ]; then
  echo "Downloading PySide6 into the app's own folder (about 100 MB, one time)…"
  python3 -m venv "$DEST/venv" || { echo "Couldn't create a Python environment (python3 -m venv)."; exit 1; }
  "$DEST/venv/bin/python3" -m pip install --quiet --upgrade pip
  "$DEST/venv/bin/python3" -m pip install --quiet PySide6-Essentials
fi
[ "$MODE" = venv ] && PY="$DEST/venv/bin/python3"

cp -r "$SRC/steam_art_fix" "$SRC/uninstall.sh" "$DEST/"
{ echo "#!$( [ "$MODE" = venv ] && echo "$PY" || echo "/usr/bin/env python3" )"; tail -n +2 "$SRC/steam-art-fix-gui"; } > "$DEST/steam-art-fix-gui"
chmod +x "$DEST/steam-art-fix-gui" "$DEST/uninstall.sh"
ln -sf "$DEST/steam-art-fix-gui" "$HOME/.local/bin/steam-art-fix-gui"
install -m 755 "$SRC/steam-art-fix" "$HOME/.local/bin/steam-art-fix"
# remove the menu entry and icon of versions before 1.1.2
rm -f "$HOME/.local/share/applications/steam-art-fix.desktop" "$HOME/.local/share/icons/hicolor/scalable/apps/steam-art-fix.svg"
install -m 644 "$SRC/artfix.svg" "$HOME/.local/share/icons/hicolor/scalable/apps/artfix.svg"
# full path to the icon, so the menu and taskbar never depend on the icon theme
sed -e "s|@EXEC@|$DEST/steam-art-fix-gui|" -e "s|^Icon=.*|Icon=$DEST/steam_art_fix/icon.svg|" \
    "$SRC/artfix.desktop" > "$HOME/.local/share/applications/artfix.desktop"
update-desktop-database "$HOME/.local/share/applications" >/dev/null 2>&1 || true
gtk-update-icon-cache -q "$HOME/.local/share/icons/hicolor" >/dev/null 2>&1 || true
command -v kbuildsycoca6 >/dev/null && kbuildsycoca6 --noincremental >/dev/null 2>&1 || true

# The app is self-contained; the terminal command needs a few common tools
need=()
for t in curl file; do command -v $t >/dev/null || need+=("$t"); done
command -v magick >/dev/null || command -v ffmpeg >/dev/null || need+=("imagemagick or ffmpeg")

echo "Installed ($( [ "$MODE" = venv ] && echo "private PySide6" || echo "system PySide6" )). Open “Steam Art Fix” from the app menu, or run: steam-art-fix-gui"
echo "Terminal command: steam-art-fix   ·   Uninstall: $DEST/uninstall.sh"
[ ${#need[@]} -gt 0 ] && echo "Note: the steam-art-fix terminal command also needs: ${need[*]} (the app doesn't)."
case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) echo "Note: add ~/.local/bin to your PATH to use the commands (fish: fish_add_path ~/.local/bin)";; esac
exit 0
