# Steam Art Fix

Fix missing or ugly Steam library artwork and blank GOverlay covers on Linux, using art from the
[SteamGridDB](https://www.steamgriddb.com) community.

Older Steam games often have no proper library cover: Steam shows a stretched banner on a blurred
background instead, and the game's page has no logo. Tools that read Steam's covers, such as
[GOverlay](https://github.com/benjamimgois/goverlay), can show blank tiles. Steam Art Fix finds these
games and gives them proper art. You pick the images, or let it choose the top-rated ones.

## Screenshots

**A game that needed fixing, now fixed.** Cover, background, logo and wide cover all come from SteamGridDB:

![A fixed game](screenshots/fixed-game.png)

**A game that already has good art from Steam.** Nothing to fix, so every piece shows "Steam's own":

![Steam's own art](screenshots/steam-art.png)

**SteamGridDB API key.** Add your free key and test it in Preferences:

![API key](screenshots/api-key.png)

**Steam detection.** Steam, its libraries and your games are found automatically:

![Steam detection](screenshots/steam-detect.png)

## Features

- **Library view** with every installed Steam game, across all your library drives
- **Status dots:** orange means the game needs attention, green means you fixed it
- **Four kinds of art per game:** cover, background (hero), logo and wide cover
- **Choose…** opens a gallery of SteamGridDB options, which you can filter by style
- **Auto-fix:** select several games and fix them all in one go
- **GOverlay support:** gives GOverlay your covers and repairs the covers it can't show
- **Maintenance:** puts your art back if Steam replaces it after an update
- **Safe:** keeps Steam's own files as backups, and **Reset** or **Undo all** takes a game back to Steam's art
- **Steam handling:** offers to close Steam before changing files and to start it again afterwards
- **Terminal command** (`steam-art-fix`) for scripts. It shares its data with the app.

## Requirements

- Linux with Steam, either the native package or Steam from Flathub
- Python 3.10 or newer
- A free [SteamGridDB API key](https://www.steamgriddb.com/profile/preferences/api)

## Install

Download `Steam-Art-Fix-<version>.tar.gz` from the
[latest release](https://github.com/BigBossAMJ/steam-art-fix/releases/latest), then:

```sh
tar xzf Steam-Art-Fix-*.tar.gz
bash steam-art-fix-app/install.sh
```

Or from a clone of this repository:

```sh
git clone https://github.com/BigBossAMJ/steam-art-fix.git
cd steam-art-fix
bash install.sh
```

The installer is per user and never changes system files:

| System | What the installer does |
|---|---|
| Arch, CachyOS, Manjaro… | Offers to install `pyside6` and `qt6-imageformats` with pacman |
| Bazzite, SteamOS, Fedora Atomic, others | Downloads PySide6 (about 100 MB) into the app's own folder, one time |

Then open **Steam Art Fix** from your app menu. On first start it asks for your SteamGridDB key.

To uninstall, run `bash ~/.local/share/steam-art-fix-app/uninstall.sh`. Art you applied stays in Steam
until you reset it.

## Using it

1. Set the filter to **Needs attention** to see the games that need fixing.
2. Click a game. **Choose…** picks a specific image and **Reset** goes back to Steam's own.
3. To fix many games at once, select them with Ctrl- or Shift-click and click **Auto-fix selected**.
4. After big Steam updates, click **Run maintenance**.
5. If you use GOverlay, right-click its game grid and choose **Refresh game library**.

**Preferences** (in the toolbar):

| Page | What you can set |
|---|---|
| SteamGridDB | API key, with a button to test it |
| Artwork | What Auto-fix changes and which style it prefers (for example Material or Official logos) |
| Steam | Steam folder, and whether to close Steam automatically before changes |
| GOverlay | Whether maintenance repairs GOverlay covers |
| Storage | Where downloads are kept, and a button to clean up unused ones |

## Terminal command

```sh
steam-art-fix key <API-KEY>               # save your key
steam-art-fix                             # maintenance
steam-art-fix add <AppID|name>...         # fix games (name can be part of the title)
steam-art-fix add --only goverlay <game>  # only the GOverlay tile, leave Steam as it is
steam-art-fix remove <AppID|name>...      # back to Steam's own art
steam-art-fix list [text]                 # installed games, AppIDs and status
```

Add `--dry-run` to any command to see what it would do, or `--force` to download fresh art. The
command uses SteamGridDB's top-rated art. Style preferences apply only in the app.

## How it works

- **Games:** it reads Steam's `libraryfolders.vdf` and each library's `appmanifest_*.acf` files.
  Proton and runtimes are skipped.
- **Steam art:** it uses Steam's own custom-artwork files in
  `userdata/<user>/config/grid/` (`<AppID>p`, `_hero`, `_logo`, and plain `<AppID>` for the wide
  cover). Steam keeps these through game updates.
- **GOverlay:** it writes the cover to GOverlay's cache (`~/.cache/goverlay/covers`) and to Steam's
  `appcache/librarycache/<AppID>/library_600x900.jpg`, which GOverlay reads first. The original is
  kept as a `.bak` file. Covers GOverlay can't read, such as progressive JPEGs or other formats
  saved with a `.jpg` name, are re-saved as plain JPEGs.
- **Data:** your key and settings are in `~/.config/steam-art-fix/`. Downloaded art is in
  `~/.local/share/steam-art-fix/`, so maintenance can put fixes back without going online.

## FAQ

**Steam still shows the old art.** Steam loads artwork when it starts, so restart it.

**GOverlay still shows a blank tile.** Refresh its game library: right-click the grid and choose
**Refresh game library**.

**Can it change the small icons?** No. Steam only allows custom icons for non-Steam shortcuts.

**Does it upload anything?** No. It only downloads art from SteamGridDB using your key.

## Credits

Artwork © its creators on [SteamGridDB](https://www.steamgriddb.com). Please support the site.

Built with [Qt for Python (PySide6)](https://doc.qt.io/qtforpython/), which is under the LGPLv3.
PySide6 is not included in this project: the installer gets it from your system's packages or PyPI.

Steam Art Fix is not affiliated with or endorsed by Valve, Steam, SteamGridDB or GOverlay.

## License

MIT. See [LICENSE](LICENSE).
