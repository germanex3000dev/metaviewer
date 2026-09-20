#!/usr/bin/env python3
"""
metaviewer - a beautiful metadata inspection & editing multitool (TUI) for Termux.

Wraps exiftool behind a curses interface. Browse files, inspect and group
metadata, scan trees, extract GPS, compare files, find duplicates, search,
edit, renamer, batch date-shift, strip categories, and export to
JSON / CSV / GPX / KML / TXT.

By Germanex3000

Run:
    python metaviewer_tui.py
    python metaviewer_tui.py /path/to/start/dir
"""

import curses
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

ENTER_KEY = getattr(curses, "KEY_ENTER", 10)

PRIORITY_FIELDS = [
    "FileName", "Directory", "FileType", "FileSize", "FileModifyDate",
    "ImageWidth", "ImageHeight", "ImageSize",
    "Make", "Model", "Software",
    "CreateDate", "DateTimeOriginal", "ModifyDate",
    "GPSLatitude", "GPSLongitude", "GPSPosition", "GPSAltitude",
    "Author", "Creator", "Producer", "Title", "Subject",
    "Duration", "AudioBitrate", "VideoCodec", "Rating",
]

QUICK_EDIT_FIELDS = [
    "DateTimeOriginal", "CreateDate", "ModifyDate", "Author", "Artist",
    "Title", "Subject", "Copyright", "GPSLatitude", "GPSLongitude",
    "Rating", "Label", "ImageDescription",
]

# file extensions grouped by media type (lowercase, without dot)
TYPE_MAP = {
    "images": {
        "jpg", "jpeg", "png", "gif", "bmp", "webp", "tif", "tiff", "heic",
        "heif", "raw", "cr2", "cr3", "nef", "arw", "dng", "orf", "rw2",
        "svg", "ico", "psd", "xcf",
    },
    "videos": {
        "mp4", "mov", "mkv", "avi", "webm", "flv", "wmv", "m4v", "mpg",
        "mpeg", "3gp", "ts", "mts", "m2ts", "vob", "ogv",
    },
    "audio": {
        "mp3", "flac", "wav", "ogg", "oga", "opus", "m4a", "aac", "wma",
        "aiff", "alac", "mid", "midi", "ac3",
    },
    "docs": {
        "pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "odt", "ods",
        "odp", "epub", "md", "txt", "rtf",
    },
    "archives": {
        "zip", "rar", "7z", "tar", "gz", "bz2", "xz", "zst", "tgz",
    },
    "code": {
        "py", "js", "ts", "c", "h", "cpp", "hpp", "rs", "go", "java",
        "sh", "json", "xml", "yaml", "yml", "toml", "html", "css",
        "sql", "rb", "php", "lua",
    },
}
TYPE_LABELS = ["all", "images", "videos", "audio", "docs", "archives", "code"]

# group prefix (from "Group:Name" keys) -> canonical group shown in the viewer
GROUP_CANON = [
    (("System", "File"), "File"),
    (("QuickTime", "MP4", "Track", "Movie", "SampleTable", "Hash"), "Video"),
    (("IFD0", "ExifIFD", "Exif", "Canon", "Nikon", "Sony", "Samsung",
      "Panasonic", "Olympus", "FujiFilm", "Pentax"), "EXIF"),
    (("XMP",), "XMP"),
    (("IPTC",), "IPTC"),
    (("PNG", "GIF", "BMP", "TIFF", "EXE"), "Format"),
    (("Photoshop", "ICC_Profile", "ICC-header"), "Embedded"),
    (("Composite", "Approximate", "Extra"), "Computed"),
    (("GPS",), "GPS"),
]


def canonical_group(raw):
    for keys, label in GROUP_CANON:
        for k in keys:
            if raw == k or raw.startswith(k + "-") or raw.startswith(k + "_"):
                return label
    return raw if raw else "Other"


GROUP_ORDER = ["File", "EXIF", "GPS", "XMP", "IPTC", "Video", "Embedded",
               "Format", "Computed", "Other"]


# ---------- exiftool backend ----------

def check_exiftool():
    return shutil.which("exiftool") is not None


def run_exiftool(paths, all_fields=False, extra=None):
    if not paths:
        return []
    cmd = ["exiftool", "-json", "-G1", "-a", "-u"]
    if extra:
        cmd += extra
    cmd += [str(p) for p in paths]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    except (OSError, subprocess.SubprocessError):
        return []
    if not result.stdout.strip():
        return []
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        return []


def run_exiftool_many(paths, on_chunk=None):
    """Run exiftool over paths in batches so we can show progress."""
    records = []
    n = max(1, min(300, len(paths)))
    for i in range(0, len(paths), n):
        chunk = paths[i:i + n]
        if on_chunk:
            on_chunk(i + 1, len(paths), chunk)
        records.extend(run_exiftool(chunk))
    return records


def strip_group(key):
    return key.split(":")[-1]


def group_of(key):
    if ":" in key:
        return canonical_group(key.split(":", 1)[0])
    return "Other"


def filter_record(record, all_fields):
    if all_fields:
        return record
    out = {}
    for k, v in record.items():
        bare = strip_group(k)
        if bare in PRIORITY_FIELDS or bare == "SourceFile":
            out[k] = v
    return out


def extract_gps(record):
    lat = lon = None
    for k, v in record.items():
        bare = strip_group(k)
        if bare == "GPSLatitude":
            lat = v
        elif bare == "GPSLongitude":
            lon = v
    return lat, lon


def dms_parse(value):
    """Turn a DMS string like \"40 deg 44' 27.96\"\" into a signed decimal."""
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value)
    m = re.match(r"([-+]?[\d.]+)\s*deg?\s*(\d+)?['\u2032]?\s*([\d.]+)?.?[\"'\u2033]?(.*)",
                 s.replace("\u2032", "'").replace("\u2033", '"'))
    if not m:
        try:
            return float(s)
        except ValueError:
            return None
    deg = float(m.group(1))
    mm = float(m.group(2) or 0)
    ss = float(m.group(3) or 0)
    hemi = m.group(4).strip()
    dec = abs(deg) + mm / 60.0 + ss / 3600.0
    if deg < 0 or hemi in ("S", "W"):
        dec = -dec
    return dec


def extract_gps_dec(record):
    lat, lon = extract_gps(record)
    return (dms_parse(lat), dms_parse(lon)) if (lat and lon) else (None, None)


def build_maps_links(lat, lon):
    return {
        "Google Maps": f"https://maps.google.com/?q={lat},{lon}",
        "OpenStreetMap": f"https://www.openstreetmap.org/?mlat={lat}&mlon={lon}#map=16/{lat}/{lon}",
    }


def write_field(path, field, value):
    cmd = ["exiftool", "-overwrite_original", f"-{field}={value}", str(path)]
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    ok = result.returncode == 0 and "error" not in result.stderr.lower()
    return ok, (result.stdout + result.stderr).strip()


def erase_field(path, field):
    cmd = ["exiftool", "-overwrite_original", f"-{field}=", str(path)]
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    ok = result.returncode == 0 and "error" not in result.stderr.lower()
    return ok, (result.stdout + result.stderr).strip()


def shift_dates(paths, offset):
    """Shift all dates by offset like '2:30:00' or '-0:03:15'. In place."""
    results = []
    for p in paths:
        cmd = ["exiftool", "-overwrite_original", f"-AllDates+={offset}", str(p)]
        r = subprocess.run(cmd, capture_output=True, text=True, check=False)
        ok = r.returncode == 0 and "error" not in r.stderr.lower()
        results.append((p, ok, (r.stdout + r.stderr).strip()))
    return results


def wipe_metadata(paths, group=None):
    """Strip all metadata, or all metadata inside one category (e.g. 'gps')."""
    results = []
    for p in paths:
        tag = f"-{group}:all=" if group else "-all="
        cmd = ["exiftool", "-overwrite_original", tag, str(p)]
        r = subprocess.run(cmd, capture_output=True, text=True, check=False)
        ok = r.returncode == 0 and "error" not in r.stderr.lower()
        results.append((p, ok, (r.stdout + r.stderr).strip()))
    return results


