"""Steam Art Fix — core logic, no GUI.

Shares its saved data with the `steam-art-fix` shell command:
  ~/.config/steam-art-fix/key        SteamGridDB API key
  ~/.config/steam-art-fix/games.txt  "<AppID> <pieces>" per fixed game
  ~/.local/share/steam-art-fix/<AppID>/  downloaded art (portrait.jpg, hero.png, logo.none, ...)
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

HOME = Path.home()
CONF = Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config") / "steam-art-fix"
DATA = Path(os.environ.get("XDG_DATA_HOME") or HOME / ".local/share") / "steam-art-fix"
FLATPAK_STEAM = HOME / ".var/app/com.valvesoftware.Steam/.local/share/Steam"
KEYFILE = CONF / "key"
LIST = CONF / "games.txt"
SETTINGS_FILE = CONF / "settings.json"

# SteamGridDB style names, per kind of art
STYLES = {
    "portrait": ("alternate", "blurred", "white_logo", "material", "no_logo"),
    "wide": ("alternate", "blurred", "white_logo", "material", "no_logo"),
    "hero": ("alternate", "blurred", "material"),
    "logo": ("official", "white", "black", "custom"),
}
DEFAULT_SETTINGS = {
    "autofix_pieces": ["goverlay", "portrait", "hero", "logo", "wide"],
    "preferred_style": {"portrait": "", "wide": "", "hero": "", "logo": ""},  # "" = top-rated
    "steam_path": "",               # "" = detect automatically
    "steam_running": "ask",         # ask | close | continue
    "repair_goverlay": True,
}


def load_settings() -> dict:
    s = json.loads(json.dumps(DEFAULT_SETTINGS))
    try:
        user = json.loads(SETTINGS_FILE.read_text())
    except (OSError, ValueError):
        user = {}
    for k, v in user.items():
        if k in s and isinstance(s[k], dict) and isinstance(v, dict):
            s[k].update({kk: vv for kk, vv in v.items() if kk in s[k]})
        elif k in s:
            s[k] = v
    return s


def save_settings(s: dict) -> None:
    CONF.mkdir(parents=True, exist_ok=True)
    tmp = SETTINGS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(s, indent=2) + "\n")
    tmp.replace(SETTINGS_FILE)


def detect_steam() -> Path | None:
    """Normal Steam package, the ~/.steam/steam link, or Steam from Flathub — first one with games."""
    for c in (HOME / ".local/share/Steam", HOME / ".steam/steam", FLATPAK_STEAM):
        if (c / "steamapps").is_dir():
            return c.resolve()
    return None


def _initial_steam() -> Path:
    if os.environ.get("STEAM"):
        return Path(os.environ["STEAM"])
    chosen = load_settings().get("steam_path") or ""
    if chosen and (Path(chosen) / "steamapps").is_dir():
        return Path(chosen)
    return detect_steam() or HOME / ".local/share/Steam"


STEAM = Path()
IS_FLATPAK = False
STEAM_CMD: list[str] = ["steam"]


def set_steam_root(path: Path) -> None:
    """Point everything at a Steam folder (used at start-up and when the user changes it)."""
    global STEAM, IS_FLATPAK, STEAM_CMD
    STEAM = Path(path)
    IS_FLATPAK = "/.var/app/com.valvesoftware.Steam/" in f"{STEAM}/"
    STEAM_CMD = ["flatpak", "run", "com.valvesoftware.Steam"] if IS_FLATPAK else ["steam"]


set_steam_root(_initial_steam())

PIECES = ("goverlay", "portrait", "hero", "logo", "wide")
STEAM_PIECES = ("portrait", "hero", "logo", "wide")
PIECE_LABEL = {"goverlay": "GOverlay tile", "portrait": "Cover", "hero": "Background",
               "logo": "Logo", "wide": "Wide cover"}
GRID_BASE = {"portrait": "{}p", "hero": "{}_hero", "logo": "{}_logo", "wide": "{}"}
LIBCACHE_FILE = {"portrait": "library_600x900.jpg", "hero": "library_hero.jpg",
                 "logo": "logo.png", "wide": "header.jpg"}
SKIP_NAMES = re.compile(r"^(Proton|Steam Linux Runtime|Steamworks Common|SteamVR)")
GOV_CACHE_CANDIDATES = (HOME / ".cache/goverlay/covers",
                        HOME / ".var/app/io.github.benjamimgois.goverlay/cache/goverlay/covers")


class ArtError(Exception):
    pass


# ---------------------------------------------------------------- Steam games
@dataclass
class Game:
    appid: str
    name: str
    library: Path


def library_dirs() -> list[Path]:
    dirs = [STEAM]
    vdf = STEAM / "steamapps/libraryfolders.vdf"
    try:
        dirs += [Path(p.replace("\\\\", "\\")) for p in re.findall(r'"path"\s+"([^"]+)"', vdf.read_text(errors="replace"))]
    except OSError:
        pass
    seen, out = set(), []
    for d in dirs:
        try:
            r = d.resolve()
        except OSError:
            continue
        if r not in seen and (d / "steamapps").is_dir():
            seen.add(r)
            out.append(d)
    return out


def load_games() -> dict[str, Game]:
    games: dict[str, Game] = {}
    for lib in library_dirs():
        for acf in (lib / "steamapps").glob("appmanifest_*.acf"):
            appid = acf.stem.split("_", 1)[1]
            try:
                m = re.search(r'"name"\s+"([^"]*)"', acf.read_text(errors="replace"))
            except OSError:
                continue
            name = m.group(1) if m else appid
            if SKIP_NAMES.match(name):
                continue
            games[appid] = Game(appid, name, lib)
    return games


# ---------------------------------------------------------------- saved state
def load_state() -> dict[str, list[str]]:
    state: dict[str, list[str]] = {}
    try:
        for line in LIST.read_text().splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[0].isdigit():
                state[parts[0]] = [p for p in parts[1].split(",") if p in PIECES]
    except OSError:
        pass
    return state


def save_state(state: dict[str, list[str]]) -> None:
    CONF.mkdir(parents=True, exist_ok=True)
    lines = [f"{a} {','.join(p for p in PIECES if p in pcs)}"
             for a, pcs in sorted(state.items(), key=lambda kv: int(kv[0])) if pcs]
    tmp = LIST.with_suffix(".tmp")
    tmp.write_text("\n".join(lines) + ("\n" if lines else ""))
    tmp.replace(LIST)


def get_key() -> str:
    k = os.environ.get("SGDB_KEY", "").strip()
    if not k:
        try:
            k = KEYFILE.read_text().strip()
        except OSError:
            k = ""
    return k


def set_key(key: str) -> None:
    CONF.mkdir(parents=True, exist_ok=True)
    KEYFILE.write_text(key.strip() + "\n")
    KEYFILE.chmod(0o600)


# ---------------------------------------------------------------- file locations
def grid_dirs(create: bool = True) -> list[Path]:
    out = []
    for cfg in sorted((STEAM / "userdata").glob("*/config")):
        g = cfg / "grid"
        if create:
            g.mkdir(exist_ok=True)
        if g.is_dir():
            out.append(g)
    return out


def gov_caches() -> list[Path]:
    return [d for d in GOV_CACHE_CANDIDATES if d.is_dir()]


def librarycache(appid: str, kind: str = "portrait") -> Path:
    return STEAM / "appcache/librarycache" / appid / LIBCACHE_FILE[kind]


def custom_art(appid: str, kind: str) -> Path | None:
    base = GRID_BASE[kind].format(appid)
    for g in grid_dirs(create=False):
        for ext in ("png", "jpg"):
            p = g / f"{base}.{ext}"
            if p.exists():
                return p
        break  # first user is enough to know
    return None


NAME_PATTERNS = {"portrait": ("library_600x900", "library_capsule"), "hero": ("library_hero",),
                 "logo": ("logo",), "wide": ("header", "library_header")}


def image_size(path: Path) -> tuple[int, int] | None:
    """Width/height from a JPEG or PNG header, without loading the image."""
    try:
        with open(path, "rb") as f:
            data = f.read(65536)
    except OSError:
        return None
    if data.startswith(b"\x89PNG") and len(data) >= 24:
        return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    if not data.startswith(b"\xff\xd8"):
        return None
    i = 2
    while i + 9 < len(data):
        if data[i] != 0xFF:
            i += 1
            continue
        m = data[i + 1]
        if m in (0xD8, 0x01, 0xFF) or 0xD0 <= m <= 0xD7:
            i += 1 if m == 0xFF else 2
            continue
        if 0xC0 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
            return int.from_bytes(data[i + 7:i + 9], "big"), int.from_bytes(data[i + 5:i + 7], "big")
        i += 2 + int.from_bytes(data[i + 2:i + 4], "big")
    return None


def _fits(kind: str, size: tuple[int, int] | None) -> bool:
    if not size or not size[1]:
        return False
    r = size[0] / size[1]
    return {"portrait": 0.6 <= r <= 0.72, "wide": 1.9 <= r <= 2.3, "hero": r >= 2.6}.get(kind, False)


def steam_own_art(appid: str, kind: str) -> Path | None:
    """Steam's own cached art. Older games keep it as librarycache/<AppID>/library_600x900.jpg;
    newer ones keep it in subfolders and/or under hashed names, so search those too."""
    d = STEAM / "appcache/librarycache" / appid
    top = d / LIBCACHE_FILE[kind]
    if top.exists():
        return top
    if not d.is_dir():
        return None
    files = [p for p in d.rglob("*") if p.is_file() and p.suffix in (".jpg", ".png") and "blur" not in p.name]
    named = [p for p in files if p.stem.startswith(NAME_PATTERNS[kind])]
    if named:
        return max(named, key=lambda p: p.stat().st_mtime)
    if kind == "logo":
        return None
    by_shape = [(p, image_size(p)) for p in files]
    by_shape = [(p, sz) for p, sz in by_shape if _fits(kind, sz)]
    if by_shape:
        return max(by_shape, key=lambda t: t[1][0] * t[1][1])[0]
    return None


def current_art(appid: str, kind: str) -> Path | None:
    """What Steam shows now: your custom art, else Steam's own cached file."""
    return custom_art(appid, kind) or steam_own_art(appid, kind)


