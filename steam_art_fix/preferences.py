"""Preferences window for Steam Art Fix."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QIcon, QPalette
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QFrame, QGroupBox,
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton,
    QStackedWidget, QVBoxLayout, QWidget,
)

from . import __version__, core

SGDB_API_PAGE = "https://www.steamgriddb.com/profile/preferences/api"
STYLE_LABEL = {"": "Top rated (any style)", "alternate": "Alternate", "blurred": "Blurred", "white_logo": "White logo",
               "material": "Material", "no_logo": "No logo", "official": "Official", "white": "White",
               "black": "Black", "custom": "Custom"}
STEAM_RUNNING = [("ask", "Ask me every time"), ("close", "Close Steam automatically"),
                 ("continue", "Continue without closing Steam")]


def human_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n} B"


def dim(w: QWidget) -> QWidget:
    """Softer text colour that follows the light/dark theme."""
    pal = w.palette()
    c = pal.color(QPalette.ColorRole.WindowText)
    c.setAlpha(160)
    pal.setColor(QPalette.ColorRole.WindowText, c)
    w.setPalette(pal)
    return w


def heading(text: str, sub: str = "") -> QWidget:
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 8)
    t = QLabel(text)
    f = t.font()
    f.setPointSize(f.pointSize() + 4)
    f.setBold(True)
    t.setFont(f)
    lay.addWidget(t)
    if sub:
        s = QLabel(sub)
        s.setWordWrap(True)
        dim(s)
        s.setOpenExternalLinks(True)
        lay.addWidget(s)
    return w


def path_row(path: Path) -> QWidget:
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(0, 0, 0, 0)
    e = QLineEdit(str(path))
    e.setReadOnly(True)
    b = QPushButton(QIcon.fromTheme("document-open-folder"), "Open")
    b.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(path if path.exists() else path.parent))))
    h.addWidget(e)
    h.addWidget(b)
    return w


class PreferencesDialog(QDialog):
    PAGES = [("SteamGridDB", "network-server"), ("Artwork", "image-x-generic"), ("Steam", "steam"),
             ("GOverlay", "preferences-desktop-display"), ("Storage", "drive-harddisk"), ("About", "help-about")]

    def __init__(self, parent, welcome: bool = False):
        super().__init__(parent)
        self.setWindowTitle("Preferences — Steam Art Fix")
        self.resize(860, 600)
        self.settings = core.load_settings()
        self.steam_changed = False

        root = QVBoxLayout(self)
        body = QHBoxLayout()
        self.nav = QListWidget()
        self.nav.setFixedWidth(190)
        self.nav.setIconSize(QSize(22, 22))
        self.nav.setSpacing(2)
        self.stack = QStackedWidget()
        for title, icon in self.PAGES:
            QListWidgetItem(QIcon.fromTheme(icon, QIcon.fromTheme("preferences-other")), title, self.nav)
        builders = [self._page_sgdb, self._page_artwork, self._page_steam, self._page_goverlay,
                    self._page_storage, self._page_about]
        for b in builders:
            page = QWidget()
            lay = QVBoxLayout(page)
            lay.setContentsMargins(18, 8, 8, 8)
            b(lay)
            lay.addStretch()
            self.stack.addWidget(page)
        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.nav.setCurrentRow(0)
        body.addWidget(self.nav)
        line = QFrame()
        line.setFrameShape(QFrame.Shape.VLine)
        body.addWidget(line)
        body.addWidget(self.stack, 1)

        if welcome:
            banner = QLabel("<b>Welcome to Steam Art Fix!</b> To download artwork, add a free SteamGridDB API key below. "
                            "Everything else works out of the box — you can change it any time in Preferences.")
            banner.setWordWrap(True)
            banner.setStyleSheet("background: palette(highlight); color: palette(highlighted-text); "
                                 "padding: 10px; border-radius: 6px;")
            root.addWidget(banner)
        root.addLayout(body, 1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.save)
        bb.rejected.connect(self.reject)
        root.addWidget(bb)

    # ------------------------------------------------------------ pages
    def _page_sgdb(self, lay):
        lay.addWidget(heading("SteamGridDB account",
                              "Artwork comes from <a href='https://www.steamgriddb.com'>SteamGridDB</a>, a free "
                              "community library of game art. It needs a personal API key — it's free and takes a minute."))
        box = QGroupBox("API key")
        f = QVBoxLayout(box)
        row = QHBoxLayout()
        self.key = QLineEdit(core.get_key())
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setPlaceholderText("Paste your SteamGridDB API key")
        self.key.setClearButtonEnabled(True)
        eye = QAction(QIcon.fromTheme("view-visible"), "Show", self.key)
        eye.setCheckable(True)
        eye.toggled.connect(lambda on: self.key.setEchoMode(
            QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password))
        self.key.addAction(eye, QLineEdit.ActionPosition.TrailingPosition)
        test = QPushButton(QIcon.fromTheme("dialog-ok-apply"), "Test key")
        test.clicked.connect(self._test_key)
        row.addWidget(self.key, 1)
        row.addWidget(test)
        f.addLayout(row)
        self.key_status = QLabel()
        f.addWidget(self.key_status)
        get = QPushButton(QIcon.fromTheme("internet-web-browser"), "Get a free API key…")
        get.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(SGDB_API_PAGE)))
        steps = QLabel("1. Log in to SteamGridDB (with your Steam account is fine)<br>"
                       "2. Open <i>Preferences → API</i> and click <i>Generate API Key</i><br>"
                       "3. Paste it above and click <i>Test key</i>")
        dim(steps)
        h = QHBoxLayout()
        h.addWidget(get)
        h.addStretch()
        f.addLayout(h)
        f.addWidget(steps)
        lay.addWidget(box)
        note = QLabel("Your key is stored only on this computer, readable by you alone "
                      f"(<code>{core.KEYFILE}</code>).")
        note.setWordWrap(True)
        dim(note)
        lay.addWidget(note)

    def _page_artwork(self, lay):
        lay.addWidget(heading("Artwork", "Choose what Auto-fix changes and which style it prefers. "
                                         "You can always pick a specific image with Choose… on a game."))
        box = QGroupBox("Auto-fix changes")
        v = QVBoxLayout(box)
        self.piece_boxes = {}
        desc = {"portrait": "Cover — the tall picture in the library grid",
                "hero": "Background — the wide banner at the top of a game's page",
                "logo": "Logo — the game title shown over the background",
                "wide": "Wide cover — used in Recent Games and some views",
                "goverlay": "GOverlay tile — use the cover for GOverlay's game list too"}
        for p in ("portrait", "hero", "logo", "wide", "goverlay"):
            cb = QCheckBox(desc[p])
            cb.setChecked(p in self.settings["autofix_pieces"])
            self.piece_boxes[p] = cb
            v.addWidget(cb)
        lay.addWidget(box)

        box2 = QGroupBox("Preferred style")
        form = QFormLayout(box2)
        self.style_combos = {}
        for kind in ("portrait", "hero", "logo", "wide"):
            c = QComboBox()
            for st in ("",) + core.STYLES[kind]:
                c.addItem(STYLE_LABEL[st], st)
            i = c.findData(self.settings["preferred_style"].get(kind, ""))
            c.setCurrentIndex(max(i, 0))
            self.style_combos[kind] = c
            form.addRow(core.PIECE_LABEL[kind] + ":", c)
        hint = QLabel("If a game has nothing in your preferred style, the top-rated image is used.")
        dim(hint)
        form.addRow(hint)
        lay.addWidget(box2)

    def _page_steam(self, lay):
        lay.addWidget(heading("Steam", "Where Steam is installed and what to do when it's running."))
        box = QGroupBox("Steam folder")
        v = QVBoxLayout(box)
        h = QHBoxLayout()
        self.steam_path = QLineEdit(self.settings.get("steam_path") or "")
        auto = core.detect_steam()
        self.steam_path.setPlaceholderText(f"Automatic — {auto}" if auto else "Automatic (Steam not found)")
        self.steam_path.setClearButtonEnabled(True)
        browse = QPushButton(QIcon.fromTheme("document-open-folder"), "Browse…")
        browse.clicked.connect(self._browse_steam)
        h.addWidget(self.steam_path, 1)
        h.addWidget(browse)
        v.addLayout(h)
        self.steam_info = QLabel()
        self.steam_info.setWordWrap(True)
        v.addWidget(self.steam_info)
        self.steam_path.textChanged.connect(self._update_steam_info)
        self._update_steam_info()
        lay.addWidget(box)

        box2 = QGroupBox("When Steam is running")
        v2 = QVBoxLayout(box2)
        self.running = QComboBox()
        for val, label in STEAM_RUNNING:
            self.running.addItem(label, val)
        self.running.setCurrentIndex(max(self.running.findData(self.settings.get("steam_running", "ask")), 0))
        v2.addWidget(self.running)
        why = QLabel("Steam only loads new artwork when it starts, and it can overwrite cover files while running, "
                     "so closing it first is the safest choice.")
        why.setWordWrap(True)
        dim(why)
        v2.addWidget(why)
        lay.addWidget(box2)

    def _page_goverlay(self, lay):
        lay.addWidget(heading("GOverlay", "GOverlay shows game covers in its Games tab. Steam Art Fix can repair "
                                          "covers it fails to show and give it your chosen covers."))
        box = QGroupBox("Cover folders found")
        v = QVBoxLayout(box)
        found = core.gov_caches()
        if found:
            for d in found:
                v.addWidget(path_row(d))
        else:
            v.addWidget(QLabel("GOverlay isn't installed, or hasn't opened its Games tab yet."))
        lay.addWidget(box)
        self.repair = QCheckBox("Repair GOverlay covers when running maintenance")
        self.repair.setChecked(bool(self.settings.get("repair_goverlay", True)))
        lay.addWidget(self.repair)
        tip = QLabel("After changes, refresh GOverlay: right-click its game grid → Refresh game library.")
        dim(tip)
        lay.addWidget(tip)

    def _page_storage(self, lay):
        lay.addWidget(heading("Storage", "Downloaded artwork is kept so fixes can be put back without "
                                         "downloading again — even offline."))
        box = QGroupBox("Folders")
        form = QFormLayout(box)
        form.addRow("Downloaded art:", path_row(core.DATA))
        form.addRow("Settings and key:", path_row(core.CONF))
        lay.addWidget(box)
        self.usage = QLabel()
        lay.addWidget(self.usage)
        clean = QPushButton(QIcon.fromTheme("edit-clear-all"), "Clear unused downloads")
        clean.setToolTip("Removes art for games that no longer have any fix. Applied art is not touched.")
        clean.clicked.connect(self._clean)
        h = QHBoxLayout()
        h.addWidget(clean)
        h.addStretch()
        lay.addLayout(h)
        self._update_usage()
        cli = QLabel("The <code>steam-art-fix</code> terminal command uses the same data, so both stay in sync.")
        dim(cli)
        lay.addWidget(cli)

    def _page_about(self, lay):
        icon = QLabel()
        from .app import app_icon
        icon.setPixmap(app_icon().pixmap(96, 96))
        lay.addWidget(icon)
        lay.addWidget(heading(f"Steam Art Fix {__version__}",
                              "Fix missing or ugly Steam library artwork and blank GOverlay covers, "
                              "with art from the SteamGridDB community."))
        about = QLabel(
            "Released under the MIT License.<br><br>"
            "Artwork © its creators on <a href='https://www.steamgriddb.com'>SteamGridDB</a>.<br>"
            "Built with <a href='https://doc.qt.io/qtforpython/'>Qt for Python (PySide6)</a>, LGPLv3.<br>"
            "Not affiliated with or endorsed by Valve, Steam, SteamGridDB or GOverlay.<br><br>"
            f"Steam folder in use: <code>{core.STEAM}</code>")
        about.setOpenExternalLinks(True)
        about.setWordWrap(True)
        lay.addWidget(about)

    # ------------------------------------------------------------ helpers
    def _browse_steam(self):
        d = QFileDialog.getExistingDirectory(self, "Choose the Steam folder (the one containing steamapps)",
                                             self.steam_path.text() or str(Path.home()))
        if d:
            self.steam_path.setText(d)

    def _update_steam_info(self):
        p = Path(self.steam_path.text().strip()) if self.steam_path.text().strip() else core.detect_steam()
        if not p or not (p / "steamapps").is_dir():
            self.steam_info.setText("<span style='color:#e5534b'>No steamapps folder here — "
                                    "pick the folder that contains steamapps.</span>")
            return
        old = core.STEAM
        core.set_steam_root(p)
        try:
            libs, games, users = core.library_dirs(), core.load_games(), core.steam_users()
        finally:
            core.set_steam_root(old)
        kind = "Flathub Steam" if "/.var/app/com.valvesoftware.Steam/" in f"{p}/" else "Steam"
        self.steam_info.setText(f"<span style='color:#3fb950'>✓</span> {kind} · {len(libs)} libraries · "
                                f"{len(games)} games · {len(users)} Steam account(s)")

    def _test_key(self):
        key = self.key.text().strip()
        if not key:
            self.key_status.setText("Enter a key first.")
            return
        self.key_status.setText("Testing…")
        from .app import run_task  # local import to avoid a cycle
        def show(text):
            try:
                self.key_status.setText(text)
            except RuntimeError:  # window already closed
                pass
        run_task(lambda: core.SGDB(key).check_key(),
                 done=lambda n: show("<span style='color:#3fb950'>✓ Key works.</span>"),
                 failed=lambda e: show(f"<span style='color:#e5534b'>✗ {e}</span>"))

    def _update_usage(self):
        size, n = core.storage_usage()
        self.usage.setText(f"Using {human_size(size)} for {n} game(s).")

    def _clean(self):
        n = core.clear_unused_downloads()
        self._update_usage()
        QMessageBox.information(self, "Storage", f"Removed downloads for {n} game(s).")

    # ------------------------------------------------------------ save
    def save(self):
        pieces = [p for p, cb in self.piece_boxes.items() if cb.isChecked()]
        if not pieces:
            QMessageBox.warning(self, "Preferences", "Choose at least one thing for Auto-fix to change.")
            self.nav.setCurrentRow(1)
            return
        steam = self.steam_path.text().strip()
        if steam and not (Path(steam) / "steamapps").is_dir():
            QMessageBox.warning(self, "Preferences", "That Steam folder has no steamapps folder inside.")
            self.nav.setCurrentRow(2)
            return
        s = self.settings
        s["autofix_pieces"] = [p for p in core.PIECES if p in pieces]
        s["preferred_style"] = {k: c.currentData() for k, c in self.style_combos.items()}
        self.steam_changed = steam != (s.get("steam_path") or "")
        s["steam_path"] = steam
        s["steam_running"] = self.running.currentData()
        s["repair_goverlay"] = self.repair.isChecked()
        core.save_settings(s)
        key = self.key.text().strip()
        if key != core.get_key():
            if key:
                core.set_key(key)
            else:
                core.KEYFILE.unlink(missing_ok=True)
        if self.steam_changed:
            core.set_steam_root(Path(steam) if steam else (core.detect_steam() or core.STEAM))
        self.accept()