# ---------- generic helpers ----------

def fmt_size(num):
    if num is None:
        return "?"
    if isinstance(num, (int, float)):
        n = float(num)
    else:
        m = re.match(r"([\d.]+)\s*([KMGTPE]?B?)", str(num))
        if not m:
            return str(num)
        n = float(m.group(1))
        u = m.group(2).upper()
        mult = {"": 1, "B": 1, "KB": 1024, "K": 1024, "MB": 1024 ** 2,
                "M": 1024 ** 2, "GB": 1024 ** 3, "G": 1024 ** 3,
                "TB": 1024 ** 4, "T": 1024 ** 4}[u]
        n *= mult
    for unit in ("B", "kB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{int(n)} B"
        n /= 1024
    return f"{n:.1f} TB"


def parse_bytes(v):
    m = re.match(r"([\d.]+)\s*([KMGT]?i?B?)", str(v))
    if not m:
        return 0
    n = float(m.group(1))
    u = m.group(2).upper()
    mult = {"": 1, "B": 1, "KB": 1024, "K": 1024, "MB": 1024 ** 2,
            "M": 1024 ** 2, "GB": 1024 ** 3, "G": 1024 ** 3,
            "TB": 1024 ** 4, "T": 1024 ** 4}.get(u, 1)
    return int(n * mult)


def fmt_num(n):
    if n is None:
        return "?"
    n = float(n)
    if n >= 1e9:
        return f"{n / 1e9:.2f}G"
    if n >= 1e6:
        return f"{n / 1e6:.1f}M"
    if n >= 1e3:
        return f"{n / 1e3:.0f}k"
    return f"{int(n)}"


def nice_date(raw):
    if raw is None:
        return "?"
    s = str(raw).strip()
    s = re.sub(r"(\d{4}):(\d{2}):(\d{2})", r"\1-\2-\3", s)
    return s[:19]


def cli_exists(cmd):
    return shutil.which(cmd) is not None


def open_url(url):
    """Open in Termux / Linux / macOS. Returns True if launched."""
    for cmd in (["termux-open-url", url], ["xdg-open", url], ["open", url]):
        if cli_exists(cmd[0]):
            try:
                subprocess.Popen(cmd, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL)
                return True
            except OSError:
                pass
    return False


def listdir_sort(path, sort_key, dirs_first, hide_dot, type_filter="all", filter_str=""):
    try:
        entries = [p for p in Path(path).iterdir()
                   if (not hide_dot) or not p.name.startswith(".")]
    except OSError:
        return []
    if filter_str:
        fl = filter_str.lower()
        entries = [e for e in entries if fl in e.name.lower()]
    if type_filter != "all":
        entries = [e for e in entries if guess_kind(e) == type_filter]
    if dirs_first:
        entries.sort(key=lambda p: (0 if p.is_dir() else 1, _sorter(p, sort_key)))
    else:
        entries.sort(key=lambda p: _sorter(p, sort_key))
    return entries


def _sorter(p, key):
    if key == "name":
        return p.name.lower()
    if key == "ext":
        return (p.suffix.lower(), p.name.lower())
    if key == "size":
        try:
            return p.stat().st_size
        except OSError:
            return 0
    if key == "mtime":
        try:
            return p.stat().st_mtime
        except OSError:
            return 0
    return p.name.lower()


def guess_kind(p):
    if p.is_dir():
        return "dir"
    ext = p.suffix.lower().lstrip(".")
    for kind, exts in TYPE_MAP.items():
        if ext in exts:
            return kind
    if p.name in (".git", ".cache", "__pycache__"):
        return "other"
    return "other"


def hash_file(path):
    h = hashlib.md5()
    try:
        with open(path, "rb") as f:
            for blk in iter(lambda: f.read(1 << 20), b""):
                h.update(blk)
        return h.hexdigest()
    except OSError:
        return None


# ---------- theming ----------

_BASIC = {
    "cyan": curses.COLOR_RED, "magenta": curses.COLOR_RED,
    "yellow": curses.COLOR_RED, "green": curses.COLOR_RED,
    "red": curses.COLOR_RED, "blue": curses.COLOR_RED,
    "white": curses.COLOR_RED, "black": curses.COLOR_BLACK,
}
_EXT = {
    "cyan": 203, "magenta": 203, "yellow": 196, "green": 203,
    "red": 196, "blue": 203, "white": 255, "black": 16,
    "gray": 124, "dim": 88, "darkgraph": 196, "softcyan": 203,
}


class Theme:
    """Resolve a palette into curses color pairs at startup."""

    def __init__(self):
        self.ext = False

    def setup(self):
        curses.start_color()
        curses.use_default_colors()
        self.ext = hasattr(curses, "COLORS") and curses.COLORS >= 256
        cc = _EXT if self.ext else _BASIC
        blk = cc["black"] if self.ext else curses.COLOR_BLACK
        red = cc["red"] if self.ext else curses.COLOR_RED
        lite = cc["cyan"] if self.ext else curses.COLOR_RED
        dim_r = cc["gray"] if self.ext else curses.COLOR_RED
        deep_r = cc["dim"] if self.ext else curses.COLOR_RED

        def p(n, fg, bg):
            try:
                curses.init_pair(n, fg, bg)
            except curses.error:
                pass

        p(17, lite, blk)
        p(18, red, blk)
        p(19, dim_r, blk)
        p(20, deep_r, blk)
        p(21, red, blk)
        p(22, lite, blk)
        # pure black canvas, crimson-red ink
        p(1, lite, blk)    # accent
        p(2, lite, blk)    # highlight / GPS
        p(3, lite, blk)    # plain title
        p(4, dim_r, blk)   # dim
        p(5, lite, blk)    # success
        p(6, red, blk)     # danger
        p(7, lite, blk)    # secondary accent
        p(8, lite, blk)    # info
        p(9, blk, red)     # bar: black on crimson
        p(10, blk, lite)   # bar accent
        p(11, blk, red)    # selected row
        p(12, blk, lite)   # marked file
        p(13, dim_r, blk)  # border
        p(14, lite, blk)   # value text
        p(15, blk, blk)    # pure background

    def pair(self, n):
        try:
            return curses.color_pair(n)
        except curses.error:
            return 0


THEME = Theme()

ACCENT = 1
WARN = 2
TITLE = 3
DIM = 4
OK = 5
DANGER = 6
MAG = 7
INFO = 8
BAR = 9
BARACC = 10
SEL = 11
MARK = 12
BORDER = 13
VALUE = 14
BG = 15# ---------- TUI core ----------

class TUI:
    def __init__(self, stdscr, start_dir):
        self.scr = stdscr
        self.cwd = Path(start_dir).resolve()
        self.selected = set()
        self.status = ""
        self.clip = ""
        self.font_ext = self._pair_type()
        curses.curs_set(0)
        THEME.setup()
        if os.environ.get("META_AUTOTEST"):
            self.scr.timeout(30)

    def _pair_type(self):
        return curses.color_pair if hasattr(curses, "color_pair") else (lambda n: 0)

    def h(self):
        return self.scr.getmaxyx()[0]

    def w(self):
        return self.scr.getmaxyx()[1]

    def a(self, n, flags=0):
        return THEME.pair(n) | flags

    # ---- drawing primitives ----
    def put(self, y, x, s, attr=0, pad=True):
        h, w = self.scr.getmaxyx()
        if y < 0 or y >= h or x >= w:
            return
        try:
            if pad:
                s = s.ljust(max(0, w - x))
                self.scr.addnstr(y, x, s[:max(0, w - x)], max(0, w - x), attr)
            else:
                self.scr.addnstr(y, x, s, max(0, w - x - 1), attr)
        except curses.error:
            pass

    def hline(self, y, attr=BORDER):
        w = self.w()
        self.put(y, 0, "─" * w, self.a(BORDER))

    def fill_bg(self, attr=0):
        h, w = self.scr.getmaxyx()
        for y in range(h):
            self.put(y, 0, " " * w, attr)

    def header(self, title):
        h, w = self.scr.getmaxyx()
        self.fill_bg(self.a(BG))
        bar = f"  metaviewer "
        self.put(0, 0, bar, self.a(BARACC, curses.A_BOLD))
        self.put(0, len(bar), f"· {title}", self.a(BAR))
        if self.status:
            self.put(1, 0, self.status, self.a(BAR))
        else:
            self.put(1, 0, " ", self.a(BAR))
        self.scr.refresh()

    def footer(self, hint, right=None):
        h, w = self.scr.getmaxyx()
        line = f"  {hint}"
        attr = self.a(BAR)
        self.put(h - 1, 0, line, attr)
        if right:
            r = f" {right} "
            self.put(h - 1, w - len(r), r, self.a(BARACC, curses.A_BOLD))
        self.scr.refresh()

    def msg(self, text, pause=True):
        h, w = self.scr.getmaxyx()
        self.put(h - 2, 0, text, self.a(WARN, curses.A_BOLD))
        self.scr.refresh()
        if pause:
            self.scr.getch()

    def err(self, text, pause=True):
        h, w = self.scr.getmaxyx()
        self.put(h - 2, 0, text, self.a(DANGER, curses.A_BOLD))
        self.scr.refresh()
        if pause:
            self.scr.getch()

    def input_line(self, prompt, default=""):
        h, w = self.scr.getmaxyx()
        y = h - 2
        curses.echo()
        curses.curs_set(1)
        self.put(y, 0, prompt, self.a(ACCENT, curses.A_BOLD))
        startx = len(prompt) + 1
        self.put(y, startx, default if default else " " * (w - startx - 2),
                 self.a(VALUE))
        self.scr.move(y, startx)
        self.scr.refresh()
        try:
            val = self.scr.getstr(y, startx, w - startx - 2).decode("utf-8")
        except Exception:
            val = ""
        curses.noecho()
        curses.curs_set(0)
        val = val.strip()
        return val if val else default

    def yesno(self, prompt, default_no=False):
        self.msg(f"{prompt}  (y/N)", pause=False)
        while True:
            key = self.scr.getch()
            if key in (ord("y"), ord("Y")):
                return True
            if key in (ord("n"), ord("N"), 27, 10, 13):
                return False

    def press_any(self, hint="press any key"):
        self.footer(hint)
        self.scr.getch()

    # ---- menu selector with descriptions ----
    def menu(self, title, options, hint="↑/↓ move   j/k   ENTER select   q back",
             width=0, start_with_prompt=None):
        """options: list of str, or list of (title, desc)."""
        idx = 0
        top = 0
        n = len(options)
        while True:
            h, w = self.scr.getmaxyx()
            self.header(f" {title}")
            list_left = 3
            vis = h - 4
            if n and idx < top:
                top = idx
            if n and idx >= top + vis:
                top = idx - vis + 1

            for row, i in enumerate(range(top, min(n, top + vis))):
                opt = options[i]
                if isinstance(opt, tuple):
                    name, desc = opt
                    line = f"▸ {name}"
                    attr = (self.a(SEL, curses.A_BOLD) if i == idx
                            else self.a(TITLE))
                    self.put(2 + row, list_left, line, attr)
                    if desc and (i == idx or w > 60):
                        dw = max(0, w - list_left - len(name) - 6)
                        if dw > 8:
                            self.put(2 + row, list_left + len(line) + 2,
                                     desc[:dw], self.a(DIM))
                else:
                    line = f"▸ {opt}"
                    attr = (self.a(SEL, curses.A_BOLD) if i == idx
                            else self.a(TITLE))
                    self.put(2 + row, list_left, line, attr)

            self.footer(hint, right=f"{idx + 1}/{n} · {self.cwd}")
            key = self.scr.getch()
            if key in (curses.KEY_UP, ord("k")):
                idx = (idx - 1) % n
            elif key in (curses.KEY_DOWN, ord("j")):
                idx = (idx + 1) % n
            elif key in (ENTER_KEY, 10, 13):
                return idx
            elif key in (curses.KEY_RESIZE,):
                continue
            elif key in (ord("q"), 27):
                return None

    # ---- file browser (multi-select) ----
    def browse(self, multi=True, title="Browse"):
        cwd = self.cwd
        idx = 0
        top = 0
        selected = set(self.selected)
        sort_key = "name"
        dirs_first = True
        hide_dot = True
        type_filter = "all"
        filter_str = ""
        show_preview = self.w() >= 84
        preview = {}        # name -> record
        preview_job = None  # thread
        preview_pending = ""
        last_move = 0.0

        while True:
            entries = listdir_sort(cwd, sort_key, dirs_first, hide_dot,
                                   type_filter, filter_str)

            if not entries and cwd.parent != cwd:
                entries = [Path(str(cwd) + "/.empty")]

            display = [".. (up)"]
            for p in entries:
                if p.name == ".empty":
                    display.append("(empty)")
                elif p.is_dir():
                    display.append(p.name + "/")
                else:
                    display.append(p.name)
            h, w = self.scr.getmaxyx()
            vis = h - 5
            if idx < top:
                top = idx
            if idx >= top + vis:
                top = idx - vis + 1

            pane_w = (max(24, min(40, (w // 2) - 6)) if show_preview else 0)
            list_col = 3
            list_w = w - list_col - pane_w - 4

            self.header(f" {title}: {cwd}" + (f"  [filter: {filter_str}]" if filter_str else ""))
            wide = list_w >= 44
            if wide:
                name_w = max(10, list_w - 40)
                tw, dw = 7, 16
                tx = list_col + name_w + 2
                sx = tx + tw + 1
                mx = sx + 8 + 1
                head = f"{'Name':<{name_w}} {'Type':<{tw}} {'Size':>8} {'Modified':<{dw}}"
                self.put(2, list_col, head[:list_w], self.a(DIM))
            else:
                name_w = max(6, list_w - 4)

            for row, i in enumerate(range(top, min(len(display), top + vis))):
                y = 3 + row
                if y >= h - 1:
                    break
                real_i = i - 1
                p = entries[real_i] if (real_i >= 0 and real_i < len(entries)) else None
                name_str = display[i]
                mark = " "
                if p is not None and p in selected:
                    mark = "■"
                is_cur = (i == idx)
                attr = (self.a(SEL, curses.A_BOLD) if is_cur else 0)
                if p is None:
                    self.put(y, list_col, f"  {name_str[:list_w-3]:<{max(1, list_w-3)}}", attr)
                    continue
                kind = guess_kind(p)
                try:
                    st = p.stat()
                    sizev = fmt_size(st.st_size)
                    mt = time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime))
                except OSError:
                    sizev, mt = "?", "?"
                icon = ICONS.get(kind, "·")
                if p.is_dir():
                    icon, sizev = "▸", ""
                color = KIND_COLORS.get(kind, DIM)
                nf = name_w - 4
                name_p = name_str
                self.put(y, list_col, f"{mark} {icon} {name_p[:nf]:<{nf}}", attr)
                if wide and not p.is_dir():
                    self.put(y, tx, f"{kind:<{tw}}", self.a(color))
                    self.put(y, sx, f"{sizev:>8}", self.a(color, curses.A_BOLD))
                    self.put(y, mx, f"{mt[:16]:<16}", self.a(DIM))
                elif not wide and not p.is_dir():
                    self.put(y, mx if False else list_col + name_w - 2, f"{sizev:>6}", self.a(color, curses.A_BOLD))

            # selected counter
            sel_line = f"{len(selected)} marked" if selected else ""
            self.put(h - 2, list_col, sel_line, self.a(MARK, curses.A_BOLD))

            # preview pane
            preview_needed = show_preview and pane_w > 20
            if preview_needed:
                px = w - pane_w - 1
                self.box(2, px, pane_w, h - 4, "preview")
                self.render_preview(preview, entries, idx, px, pane_w, h)
            else:
                if show_preview:
                    show_preview = False
                # clear any stale pane drawing on the right side
                for yy in range(2, h - 2):
                    self.put(yy, max(42, w // 2),
                             " " * (w - max(42, w // 2)), 0)

            hint = ("↑/↓ move  ENTER open/select  SPACE mark  a all  / find  s sort  "
                    "t type  p preview  q back")
            self.footer(hint, right=sort_key)

            # ---- idle preview fetch ----
            now_key = entries[idx - 1].as_posix() if (idx > 0 and idx - 1 < len(entries)
                                                      and not entries[idx - 1].is_dir()
                                                      and not entries[idx - 1].name == ".empty") else ""
            if show_preview:
                t_now = time.time()
                if preview_pending != now_key and t_now - last_move > 0.25:
                    preview_pending = now_key
                    last_move = t_now
                    if now_key:
                        preview_job = PreviewJob(preview, now_key)
                        preview_job.start()

            self.scr.refresh()

            key = self.scr.getch()
            if key in (curses.KEY_UP, ord("k")):
                idx = (idx - 1) % max(1, len(display))
            elif key in (curses.KEY_DOWN, ord("j")):
                idx = (idx + 1) % max(1, len(display))
            elif key == ord(" "):
                if not multi or idx == 0:
                    continue
                p = entries[idx - 1]
                if p.name == ".empty":
                    continue
                if p.is_dir():
                    # mark whole subtree
                    sub = collect_recursive(p)
                    if p in selected:
                        for s in list(selected):
                            if s.is_relative_to(p):
                                selected.discard(s)
                    else:
                        selected.update(sub)
                else:
                    if p in selected:
                        selected.discard(p)
                    else:
                        selected.add(p)
            elif key == ord("a"):
                if not multi:
                    continue
                for p in entries:
                    if p.is_file():
                        selected.add(p)
                    elif p.name != ".empty":
                        selected.update(collect_recursive(p))
            elif key == ord("d"):
                selected.clear()
            elif key == ord("/"):
                filter_str = self.input_line("Filter (name contains): ", filter_str)
                idx, top = 0, 0
            elif key == ord("s"):
                sk = self.menu("Sort by", ["name", "extension", "size", "modified"])
                if sk is not None:
                    sort_key = ["name", "ext", "size", "mtime"][sk]
            elif key == ord("t"):
                t = self.menu("Type filter", TYPE_LABELS)
                if t is not None:
                    type_filter = TYPE_LABELS[t]
                idx, top = 0, 0
            elif key == ord("."):
                hide_dot = not hide_dot
            elif key == ord("p"):
                show_preview = not show_preview
            elif key == ord("r"):
                pass  # refresh (entries recomputed each frame)
            elif key in (ENTER_KEY, 10, 13):
                if idx == 0:
                    cwd = cwd.parent if cwd.parent != cwd else cwd
                    idx, top = 0, 0
                    continue
                p = entries[idx - 1]
                if p.name == ".empty":
                    continue
                if p.is_dir():
                    cwd = p
                    idx, top = 0, 0
                    continue
                if multi:
                    selected.add(p)
                    self.selected = set(selected)
                    self.cwd = cwd
                    return list(selected), cwd
                else:
                    self.cwd = cwd
                    return [p], cwd
            elif key in (ord("q"), 27):
                self.selected = set(selected)
                self.cwd = cwd
                if selected:
                    return list(selected), cwd
                return None, cwd
        return None, cwd

    def box(self, y, x, w, h, title, attr=None):
        attr = attr or self.a(BORDER)
        self.put(y, x, "╭" + "─" * max(0, w - 2) + "╮", attr)
        self.put(y + h - 1, x, "╰" + "─" * max(0, w - 2) + "╯", attr)
        for yy in range(y + 1, y + h - 1):
            self.put(yy, x, "│", attr)
            self.put(yy, x + w - 1, "│", attr)
        if title:
            self.put(y, x + 1, f" {title} ", self.a(BAR))

    def render_preview(self, preview, entries, idx, px, pane_w, h):
        if idx == 0 or idx - 1 >= len(entries):
            for yy in range(3, h - 1):
                self.put(yy, px + 1, " " * (pane_w - 2))
            self.put(3, px + 1, "no selection", self.a(DIM))
            return
        p = entries[idx - 1]
        if p.is_dir():
            for yy in range(3, h - 1):
                self.put(yy, px + 1, " " * (pane_w - 2))
            self.put(3, px + 1, "directory", self.a(DIM))
            return
        rec = preview.get(p.as_posix())
        for yy in range(3, h - 1):
            self.put(yy, px + 1, " " * (pane_w - 2))
        if rec is None:
            self.put(3, px + 1, "reading…", self.a(DIM))
            return
        lines = []
        for k, v in rec.items():
            if k in ("SourceFile",):
                continue
            bare = strip_group(k)
            if bare in PRIORITY_FIELDS:
                lines.append((bare, str(v) if v is not None else ""))
        if not lines:
            lines = [("FileType", rec.get("File:FileType", "unknown")),
                     ("FileSize", rec.get("System:FileSize", ""))]
        row = 3
        for bare, val in lines[:h - 8]:
            val = val[:pane_w - len(bare) - 4]
            self.put(row, px + 1, f"{bare:<{min(14, pane_w - 3)}}: {val[:max(0, pane_w - 20)]}",
                     (self.a(ACCENT) if row % 2 == 0 else self.a(BORDER)))
            row += 1


class PreviewJob(threading.Thread):
    def __init__(self, store, path):
        super().__init__(daemon=True)
        self.store = store
        self.path = path

    def run(self):
        if self.path in self.store:
            return
        recs = run_exiftool([self.path])
        if recs:
            self.store[self.path] = recs[0]


ICONS = {
    "dir": "▸", "images": "▣", "videos": "▶", "audio": "♪", "docs": "¶",
    "archives": "▤", "code": "{}", "other": "·",
}
KIND_COLORS = {
    "dir": ACCENT, "images": INFO, "videos": MAG, "audio": WARN,
    "docs": OK, "archives": DIM, "code": MAG, "other": DIM,
}

# ---------- record viewer ----------

def value_attr(key, v):
    bare = strip_group(key)
    if "GPS" in bare or "Latitude" in bare or "Longitude" in bare:
        return (WARN, curses.A_BOLD)
    if "Date" in bare or "Time" in bare:
        return (OK, 0)
    if "Size" in bare or "Width" in bare or "Height" in bare:
        return (INFO, 0)
    if bare in ("Make", "Model", "Software", "Creator", "Author"):
        return (MAG, 0)
    return (VALUE, 0)


def build_view_lines(record):
    """Return (sections, gps line) where sections is list of (group, [(key, val)])."""
    by_group = {}
    for k, v in record.items():
        if k == "SourceFile":
            continue
        g = group_of(k)
        by_group.setdefault(g, []).append((k, v))
    ordered = [g for g in GROUP_ORDER if g in by_group]
    ordered += [g for g in by_group if g not in GROUP_ORDER]
    return [(g, by_group[g]) for g in ordered]


def render_viewer(tui, title, total, idx, sections, src, gps, scroll, name_col):
    h, w = tui.h(), tui.w()
    tui.header(f" {title}" + (f"  [{idx + 1}/{total}]" if total > 1 else ""))
    if src:
        tui.put(1, 3, Path(src).name, tui.a(BARACC, curses.A_BOLD))
        tui.put(2, 3, str(Path(src).parent), tui.a(BAR))
        tui.hline(3)

    flat = []
    for g, items in sections:
        flat.append(("__HEAD__", g))
        flat.extend(items)
    vis = h - 5
    if scroll > max(0, len(flat) - vis):
        scroll = max(0, len(flat) - vis)
    row = 4
    for k, v in flat[scroll:scroll + vis]:
        if row >= h - 2:
            break
        if k == "__HEAD__":
            tui.put(row, 3, f"◆ {v}", tui.a(ACCENT, curses.A_BOLD))
        else:
            bare = strip_group(k)
            col, extra = value_attr(k, v)
            text = f"{bare[:name_col]:<{name_col}}: {v}"
            tui.put(row, 3, text, tui.a(col, extra))
        row += 1

    if gps:
        tui.put(h - 2, 3, f"GPS {gps}", tui.a(WARN, curses.A_BOLD))
    return scroll


def view_records(tui, records, all_fields=False, title="Metadata"):
    rec_idx = 0
    scroll = 0
    gutter = True
    while True:
        h, w = tui.h(), tui.w()
        if not records:
            tui.header(f" {title}")
            tui.put(3, 3, "No metadata returned.", tui.a(DIM))
            tui.footer("q back")
            if tui.scr.getch() in (ord("q"), 27):
                return
            continue
        record = records[rec_idx]
        filtered = filter_record(record, all_fields)
        src = record.get("SourceFile", "unknown")
        lat, lon = extract_gps(record)
        gps = f"{nice_date(lat)}, {nice_date(lon)}" if (lat and lon) else None
        name_col = max(14, min(24, (w // 3)))
        view_lines = build_view_lines(filtered)
        render_viewer(tui, title, len(records), rec_idx, view_lines, src,
                      gps, scroll, name_col)
        hint = ("↑/↓ scroll  n/p files  a fields  g maps  c copy GPS  q back")
        tui.footer(hint, right=f"{rec_idx + 1}/{len(records)}")
        tui.scr.refresh()
        key = tui.scr.getch()
        if key in (curses.KEY_UP, ord("k")):
            scroll = max(0, scroll - 1)
        elif key in (curses.KEY_DOWN, ord("j")):
            scroll += 1
        elif key == ord("n"):
            rec_idx = (rec_idx + 1) % len(records)
            scroll = 0
        elif key == ord("p"):
            rec_idx = (rec_idx - 1) % len(records)
            scroll = 0
        elif key == ord("a"):
            all_fields = not all_fields
            scroll = 0
        elif key in (ord("g"), ord("m")):
            if gps:
                links = build_maps_links(lat, lon)
                tui.clip = links["Google Maps"]
                opts = [("Google Maps", links["Google Maps"]),
                        ("OpenStreetMap", links["OpenStreetMap"]),
                        ("Copy link to clipboard", ""),
                        ("Back", "")]
                c = tui.menu("Maps", opts, hint="ENTER open/q back")
                if c in (0, 1):
                    if not open_url(opts[c][1]):
                        tui.msg(f"Could not open browser.\n{opts[c][1]}", pause=True)
            else:
                tui.msg("No GPS data for this file.", pause=False)
        elif key == ord("c"):
            if gps:
                tui.clip = f"{lat},{lon}"
                tui.msg(f"Copied: {tui.clip}  (paste in your terminal)", pause=False)
        elif key == ord("e"):
            export_records_quick(tui, [record])
        elif key in (ord("q"), 27):
            return

def collect_recursive(base):
    try:
        return sorted([p for p in Path(base).rglob("*") if p.is_file()])
    except OSError:
        return []# ---------- scanning / progress ----------

def scan_many(tui, files, label="Scanning"):
    def cb(done, total, chunk):
        tui.status = f" {label}… {done}/{total} "
    tui.status = f" {label}… 0/{len(files)} "
    tui.header(f" {label}")
    tui.scr.refresh()
    out = run_exiftool_many(files, on_chunk=cb)
    tui.status = ""
    return out


def view_lines(tui, title, lines, hint="↑/↓ scroll  q back", footer_right="",
               on_sel=None):
    """Scrollable report view. lines may be (text, attr) tuples or plain str."""
    idx = 0
    top = 0
    while True:
        h, w = tui.h(), tui.w()
        tui.header(f" {title}")
        vis = h - 4
        if idx < top:
            top = idx
        if idx >= top + vis:
            top = idx - vis + 1
        for row, i in enumerate(range(top, min(len(lines), top + vis))):
            line = lines[i]
            if isinstance(line, tuple):
                text, attr = line
            else:
                text, attr = (line, 0)
            tui.put(2 + row, 3, text[:w - 6], attr)
        tui.footer(hint, right=footer_right)
        tui.scr.refresh()
        key = tui.scr.getch()
        if key in (curses.KEY_UP, ord("k")):
            idx = max(0, idx - 1)
        elif key in (curses.KEY_DOWN, ord("j")):
            idx = min(len(lines) - 1, idx + 1)
        elif key == curses.KEY_PPAGE:
            idx = max(0, idx - vis)
        elif key == curses.KEY_NPAGE:
            idx = min(len(lines) - 1, idx + vis)
        elif on_sel and key in (ENTER_KEY, 10, 13):
            if on_sel(idx):
                return
        elif key in (ord("q"), 27):
            return


# ---------- actions ----------

def action_inspect_single(tui):
    result, tui.cwd = tui.browse(multi=False, title="Pick a file")
    if not result:
        return
    records = run_exiftool(result)
    view_records(tui, records, title="Metadata")

def action_batch_scan(tui):
    result, tui.cwd = tui.browse(multi=True, title="Select files")
    if not result:
        return
    records = scan_many(tui, result, "Batch scan")
    view_records(tui, records, title="Batch scan")

def action_recursive_scan(tui):
    result, tui.cwd = tui.browse(multi=False, title="Pick a directory")
    if not result:
        return
    base = tui.cwd
    files = collect_recursive(base)
    tui.status = f" {len(files)} files found"
    if not files:
        tui.err("No files in this directory.", pause=True)
        return
    records = scan_many(tui, files, "Recursive scan")
    view_records(tui, records, title=f"Recursive · {base.name}")

def action_type_scan(tui):
    opts = [
        ("Images", "jpeg, png, raw, heic, …"),
        ("Videos", "mp4, mov, mkv, …"),
        ("Audio", "mp3, flac, ogg, …"),
        ("Documents", "pdf, docx, md, txt, …"),
        ("Archives", "zip, rar, tar, …"),
        ("Code & config", "py, js, json, yaml, …"),
    ]
    choice = tui.menu("Scan by media type", opts)
    if choice is None:
        return
    kind = TYPE_LABELS[choice + 1]
    result, tui.cwd = tui.browse(multi=False, title=f"Pick directory ({kind})")
    if not result:
        return
    exts = TYPE_MAP.get(kind, set())
    files = [p for p in collect_recursive(tui.cwd)
             if p.suffix.lower().lstrip(".") in exts]
    tui.status = f" {len(files)} {kind} file(s)"
    if not files:
        tui.err(f"No {kind} files found.", pause=True)
        return
    records = scan_many(tui, files, kind)
    view_records(tui, records, title=f"{kind.title()} · {tui.cwd.name}")

def action_gps_extract(tui):
    result, tui.cwd = tui.browse(multi=True, title="Select files")
    if not result:
        return
    records = scan_many(tui, result, "GPS scan")
    hits = []
    for r in records:
        lat, lon = extract_gps_dec(r)
        if lat is not None and lon is not None:
            hits.append((r, lat, lon))
    lines = []
    for i, (r, lat, lon) in enumerate(hits):
        lines.append((f"{Path(r.get('SourceFile','?')).name}"
                      f"  ({lat:.6f}, {lon:.6f})",
                      tui.a(WARN, curses.A_BOLD)))
    tui.header("GPS extraction")
    if not hits:
        tui.put(3, 2, "No GPS coordinates found.", tui.a(DIM))
        tui.footer("any key")
        tui.scr.refresh()
        tui.scr.getch()
        return

    def on_sel(idx):
        r, lat, lon = hits[idx]
        links = build_maps_links(lat, lon)
        opts = [("Google Maps", links["Google Maps"]),
                ("OpenStreetMap", links["OpenStreetMap"]),
                ("Back", "")]
        c = tui.menu(f"GPS · {Path(r.get('SourceFile','?')).name}",
                     [f"{k}: {v}" for k, v in links.items()] + ["Back"])
        if c == 0:
            if not open_url(links["Google Maps"]):
                tui.msg(links["Google Maps"], pause=True)
        elif c == 1:
            if not open_url(links["OpenStreetMap"]):
                tui.msg(links["OpenStreetMap"], pause=True)
        return False

    view_lines(tui, f"GPS extraction · {len(hits)} hit(s)",
               lines, hint="j/k move  ENTER maps  e export GPX/KML  q back",
               on_sel=on_sel, footer_right=f"{len(hits)}")

    # export prompt happens after view returns
    tui.yesno("Export GPX / KML of these coordinates?", default_no=True) and export_gps(tui, hits)


def export_gps(tui, hits):
    fmt = tui.menu("Export GPS", ["GPX (waypoints)", "KML (placemarks)", "Cancel"])
    if fmt is None or fmt == 2:
        return
    fname = tui.input_line("Output filename: ",
                           "gps." + ("gpx" if fmt == 0 else "kml"))
    if not fname:
        return
    out = Path(tui.cwd) / fname
    try:
        if fmt == 0:
            out.write_text(gpx_dump(hits))
        else:
            out.write_text(kml_dump(hits))
        tui.msg(f"Wrote {out}")
    except OSError as e:
        tui.err(f"Export failed: {e}", pause=True)


def gpx_dump(hits):
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<gpx version="1.1" creator="metaviewer" '
             'xmlns="http://www.topografix.com/GPX/1/1">',
             "  <metadata><name>metaviewer GPS export</name></metadata>"]
    for r, lat, lon in hits:
        name = Path(r.get("SourceFile", "?"))
        cd = nice_date(extract_gps_dec(r) and r.get("ExifIFD:DateTimeOriginal")
                       or r.get("Composite:GPSDateTime"))
        lines.append(f'  <wpt lat="{lat:.7f}" lon="{lon:.7f}">')
        lines.append(f"    <name>{escape_xml(name.name)}</name>")
        if cd and cd != "?":
            lines.append(f"    <time>{cd.replace(' ', 'T')}Z</time>")
        lines.append("  </wpt>")
    lines.append("</gpx>")
    return "\n".join(lines) + "\n"


def kml_dump(hits):
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<kml xmlns="http://www.opengis.net/kml/2.2"><Document>',
             "  <name>metaviewer GPS export</name>"]
    for r, lat, lon in hits:
        name = Path(r.get("SourceFile", "?"))
        lines.append("  <Placemark>")
        lines.append(f"    <name>{escape_xml(name.name)}</name>")
        lines.append(f"    <Point><coordinates>{lon:.7f},{lat:.7f},0</coordinates></Point>")
        lines.append("  </Placemark>")
    lines.append("</Document></kml>")
    return "\n".join(lines) + "\n"


def escape_xml(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def action_search(tui):
    result, tui.cwd = tui.browse(multi=True, title="Select files")
    if not result:
        return
    scope = tui.menu("Search scope", ["Full metadata (slow)",
                                      "Priority fields only", "Cancel"])
    if scope is None or scope == 2:
        return
    term = tui.input_line("Search term (field or value): ")
    if not term:
        return
    all_fields = scope == 0
    records = scan_many(tui, result, "Search")
    term_l = term.lower()
    matches = []
    for r in records:
        items = r.items()
        if not all_fields:
            items = filter_record(r, False).items()
        if any(term_l in strip_group(k).lower() or term_l in str(v).lower()
               for k, v in items):
            matches.append(r)
    if not matches:
        tui.err(f"No matches for '{term}'.", pause=True)
        return
    view_records(tui, matches, all_fields=all_fields, title=f"Search · {term}")

def action_compare(tui):
    a, tui.cwd = tui.browse(multi=False, title="First file")
    if not a:
        return
    b, tui.cwd = tui.browse(multi=False, title="Second file")
    if not b:
        return
    ra, rb = {}, {}
    ra_res, rb_res = run_exiftool([a[0]]), run_exiftool([b[0]])
    if ra_res:
        ra = ra_res[0]
    if rb_res:
        rb = rb_res[0]
    only_a, only_b, changed = [], [], []
    keys = sorted(set(ra) | set(rb))
    for k in keys:
        if k == "SourceFile":
            continue
        va, vb = ra.get(k), rb.get(k)
        if va is None:
            only_b.append((strip_group(k), "→", vb))
        elif vb is None:
            only_a.append((strip_group(k), va, "→"))
        elif str(va) != str(vb):
            changed.append((strip_group(k), va, vb))
    lines = []
    lines.append((f" ● {a[0].name}  ({len(only_a)} unique)",
                  tui.a(ACCENT, curses.A_BOLD)))
    for k, va, vb in only_a:
        lines.append(f"   {k}: {va}")
    lines.append((f" ● {b[0].name}  ({len(only_b)} unique)",
                  tui.a(MAG, curses.A_BOLD)))
    for k, va, vb in only_b:
        lines.append(f"   {k}: {vb}")
    lines.append((f" ● changed  ({len(changed)})", tui.a(WARN, curses.A_BOLD)))
    for k, va, vb in changed:
        lines.append(f"   {k}: {va}  →  {vb}")
    if len(lines) == 3:
        lines.append(("   identical metadata", tui.a(OK)))
    view_lines(tui, f"Compare · {a[0].name} vs {b[0].name}", lines,
               footer_right=f"{len(only_a)}/{len(only_b)}/{len(changed)}")


def action_duplicates(tui):
    result, tui.cwd = tui.browse(multi=False, title="Directory to scan")
    if not result:
        return
    files = collect_recursive(tui.cwd)
    if not files:
        tui.err("No files.", pause=True)
        return
    by_size = {}
    for i, p in enumerate(files):
        try:
            s = p.stat().st_size
        except OSError:
            continue
        by_size.setdefault(s, []).append(p)
        if i % 200 == 0:
            tui.status = f" sizing… {i}/{len(files)} "
    groups = []
    for size, plist in by_size.items():
        if len(plist) > 1:
            hashes = {}
            for p in plist:
                h = hash_file(p)
                hashes.setdefault(h, []).append(p)
            for h, hp in hashes.items():
                if len(hp) > 1:
                    groups.append(hp)
    groups.sort(key=lambda g: -g[0].stat().st_size)
    if not groups:
        tui.err("No duplicate files found.", pause=True)
        return
    lines = []
    for gi, g in enumerate(groups, 1):
        lines.append((f" ── #{gi}  {fmt_size(g[0].stat().st_size)} · {len(g)} files",
                      tui.a(WARN, curses.A_BOLD)))
        for p in g:
            lines.append(f"    {p}")
    view_lines(tui, f"Duplicates · {len(groups)} group(s)", lines,
               hint="scroll  e export list  q back", footer_right=str(len(groups)))
    if tui.yesno("Export duplicate list to text file?", default_no=True):
        fname = tui.input_line("Filename: ", "duplicates.txt")
        if fname:
            out = Path(tui.cwd) / fname
            out.write_text("\n".join(l[1] if isinstance(l, tuple) else l
                                     for l in ["metaviewer duplicate report"] + lines) + "\n")
            tui.msg(f"Wrote {out}")


def action_stats(tui):
    result, tui.cwd = tui.browse(multi=False, title="Directory to analyze")
    if not result:
        return
    files = collect_recursive(tui.cwd)
    if not files:
        tui.err("No files.", pause=True)
        return
    records = scan_many(tui, files, "Analyzing")
    kind_count = {}
    total_size = 0
    dates = []
    authors = {}
    cameras = {}
    gps_count = 0
    for r in records:
        ft = r.get("File:FileType") or "unknown"
        kind_count[ft] = kind_count.get(ft, 0) + 1
        try:
            total_size += parse_bytes(r.get("System:FileSize", "0"))
        except (ValueError, IndexError):
            pass
        for dk in ("ExifIFD:DateTimeOriginal", "Composite:DateTimeOriginal",
                   "System:FileModifyDate"):
            if r.get(dk):
                dates.append(str(r[dk]))
                break
        au = (r.get("XMP-dc:Creator") or r.get("XMP-pdf:Author")
              or r.get("EXIF:Author") or r.get("System:UserName"))
        if au:
            authors[au] = authors.get(au, 0) + 1
        cam = f"{r.get('IFD0:Make') or ''} {r.get('IFD0:Model') or ''}".strip()
        if cam:
            cameras[cam] = cameras.get(cam, 0) + 1
        lat, lon = extract_gps_dec(r)
        if lat is not None:
            gps_count += 1
    top_author = max(authors.items(), key=lambda kv: kv[1])[0] if authors else "—"
    top_cam = max(cameras.items(), key=lambda kv: kv[1])[0] if cameras else "—"
    lines = [
        (f"Statistics · {tui.cwd}", tui.a(BARACC, curses.A_BOLD)),
        ("", 0),
        (f"  files scanned      {len(files)}", 0),
        (f"  total size         {fmt_size(total_size)}", 0),
        (f"  with GPS           {gps_count}", tui.a(WARN)),
        (f"  most common author {top_author} ({authors.get(top_author, 0)})", 0),
        (f"  most used camera   {top_cam} ({cameras.get(top_cam, 0)})", 0),
        (f"  oldest file        {nice_date(min(dates)) if dates else '—'}", 0),
        (f"  newest file        {nice_date(max(dates)) if dates else '—'}", 0),
        ("", 0),
        ("  by type:", tui.a(ACCENT, curses.A_BOLD)),
    ]
    for ft, n in sorted(kind_count.items(), key=lambda kv: -kv[1]):
        lines.append((f"    {fmt_num(n):>6}  {ft[:40]}", 0))
    view_lines(tui, "Directory statistics", lines,
               hint="q back  e export txt", footer_right=fmt_size(total_size))
    if tui.yesno("Export report as TXT?", default_no=True):
        fname = tui.input_line("Filename: ", "report.txt")
        if fname:
            out = Path(tui.cwd) / fname
            out.write_text("\n".join(l[1] if isinstance(l, tuple) else l for l in lines) + "\n")
            tui.msg(f"Wrote {out}")


def export_records_quick(tui, records):
    fname = tui.input_line("Export file: ", "metadata.json")
    if not fname:
        return
    try:
        (Path(tui.cwd) / fname).write_text(json.dumps(records, indent=2))
        tui.msg(f"Wrote {(Path(tui.cwd) / fname)}")
    except OSError as e:
        tui.err(str(e), pause=True)


def action_export(tui):
    result, tui.cwd = tui.browse(multi=True, title="Select files")
    if not result:
        return
    fmt = tui.menu("Export format",
                   [("JSON", "full exiftool output"),
                    ("CSV", "flattened, priority fields"),
                    ("TXT", "readable table"),
                    ("Cancel", "")])
    if fmt is None or fmt == 3:
        return
    records = scan_many(tui, result, "Export")
    fname = tui.input_line("Output filename: ",
                           "metadata." + ["json", "csv", "txt"][fmt])
    if not fname:
        return
    out = Path(tui.cwd) / fname
    try:
        if fmt == 0:
            out.write_text(json.dumps(records, indent=2))
        elif fmt == 1:
            import csv
            fields = ["SourceFile"] + PRIORITY_FIELDS
            with open(out, "w", newline="") as f:
                writer = csv.writer(f)
                writer.writerow(fields)
                for r in records:
                    flat = {strip_group(k): v for k, v in r.items()}
                    writer.writerow([flat.get(f, "") for f in fields])
        else:
            with open(out, "w") as f:
                f.write(f"{'field':<26} value\n{'─' * 70}\n")
                for r in records:
                    f.write(f"\n# {r.get('SourceFile','?')}\n")
                    for k, v in filter_record(r, True).items():
                        if k != "SourceFile":
                            f.write(f"  {strip_group(k):<24} {v}\n")
        tui.msg(f"Wrote {out}")
    except OSError as e:
        tui.err(f"Export failed: {e}", pause=True)


def action_editor(tui):
    opener = tui.menu("Editor",
                      [("Quick-edit common fields", "on one file"),
                       ("Raw field editor", "any exiftool field"),
                       ("Batch set field", "same field on many files"),
                       ("Batch date shift", "move dates by an offset"),
                       ("Cancel", "")])
    if opener is None or opener == 4:
        return
    multi_ok = opener in (2, 3)
    result, tui.cwd = tui.browse(multi=multi_ok, title="Select files")
    if not result:
        return
    if opener == 0:
        field_choice = tui.menu("Quick-edit field",
                                QUICK_EDIT_FIELDS + ["Back"])
        if field_choice is None or field_choice == len(QUICK_EDIT_FIELDS):
            return
        field = QUICK_EDIT_FIELDS[field_choice]
        for p in result:
            value = tui.input_line(f"New value for {field} on {p.name} (blank clears): ")
            ok, msg = write_field(p, field, value)
            if ok:
                tui.msg(f"✓ {p.name}: {field} set")
            else:
                tui.err(f"{p.name}: {msg[:160]}", pause=True)
    elif opener == 1:
        field = tui.input_line("Field name (e.g. Author, GPSLatitude): ")
        if not field:
            return
        value = tui.input_line(f"New value for {field} (blank clears): ")
        ok, msg = write_field(result[0], field, value)
        if ok:
            tui.msg(f"✓ {result[0].name}: {field} = {value or '(cleared)'}")
        else:
            tui.err(msg[:200], pause=True)
    elif opener == 2:
        field = tui.input_line("Field name: ")
        if not field:
            return
        value = tui.input_line(f"New value for {field} (blank clears): ")
        oc = 0
        lines = [(f"Set {field} on {len(result)} file(s)", tui.a(WARN, curses.A_BOLD))]
        for p in result:
            ok, msg = write_field(p, field, value)
            lines.append((f"  {'OK ' if ok else 'FAIL'} {p.name}", 0))
            oc += ok
        view_lines(tui, "Batch set result",
                   lines, footer_right=f"{oc}/{len(result)}")
    elif opener == 3:
        offset = tui.input_line("Date offset (e.g. 2:30:00 or -0:03:15): ")
        if not offset:
            return
        if not tui.yesno(f"Shift dates by {offset} on {len(result)} file(s)?",
                         default_no=True):
            return
        oc = 0
        lines = [(f"Shift AllDates by {offset}", tui.a(WARN, curses.A_BOLD))]
        for p, ok, msg in shift_dates(result, offset):
            lines.append((f"  {'OK ' if ok else 'FAIL'} {p.name}", 0))
            oc += ok
        view_lines(tui, "Date shift result",
                   lines, footer_right=f"{oc}/{len(result)}")


def template_name(tui, p, rec):
    stem, ext = p.stem, p.suffix
    def g(*names):
        for n in names:
            for k, v in (rec or {}).items():
                if strip_group(k) == n and v:
                    return str(v)
        return ""
    date = g("DateTimeOriginal", "CreateDate", "FileModifyDate")
    if date:
        m = re.search(r"(\d{4}):(\d{2}):(\d{2})[ T]?(\d{2})?:?(\d{2})?:?(\d{2})?",
                      str(date))
        date = "".join(x or "" for x in m.groups()) if m else ""
    tokens = {
        "name": stem,
        "ext": ext.lstrip("."),
        "date": date,
        "author": g("Author", "Creator", "Artist", "OwnerName"),
        "title": g("Title", "ImageDescription"),
        "model": g("Model") or g("Make"),
        "make": g("Make"),
    }
    t = tui._tmpl
    for k, v in tokens.items():
        t = t.replace("{" + k + "}", str(v))
    t = re.sub(r"[^A-Za-z0-9._\-() ]+", "_", t).replace("  ", " ")
    if not t:

        t = stem
    if os.path.sep not in t:
        t = t + ext
    return t.strip()


def action_renamer(tui):
    result, tui.cwd = tui.browse(multi=True, title="Select files")
    if not result:
        return
    tui.put(2, 2, "Template tokens: {name} {date} {author} {title} {model} {make} {ext}",
            tui.a(ACCENT))
    tui.scr.refresh()
    t = tui.input_line("Template (e.g. {date}_{author}_{name}): ", "{date}_{name}")
    if not t:
        return
    if "{" not in t:
        tui.err("Template must contain at least one {token}.", pause=True)
        return
    records = scan_many(tui, result, "Reading metadata")
    recmap = {}
    for r in records:
        recmap[Path(r.get("SourceFile", "")).resolve()] = r
    tui._tmpl = t
    lines = [(f"Rename preview · {len(result)} file(s)", tui.a(WARN, curses.A_BOLD))]
    wanted = {}
    for p in result:
        nn = template_name(tui, p, recmap.get(p.resolve(), {}))
        wanted[p] = nn
        lines.append((f"  {p.name}  →  {nn}", 0))
    view_lines(tui, "Rename preview", lines, hint="q cancel  e apply rename")
    if not tui.yesno("Apply these renames?", default_no=True):
        return
    okc = 0
    for p, nn in wanted.items():
        try:
            np = p.with_name(nn)
            if np != p:
                if np.exists():
                    np = np.with_name(Path(nn).stem + "-copy" + p.suffix)
                p.rename(np)
                okc += 1
        except OSError as e:
            tui.err(f"{p.name}: {e}", pause=True)
    tui.msg(f"Renamed {okc}/{len(result)} file(s)")


def action_eraser(tui):
    mode = tui.menu("Eraser",
                    [("Full metadata wipe", "strip everything"),
                     ("Strip one category", "GPS / EXIF / XMP / IPTC only"),
                     ("Cancel", "")])
    if mode is None or mode == 2:
        return
    group = None
    if mode == 1:
        cats = [("GPS", "coordinates"), ("EXIF", "camera & dates"),
                ("XMP", "Adobe records"), ("IPTC", "news fields"),
                ("Cancel", "")]
        c = tui.menu("Strip category", cats)
        if c is None or c == 4:
            return
        group = ["gps", "exif", "xmp", "iptc"][c]
    result, tui.cwd = tui.browse(multi=True, title="Select files")
    if not result:
        return
    tui.header("Eraser")
    tui.box(2, 2, min(60, tui.w() - 4), 4, "WARNING")
    tui.put(3, 4, "This overwrites the original file(s). Cannot be undone.",
            tui.a(DANGER, curses.A_BOLD))
    tui.put(5, 4, f"{len(result)} file(s) selected."
            + ("  Category: " + group.upper() if group else "  Full wipe."
               ), tui.a(BARACC))
    tui.press_any("press any key")
    confirm = tui.input_line("Type WIPE to confirm: ")
    if confirm != "WIPE":
        tui.err("Cancelled. No changes made.", pause=True)
        return
    tui.status = " wiping… "
    results = wipe_metadata(result, group)
    lines = [(f"Eraser results · {len(result)} file(s)",
              tui.a(WARN, curses.A_BOLD))]
    for p, ok, msg in results:
        lines.append((f"  [{'OK' if ok else 'FAIL'}] {p.name}", 0))
    view_lines(tui, "Eraser results", lines,
               footer_right=f"{sum(1 for _, ok, _ in results if ok)}/{len(results)}")


# ---------- main menu ----------

def main_menu(tui):
    items = [
        ("Inspect single file", "view metadata of one file"),
        ("Batch scan", "inspect several selected files"),
        ("Recursive directory scan", "every file under a folder"),
        ("Scan by media type", "images / videos / audio / docs…"),
        ("GPS extraction", "list coordinates, open maps, export GPX/KML"),
        ("Search fields / values", "find records containing a term"),
        ("Directory statistics", "a summary report of a folder tree"),
        ("Compare two files", "diff their metadata"),
        ("Find duplicate files", "by size + checksum"),
        ("Export", "JSON / CSV / TXT"),
        ("Editor", "set fields, batch set, date shift"),
        ("Rename from metadata", "token-based batch rename"),
        ("Eraser", "wipe metadata, strip categories"),
        ("Quit", "exit metaviewer"),
    ]
    actions = [
        action_inspect_single, action_batch_scan, action_recursive_scan,
        action_type_scan, action_gps_extract, action_search, action_stats,
        action_compare, action_duplicates, action_export, action_editor,
        action_renamer, action_eraser, None,
    ]
    while True:
        choice = tui.menu("Main Menu", items, hint="↑/↓ move  ENTER select  q quit",
                          width=0)
        if choice is None or choice == len(items) - 1:
            return
        act = actions[choice]
        if act:
            try:
                act(tui)
            except curses.error:
                tui.err("Terminal too small for this view.", pause=True)


def splash(tui, ver):
    h, w = tui.h(), tui.w()
    tui.fill_bg(tui.a(BG))
    logo = [
        "M   M EEEEE TTTTT A   A",
        "MM MM E     T     A   A",
        "M M M EEE   T     AAAAA",
        "M   M E     T     A   A",
        "M   M EEEEE T     A   A",
        "",
        "V   V IIIII EEEEE W   W EEEEE RRRR",
        "V   V   I   E     W   W E     R   R",
        " V V    I   EEE   W W W EEE   RRRR",
        "  V     I   E     WW WW E     R   R",
        "  V   IIIII EEEEE W   W EEEEE R   R",
    ]
    content_w = max(len(x) for x in logo)
    bw = min(content_w + 4, max(18, w - 2))
    bx = max(0, (w - bw) // 2)
    inw = bw - 4
    start = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else os.getcwd()

    # crimson brand bar across the top
    tui.put(0, 0, "━" * w, tui.a(BAR))
    tui.put(0, 2, " metaviewer ", tui.a(BARACC, curses.A_BOLD))

    lines = [("┏" + "━" * (bw - 2) + "┓", tui.a(BORDER))]
    body = (logo + ["", "metadata inspection & editing",
                    f"exiftool {ver} · {start}", ""])
    for i, ln in enumerate(body):
        if i < len(logo):
            s = ln
            a = tui.a(ACCENT, curses.A_BOLD)
        elif i == len(logo) + 1:
            s = "metadata inspection & editing"
            a = tui.a(ACCENT)
        elif i == len(logo) + 2:
            s = f"exiftool {ver} · {start}"
            a = tui.a(DIM)
        else:
            s = ""
            a = tui.a(DIM)
        lines.append((f"┃ {s[:inw].ljust(inw)} ┃", a))
    lines.append(("┗" + "━" * (bw - 2) + "┛", tui.a(BORDER)))

    top = max(1, (h - len(lines) - 1) // 2)
    for i, (ln, a) in enumerate(lines):
        tui.put(top + i, bx, ln, a)
    tui.footer("press any key to continue")
    tui.scr.getch()


def main(stdscr, start_dir):
    tui = TUI(stdscr, start_dir)
    curses.cbreak()
    if not check_exiftool():
        tui.header("metaviewer")
        tui.put(3, 2, "exiftool is not installed.", tui.a(DANGER, curses.A_BOLD))
        tui.put(4, 2, "Install with:  pkg install exiftool", tui.a(ACCENT))
        tui.footer("press any key")
        tui.scr.getch()
        return
    ver = shutil.which("exiftool") and subprocess.run(
        ["exiftool", "-ver"], capture_output=True, text=True).stdout.strip() or "?"
    splash(tui, ver)
    main_menu(tui)


def entry():
    start_dir = sys.argv[1] if len(sys.argv) > 1 else os.getcwd()
    if not Path(start_dir).is_dir():
        print(f"Not a directory: {start_dir}")
        sys.exit(1)
    curses.wrapper(main, start_dir)


if __name__ == "__main__":
    entry()