def data_dir(appid: str) -> Path:
    return DATA / appid


def stored(appid: str, kind: str) -> Path | None:
    d = data_dir(appid)
    if kind == "portrait":
        p = d / "portrait.jpg"
        return p if p.exists() and p.stat().st_size > 0 else None
    for ext in ("png", "jpg"):
        p = d / f"{kind}.{ext}"
        if p.exists():
            return p
    return None


# ---------------------------------------------------------------- image checks
def image_kind(path: Path) -> str | None:
    try:
        with open(path, "rb") as f:
            h = f.read(16)
    except OSError:
        return None
    if h.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if h.startswith(b"\x89PNG"):
        return "png"
    if h[:4] == b"RIFF" and h[8:12] == b"WEBP":
        return "webp"
    if h.startswith(b"GIF8"):
        return "gif"
    if h[4:8] == b"ftyp":
        return "avif"
    return None


def is_progressive_jpeg(path: Path) -> bool:
    try:
        data = path.read_bytes()
    except OSError:
        return False
    i = 2
    while i + 4 <= len(data):
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7 or marker == 0xFF:
            i += 1 if marker == 0xFF else 2
            continue
        if marker in (0xC2, 0xC6, 0xCA, 0xCE):
            return True
        if marker in (0xC0, 0xC1, 0xC3, 0xC5, 0xC7, 0xC9, 0xCB, 0xCD, 0xDA):
            return False
        seg = int.from_bytes(data[i + 2:i + 4], "big")
        i += 2 + seg
    return False


