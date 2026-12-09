"""Steam Art Fix — Qt (PySide6) app."""
from __future__ import annotations

import sys
import time
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QSize, Qt, QThreadPool, QTimer, Signal, Slot
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QImage, QImageReader, QPainter, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFrame,
    QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListView, QListWidget,
    QListWidgetItem, QMainWindow, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy,
    QSplitter, QToolBar, QVBoxLayout, QWidget,
)

from . import __version__, core

APP_NAME = "Steam Art Fix"
ICON_FILE = Path(__file__).with_name("icon.svg")


def app_icon() -> QIcon:
    """Our own icon, loaded from the app folder so it never depends on the icon theme."""
    icon = QIcon(str(ICON_FILE)) if ICON_FILE.exists() else QIcon()
    return icon if not icon.isNull() else QIcon.fromTheme("artfix", QIcon.fromTheme("applications-graphics"))
THUMB = QSize(120, 180)
SLOT_SIZE = {"portrait": QSize(160, 240), "hero": QSize(384, 124), "logo": QSize(240, 120), "wide": QSize(276, 129)}
PICK_SIZE = {"portrait": QSize(120, 180), "hero": QSize(288, 93), "logo": QSize(200, 100), "wide": QSize(230, 108)}


# ---------------------------------------------------------------- images via Qt
class QtImageOps:
    @staticmethod
    def _load(src) -> QImage:
        img = QImage(str(src))
        if img.isNull():
            raise core.ArtError(f"Can't read image {Path(src).name} (for WebP/AVIF install qt6-imageformats)")
        return img

    def _save(self, img: QImage, dst, fmt: str, quality: int = 92) -> None:
        if not img.save(str(dst), fmt, quality):
            raise core.ArtError(f"Couldn't write {dst}")

    def to_portrait(self, src, dst) -> None:
        img = self._load(src).convertToFormat(QImage.Format.Format_RGB32)
        s = img.scaled(600, 900, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
        self._save(s.copy((s.width() - 600) // 2, (s.height() - 900) // 2, 600, 900), dst, "JPG")

    def to_baseline(self, src, dst) -> None:
        self._save(self._load(src).convertToFormat(QImage.Format.Format_RGB32), dst, "JPG")

    def to_png(self, src, dst) -> None:
        self._save(self._load(src), dst, "PNG", -1)


def load_scaled(path: Path | None, box: QSize, fit: bool = True) -> QImage | None:
    """Load an image scaled to fit (or fill) box. Reads fresh from disk every time."""
    if not path or not path.exists():
        return None
    r = QImageReader(str(path))
    r.setAutoTransform(True)
    img = r.read()
    if img.isNull():
        return None
    mode = Qt.AspectRatioMode.KeepAspectRatio if fit else Qt.AspectRatioMode.KeepAspectRatioByExpanding
    return img.scaled(box, mode, Qt.TransformationMode.SmoothTransformation)


def placeholder(box: QSize, text: str) -> QPixmap:
    pm = QPixmap(box)
    pm.fill(QColor("#2a2e36"))
    p = QPainter(pm)
    p.setPen(QColor("#8a93a3"))
    p.drawText(pm.rect(), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, text)
    p.end()
    return pm


def game_thumb(appid: str, status: dict) -> QPixmap:
    pm = QPixmap(THUMB)
    pm.fill(QColor("#1b1e24"))
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    img = load_scaled(core.current_art(appid, "portrait"), THUMB, fit=False)
    if img is not None:
        p.drawImage((THUMB.width() - img.width()) // 2, (THUMB.height() - img.height()) // 2, img)
    else:
        hdr = load_scaled(core.current_art(appid, "wide"), THUMB, fit=True)
        if hdr is not None:
            p.drawImage(0, (THUMB.height() - hdr.height()) // 2, hdr)
    color = None
    if status["fixed"]:
        color = QColor("#3fb950")
    elif status["attention"]:
        color = QColor("#e3a008")
    if color:
        p.setPen(QColor("#111"))
        p.setBrush(color)
        p.drawEllipse(THUMB.width() - 22, 6, 16, 16)
    p.end()
    return pm


# ---------------------------------------------------------------- background tasks
class _Signals(QObject):
    done = Signal(object)
    failed = Signal(str)


class _Relay(QObject):
    """Lives in the GUI thread, so callbacks run there."""

    def __init__(self, done, failed):
        super().__init__()
        self._done, self._failed = done, failed

    @Slot(object)
    def on_done(self, r):
        _live.discard(self)
        if self._done:
            self._done(r)

    @Slot(str)
    def on_failed(self, e):
        _live.discard(self)
        if self._failed:
            self._failed(e)


class _Task(QRunnable):
    def __init__(self, fn, args, kwargs):
        super().__init__()
        self.fn, self.args, self.kwargs = fn, args, kwargs
        self.sig = _Signals()

    def run(self):
        try:
            r = self.fn(*self.args, **self.kwargs)
        except Exception as e:  # noqa: BLE001
            self.sig.failed.emit(str(e) or e.__class__.__name__)
            return
        self.sig.done.emit(r)


_live: set = set()


def run_task(fn, *args, done=None, failed=None, **kwargs):
    t = _Task(fn, args, kwargs)
    relay = _Relay(done, failed)
    _live.add(relay)
    _live.add(t.sig)
    t.sig.done.connect(relay.on_done)
    t.sig.failed.connect(relay.on_failed)
    t.sig.done.connect(lambda *_: _live.discard(t.sig))
    QThreadPool.globalInstance().start(t)


# ---------------------------------------------------------------- SteamGridDB picker
class PickerDialog(QDialog):
    def __init__(self, parent, appid: str, name: str, kind: str):
        super().__init__(parent)
        self.kind, self.appid, self.chosen = kind, appid, None
        self.setWindowTitle(f"Choose {core.PIECE_LABEL[kind].lower()} — {name}")
        self.resize(980, 680)
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.info = QLabel("Loading from SteamGridDB…")
        top.addWidget(self.info, 1)
        self.style_filter = QComboBox()
        self.style_filter.addItem("All styles", "")
        for st in core.STYLES[kind]:
            self.style_filter.addItem(st.replace("_", " ").capitalize(), st)
        self.style_filter.currentIndexChanged.connect(self._filter)
        top.addWidget(QLabel("Style:"))
        top.addWidget(self.style_filter)
        lay.addLayout(top)
        self.list = QListWidget()
        self.list.setViewMode(QListView.ViewMode.IconMode)
        self.list.setIconSize(PICK_SIZE[kind])
        self.list.setGridSize(PICK_SIZE[kind] + QSize(16, 16))
        self.list.setResizeMode(QListView.ResizeMode.Adjust)
        self.list.setMovement(QListView.Movement.Static)
        self.list.setUniformItemSizes(True)
        self.list.setSpacing(4)
        self.list.itemDoubleClicked.connect(lambda *_: self.accept())
        if kind == "logo":
            self.list.setStyleSheet("QListWidget { background: #3a3f4b; }")
        lay.addWidget(self.list)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText("Use this one")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        try:
            sg = core.SGDB(core.get_key())
        except core.ArtError as e:
            self.info.setText(str(e))
            return
        run_task(sg.candidates, kind, appid, done=self._got, failed=lambda e: self.info.setText(f"⚠ {e}"))

    def _got(self, cands: list[dict]):
        if not cands:
            self.info.setText("SteamGridDB has nothing of this kind for this game yet.")
            return
        self.info.setText(f"{len(cands)} options — top-rated first. Double-click to use one.")
        blank = placeholder(PICK_SIZE[self.kind], "…")
        for c in cands[:60]:
            it = QListWidgetItem(QIcon(blank), "")
            it.setData(Qt.ItemDataRole.UserRole, c)
            w, h = c.get("width"), c.get("height")
            it.setToolTip(f"{c.get('style', '')}  {w}×{h}  by {c.get('author', {}).get('name', '?')}")
            self.list.addItem(it)
            run_task(core.SGDB.fetch, c.get("thumb") or c["url"], done=lambda data, it=it: self._thumb(it, data))

    def _filter(self):
        want = self.style_filter.currentData()
        for i in range(self.list.count()):
            it = self.list.item(i)
            c = it.data(Qt.ItemDataRole.UserRole) or {}
            it.setHidden(bool(want) and c.get("style") != want)

    def _thumb(self, it: QListWidgetItem, data: bytes):
        img = QImage.fromData(data)
        if img.isNull():
            return
        box = PICK_SIZE[self.kind]
        img = img.scaled(box, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        try:
            it.setIcon(QIcon(QPixmap.fromImage(img)))
        except RuntimeError:  # dialog already closed
            pass

    def accept(self):
        it = self.list.currentItem()
        if it is None:
            return
        self.chosen = it.data(Qt.ItemDataRole.UserRole)
        super().accept()


# ---------------------------------------------------------------- detail panel
class ArtSlot(QFrame):
    def __init__(self, kind: str, panel: "DetailPanel"):
        super().__init__()
        self.kind, self.panel = kind, panel
        self.setFrameShape(QFrame.Shape.StyledPanel)
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.title = QLabel(f"<b>{core.PIECE_LABEL[kind]}</b>")
        self.badge = QLabel()
        top.addWidget(self.title)
        top.addStretch()
        top.addWidget(self.badge)
        lay.addLayout(top)
        self.pic = QLabel()
        self.pic.setFixedSize(SLOT_SIZE[kind])
        self.pic.setAlignment(Qt.AlignmentFlag.AlignCenter)
        bg = "#3a3f4b" if kind == "logo" else "#1b1e24"
        self.pic.setStyleSheet(f"background: {bg}; border-radius: 4px;")
        lay.addWidget(self.pic, alignment=Qt.AlignmentFlag.AlignHCenter)
        row = QHBoxLayout()
        self.choose = QPushButton("Choose…")
        self.choose.setToolTip("Pick from SteamGridDB")
        self.reset = QPushButton("Reset")
        self.reset.setToolTip("Go back to Steam's own art")
        self.choose.clicked.connect(lambda: panel.choose(kind))
        self.reset.clicked.connect(lambda: panel.reset(kind))
        row.addWidget(self.choose)
        row.addWidget(self.reset)
        lay.addLayout(row)

    def refresh(self, appid: str, fixed: list[str]):
        path = core.current_art(appid, self.kind)
        img = load_scaled(path, SLOT_SIZE[self.kind], fit=True)
        self.pic.setPixmap(QPixmap.fromImage(img) if img is not None
                           else placeholder(SLOT_SIZE[self.kind], "Steam has none"))
        custom = core.custom_art(appid, self.kind) is not None
        self.badge.setText("✓ custom" if custom else "Steam's own")
        self.badge.setStyleSheet("color: #3fb950;" if custom else "color: #8a93a3;")
        self.reset.setEnabled(custom or self.kind in fixed)


class DetailPanel(QWidget):
    def __init__(self, win: "MainWindow"):
        super().__init__()
        self.win = win
        self.appid: str | None = None
        outer = QVBoxLayout(self)
        self.empty = QLabel("Select a game on the left.\n\nTip: select several (Ctrl/Shift-click) and use\n“Auto-fix selected” in the toolbar.")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setStyleSheet("color: #8a93a3;")
        outer.addWidget(self.empty)

        self.body = QWidget()
        b = QVBoxLayout(self.body)
        self.name = QLabel()
        f = self.name.font()
        f.setPointSize(f.pointSize() + 6)
        f.setBold(True)
        self.name.setFont(f)
        self.name.setWordWrap(True)
        self.meta = QLabel()
        self.meta.setStyleSheet("color: #8a93a3;")
        self.meta.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.status = QLabel()
        self.status.setWordWrap(True)
        b.addWidget(self.name)
        b.addWidget(self.meta)
        b.addWidget(self.status)

        grid = QGridLayout()
        self.slots = {k: ArtSlot(k, self) for k in core.STEAM_PIECES}
        grid.addWidget(self.slots["portrait"], 0, 0, 2, 1)
        grid.addWidget(self.slots["hero"], 0, 1, 1, 2)
        grid.addWidget(self.slots["logo"], 1, 1)
        grid.addWidget(self.slots["wide"], 1, 2)
        b.addLayout(grid)

        self.gov = QCheckBox("Use this cover for the GOverlay tile too (and keep it there)")
        self.gov.toggled.connect(self._gov_toggled)
        b.addWidget(self.gov)

        row = QHBoxLayout()
        self.autofix = QPushButton("✨ Auto-fix with top picks")
        self.autofix.setToolTip("Downloads SteamGridDB's best match for everything chosen in Preferences → Artwork.\nKeeps any art you already picked yourself.")
        self.undo = QPushButton("Undo all for this game")
        self.autofix.clicked.connect(lambda: win.autofix([self.appid]))
        self.undo.clicked.connect(self._undo)
        row.addWidget(self.autofix)
        row.addWidget(self.undo)
        row.addStretch()
        b.addLayout(row)
        b.addStretch()

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(self.body)
        outer.addWidget(scroll)
        self.scroll = scroll
        self.show_game(None)

    def show_game(self, appid: str | None):
        self.appid = appid
        self.empty.setVisible(appid is None)
        self.scroll.setVisible(appid is not None)
        if appid:
            self.refresh()

    def refresh(self):
        appid = self.appid
        if not appid:
            return
        game = self.win.games.get(appid)
        state = core.load_state()
        st = core.game_status(appid, state)
        self.name.setText(game.name if game else appid)
        self.meta.setText(f"AppID {appid}" + (f"  ·  {game.library}" if game else ""))
        notes = []
        if st["fixed"]:
            notes.append("<span style='color:#3fb950'>● Fixed: " +
                         ", ".join(core.PIECE_LABEL[p] for p in st["fixed"]) + "</span>")
        if st["goverlay_unreadable"] and "goverlay" not in st["fixed"]:
            notes.append("<span style='color:#e3a008'>● GOverlay probably can't show Steam's cover file "
                         "(Run maintenance re-saves it).</span>")
        if st["goverlay_broken"]:
            notes.append("<span style='color:#e3a008'>● GOverlay's cached cover is broken.</span>")
        if st["no_cover"]:
            notes.append("<span style='color:#e3a008'>● Steam has no cover for this game.</span>")
        if core.steam_running():
            notes.append("<span style='color:#8a93a3'>Steam shows new art after it restarts.</span>")
        self.status.setText("<br>".join(notes))
        for s in self.slots.values():
            s.refresh(appid, st["fixed"])
        self.gov.blockSignals(True)
        self.gov.setChecked("goverlay" in st["fixed"])
        self.gov.setEnabled(bool(core.gov_caches()) or "goverlay" in st["fixed"])
        if not core.gov_caches():
            self.gov.setToolTip("GOverlay's cover folder wasn't found.")
        self.gov.blockSignals(False)

    def choose(self, kind: str):
        if not self.appid or not self.win.need_key():
            return
        game = self.win.games.get(self.appid)
        dlg = PickerDialog(self, self.appid, game.name if game else self.appid, kind)
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.chosen:
            return
        if not self.win.confirm_steam():
            return
        appid = self.appid
        self.win.busy(f"Applying {core.PIECE_LABEL[kind].lower()}…")
        run_task(self.win.fixer.set_from_url, appid, kind, dlg.chosen["url"],
                 done=lambda r: self.win.finished([r]), failed=self.win.failed)

    def reset(self, kind: str):
        if not self.appid or not self.win.confirm_steam():
            return
        self.win.fixer.reset(self.appid, kind)
        self.win.after_change([self.appid], f"{core.PIECE_LABEL[kind]} reset to Steam's own.")

    def _gov_toggled(self, on: bool):
        if not self.appid:
            return
        if not on:
            self.win.fixer.reset(self.appid, "goverlay")
            self.win.after_change([self.appid], "GOverlay tile back to normal.")
            return
        if not self.win.need_key() or not self.win.confirm_steam():
            self.refresh()
            return
        self.win.busy("Setting GOverlay tile…")
        run_task(self.win.fixer.add, self.appid, ["goverlay"],
                 done=lambda r: self.win.finished([r]), failed=self.win.failed)

    def _undo(self):
        if not self.appid:
            return
        game = self.win.games.get(self.appid)
        if QMessageBox.question(self, APP_NAME, f"Remove all custom art for {game.name if game else self.appid} "
                                "and go back to Steam's own?") != QMessageBox.StandardButton.Yes:
            return
        if not self.win.confirm_steam():
            return
        self.win.fixer.remove(self.appid)
        self.win.after_change([self.appid], "Back to Steam's own art.")


# ---------------------------------------------------------------- main window
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(app_icon())
        self.resize(1500, 920)
        self.fixer = core.Fixer(QtImageOps())
        self.games: dict[str, core.Game] = {}
        self.items: dict[str, QListWidgetItem] = {}
        self.closed_steam = False
        self.steam_ok = False

        tb = QToolBar("Main")
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.addToolBar(tb)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search games…")
        self.search.setClearButtonEnabled(True)
        self.search.setMaximumWidth(280)
        self.search.textChanged.connect(self.apply_filter)
        tb.addWidget(self.search)
        self.filter = QComboBox()
        self.filter.addItems(["All games", "Needs attention", "Fixed by me"])
        self.filter.currentIndexChanged.connect(self.apply_filter)
        tb.addWidget(self.filter)
        tb.addSeparator()
        self.act_fix = self._act(tb, "✨ Auto-fix selected", "tools-wizard", lambda: self.autofix(self.selected()))
        self._act(tb, "Run maintenance", "view-refresh", self.maintenance,
                  "Put saved fixes back if Steam replaced them, repair covers GOverlay can't show")
        self._act(tb, "Reload", "view-refresh-symbolic", self.reload)
        tb.addSeparator()
        self.act_steam = self._act(tb, "Start Steam", "steam", self.start_steam)
        self.act_steam.setVisible(False)
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        tb.addWidget(spacer)
        self._act(tb, "Preferences", "configure", self.settings, "SteamGridDB key, artwork style, Steam and GOverlay options")
        self._act(tb, "Help", "help-about", self.help)

        self.list = QListWidget()
        self.list.setViewMode(QListView.ViewMode.IconMode)
        self.list.setIconSize(THUMB)
        self.list.setGridSize(QSize(THUMB.width() + 22, THUMB.height() + 46))
        self.list.setResizeMode(QListView.ResizeMode.Adjust)
        self.list.setMovement(QListView.Movement.Static)
        self.list.setWordWrap(True)
        self.list.setUniformItemSizes(True)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.itemSelectionChanged.connect(self._sel_changed)
        self.detail = DetailPanel(self)

        split = QSplitter()
        split.addWidget(self.list)
        split.addWidget(self.detail)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        split.setSizes([820, 680])
        self.setCentralWidget(split)
        self.statusBar()
        self.reload()
        if not core.get_key():
            QTimer.singleShot(400, lambda: self.settings(welcome=True))

    def _act(self, tb, text, icon, fn, tip=""):
        a = QAction(QIcon.fromTheme(icon), text, self)
        a.triggered.connect(fn)
        if tip:
            a.setToolTip(tip)
        tb.addAction(a)
        return a

    # ---- list
    def reload(self):
        keep = self.detail.appid
        self.games = core.load_games()
        state = core.load_state()
        self.list.clear()
        self.items.clear()
        for appid, g in sorted(self.games.items(), key=lambda kv: kv[1].name.lower()):
            it = QListWidgetItem(g.name)
            it.setData(Qt.ItemDataRole.UserRole, appid)
            it.setToolTip(f"{g.name}\nAppID {appid}")
            self._decorate(it, appid, state)
            self.list.addItem(it)
            self.items[appid] = it
        self.apply_filter()
        if keep in self.items:
            self.items[keep].setSelected(True)
            self.list.scrollToItem(self.items[keep])
        n_att = sum(1 for i in self.items.values() if i.data(Qt.ItemDataRole.UserRole + 1)["attention"])
        self.statusBar().showMessage(f"{len(self.games)} games · {len(state)} fixed · {n_att} need attention", 8000)

    def _decorate(self, it: QListWidgetItem, appid: str, state=None):
        st = core.game_status(appid, state if state is not None else core.load_state())
        it.setData(Qt.ItemDataRole.UserRole + 1, st)
        it.setIcon(QIcon(game_thumb(appid, st)))

    def apply_filter(self):
        text = self.search.text().strip().lower()
        mode = self.filter.currentIndex()
        for appid, it in self.items.items():
            st = it.data(Qt.ItemDataRole.UserRole + 1)
            show = (not text or text in it.text().lower() or text == appid)
            if mode == 1:
                show = show and st["attention"]
            elif mode == 2:
                show = show and bool(st["fixed"])
            it.setHidden(not show)

    def selected(self) -> list[str]:
        return [it.data(Qt.ItemDataRole.UserRole) for it in self.list.selectedItems()]

    def _sel_changed(self):
        sel = self.selected()
        self.act_fix.setText(f"✨ Auto-fix selected ({len(sel)})" if len(sel) > 1 else "✨ Auto-fix selected")
        self.detail.show_game(sel[0] if len(sel) == 1 else (self.detail.appid if sel else None))

    # ---- Steam handling
    def confirm_steam(self) -> bool:
        if self.steam_ok or not core.steam_running():
            return True
        pref = core.load_settings().get("steam_running", "ask")
        if pref == "continue":
            return True
        if pref == "close":
            return self._close_steam()
        box = QMessageBox(self)
        box.setWindowTitle(APP_NAME)
        box.setIcon(QMessageBox.Icon.Question)
        box.setText("Steam is running.")
        box.setInformativeText("Steam only loads new artwork when it starts, and it can overwrite cover files "
                               "while running. Close it now? You can start it again from the toolbar.")
        close = box.addButton("Close Steam", QMessageBox.ButtonRole.AcceptRole)
        anyway = box.addButton("Continue anyway", QMessageBox.ButtonRole.ActionRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        remember = QCheckBox("Remember my choice (change it in Preferences → Steam)")
        box.setCheckBox(remember)
        box.exec()
        clicked = box.clickedButton()
        if remember.isChecked() and clicked in (close, anyway):
            st = core.load_settings()
            st["steam_running"] = "close" if clicked is close else "continue"
            core.save_settings(st)
        if clicked is anyway:
            self.steam_ok = True
            return True
        if clicked is not close:
            return False
        return self._close_steam()

    def _close_steam(self) -> bool:
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        self.statusBar().showMessage("Closing Steam…")
        try:
            ok = self._wait_steam_closed()
        finally:
            QApplication.restoreOverrideCursor()
        if not ok:
            QMessageBox.warning(self, APP_NAME, "Steam didn't close within 30 seconds. Quit it yourself and try again.")
            return False
        self.closed_steam = True
        self.act_steam.setVisible(True)
        self.statusBar().showMessage("Steam closed.", 4000)
        return True

    def _wait_steam_closed(self) -> bool:
        import subprocess
        subprocess.Popen(core.STEAM_CMD + ["-shutdown"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
        end = time.time() + 30
        while time.time() < end:
            QApplication.processEvents()
            if not core.steam_running():
                return True
            time.sleep(0.2)
        return False

    def start_steam(self):
        core.start_steam()
        self.act_steam.setVisible(False)
        self.closed_steam = False
        self.statusBar().showMessage("Starting Steam…", 5000)

    def need_key(self) -> bool:
        if core.get_key():
            return True
        QMessageBox.information(self, APP_NAME, "Downloading artwork needs a free SteamGridDB API key. "
                                "Add it on the SteamGridDB page of Preferences.")
        self.settings()
        return bool(core.get_key())

    # ---- actions
    def busy(self, msg: str):
        QApplication.setOverrideCursor(Qt.CursorShape.BusyCursor)
        self.statusBar().showMessage(msg)

    def _idle(self):
        while QApplication.overrideCursor() is not None:
            QApplication.restoreOverrideCursor()

    def finished(self, results: list[core.Result]):
        self._idle()
        lines = [r.summary(self.games[r.appid].name if r.appid in self.games else "") for r in results]
        self.after_change([r.appid for r in results], lines[0] if len(lines) == 1 else f"{len(lines)} games done")
        if len(lines) > 1 or any(r.error for r in results):
            self.show_log("Results", lines)

    def failed(self, err: str):
        self._idle()
        QMessageBox.warning(self, APP_NAME, err)
        self.detail.refresh()

    def after_change(self, appids: list[str], msg: str):
        state = core.load_state()
        for a in appids:
            if a in self.items:
                self._decorate(self.items[a], a, state)
        self.apply_filter()
        self.detail.refresh()
        self.statusBar().showMessage(msg, 10000)

    def autofix(self, appids: list[str]):
        appids = [a for a in appids if a]
        if not appids:
            QMessageBox.information(self, APP_NAME, "Select one or more games first.")
            return
        if not self.need_key() or not self.confirm_steam():
            return
        self.busy(f"Fixing {len(appids)} game(s)…")
        pieces = core.load_settings()["autofix_pieces"]
        run_task(lambda ids: [self.fixer.add(a, pieces) for a in ids], appids, done=self.finished, failed=self.failed)

    def maintenance(self):
        if not self.confirm_steam():
            return
        self.busy("Running maintenance…")

        def done(lines):
            self._idle()
            self.reload()
            self.show_log("Maintenance", lines + ["", "In GOverlay: right-click the grid → Refresh game library."])
        run_task(self.fixer.maintenance, self.games, done=done, failed=self.failed)

    def show_log(self, title: str, lines: list[str]):
        dlg = QDialog(self)
        dlg.setWindowTitle(title)
        dlg.resize(760, 460)
        lay = QVBoxLayout(dlg)
        te = QPlainTextEdit("\n".join(lines))
        te.setReadOnly(True)
        te.setFont(QFont("monospace"))
        lay.addWidget(te)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        dlg.exec()

    def settings(self, welcome: bool = False):
        from .preferences import PreferencesDialog
        dlg = PreferencesDialog(self, welcome=welcome)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        if dlg.steam_changed:
            self.reload()
        self.detail.refresh()
        self.statusBar().showMessage("Preferences saved.", 5000)

    def help(self):
        QMessageBox.about(self, f"About {APP_NAME}", f"""<h3>{APP_NAME} {__version__}</h3>
<p>Fix missing or ugly Steam library artwork and blank GOverlay covers, with art from the SteamGridDB community.</p>
<p><b>Quick guide</b></p>
<ul>
<li><span style='color:#e3a008'>●</span> <b>Orange dot</b>: needs attention (no cover, or GOverlay can't show it).<br>
    <span style='color:#3fb950'>●</span> <b>Green dot</b>: fixed by you.</li>
<li><b>Choose…</b> picks a specific image from SteamGridDB; <b>Reset</b> goes back to Steam's own.</li>
<li><b>Auto-fix</b> downloads the best match for everything you chose in Preferences → Artwork.
    Select several games with Ctrl/Shift-click to fix them together.</li>
<li><b>Run maintenance</b> after big Steam updates: it puts your art back if Steam replaced it.</li>
</ul>
<p>The <code>steam-art-fix</code> terminal command uses the same data.</p>
<p>MIT License · Artwork from <a href="https://www.steamgriddb.com">SteamGridDB</a> ·
Built with Qt for Python (PySide6, LGPLv3) ·
Not affiliated with Valve, SteamGridDB or GOverlay.</p>""")

    def closeEvent(self, e):
        if self.closed_steam and QMessageBox.question(
                self, APP_NAME, "Start Steam again?") == QMessageBox.StandardButton.Yes:
            core.start_steam()
        QThreadPool.globalInstance().clear()
        super().closeEvent(e)


def main() -> int:
    if "--maintenance" in sys.argv:  # headless: steam-art-fix-gui --maintenance
        app = QApplication(sys.argv[:1] + ["-platform", "offscreen"])
        print("\n".join(core.Fixer(QtImageOps()).maintenance()))
        return 0
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setDesktopFileName("artfix")  # app ID, matches artfix.desktop
    app.setWindowIcon(app_icon())
    w = MainWindow()
    w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
