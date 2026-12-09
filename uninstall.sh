#!/usr/bin/env bash
# Removes the app and command. Your art, key and list of fixed games stay
# (~/.config/steam-art-fix, ~/.local/share/steam-art-fix) — delete those too to remove everything.
rm -f "$HOME/.local/bin/steam-art-fix-gui" "$HOME/.local/bin/steam-art-fix" \
      "$HOME/.local/share/applications/artfix.desktop" \
      "$HOME/.local/share/icons/hicolor/scalable/apps/artfix.svg" \
      "$HOME/.local/share/applications/steam-art-fix.desktop" \
      "$HOME/.local/share/icons/hicolor/scalable/apps/steam-art-fix.svg"
rm -rf "$HOME/.local/share/steam-art-fix-app"
update-desktop-database "$HOME/.local/share/applications" >/dev/null 2>&1 || true
echo "Steam Art Fix removed. Custom art you set in Steam stays until you reset it."