def unreadable_for_goverlay(path: Path) -> bool:
    """True if a .jpg is really another format or a progressive JPEG."""
    return image_kind(path) != "jpeg" or is_progressive_jpeg(path)


def broken_cover(path: Path) -> bool:
    try:
        size = path.stat().st_size
    except OSError:
        return False
    return image_kind(path) is None or size < 2048 or Path(f"{path}.fallback").exists()


# ---------------------------------------------------------------- SteamGridDB
class SGDB:
    BASE = "https://www.steamgriddb.com/api/v2/"

    def __init__(self, key: str):
        if not key:
            raise ArtError("No SteamGridDB API key set. Add it in Settings.")
        self.key = key

    def _get(self, path: str, params: dict) -> list[dict]:
        url = self.BASE + path + "?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {self.key}",
                                                   "User-Agent": "steam-art-fix/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=25) as r:
                body = json.loads(r.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return []
            if e.code in (401, 403):
                raise ArtError("SteamGridDB rejected the API key.") from e
            raise ArtError(f"SteamGridDB error {e.code}") from e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise ArtError(f"Can't reach SteamGridDB ({e})") from e
        if not body.get("success"):
            return []
        return body.get("data") or []

    def candidates(self, kind: str, appid: str, style: str = "") -> list[dict]:
        p = {"types": "static", "nsfw": "false", "humor": "false"}
        if style:
            p["styles"] = style
        if kind == "portrait":
            return self._get(f"grids/steam/{appid}", {**p, "dimensions": "600x900"})
        if kind == "wide":
            return self._get(f"grids/steam/{appid}", {**p, "dimensions": "920x430,460x215"})
        if kind == "hero":
            return self._get(f"heroes/steam/{appid}", p)
        if kind == "logo":
            return self._get(f"logos/steam/{appid}", p)
        raise ValueError(kind)

    def check_key(self) -> int:
        return len(self.candidates("portrait", "220"))

    @staticmethod
    def fetch(url: str) -> bytes:
        req = urllib.request.Request(url, headers={"User-Agent": "steam-art-fix/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=40) as r:
                return r.read()
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise ArtError(f"Download failed ({e})") from e


# ---------------------------------------------------------------- Steam process
def steam_running() -> bool:
    return subprocess.run(["pgrep", "-x", "steam"], stdout=subprocess.DEVNULL).returncode == 0


def close_steam(timeout: float = 30) -> bool:
    if not steam_running():
        return True
    subprocess.Popen(STEAM_CMD + ["-shutdown"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)
    end = time.time() + timeout
    while time.time() < end:
        if not steam_running():
            return True
        time.sleep(0.5)
    return False


def start_steam() -> None:
    subprocess.Popen(STEAM_CMD, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


# ---------------------------------------------------------------- the fixer
@dataclass
class Result:
    appid: str
    changes: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    error: str = ""

    def summary(self, name: str = "") -> str:
        who = f"{self.appid}" + (f" ({name})" if name else "")
        if self.error:
            return f"✗ {who}: {self.error}"
        msg = f"✓ {who}: " + (", ".join(self.changes) if self.changes else "already fine")
        if self.missing:
            msg += f"  — SteamGridDB has no {', '.join(PIECE_LABEL[m].lower() for m in self.missing)}"
        return msg


class Fixer:
    """img must provide to_portrait(src, dst), to_baseline(src, dst), to_png(src, dst)."""

    def __init__(self, img):
        self.img = img

    def _sgdb(self) -> SGDB:
        return SGDB(get_key())

    # ---- getting art into DATA
    def _store_bytes(self, appid: str, kind: str, data: bytes) -> Path:
        d = data_dir(appid)
        d.mkdir(parents=True, exist_ok=True)
        tmp = d / f".{kind}.download"
        tmp.write_bytes(data)
        try:
            fmt = image_kind(tmp)
            if fmt is None:
                raise ArtError("Downloaded file is not an image")
            for old in d.glob(f"{kind}.*"):
                old.unlink()
            if kind == "portrait":
                out = d / "portrait.jpg"
                self.img.to_portrait(tmp, out)
            elif fmt in ("png", "jpeg"):
                out = d / f"{kind}.{'png' if fmt == 'png' else 'jpg'}"
                shutil.copyfile(tmp, out)
            else:
                out = d / f"{kind}.png"
                self.img.to_png(tmp, out)
            return out
        finally:
            tmp.unlink(missing_ok=True)

    def fetch_top(self, appid: str, kind: str, force: bool = False) -> Path | None:
        """Stored art for kind, downloading SteamGridDB's top pick if needed. None if SGDB has none."""
        have = stored(appid, kind)
        none_marker = data_dir(appid) / f"{kind}.none"
        if have and not force:
            return have
        if none_marker.exists() and not force:
            return None
        sg = self._sgdb()
        style = load_settings()["preferred_style"].get(kind, "")
        cands = (sg.candidates(kind, appid, style) if style else []) or sg.candidates(kind, appid)
        if not cands:
            data_dir(appid).mkdir(parents=True, exist_ok=True)
            none_marker.touch()
            return None
        none_marker.unlink(missing_ok=True)
        return self._store_bytes(appid, kind, SGDB.fetch(cands[0]["url"]))

    # ---- putting art where Steam / GOverlay read it
    def _apply_goverlay(self, appid: str, portrait: Path) -> list[str]:
        changes = []
        for c in gov_caches():
            dst = c / f"{appid}.jpg"
            fb = Path(f"{dst}.fallback")
            if dst.exists() and not fb.exists() and dst.read_bytes() == portrait.read_bytes():
                continue
            shutil.copyfile(portrait, dst)
            fb.unlink(missing_ok=True)
            changes.append("GOverlay cover")
        lc = librarycache(appid)
        if lc.parent.is_dir() and not (lc.exists() and lc.read_bytes() == portrait.read_bytes()):
            bak = Path(f"{lc}.bak")
            if lc.exists() and not bak.exists():
                lc.rename(bak)
            shutil.copyfile(portrait, lc)
            changes.append("Steam cover file")
        return changes

    def _apply_steam(self, appid: str, kind: str, src: Path, force: bool) -> bool:
        grids = grid_dirs()
        if not grids:
            raise ArtError("No Steam user folder found (is Steam set up?)")
        base = GRID_BASE[kind].format(appid)
        if not force and any((grids[0] / f"{base}.{e}").exists() for e in ("png", "jpg")):
            return False
        ext = "jpg" if src.suffix == ".jpg" else "png"
        for g in grids:
            for e in ("png", "jpg"):
                (g / f"{base}.{e}").unlink(missing_ok=True)
            shutil.copyfile(src, g / f"{base}.{ext}")
        return True

    def apply(self, appid: str, pieces, force: bool = False) -> Result:
        res = Result(appid)
        pieces = [p for p in PIECES if p in pieces]
        try:
            portrait = None
            known_none = {k for k in PIECES if (data_dir(appid) / f"{k}.none").exists()} if not force else set()
            if "goverlay" in pieces or "portrait" in pieces:
                portrait = self.fetch_top(appid, "portrait", force)
                if portrait is None:
                    res.missing.append("portrait")
            if portrait and "goverlay" in pieces:
                res.changes += self._apply_goverlay(appid, portrait)
            for kind in STEAM_PIECES:
                if kind not in pieces:
                    continue
                src = portrait if kind == "portrait" else self.fetch_top(appid, kind, force)
                if src is None:
                    if kind != "portrait" and kind not in known_none:
                        res.missing.append(kind)
                    continue
                if self._apply_steam(appid, kind, src, force):
                    res.changes.append(f"Steam {PIECE_LABEL[kind].lower()}")
        except ArtError as e:
            res.error = str(e)
        res.changes = list(dict.fromkeys(res.changes))
        return res

    # ---- public actions (all save state)
    def add(self, appid: str, pieces=PIECES, force: bool = False) -> Result:
        res = self.apply(appid, pieces, force)
        if not res.error:
            state = load_state()
            got = [p for p in pieces if not (p in ("goverlay", "portrait") and "portrait" in res.missing)]
            state[appid] = [p for p in PIECES if p in set(state.get(appid, [])) | set(got)]
            save_state(state)
        return res

    def set_from_url(self, appid: str, kind: str, url: str) -> Result:
        """User picked a specific image on SteamGridDB."""
        res = Result(appid)
        try:
            src = self._store_bytes(appid, kind, SGDB.fetch(url))
            (data_dir(appid) / f"{kind}.none").unlink(missing_ok=True)
            self._apply_steam(appid, kind, src, force=True)
            res.changes.append(f"Steam {PIECE_LABEL[kind].lower()}")
            state = load_state()
            pcs = set(state.get(appid, [])) | {kind}
            if kind == "portrait" and "goverlay" in pcs:
                res.changes += self._apply_goverlay(appid, src)
            state[appid] = [p for p in PIECES if p in pcs]
            save_state(state)
        except ArtError as e:
            res.error = str(e)
        return res

    def reset(self, appid: str, kind: str) -> None:
        """Undo one piece and go back to Steam's own art for it."""
        state = load_state()
        pcs = set(state.get(appid, []))
        if kind == "goverlay":
            lc = librarycache(appid)
            bak = Path(f"{lc}.bak")
            if bak.exists():
                bak.replace(lc)
            for c in gov_caches():
                (c / f"{appid}.jpg").unlink(missing_ok=True)
                (c / f"{appid}.jpg.fallback").unlink(missing_ok=True)
        else:
            base = GRID_BASE[kind].format(appid)
            for g in grid_dirs(create=False):
                for e in ("png", "jpg"):
                    (g / f"{base}.{e}").unlink(missing_ok=True)
            if kind != "portrait":
                for p in data_dir(appid).glob(f"{kind}.*"):
                    p.unlink()
        pcs.discard(kind)
        if not ({"goverlay", "portrait"} & pcs):
            (data_dir(appid) / "portrait.jpg").unlink(missing_ok=True)
            (data_dir(appid) / "portrait.none").unlink(missing_ok=True)
        if pcs:
            state[appid] = [p for p in PIECES if p in pcs]
        else:
            state.pop(appid, None)
            shutil.rmtree(data_dir(appid), ignore_errors=True)
        save_state(state)

    def remove(self, appid: str) -> None:
        for kind in PIECES:
            self.reset(appid, kind)
        shutil.rmtree(data_dir(appid), ignore_errors=True)
        state = load_state()
        state.pop(appid, None)
        save_state(state)

    def maintenance(self, games: dict[str, Game] | None = None) -> list[str]:
        games = games if games is not None else load_games()
        name = lambda a: games[a].name if a in games else ""
        log = ["Saved fixes:"]
        state = load_state()
        if not state:
            log.append("   none yet")
        for appid, pcs in state.items():
            log.append("   " + self.apply(appid, pcs).summary(name(appid)))

        if not load_settings().get("repair_goverlay", True):
            log.append("GOverlay repair is turned off in Preferences.")
            return log
        log.append("Steam covers GOverlay can't read:")
        n = 0
        for appid in games:
            if appid in state:
                continue
            lc = librarycache(appid)
            if not lc.exists() or not unreadable_for_goverlay(lc):
                continue
            n += 1
            try:
                tmp = lc.with_name(".baseline.jpg")
                self.img.to_baseline(lc, tmp)
                bak = Path(f"{lc}.bak")
                if not bak.exists():
                    shutil.copyfile(lc, bak)
                tmp.replace(lc)
                for c in gov_caches():
                    (c / f"{appid}.jpg").unlink(missing_ok=True)
                    (c / f"{appid}.jpg.fallback").unlink(missing_ok=True)
                log.append(f"   ✓ {appid} ({name(appid)}): re-saved Steam's cover as plain JPEG")
            except Exception as e:  # noqa: BLE001 — keep going with the rest
                log.append(f"   ✗ {appid} ({name(appid)}): {e}")
        if not n:
            log.append("   none")

        log.append("Broken GOverlay covers:")
        n = 0
        have_key = bool(get_key())
        for c in gov_caches():
            for f in sorted(c.glob("*.jpg")):
                appid = f.stem
                if not appid.isdigit() or appid in load_state() or not broken_cover(f):
                    continue
                n += 1
                if have_key:
                    r = self.add(appid, ["goverlay"])
                    if "portrait" in r.missing:
                        f.unlink(missing_ok=True)
                        Path(f"{f}.fallback").unlink(missing_ok=True)
                        log.append(f"   • {appid} ({name(appid)}): no cover on SteamGridDB — removed the broken file")
                    else:
                        log.append("   " + r.summary(name(appid)))
                else:
                    f.unlink(missing_ok=True)
                    Path(f"{f}.fallback").unlink(missing_ok=True)
                    log.append(f"   ✓ {appid} ({name(appid)}): removed so GOverlay retries")
        if not n:
            log.append("   none")
        return log


def game_status(appid: str, state: dict[str, list[str]]) -> dict:
    lc = librarycache(appid)
    st = {
        "fixed": state.get(appid, []),
        "goverlay_unreadable": lc.exists() and unreadable_for_goverlay(lc),
        "goverlay_broken": any(broken_cover(c / f"{appid}.jpg") for c in gov_caches()),
        "no_cover": current_art(appid, "portrait") is None,
    }
    st["attention"] = not st["fixed"] and (st["goverlay_unreadable"] or st["goverlay_broken"] or st["no_cover"])
    return st


def steam_users() -> list[str]:
    return sorted(p.parent.name for p in (STEAM / "userdata").glob("*/config") if p.parent.name != "0")


def storage_usage() -> tuple[int, int]:
    """(bytes used by downloaded art, number of games with downloads)"""
    total, games = 0, 0
    if DATA.is_dir():
        for d in DATA.iterdir():
            if d.is_dir():
                games += 1
                total += sum(f.stat().st_size for f in d.rglob("*") if f.is_file())
    return total, games


def clear_unused_downloads() -> int:
    """Delete downloads for games that no longer have any fix. Returns how many folders were removed."""
    state = load_state()
    n = 0
    if DATA.is_dir():
        for d in DATA.iterdir():
            if d.is_dir() and d.name not in state:
                shutil.rmtree(d, ignore_errors=True)
                n += 1
    return n
