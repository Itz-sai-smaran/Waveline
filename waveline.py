"""
Waveline v3 — Offline Desktop Music Player
============================================
Install once:
    pip install pygame mutagen pycaw comtypes

Run:
    python waveline.py

What's new in v3:
  • Auto-ducking — Waveline lowers its volume when another app plays audio,
    then restores it when they stop. Toggle on/off + set duck level in the UI.
    Requires Windows + pycaw (pip install pycaw comtypes).
    On Mac/Linux the toggle simply hides (ducking not supported there).

What's in v2:
  • Inline rename — double-click any title or artist cell directly in the table
  • Song time shown for every track in the list
  • Playlists — create, rename, delete, reorder tracks inside them
  • Playlist shuffle (toggle per playlist)
  • Everything saved permanently in waveline_library.json

Keyboard shortcuts:
    Space      play / pause
    → / ←      seek ±10s
    ↑ / ↓      volume ±5%
    N / P      next / previous track
    F2         rename selected track title
    Delete     remove selected track from view
"""

import tkinter as tk
from tkinter import ttk, filedialog, simpledialog, messagebox
import threading, json, os, sys, time, random, math
import urllib.request, urllib.parse, urllib.error
import ssl

# Fix SSL cert verification on Windows
ssl._create_default_https_context = ssl._create_unverified_context

# ── Deps ───────────────────────────────────────────────
try:
    import pygame
except ImportError:
    print("Missing pygame — run:  pip install pygame mutagen pycaw comtypes"); sys.exit(1)

try:
    from mutagen import File as MutagenFile
    HAS_MUTAGEN = True
except ImportError:
    HAS_MUTAGEN = False

# ── pycaw (Windows audio ducking) ─────────────────────
try:
    from pycaw.pycaw import AudioUtilities, ISimpleAudioVolume
    import comtypes
    HAS_PYCAW = True
except ImportError:
    HAS_PYCAW = False


class DuckingMonitor:
    """
    Runs in a background thread.
    Every second it checks all Windows audio sessions.
    If any session OTHER than Waveline's own process is actively playing,
    it triggers the duck callback. When they stop, it triggers restore.
    """
    def __init__(self, on_duck, on_restore, check_interval=1.0):
        self.on_duck       = on_duck
        self.on_restore    = on_restore
        self.interval      = check_interval
        self._stop_evt     = threading.Event()
        self._ducked       = False
        self._thread       = threading.Thread(target=self._run, daemon=True)
        self.enabled       = False
        self._own_pid      = os.getpid()

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop_evt.set()

    def _run(self):
        while not self._stop_evt.wait(self.interval):
            if not self.enabled:
                # If we were ducked but ducking got disabled, restore
                if self._ducked:
                    self._ducked = False
                    self.on_restore()
                continue
            try:
                other_playing = self._other_apps_playing()
            except Exception:
                other_playing = False

            if other_playing and not self._ducked:
                self._ducked = True
                self.on_duck()
            elif not other_playing and self._ducked:
                self._ducked = False
                self.on_restore()

    def _other_apps_playing(self):
        """Return True if any audio session besides ours is active."""
        try:
            sessions = AudioUtilities.GetAllSessions()
            for s in sessions:
                if s.Process is None:
                    continue
                if s.Process.pid == self._own_pid:
                    continue
                vol_ctl = s._ctl.QueryInterface(ISimpleAudioVolume)
                # A session is "playing" if it's not muted and volume > 0
                if not vol_ctl.GetMute() and vol_ctl.GetMasterVolume() > 0:
                    # Check audio meter (peak value) to confirm actual sound
                    try:
                        meter = s._ctl.QueryInterface(
                            comtypes.GUID("{C02216F6-8C67-4B5B-9D00-D008E73E0064}")
                        )
                        peak = meter.GetPeakValue()
                        if peak > 0.01:
                            return True
                    except Exception:
                        # If meter not available, trust vol > 0 as signal
                        return True
        except Exception:
            pass
        return False

# ── Themes ─────────────────────────────────────────────
THEMES = {
    "Waveline Dark": {
        "BG":"#0b0b0e","SURFACE":"#131317","CARD":"#1a1a20","CARD2":"#1f1f26",
        "BORDER":"#2a2a33","ACCENT":"#c8f135","ACCENT2":"#a8d120",
        "TEXT":"#eeeef2","MUTED":"#76768a","MUTED2":"#4a4a5a","DANGER":"#f07070",
    },
    "Midnight Blue": {
        "BG":"#070b14","SURFACE":"#0e1525","CARD":"#162035","CARD2":"#1c2a45",
        "BORDER":"#1e3054","ACCENT":"#4fc3f7","ACCENT2":"#0288d1",
        "TEXT":"#e8f0fe","MUTED":"#607d9a","MUTED2":"#374a60","DANGER":"#ef5350",
    },
    "Rose Gold": {
        "BG":"#110a0d","SURFACE":"#1c1115","CARD":"#261820","CARD2":"#2e1e28",
        "BORDER":"#3d2533","ACCENT":"#f48fb1","ACCENT2":"#c2185b",
        "TEXT":"#fce4ec","MUTED":"#9e7281","MUTED2":"#5c3a48","DANGER":"#ff5252",
    },
    "Forest": {
        "BG":"#080e08","SURFACE":"#101a10","CARD":"#162016","CARD2":"#1c2a1c",
        "BORDER":"#243824","ACCENT":"#69f0ae","ACCENT2":"#00c853",
        "TEXT":"#e8f5e9","MUTED":"#5a8060","MUTED2":"#2e4a30","DANGER":"#ff6e40",
    },
    "Sunset": {
        "BG":"#0f080a","SURFACE":"#1a1012","CARD":"#241518","CARD2":"#2e1a1e",
        "BORDER":"#3d2228","ACCENT":"#ff7043","ACCENT2":"#e64a19",
        "TEXT":"#fff3e0","MUTED":"#9e7060","MUTED2":"#5c3830","DANGER":"#ff1744",
    },
    "Lavender": {
        "BG":"#09080f","SURFACE":"#111020","CARD":"#18162e","CARD2":"#1e1c3a",
        "BORDER":"#2a2650","ACCENT":"#ce93d8","ACCENT2":"#8e24aa",
        "TEXT":"#ede7f6","MUTED":"#7b6e90","MUTED2":"#3e3550","DANGER":"#ff4081",
    },
    "Light Mode": {
        "BG":"#f5f5f7","SURFACE":"#ffffff","CARD":"#e8e8ee","CARD2":"#dcdce6",
        "BORDER":"#c8c8d4","ACCENT":"#5c35cc","ACCENT2":"#3d1fa8",
        "TEXT":"#1a1a2e","MUTED":"#6b6b80","MUTED2":"#a0a0b0","DANGER":"#d32f2f",
    },
}

# Active theme globals (mutated by _apply_theme)
BG      = THEMES["Waveline Dark"]["BG"]
SURFACE = THEMES["Waveline Dark"]["SURFACE"]
CARD    = THEMES["Waveline Dark"]["CARD"]
CARD2   = THEMES["Waveline Dark"]["CARD2"]
BORDER  = THEMES["Waveline Dark"]["BORDER"]
ACCENT  = THEMES["Waveline Dark"]["ACCENT"]
ACCENT2 = THEMES["Waveline Dark"]["ACCENT2"]
TEXT    = THEMES["Waveline Dark"]["TEXT"]
MUTED   = THEMES["Waveline Dark"]["MUTED"]
MUTED2  = THEMES["Waveline Dark"]["MUTED2"]
DANGER  = THEMES["Waveline Dark"]["DANGER"]

FN   = ("Segoe UI", 10)
FN_B = ("Segoe UI", 10, "bold")
FN_T = ("Segoe UI", 13, "bold")
FN_S = ("Segoe UI", 9)
FN_M = ("Consolas", 9)

AUDIO_EXTS = {".mp3",".flac",".ogg",".wav",".m4a",".aac",".opus",".wma"}
SAVE_FILE  = os.path.join(os.path.dirname(os.path.abspath(__file__)), "waveline_library.json")
NOTES      = ["♪","♫","🎵","🎶","🎸","🎹","🎷","🎺"]

# ── Audio helpers ──────────────────────────────────────
pygame.mixer.pre_init(44100, -16, 2, 2048)
pygame.mixer.init()
pygame.init()

def get_duration(path):
    if not HAS_MUTAGEN: return 0
    try:
        f = MutagenFile(path)
        if f and hasattr(f.info, "length"):
            return float(f.info.length)
    except: pass
    return 0

def get_tags(path):
    base = os.path.splitext(os.path.basename(path))[0]
    title, artist, album = base, "Unknown Artist", ""
    if " - " in base:
        p = base.split(" - ", 1)
        artist, title = p[0].strip(), p[1].strip()
    if HAS_MUTAGEN:
        try:
            f = MutagenFile(path, easy=True)
            if f:
                title  = str(f.get("title",  [title])[0])
                artist = str(f.get("artist", [artist])[0])
                album  = str(f.get("album",  [""])[0])
        except: pass
    return title, artist, album

def sec_to_str(s):
    s = max(0, int(s))
    return f"{s//60}:{s%60:02d}"

def trunc(s, n=36):
    return s[:n] + "…" if len(s) > n else s


# ══════════════════════════════════════════════════════════
class Waveline:
    def __init__(self, root):
        self.root = root
        self.root.title("Waveline")
        self.root.geometry("1060x660")
        self.root.minsize(820, 520)
        self.root.configure(bg=BG)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

        # Library
        self.tracks      = []   # [{path,title,artist,album,duration,note}, ...]
        self.playlists   = {}   # {name: {tracks:[path,...], shuffle:bool}}

        # Playback state
        self.current_idx     = -1   # index into self._active_list
        self._active_list    = []   # list of track dicts currently being played (library or playlist)
        self._active_pl      = None # name of active playlist, or None = library
        self.playing         = False
        self.shuffle         = False
        self.repeat          = False
        self.volume          = 0.8
        self.seek_pos        = 0.0
        self.track_start     = 0.0
        self.paused_at       = 0.0
        self.duration        = 0.0
        self._viz_phase      = 0.0
        self._ctx_idx        = -1
        self._edit_entry     = None
        self._edit_item      = None
        self._edit_col       = None

        # ── Lyrics state ──────────────────────────────────
        self._lyrics_visible  = False
        self._lrc_lines       = []    # list of (timestamp_seconds, text)
        self._lyrics_plain    = ""    # plain text when no timestamps
        self._lyrics_cur_line = -1
        self._lyrics_track    = None  # path of track lyrics are loaded for

        pygame.mixer.music.set_volume(self.volume)
        self._build_ui()
        self._bind_keys()
        self._load_state()

        # ── Ducking ───────────────────────────────────────
        self.duck_enabled    = False
        self.duck_level      = 0.2   # volume multiplier when ducked (0.0–1.0)
        self._is_ducked      = False
        self._pre_duck_vol   = self.volume

        if HAS_PYCAW:
            self._duck_monitor = DuckingMonitor(
                on_duck    = self._on_duck,
                on_restore = self._on_restore,
                check_interval = 1.0
            )
            self._duck_monitor.start()
        else:
            self._duck_monitor = None

        self._tick()

    # ══════════════════════════════════════════════════════
    # UI BUILD
    # ══════════════════════════════════════════════════════
    def _build_ui(self):
        top = tk.Frame(self.root, bg=BG)
        top.pack(fill=tk.BOTH, expand=True)
        self._build_sidebar(top)
        self._build_main(top)
        self._build_player()

    # ── Sidebar ───────────────────────────────────────────
    def _build_sidebar(self, parent):
        self.sb = tk.Frame(parent, bg=SURFACE, width=220)
        self.sb.pack(side=tk.LEFT, fill=tk.Y)
        self.sb.pack_propagate(False)

        tk.Label(self.sb, text="◈ Waveline", bg=SURFACE, fg=ACCENT,
                 font=("Segoe UI", 15, "bold")).pack(anchor="w", padx=18, pady=(22,4))
        tk.Frame(self.sb, bg=BORDER, height=1).pack(fill=tk.X, pady=6)

        bf = tk.Frame(self.sb, bg=SURFACE)
        bf.pack(fill=tk.X, padx=12)
        self._sb_btn(bf, "＋  Add Files",    self.add_files)
        self._sb_btn(bf, "📁  Add Folder",    self.add_folder)
        self._sb_btn(bf, "🌐  Discover Free Music", self._open_discover)

        tk.Frame(self.sb, bg=BORDER, height=1).pack(fill=tk.X, pady=8)

        # Library nav button
        self.lib_nav_btn = tk.Button(
            self.sb, text="  🎵  Library", bg=CARD2, fg=ACCENT,
            activebackground=CARD2, activeforeground=ACCENT,
            font=FN_B, relief=tk.FLAT, bd=0, cursor="hand2",
            anchor="w", padx=14, pady=7,
            command=self._show_library)
        self.lib_nav_btn.pack(fill=tk.X, padx=12, pady=(0,2))

        tk.Frame(self.sb, bg=BORDER, height=1).pack(fill=tk.X, pady=6)

        # Playlists header
        ph = tk.Frame(self.sb, bg=SURFACE)
        ph.pack(fill=tk.X, padx=14, pady=(0,4))
        tk.Label(ph, text="PLAYLISTS", bg=SURFACE, fg=MUTED2,
                 font=("Segoe UI", 8)).pack(side=tk.LEFT)
        tk.Button(ph, text="＋", bg=SURFACE, fg=ACCENT,
                  activebackground=CARD, activeforeground=ACCENT,
                  font=("Segoe UI", 11), relief=tk.FLAT, bd=0, cursor="hand2",
                  command=self._new_playlist).pack(side=tk.RIGHT)

        # Playlist listbox
        pf = tk.Frame(self.sb, bg=SURFACE)
        pf.pack(fill=tk.BOTH, expand=True, padx=6)
        ps = ttk.Scrollbar(pf, orient=tk.VERTICAL)
        self.pl_lb = tk.Listbox(
            pf, bg=SURFACE, fg=TEXT, selectbackground=CARD2,
            selectforeground=ACCENT, font=FN_S,
            relief=tk.FLAT, bd=0, highlightthickness=0,
            activestyle="none", yscrollcommand=ps.set, exportselection=False)
        ps.config(command=self.pl_lb.yview)
        self.pl_lb.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        ps.pack(side=tk.RIGHT, fill=tk.Y)
        self.pl_lb.bind("<Double-Button-1>", self._open_playlist)
        self.pl_lb.bind("<Button-3>",        self._ctx_playlist)

        tk.Frame(self.sb, bg=BORDER, height=1).pack(fill=tk.X, pady=4)
        self._sb_btn(tk.Frame(self.sb, bg=SURFACE).pack(fill=tk.X, padx=12) or self.sb,
                     "🗑  Clear Library", self.clear_library, danger=True)

        # ── Theme picker ──────────────────────────────────
        tk.Frame(self.sb, bg=BORDER, height=1).pack(fill=tk.X, pady=6)
        th_outer = tk.Frame(self.sb, bg=SURFACE)
        th_outer.pack(fill=tk.X, padx=14, pady=(0,6))
        tk.Label(th_outer, text="THEME", bg=SURFACE, fg=MUTED2,
                 font=("Segoe UI", 8)).pack(anchor="w", pady=(0,4))
        self._theme_var = tk.StringVar(value="Waveline Dark")
        th_menu = tk.OptionMenu(th_outer, self._theme_var, *THEMES.keys(),
                                command=self._on_theme_change)
        th_menu.config(bg=CARD, fg=TEXT, activebackground=CARD2,
                       activeforeground=ACCENT, relief=tk.FLAT,
                       highlightthickness=0, font=FN_S, bd=0,
                       indicatoron=True, width=16)
        th_menu["menu"].config(bg=CARD2, fg=TEXT, activebackground=CARD,
                               activeforeground=ACCENT, font=FN_S, bd=0)
        th_menu.pack(fill=tk.X)

        # ── Ducking section ───────────────────────────────
        tk.Frame(self.sb, bg=BORDER, height=1).pack(fill=tk.X, pady=6)

        duck_outer = tk.Frame(self.sb, bg=SURFACE)
        duck_outer.pack(fill=tk.X, padx=14, pady=(0, 10))

        duck_hdr = tk.Frame(duck_outer, bg=SURFACE)
        duck_hdr.pack(fill=tk.X)

        tk.Label(duck_hdr, text="AUTO-DUCK", bg=SURFACE, fg=MUTED2,
                 font=("Segoe UI", 8)).pack(side=tk.LEFT)

        if HAS_PYCAW:
            self.duck_var = tk.BooleanVar(value=False)
            self.duck_chk = tk.Checkbutton(
                duck_hdr, variable=self.duck_var,
                command=self._toggle_duck,
                bg=SURFACE, fg=ACCENT,
                activebackground=SURFACE, activeforeground=ACCENT,
                selectcolor=CARD2, relief=tk.FLAT, bd=0, cursor="hand2"
            )
            self.duck_chk.pack(side=tk.RIGHT)

            # Duck level label
            self.duck_status = tk.Label(duck_outer, text="Off", bg=SURFACE,
                                        fg=MUTED, font=FN_S, anchor="w")
            self.duck_status.pack(fill=tk.X, pady=(2, 4))

            # Duck level slider row
            sldr_f = tk.Frame(duck_outer, bg=SURFACE)
            sldr_f.pack(fill=tk.X)
            tk.Label(sldr_f, text="Duck to:", bg=SURFACE, fg=MUTED,
                     font=FN_S).pack(side=tk.LEFT)
            self.duck_lbl = tk.Label(sldr_f, text="20%", bg=SURFACE,
                                     fg=ACCENT, font=FN_S, width=4)
            self.duck_lbl.pack(side=tk.RIGHT)

            self.duck_slider = tk.Scale(
                duck_outer, from_=0, to=80, orient=tk.HORIZONTAL,
                command=self._duck_slider_changed,
                bg=SURFACE, fg=TEXT, troughcolor=BORDER,
                highlightthickness=0, bd=0, sliderrelief=tk.FLAT,
                activebackground=ACCENT, showvalue=False, length=160
            )
            self.duck_slider.set(20)
            self.duck_slider.pack(fill=tk.X, pady=(2,0))
        else:
            tk.Label(duck_outer,
                     text="Install pycaw for\nauto-ducking on Windows\n(pip install pycaw comtypes)",
                     bg=SURFACE, fg=MUTED2, font=("Segoe UI", 8),
                     justify=tk.LEFT).pack(anchor="w", pady=4)

    def _sb_btn(self, parent, text, cmd, danger=False):
        fg = DANGER if danger else ACCENT
        tk.Button(parent, text=text, command=cmd, bg=CARD, fg=fg,
                  activebackground=CARD2, activeforeground=fg, font=FN_S,
                  relief=tk.FLAT, bd=0, cursor="hand2",
                  anchor="w", padx=10, pady=7).pack(fill=tk.X, pady=2)

    # ── Main panel ────────────────────────────────────────
    def _build_main(self, parent):
        self.main_frame = tk.Frame(parent, bg=BG)
        self.main_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        # Header row
        hdr = tk.Frame(self.main_frame, bg=BG)
        hdr.pack(fill=tk.X, padx=24, pady=(18,4))
        self.view_title = tk.Label(hdr, text="Your Library", bg=BG, fg=TEXT, font=FN_T)
        self.view_title.pack(side=tk.LEFT)
        self.view_sub = tk.Label(hdr, text="", bg=BG, fg=MUTED, font=FN_S)
        self.view_sub.pack(side=tk.LEFT, padx=10)
        tk.Label(hdr, text="● OFFLINE", bg=BG, fg=ACCENT, font=("Segoe UI",8)).pack(side=tk.RIGHT)
        self.lyrics_toggle_btn = tk.Button(
            hdr, text="🎤 Lyrics", command=self._toggle_lyrics_panel,
            bg=CARD, fg=MUTED, activebackground=CARD2, activeforeground=ACCENT,
            font=FN_S, relief=tk.FLAT, bd=0, cursor="hand2", padx=10, pady=4)
        self.lyrics_toggle_btn.pack(side=tk.RIGHT, padx=8)

        # Playlist toolbar (hidden when showing library)
        self.pl_toolbar = tk.Frame(self.main_frame, bg=BG)
        self._btn(self.pl_toolbar, "＋ Add tracks",    self._pl_add_tracks)
        self._btn(self.pl_toolbar, "⇄ Shuffle playlist", self._pl_toggle_shuffle)
        self._btn(self.pl_toolbar, "▶ Play all",       self._pl_play_all)
        self._btn(self.pl_toolbar, "✏ Rename playlist", self._pl_rename)
        self._btn(self.pl_toolbar, "🗑 Delete playlist", self._pl_delete, danger=True)

        # Visualizer
        self.viz = tk.Canvas(self.main_frame, bg=BG, height=48, highlightthickness=0)
        self.viz.pack(fill=tk.X, padx=24, pady=(0,6))

        # Content row: tree + lyrics panel side by side
        self.content_frame = tk.Frame(self.main_frame, bg=BG)
        self.content_frame.pack(fill=tk.BOTH, expand=True)

        # Left: track table
        self.tree_frame = tk.Frame(self.content_frame, bg=BG)
        self.tree_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        # Right: lyrics panel (hidden by default)
        self.lyrics_frame = tk.Frame(self.content_frame, bg=SURFACE, width=280)
        self._build_lyrics_panel()

        # Treeview inside tree_frame
        self._build_tree()

    def _build_lyrics_panel(self):
        lf = self.lyrics_frame

        # Header
        lhdr = tk.Frame(lf, bg=SURFACE)
        lhdr.pack(fill=tk.X, padx=12, pady=(12,4))
        tk.Label(lhdr, text="🎤 Lyrics", bg=SURFACE, fg=ACCENT,
                 font=FN_B).pack(side=tk.LEFT)
        self.lyrics_status = tk.Label(lhdr, text="", bg=SURFACE, fg=MUTED, font=("Segoe UI",8))
        self.lyrics_status.pack(side=tk.LEFT, padx=8)
        tk.Button(lhdr, text="⊕ Load .lrc", command=self._load_lrc_file,
                  bg=SURFACE, fg=MUTED, activebackground=CARD, activeforeground=ACCENT,
                  font=("Segoe UI",8), relief=tk.FLAT, bd=0, cursor="hand2",
                  padx=6, pady=2).pack(side=tk.RIGHT)

        tk.Frame(lf, bg=BORDER, height=1).pack(fill=tk.X, padx=0, pady=(0,4))

        # Lyrics text widget (read-only, scrollable)
        lsf = tk.Frame(lf, bg=SURFACE)
        lsf.pack(fill=tk.BOTH, expand=True, padx=4, pady=(0,8))
        lscroll = ttk.Scrollbar(lsf, orient=tk.VERTICAL)
        self.lyrics_text = tk.Text(
            lsf, bg=SURFACE, fg=MUTED, font=("Segoe UI", 11),
            relief=tk.FLAT, bd=0, wrap=tk.WORD,
            highlightthickness=0, state=tk.DISABLED,
            yscrollcommand=lscroll.set, spacing1=6, spacing3=6,
            selectbackground=CARD2, selectforeground=TEXT,
            cursor="arrow"
        )
        lscroll.config(command=self.lyrics_text.yview)
        self.lyrics_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        lscroll.pack(side=tk.RIGHT, fill=tk.Y)

        # Tags for highlighting
        self.lyrics_text.tag_configure("active",   foreground=ACCENT,
                                       font=("Segoe UI", 12, "bold"))
        self.lyrics_text.tag_configure("inactive", foreground=MUTED)
        self.lyrics_text.tag_configure("plain",    foreground=TEXT)

    def _btn(self, parent, text, cmd, danger=False):
        fg = DANGER if danger else ACCENT
        tk.Button(parent, text=text, command=cmd, bg=BG, fg=fg,
                  activebackground=CARD, activeforeground=fg, font=FN_S,
                  relief=tk.FLAT, bd=0, cursor="hand2", padx=8, pady=5
                  ).pack(side=tk.LEFT, padx=2)

    def _build_tree(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("W.Treeview", background=BG, foreground=TEXT,
                        fieldbackground=BG, rowheight=38, font=FN, borderwidth=0)
        style.configure("W.Treeview.Heading", background=SURFACE, foreground=MUTED2,
                        font=("Segoe UI",8), relief="flat", borderwidth=0)
        style.map("W.Treeview",
                  background=[("selected", CARD2)],
                  foreground=[("selected", ACCENT)])

        tf = tk.Frame(self.tree_frame, bg=BG)
        tf.pack(fill=tk.BOTH, expand=True, padx=16, pady=(0,4))
        ts = ttk.Scrollbar(tf, orient=tk.VERTICAL)
        self.tree = ttk.Treeview(tf, columns=("num","title","artist","album","dur"),
                                 show="headings", style="W.Treeview",
                                 yscrollcommand=ts.set, selectmode="browse")
        ts.config(command=self.tree.yview)
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        ts.pack(side=tk.RIGHT, fill=tk.Y)

        self.tree.heading("num",    text="#",       anchor="center")
        self.tree.heading("title",  text="Title",   anchor="w")
        self.tree.heading("artist", text="Artist",  anchor="w")
        self.tree.heading("album",  text="Album",   anchor="w")
        self.tree.heading("dur",    text="Time",    anchor="e")

        self.tree.column("num",    width=38,  stretch=False, anchor="center")
        self.tree.column("title",  width=240, anchor="w")
        self.tree.column("artist", width=170, anchor="w")
        self.tree.column("album",  width=150, anchor="w")
        self.tree.column("dur",    width=55,  stretch=False, anchor="e")

        self.tree.bind("<Double-Button-1>", self._tree_double_click)
        self.tree.bind("<Button-3>",        self._ctx_tree)
        self.tree.tag_configure("playing",  foreground=ACCENT)

    # ── Player bar ────────────────────────────────────────
    def _build_player(self):
        bar = tk.Frame(self.root, bg=SURFACE, height=88)
        bar.pack(fill=tk.X, side=tk.BOTTOM)
        bar.pack_propagate(False)
        tk.Frame(bar, bg=BORDER, height=1).pack(fill=tk.X)

        inner = tk.Frame(bar, bg=SURFACE)
        inner.pack(fill=tk.BOTH, expand=True, padx=20)

        # Left: now playing
        left = tk.Frame(inner, bg=SURFACE, width=250)
        left.pack(side=tk.LEFT, fill=tk.Y)
        left.pack_propagate(False)
        self.pb_note = tk.Label(left, text="♪", bg=CARD2, fg=ACCENT,
                                font=("Segoe UI",18), width=3)
        self.pb_note.pack(side=tk.LEFT, padx=(0,12), pady=16)
        pm = tk.Frame(left, bg=SURFACE)
        pm.pack(side=tk.LEFT, fill=tk.Y, pady=16)
        self.pb_title  = tk.Label(pm, text="Nothing playing", bg=SURFACE,
                                  fg=TEXT, font=FN_B, anchor="w")
        self.pb_title.pack(fill=tk.X)
        self.pb_artist = tk.Label(pm, text="—", bg=SURFACE,
                                  fg=MUTED, font=FN_S, anchor="w")
        self.pb_artist.pack(fill=tk.X)
        self.pb_time   = tk.Label(pm, text="", bg=SURFACE,
                                  fg=MUTED2, font=FN_M, anchor="w")
        self.pb_time.pack(fill=tk.X)

        # Center: controls
        center = tk.Frame(inner, bg=SURFACE)
        center.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, pady=8)
        ctrl = tk.Frame(center, bg=SURFACE)
        ctrl.pack()
        self.shuf_btn = self._cbtn(ctrl, "⇄", self._toggle_shuffle)
        self._cbtn(ctrl, "⏮", self.prev_track)
        self.play_btn = self._cbtn(ctrl, "▶", self.toggle_play, main=True)
        self._cbtn(ctrl, "⏭", self.next_track)
        self.rep_btn  = self._cbtn(ctrl, "↻", self._toggle_repeat)

        pf = tk.Frame(center, bg=SURFACE)
        pf.pack(fill=tk.X, pady=(4,0))
        self.cur_lbl = tk.Label(pf, text="0:00", bg=SURFACE, fg=MUTED, font=FN_M, width=5)
        self.cur_lbl.pack(side=tk.LEFT)
        self.prog_c = tk.Canvas(pf, bg=BORDER, height=4, highlightthickness=0, cursor="hand2")
        self.prog_c.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=6)
        self.prog_fill = self.prog_c.create_rectangle(0,0,0,4, fill=ACCENT, width=0)
        self.prog_c.bind("<Button-1>",       self._seek_click)
        self.prog_c.bind("<B1-Motion>",      self._seek_click)
        self.tot_lbl = tk.Label(pf, text="0:00", bg=SURFACE, fg=MUTED, font=FN_M, width=5)
        self.tot_lbl.pack(side=tk.LEFT)

        # Right: volume
        right = tk.Frame(inner, bg=SURFACE, width=180)
        right.pack(side=tk.RIGHT, fill=tk.Y)
        right.pack_propagate(False)
        vf = tk.Frame(right, bg=SURFACE)
        vf.pack(side=tk.RIGHT, fill=tk.Y, pady=28)
        tk.Label(vf, text="🔊", bg=SURFACE, fg=MUTED, font=FN_S).pack(side=tk.LEFT, padx=(0,4))
        self.vol_c = tk.Canvas(vf, bg=BORDER, height=4, width=90, highlightthickness=0, cursor="hand2")
        self.vol_c.pack(side=tk.LEFT)
        self.vol_fill = self.vol_c.create_rectangle(0,0,int(90*self.volume),4, fill=TEXT, width=0)
        self.vol_c.bind("<Button-1>",  self._vol_click)
        self.vol_c.bind("<B1-Motion>", self._vol_click)
        self._update_vol_bar()

    def _cbtn(self, parent, text, cmd, main=False):
        b = tk.Button(parent, text=text, command=cmd,
                      bg=ACCENT if main else SURFACE,
                      fg=BG if main else MUTED,
                      activebackground=CARD2,
                      activeforeground=BG if main else ACCENT,
                      font=("Segoe UI", 14 if main else 12),
                      relief=tk.FLAT, bd=0, cursor="hand2", width=3, pady=4)
        b.pack(side=tk.LEFT, padx=3)
        return b

    # ══════════════════════════════════════════════════════
    # VIEWS
    # ══════════════════════════════════════════════════════
    def _show_library(self):
        self._active_pl = None
        self._active_list = list(self.tracks)
        self.pl_toolbar.pack_forget()
        self.view_title.config(text="Your Library")
        self.view_sub.config(text=f"{len(self.tracks)} tracks")
        self._refresh_tree(self.tracks)
        self._hl_nav(None)

    def _open_playlist(self, event=None):
        sel = self.pl_lb.curselection()
        if not sel: return
        name = self.pl_lb.get(sel[0])
        self._load_playlist_view(name)

    def _load_playlist_view(self, name):
        if name not in self.playlists: return
        self._active_pl = name
        pl = self.playlists[name]
        path_set = {t["path"]: t for t in self.tracks}
        tlist = [path_set[p] for p in pl["tracks"] if p in path_set]
        self._active_list = tlist

        shuf_icon = " ⇄" if pl.get("shuffle") else ""
        self.view_title.config(text=name)
        self.view_sub.config(text=f"{len(tlist)} tracks{shuf_icon}")
        self.pl_toolbar.pack(fill=tk.X, padx=24, pady=(0,4))
        self.pl_toolbar.lift(self.viz)
        self._refresh_tree(tlist)
        self._hl_nav(name)

    def _hl_nav(self, pl_name):
        # Highlight active nav item
        for w in self.pl_lb.winfo_children() if hasattr(self.pl_lb,"winfo_children") else []:
            pass
        if pl_name is None:
            self.lib_nav_btn.config(bg=CARD2, fg=ACCENT)
        else:
            self.lib_nav_btn.config(bg=CARD, fg=MUTED)
        self._refresh_pl_list()

    def _refresh_pl_list(self):
        self.pl_lb.delete(0, tk.END)
        for name in self.playlists:
            shuf = " ⇄" if self.playlists[name].get("shuffle") else ""
            self.pl_lb.insert(tk.END, f"  {name}{shuf}")
            active = (self._active_pl == name)
            self.pl_lb.itemconfig(tk.END, fg=ACCENT if active else TEXT, bg=CARD2 if active else SURFACE)

    # ══════════════════════════════════════════════════════
    # TREE DISPLAY
    # ══════════════════════════════════════════════════════
    def _refresh_tree(self, track_list):
        self._cancel_edit()
        self.tree.delete(*self.tree.get_children())
        for i, t in enumerate(track_list):
            playing = (self._active_list == track_list or not track_list) and i == self.current_idx
            num = "▶" if playing else str(i+1)
            tag = "playing" if playing else ""
            self.tree.insert("", "end", iid=str(i), tags=(tag,),
                             values=(num, t["title"], t["artist"],
                                     t["album"] or "—", sec_to_str(t["duration"])))

    def _refresh_ui(self):
        self.view_sub.config(text=f"{len(self.tracks)} tracks" if self._active_pl is None
                             else f"{len(self._active_list)} tracks")
        if self._active_pl is None:
            self._refresh_tree(self.tracks)
        else:
            self._load_playlist_view(self._active_pl)
        self._refresh_pl_list()
        self._update_pb()

    # ══════════════════════════════════════════════════════
    # INLINE RENAME (double-click cell)
    # ══════════════════════════════════════════════════════
    def _tree_double_click(self, event):
        region = self.tree.identify_region(event.x, event.y)
        if region != "cell":
            return
        col   = self.tree.identify_column(event.x)   # "#1", "#2", ...
        row   = self.tree.identify_row(event.y)
        if not row: return
        col_n = int(col[1:]) - 1  # 0-indexed
        col_names = ("num","title","artist","album","dur")
        if col_names[col_n] in ("title","artist"):
            self._start_inline_edit(row, col, col_n)
        else:
            # Play on double-click of other columns
            idx = int(row)
            self._play_from_view(idx)

    def _start_inline_edit(self, row, col, col_n):
        self._cancel_edit()
        col_names = ("num","title","artist","album","dur")
        field = col_names[col_n]
        idx   = int(row)
        tlist = self._get_current_tlist()
        if idx >= len(tlist): return
        t = tlist[idx]
        current_val = t[field]

        # Get cell bbox
        bbox = self.tree.bbox(row, col)
        if not bbox: return
        x, y, w, h = bbox

        self._edit_item  = idx
        self._edit_col   = field
        self._edit_track = t

        var = tk.StringVar(value=current_val)
        entry = tk.Entry(self.tree, textvariable=var, bg=CARD2, fg=ACCENT,
                         insertbackground=ACCENT, relief=tk.FLAT,
                         font=FN, highlightthickness=1,
                         highlightcolor=ACCENT, highlightbackground=BORDER)
        entry.place(x=x, y=y, width=w, height=h)
        entry.select_range(0, tk.END)
        entry.focus_set()
        entry.bind("<Return>",  lambda e: self._commit_edit(var.get()))
        entry.bind("<Escape>",  lambda e: self._cancel_edit())
        entry.bind("<FocusOut>",lambda e: self._commit_edit(var.get()))
        self._edit_entry = entry

    def _commit_edit(self, val):
        val = val.strip()
        if val and self._edit_track is not None and self._edit_col:
            # Update in tracks list
            for t in self.tracks:
                if t is self._edit_track:
                    t[self._edit_col] = val
                    break
            if self.current_idx >= 0 and self._active_list:
                ct = self._active_list[self.current_idx]
                if ct is self._edit_track:
                    self._update_pb()
            self._save_state()
        self._cancel_edit()
        self._refresh_ui()

    def _cancel_edit(self):
        if self._edit_entry:
            self._edit_entry.destroy()
            self._edit_entry = None
        self._edit_item  = None
        self._edit_col   = None
        self._edit_track = None

    def _get_current_tlist(self):
        if self._active_pl is None:
            return self.tracks
        pl = self.playlists.get(self._active_pl, {})
        path_set = {t["path"]: t for t in self.tracks}
        return [path_set[p] for p in pl.get("tracks",[]) if p in path_set]

    # ══════════════════════════════════════════════════════
    # CONTEXT MENUS
    # ══════════════════════════════════════════════════════
    def _ctx_tree(self, event):
        row = self.tree.identify_row(event.y)
        if not row: return
        self.tree.selection_set(row)
        idx = int(row)
        self._ctx_idx = idx
        m = tk.Menu(self.root, tearoff=0, bg=CARD2, fg=TEXT,
                    activebackground=CARD, activeforeground=ACCENT, bd=0)
        m.add_command(label="▶  Play",            command=lambda: self._play_from_view(idx))
        m.add_command(label="✏  Rename title",     command=lambda: self._rename_track(idx,"title"))
        m.add_command(label="✏  Rename artist",    command=lambda: self._rename_track(idx,"artist"))
        m.add_separator()
        # Add to playlist submenu
        if self.playlists:
            sub = tk.Menu(m, tearoff=0, bg=CARD2, fg=TEXT,
                          activebackground=CARD, activeforeground=ACCENT)
            for pl_name in self.playlists:
                sub.add_command(label=pl_name,
                                command=lambda n=pl_name, i=idx: self._add_to_playlist(i, n))
            m.add_cascade(label="➕  Add to playlist", menu=sub)
        else:
            m.add_command(label="➕  Add to playlist", command=self._new_playlist)
        if self._active_pl:
            m.add_command(label="✂  Remove from playlist",
                          command=lambda: self._remove_from_playlist(idx),
                          foreground=DANGER, activeforeground=DANGER)
        m.add_separator()
        m.add_command(label="🗑  Remove from library",
                      command=lambda: self._remove_track(idx),
                      foreground=DANGER, activeforeground=DANGER)
        m.tk_popup(event.x_root, event.y_root)

    def _ctx_playlist(self, event):
        sel = self.pl_lb.nearest(event.y)
        if sel < 0: return
        name = self.pl_lb.get(sel).strip().rstrip(" ⇄").strip()
        m = tk.Menu(self.root, tearoff=0, bg=CARD2, fg=TEXT,
                    activebackground=CARD, activeforeground=ACCENT, bd=0)
        m.add_command(label="▶  Play all",    command=lambda: self._pl_play_all_named(name))
        m.add_command(label="✏  Rename",      command=lambda: self._pl_rename_named(name))
        m.add_command(label="⇄  Toggle shuffle", command=lambda: self._pl_toggle_shuffle_named(name))
        m.add_separator()
        m.add_command(label="🗑  Delete",      command=lambda: self._pl_delete_named(name),
                      foreground=DANGER, activeforeground=DANGER)
        m.tk_popup(event.x_root, event.y_root)

    # ══════════════════════════════════════════════════════
    # PLAYLIST OPERATIONS
    # ══════════════════════════════════════════════════════
    def _new_playlist(self):
        name = simpledialog.askstring("New Playlist", "Playlist name:", parent=self.root)
        if not name or not name.strip(): return
        name = name.strip()
        if name in self.playlists:
            messagebox.showwarning("Name Taken", f'"{name}" already exists.'); return
        self.playlists[name] = {"tracks": [], "shuffle": False}
        self._refresh_pl_list()
        self._save_state()
        self._load_playlist_view(name)

    def _pl_add_tracks(self):
        if not self._active_pl: return
        # Open a picker dialog showing all library tracks not already in playlist
        pl = self.playlists[self._active_pl]
        existing = set(pl["tracks"])
        available = [t for t in self.tracks if t["path"] not in existing]
        if not available:
            messagebox.showinfo("All Added", "All library tracks are already in this playlist."); return
        self._track_picker(available, self._active_pl)

    def _track_picker(self, available, pl_name):
        win = tk.Toplevel(self.root)
        win.title(f"Add tracks to '{pl_name}'")
        win.geometry("500x400")
        win.configure(bg=BG)
        win.grab_set()

        tk.Label(win, text="Select tracks to add:", bg=BG, fg=TEXT, font=FN_B).pack(padx=16, pady=(14,6), anchor="w")

        frame = tk.Frame(win, bg=BG)
        frame.pack(fill=tk.BOTH, expand=True, padx=16)
        sb = ttk.Scrollbar(frame, orient=tk.VERTICAL)
        lb = tk.Listbox(frame, selectmode=tk.MULTIPLE, bg=CARD, fg=TEXT,
                        selectbackground=CARD2, selectforeground=ACCENT,
                        font=FN_S, relief=tk.FLAT, bd=0, highlightthickness=0,
                        activestyle="none", yscrollcommand=sb.set)
        sb.config(command=lb.yview)
        lb.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        sb.pack(side=tk.RIGHT, fill=tk.Y)

        for t in available:
            lb.insert(tk.END, f"  {t['title']}  —  {t['artist']}  ({sec_to_str(t['duration'])})")

        def add_sel():
            sel = lb.curselection()
            if not sel: win.destroy(); return
            pl = self.playlists[pl_name]
            for i in sel:
                pl["tracks"].append(available[i]["path"])
            self._save_state()
            self._load_playlist_view(pl_name)
            win.destroy()

        bf = tk.Frame(win, bg=BG)
        bf.pack(fill=tk.X, padx=16, pady=10)
        tk.Button(bf, text="Add Selected", command=add_sel,
                  bg=ACCENT, fg=BG, activebackground=ACCENT2, activeforeground=BG,
                  font=FN_B, relief=tk.FLAT, bd=0, cursor="hand2", padx=16, pady=7).pack(side=tk.LEFT)
        tk.Button(bf, text="Cancel", command=win.destroy,
                  bg=CARD, fg=MUTED, activebackground=CARD2, activeforeground=TEXT,
                  font=FN_S, relief=tk.FLAT, bd=0, cursor="hand2", padx=12, pady=7).pack(side=tk.LEFT, padx=8)

    def _add_to_playlist(self, track_idx, pl_name):
        tlist = self._get_current_tlist()
        if track_idx >= len(tlist): return
        t = tlist[track_idx]
        pl = self.playlists[pl_name]
        if t["path"] in pl["tracks"]:
            messagebox.showinfo("Already There", f'"{t["title"]}" is already in "{pl_name}".'); return
        pl["tracks"].append(t["path"])
        self._save_state()
        messagebox.showinfo("Added", f'"{t["title"]}" added to "{pl_name}".')

    def _remove_from_playlist(self, idx):
        if not self._active_pl: return
        tlist = self._get_current_tlist()
        if idx >= len(tlist): return
        t = tlist[idx]
        pl = self.playlists[self._active_pl]
        if t["path"] in pl["tracks"]:
            pl["tracks"].remove(t["path"])
        self._save_state()
        self._load_playlist_view(self._active_pl)

    def _pl_toggle_shuffle(self):
        if self._active_pl:
            self._pl_toggle_shuffle_named(self._active_pl)

    def _pl_toggle_shuffle_named(self, name):
        if name not in self.playlists: return
        self.playlists[name]["shuffle"] = not self.playlists[name].get("shuffle", False)
        self._save_state()
        if self._active_pl == name:
            self._load_playlist_view(name)
        else:
            self._refresh_pl_list()

    def _pl_play_all(self):
        if self._active_pl:
            self._pl_play_all_named(self._active_pl)

    def _pl_play_all_named(self, name):
        self._load_playlist_view(name)
        if not self._active_list: return
        pl = self.playlists[name]
        order = list(range(len(self._active_list)))
        if pl.get("shuffle"):
            random.shuffle(order)
        self._play_from_view(order[0])

    def _pl_rename(self):
        if self._active_pl:
            self._pl_rename_named(self._active_pl)

    def _pl_rename_named(self, name):
        new = simpledialog.askstring("Rename Playlist", "New name:", initialvalue=name, parent=self.root)
        if not new or not new.strip() or new.strip() == name: return
        new = new.strip()
        if new in self.playlists:
            messagebox.showwarning("Name Taken", f'"{new}" already exists.'); return
        self.playlists[new] = self.playlists.pop(name)
        if self._active_pl == name:
            self._active_pl = new
        self._save_state()
        self._refresh_pl_list()
        if self._active_pl == new:
            self._load_playlist_view(new)

    def _pl_delete(self):
        if self._active_pl:
            self._pl_delete_named(self._active_pl)

    def _pl_delete_named(self, name):
        if not messagebox.askyesno("Delete Playlist", f'Delete "{name}"?\n(Library tracks are kept)'): return
        del self.playlists[name]
        if self._active_pl == name:
            self._active_pl = None
            self._show_library()
        self._save_state()
        self._refresh_pl_list()

    # ══════════════════════════════════════════════════════
    # TRACK MANAGEMENT
    # ══════════════════════════════════════════════════════
    def add_files(self):
        paths = filedialog.askopenfilenames(
            title="Add Music Files",
            filetypes=[("Audio", " ".join(f"*{e}" for e in AUDIO_EXTS)), ("All","*.*")])
        if paths:
            threading.Thread(target=self._load_paths, args=(list(paths),), daemon=True).start()

    def add_folder(self):
        folder = filedialog.askdirectory(title="Add Folder")
        if not folder: return
        paths = []
        for r, _, files in os.walk(folder):
            for f in files:
                if os.path.splitext(f)[1].lower() in AUDIO_EXTS:
                    paths.append(os.path.join(r, f))
        paths.sort()
        if paths:
            threading.Thread(target=self._load_paths, args=(paths,), daemon=True).start()

    def _load_paths(self, paths):
        existing = {t["path"] for t in self.tracks}
        added = 0
        for path in paths:
            if path in existing: continue
            title, artist, album = get_tags(path)
            dur = get_duration(path)
            self.tracks.append({"path":path,"title":title,"artist":artist,
                                 "album":album,"duration":dur,
                                 "note":NOTES[len(self.tracks)%len(NOTES)]})
            added += 1
        if added:
            self.root.after(0, self._refresh_ui)
            self.root.after(0, self._save_state)

    def clear_library(self):
        if not self.tracks: return
        if not messagebox.askyesno("Clear Library","Remove all tracks from library?\nPlaylists will also be cleared."): return
        self._stop()
        self.tracks = []
        self.playlists = {}
        self.current_idx = -1
        self._active_list = []
        self._active_pl = None
        self._show_library()
        self._save_state()

    def _remove_track(self, idx):
        tlist = self._get_current_tlist()
        if idx >= len(tlist): return
        t = tlist[idx]
        path = t["path"]
        # Remove from library
        self.tracks = [x for x in self.tracks if x["path"] != path]
        # Remove from all playlists
        for pl in self.playlists.values():
            if path in pl["tracks"]:
                pl["tracks"].remove(path)
        if self.current_idx >= 0 and self._active_list:
            try:
                ct = self._active_list[self.current_idx]
                if ct["path"] == path:
                    self._stop(); self.current_idx = -1
            except: pass
        self._active_list = [x for x in self._active_list if x["path"] != path]
        self._refresh_ui()
        self._save_state()

    def _rename_track(self, idx, field):
        tlist = self._get_current_tlist()
        if idx >= len(tlist): return
        t = tlist[idx]
        val = simpledialog.askstring(f"Rename {field.title()}",
                                     f"New {field.title()}:", initialvalue=t[field], parent=self.root)
        if val and val.strip():
            # Update in master tracks list
            for mt in self.tracks:
                if mt["path"] == t["path"]:
                    mt[field] = val.strip(); break
            self._refresh_ui()
            if self.current_idx >= 0:
                try:
                    ct = self._active_list[self.current_idx]
                    if ct["path"] == t["path"]:
                        self._update_pb()
                except: pass
            self._save_state()

    # ══════════════════════════════════════════════════════
    # PLAYBACK
    # ══════════════════════════════════════════════════════
    def _play_from_view(self, idx):
        if not self._active_list or idx >= len(self._active_list): return
        t = self._active_list[idx]
        # If playlist shuffle is on, reorder active list
        if self._active_pl and self.playlists[self._active_pl].get("shuffle"):
            shuffled = list(self._active_list)
            random.shuffle(shuffled)
            # Put chosen track first
            shuffled.remove(t)
            shuffled.insert(0, t)
            self._active_list = shuffled
            idx = 0
        self._play_track(idx)

    def _play_track(self, idx):
        if idx < 0 or idx >= len(self._active_list): return
        self.current_idx = idx
        t = self._active_list[idx]
        path = t["path"]
        if not os.path.isfile(path):
            messagebox.showerror("File Missing", f"Cannot find:\n{path}"); return
        try:
            pygame.mixer.music.load(path)
            pygame.mixer.music.set_volume(self.volume)
            pygame.mixer.music.play()
        except Exception as e:
            messagebox.showerror("Playback Error", str(e)); return
        self.playing     = True
        self.duration    = t["duration"] or get_duration(path)
        self.track_start = time.time()
        self.paused_at   = 0.0
        self.seek_pos    = 0.0
        self._update_pb()
        self._refresh_ui()
        self._save_state()
        # Fetch lyrics for new track
        self._fetch_lyrics(t)

    def toggle_play(self):
        if self.current_idx < 0:
            if self._active_list: self._play_track(0)
            elif self.tracks: self._show_library(); self._play_track(0)
            return
        if self.playing:
            pygame.mixer.music.pause()
            self.paused_at = self.seek_pos
            self.playing = False
            self.play_btn.config(text="▶")
        else:
            pygame.mixer.music.unpause()
            self.track_start = time.time() - self.paused_at
            self.playing = True
            self.play_btn.config(text="⏸")

    def next_track(self):
        if not self._active_list: return
        if self.shuffle:
            nxt = random.randint(0, len(self._active_list)-1)
        else:
            nxt = (self.current_idx + 1) % len(self._active_list)
        self._play_track(nxt)

    def prev_track(self):
        if not self._active_list: return
        if self.seek_pos > 3:
            self._seek_to(0); return
        prv = (self.current_idx - 1) % len(self._active_list)
        self._play_track(prv)

    def _stop(self):
        pygame.mixer.music.stop()
        self.playing = False; self.seek_pos = 0.0
        self.play_btn.config(text="▶")
        self.pb_title.config(text="Nothing playing")
        self.pb_artist.config(text="—")
        self.pb_time.config(text="")
        self.pb_note.config(text="♪")
        self.cur_lbl.config(text="0:00")
        self.tot_lbl.config(text="0:00")

    def _seek_to(self, seconds):
        seconds = max(0, min(seconds, self.duration))
        try:
            pygame.mixer.music.play(start=seconds)
            if not self.playing:
                pygame.mixer.music.pause()
                self.paused_at = seconds
            else:
                self.track_start = time.time() - seconds
            self.seek_pos = seconds
        except: pass

    def _toggle_shuffle(self):
        self.shuffle = not self.shuffle
        self.shuf_btn.config(fg=ACCENT if self.shuffle else MUTED)

    def _toggle_repeat(self):
        self.repeat = not self.repeat
        self.rep_btn.config(fg=ACCENT if self.repeat else MUTED)

    # ── Progress & vol ────────────────────────────────────
    def _seek_click(self, event):
        w = self.prog_c.winfo_width()
        if w <= 0 or self.duration <= 0: return
        self._seek_to(max(0,min(event.x/w,1)) * self.duration)

    def _vol_click(self, event):
        w = self.vol_c.winfo_width()
        if w <= 0: return
        self.volume = max(0, min(event.x/w, 1))
        pygame.mixer.music.set_volume(self.volume)
        self._update_vol_bar()

    def _update_vol_bar(self):
        w = self.vol_c.winfo_width() or 90
        self.vol_c.coords(self.vol_fill, 0, 0, int(w*self.volume), 4)

    def _update_pb(self):
        if self.current_idx < 0 or not self._active_list: return
        if self.current_idx >= len(self._active_list): return
        t = self._active_list[self.current_idx]
        self.pb_title.config(text=trunc(t["title"], 40))
        self.pb_artist.config(text=trunc(t["artist"], 40))
        self.pb_note.config(text=t.get("note","♪"))
        self.tot_lbl.config(text=sec_to_str(self.duration))
        self.play_btn.config(text="⏸" if self.playing else "▶")
        pl_info = f"  ·  {self._active_pl}" if self._active_pl else ""
        self.pb_time.config(text=f"{sec_to_str(self.duration)}{pl_info}")

    # ── Tick loop ─────────────────────────────────────────
    def _tick(self):
        if self.playing:
            self.seek_pos = time.time() - self.track_start

        if self.playing and not pygame.mixer.music.get_busy():
            if self.repeat:
                self._seek_to(0); pygame.mixer.music.play()
            else:
                self.next_track()

        if self.duration > 0:
            pct = min(self.seek_pos/self.duration, 1.0)
            w   = self.prog_c.winfo_width()
            self.prog_c.coords(self.prog_fill, 0, 0, int(w*pct), 4)
        self.cur_lbl.config(text=sec_to_str(self.seek_pos))
        self._draw_viz()
        self._tick_lyrics()
        self.root.after(80, self._tick)

    def _draw_viz(self):
        c = self.viz
        w = c.winfo_width(); h = c.winfo_height()
        if w <= 1: return
        c.delete("all")
        if not self.playing: return
        self._viz_phase += 0.18
        bw, gap = 3, 2
        cols = w // (bw + gap)
        for i in range(cols):
            f  = 0.4 + (i/cols)*2.5
            a  = (math.sin(self._viz_phase*f + i*0.6)*0.6 +
                  math.sin(self._viz_phase*1.3 + i*0.3)*0.4) * 0.5 + 0.5
            bh = max(2, int(a*(h-4)))
            x0 = i*(bw+gap)
            c.create_rectangle(x0, h-bh, x0+bw, h, fill=ACCENT, outline="")

    # ══════════════════════════════════════════════════════
    # KEYBOARD
    # ══════════════════════════════════════════════════════
    def _bind_keys(self):
        self.root.bind("<space>",  lambda e: self.toggle_play()  if not isinstance(self.root.focus_get(), tk.Entry) else None)
        self.root.bind("<Right>",  lambda e: self._seek_to(self.seek_pos+10))
        self.root.bind("<Left>",   lambda e: self._seek_to(self.seek_pos-10))
        self.root.bind("<Up>",     lambda e: self._set_vol(self.volume+0.05))
        self.root.bind("<Down>",   lambda e: self._set_vol(self.volume-0.05))
        self.root.bind("<n>",      lambda e: self.next_track())
        self.root.bind("<p>",      lambda e: self.prev_track())
        self.root.bind("<F2>",     self._f2_rename)
        self.root.bind("<Delete>", self._delete_selected)

    def _set_vol(self, v):
        self.volume = max(0.0, min(1.0, v))
        pygame.mixer.music.set_volume(self.volume)
        self._update_vol_bar()

    def _f2_rename(self, event=None):
        sel = self.tree.selection()
        if sel: self._rename_track(int(sel[0]), "title")

    def _delete_selected(self, event=None):
        if isinstance(self.root.focus_get(), tk.Entry): return
        sel = self.tree.selection()
        if sel: self._remove_track(int(sel[0]))

    # ══════════════════════════════════════════════════════
    # PERSISTENCE
    # ══════════════════════════════════════════════════════
    def _save_state(self):
        data = {
            "tracks":      self.tracks,
            "playlists":   self.playlists,
            "current_idx": self.current_idx,
            "active_pl":   self._active_pl,
            "seek_pos":    self.seek_pos if isfinite_safe(self.seek_pos) else 0,
            "volume":      self.volume,
            "shuffle":     self.shuffle,
            "repeat":      self.repeat,
            "duck_enabled": self.duck_enabled,
            "duck_level":   self.duck_level,
            "theme":        self._theme_var.get() if hasattr(self,"_theme_var") else "Waveline Dark",
        }
        try:
            with open(SAVE_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
        except Exception as e:
            print(f"Save error: {e}")

    def _load_state(self):
        if not os.path.isfile(SAVE_FILE): return
        try:
            with open(SAVE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.tracks    = data.get("tracks", [])
            self.playlists = data.get("playlists", {})
            saved_idx      = data.get("current_idx", -1)
            saved_pos      = data.get("seek_pos", 0)
            saved_pl       = data.get("active_pl", None)
            self.volume    = data.get("volume", 0.8)
            self.shuffle   = data.get("shuffle", False)
            self.repeat    = data.get("repeat", False)
            self.duck_enabled = data.get("duck_enabled", False)
            self.duck_level   = data.get("duck_level", 0.2)
            saved_theme       = data.get("theme", "Waveline Dark")
            if saved_theme in THEMES and hasattr(self, "_theme_var"):
                self._theme_var.set(saved_theme)
                self._apply_theme(saved_theme)

            pygame.mixer.music.set_volume(self.volume)
            self.shuf_btn.config(fg=ACCENT if self.shuffle else MUTED)
            self.rep_btn.config(fg=ACCENT  if self.repeat  else MUTED)
            self._update_vol_bar()

            # Restore ducking UI
            if HAS_PYCAW:
                self.duck_var.set(self.duck_enabled)
                pct = int(self.duck_level * 100)
                self.duck_slider.set(pct)
                self.duck_lbl.config(text=f"{pct}%")
                self.duck_status.config(
                    text=f"On — ducks to {pct}%" if self.duck_enabled else "Off",
                    fg=ACCENT if self.duck_enabled else MUTED
                )
                if self._duck_monitor:
                    self._duck_monitor.enabled = self.duck_enabled

            # Drop missing files
            missing = [t["title"] for t in self.tracks if not os.path.isfile(t.get("path",""))]
            valid   = {t["path"] for t in self.tracks if os.path.isfile(t.get("path",""))}
            self.tracks = [t for t in self.tracks if t["path"] in valid]
            for pl in self.playlists.values():
                pl["tracks"] = [p for p in pl["tracks"] if p in valid]

            if missing:
                self.root.after(600, lambda: messagebox.showinfo(
                    "Missing Files",
                    f"{len(missing)} track(s) not found and removed:\n" +
                    "\n".join(f"  • {m}" for m in missing[:8]) +
                    ("\n  ..." if len(missing)>8 else "")))

            # Restore view
            if saved_pl and saved_pl in self.playlists:
                self._load_playlist_view(saved_pl)
            else:
                self._show_library()

            # Clamp idx
            self.current_idx = min(saved_idx, len(self._active_list)-1)

            # Restore paused position
            if self.current_idx >= 0 and self._active_list:
                t = self._active_list[self.current_idx]
                if os.path.isfile(t["path"]):
                    try:
                        pygame.mixer.music.load(t["path"])
                        pygame.mixer.music.play(start=saved_pos)
                        pygame.mixer.music.pause()
                        self.playing     = False
                        self.duration    = t.get("duration") or get_duration(t["path"])
                        self.seek_pos    = saved_pos
                        self.paused_at   = saved_pos
                        self.track_start = time.time() - saved_pos
                        self._update_pb()
                        self.tot_lbl.config(text=sec_to_str(self.duration))
                        self.cur_lbl.config(text=sec_to_str(saved_pos))
                    except Exception as e:
                        print(f"Restore error: {e}")

        except Exception as e:
            print(f"Load error: {e}")

    # ══════════════════════════════════════════════════════
    # DUCKING
    # ══════════════════════════════════════════════════════
    def _toggle_duck(self):
        self.duck_enabled = self.duck_var.get()
        if self._duck_monitor:
            self._duck_monitor.enabled = self.duck_enabled
        if not self.duck_enabled and self._is_ducked:
            self._on_restore()
        pct = int(self.duck_level * 100)
        self.duck_status.config(
            text=f"On — ducks to {pct}%" if self.duck_enabled else "Off",
            fg=ACCENT if self.duck_enabled else MUTED
        )
        self._save_state()

    def _duck_slider_changed(self, val):
        self.duck_level = int(val) / 100
        self.duck_lbl.config(text=f"{int(val)}%")
        pct = int(self.duck_level * 100)
        if self.duck_enabled:
            self.duck_status.config(text=f"On — ducks to {pct}%")
        # If already ducked, apply new level immediately
        if self._is_ducked:
            ducked_vol = self._pre_duck_vol * self.duck_level
            pygame.mixer.music.set_volume(max(0.0, ducked_vol))
        self._save_state()

    def _on_duck(self):
        """Called from background thread when another app starts playing."""
        if not self.playing or self._is_ducked:
            return
        self._pre_duck_vol = self.volume
        self._is_ducked    = True
        ducked_vol = self.volume * self.duck_level
        # Smooth fade down over 300ms (15 steps × 20ms)
        self.root.after(0, lambda: self._fade_vol(self.volume, ducked_vol, 15, 20))

    def _on_restore(self):
        """Called from background thread when other apps stop playing."""
        if not self._is_ducked:
            return
        self._is_ducked = False
        target = self._pre_duck_vol
        current = pygame.mixer.music.get_volume()
        # Smooth fade back up
        self.root.after(0, lambda: self._fade_vol(current, target, 15, 20))

    def _fade_vol(self, start, end, steps_left, delay_ms):
        """Recursively fade volume from start to end over steps."""
        if steps_left <= 0:
            pygame.mixer.music.set_volume(max(0.0, min(1.0, end)))
            return
        progress = 1 - (steps_left / 15)
        current  = start + (end - start) * progress
        pygame.mixer.music.set_volume(max(0.0, min(1.0, current)))
        self.root.after(delay_ms, lambda: self._fade_vol(start, end, steps_left - 1, delay_ms))

    # ══════════════════════════════════════════════════════
    # DISCOVER / DOWNLOAD
    # ══════════════════════════════════════════════════════
    def _open_discover(self):
        DiscoverWindow(self.root, download_dir=self._get_download_dir(),
                       on_import=self._import_downloaded)

    def _get_download_dir(self):
        d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "downloads")
        os.makedirs(d, exist_ok=True)
        return d

    def _import_downloaded(self, path):
        """Called after a file is downloaded — adds it to library."""
        if path in {t["path"] for t in self.tracks}:
            return
        title, artist, album = get_tags(path)
        dur = get_duration(path)
        self.tracks.append({"path":path,"title":title,"artist":artist,
                             "album":album,"duration":dur,
                             "note":NOTES[len(self.tracks)%len(NOTES)]})
        self._refresh_ui()
        self._save_state()

    # ══════════════════════════════════════════════════════
    # LYRICS
    # ══════════════════════════════════════════════════════
    def _toggle_lyrics_panel(self):
        self._lyrics_visible = not self._lyrics_visible
        if self._lyrics_visible:
            self.lyrics_frame.pack(side=tk.RIGHT, fill=tk.Y, padx=(4,0))
            self.lyrics_toggle_btn.config(fg=ACCENT, bg=CARD2)
        else:
            self.lyrics_frame.pack_forget()
            self.lyrics_toggle_btn.config(fg=MUTED, bg=CARD)

    def _get_lyrics_cache_dir(self):
        d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lyrics")
        os.makedirs(d, exist_ok=True)
        return d

    def _cache_key(self, track):
        safe = "".join(c for c in f"{track['artist']}_{track['title']}" if c.isalnum() or c in "_ -")
        return os.path.join(self._get_lyrics_cache_dir(), safe[:100] + ".lrc")

    def _fetch_lyrics(self, track):
        if self._lyrics_track == track["path"]:
            return  # already loaded
        self._lyrics_track   = track["path"]
        self._lrc_lines      = []
        self._lyrics_plain   = ""
        self._lyrics_cur_line = -1

        # Check cache first
        cache_path = self._cache_key(track)
        if os.path.isfile(cache_path):
            with open(cache_path, "r", encoding="utf-8") as f:
                content = f.read()
            self._parse_lrc(content)
            self._render_lyrics()
            return

        # Fetch from LRCLib in background
        if self._lyrics_visible:
            self._set_lyrics_status("Fetching…")
        threading.Thread(target=self._do_fetch_lrclib,
                         args=(track, cache_path), daemon=True).start()

    def _do_fetch_lrclib(self, track, cache_path):
        try:
            params = urllib.parse.urlencode({
                "track_name":  track["title"],
                "artist_name": track["artist"],
            })
            url = f"https://lrclib.net/api/get?{params}"
            req = urllib.request.Request(url, headers={"User-Agent": "Waveline/3"})
            with urllib.request.urlopen(req, timeout=8) as r:
                data = json.loads(r.read().decode())

            # Prefer synced lyrics (has timestamps), fall back to plain
            synced = data.get("syncedLyrics") or ""
            plain  = data.get("plainLyrics")  or ""

            if synced:
                content = synced
            elif plain:
                content = plain
            else:
                self.root.after(0, lambda: self._set_lyrics_status("Not found"))
                self.root.after(0, lambda: self._show_lyrics_text("No lyrics found for this track.\n\nYou can load a local .lrc file using the ⊕ button above."))
                return

            # Cache it
            with open(cache_path, "w", encoding="utf-8") as f:
                f.write(content)

            self.root.after(0, lambda: self._parse_lrc(content))
            self.root.after(0, self._render_lyrics)

        except Exception as e:
            self.root.after(0, lambda: self._set_lyrics_status("Not found"))
            self.root.after(0, lambda: self._show_lyrics_text(
                "Couldn't fetch lyrics.\n\nCheck your internet connection or load a local .lrc file."))

    def _parse_lrc(self, content):
        """Parse .lrc format into list of (seconds, text) tuples."""
        import re
        self._lrc_lines    = []
        self._lyrics_plain = ""

        lines = content.strip().splitlines()
        timed = []
        plain_lines = []

        for line in lines:
            # Match [mm:ss.xx] or [mm:ss]
            m = re.match(r"\[(\d+):(\d+(?:\.\d+)?)\](.*)", line)
            if m:
                mins  = int(m.group(1))
                secs  = float(m.group(2))
                text  = m.group(3).strip()
                ts    = mins * 60 + secs
                timed.append((ts, text))
            else:
                # Strip any remaining bracketed tags like [ar:...] [ti:...]
                stripped = re.sub(r"\[.*?\]", "", line).strip()
                if stripped:
                    plain_lines.append(stripped)

        if timed:
            self._lrc_lines = sorted(timed, key=lambda x: x[0])
            self._set_lyrics_status("Synced ✓")
        elif plain_lines:
            self._lyrics_plain = "\n".join(plain_lines)
            self._set_lyrics_status("Plain")
        else:
            self._set_lyrics_status("Empty")

    def _render_lyrics(self):
        """Populate the lyrics text widget."""
        txt = self.lyrics_text
        txt.config(state=tk.NORMAL)
        txt.delete("1.0", tk.END)

        if self._lrc_lines:
            for i, (ts, line) in enumerate(self._lrc_lines):
                txt.insert(tk.END, (line or "·") + "\n", f"line_{i}")
                txt.tag_configure(f"line_{i}", foreground=MUTED,
                                  font=("Segoe UI", 11), spacing1=5, spacing3=5)
        elif self._lyrics_plain:
            txt.insert(tk.END, self._lyrics_plain, "plain")
        else:
            txt.insert(tk.END, "No lyrics loaded.", "inactive")

        txt.config(state=tk.DISABLED)
        self._lyrics_cur_line = -1

    def _tick_lyrics(self):
        """Called every tick — highlights the current lyric line."""
        if not self._lyrics_visible: return
        if not self._lrc_lines: return

        pos = self.seek_pos
        # Find the last line whose timestamp <= current position
        cur = -1
        for i, (ts, _) in enumerate(self._lrc_lines):
            if ts <= pos:
                cur = i
            else:
                break

        if cur == self._lyrics_cur_line:
            return  # no change

        txt = self.lyrics_text
        txt.config(state=tk.NORMAL)

        # De-highlight previous
        if self._lyrics_cur_line >= 0:
            old = f"line_{self._lyrics_cur_line}"
            txt.tag_configure(old, foreground=MUTED,
                              font=("Segoe UI", 11))

        # Highlight current
        if cur >= 0:
            tag = f"line_{cur}"
            txt.tag_configure(tag, foreground=ACCENT,
                              font=("Segoe UI", 12, "bold"))
            # Auto-scroll to keep active line visible
            txt.see(f"{cur+1}.0")

        txt.config(state=tk.DISABLED)
        self._lyrics_cur_line = cur

    def _set_lyrics_status(self, msg):
        if hasattr(self, "lyrics_status"):
            self.lyrics_status.config(text=msg)

    def _show_lyrics_text(self, msg):
        txt = self.lyrics_text
        txt.config(state=tk.NORMAL)
        txt.delete("1.0", tk.END)
        txt.insert(tk.END, msg, "inactive")
        txt.config(state=tk.DISABLED)

    def _load_lrc_file(self):
        """Let user manually load a .lrc or .txt lyrics file."""
        path = filedialog.askopenfilename(
            title="Load Lyrics File",
            filetypes=[("LRC / Text", "*.lrc *.txt"), ("All Files", "*.*")])
        if not path: return
        try:
            with open(path, "r", encoding="utf-8") as f:
                content = f.read()
            self._parse_lrc(content)
            self._render_lyrics()
            # Also save to cache for this track
            if self.current_idx >= 0 and self._active_list:
                t = self._active_list[self.current_idx]
                cache_path = self._cache_key(t)
                with open(cache_path, "w", encoding="utf-8") as f:
                    f.write(content)
        except Exception as e:
            messagebox.showerror("Load Error", str(e))

    # ══════════════════════════════════════════════════════
    # THEMES
    # ══════════════════════════════════════════════════════
    def _on_theme_change(self, name):
        self._apply_theme(name)
        self._save_state()

    def _apply_theme(self, name):
        global BG, SURFACE, CARD, CARD2, BORDER, ACCENT, ACCENT2, TEXT, MUTED, MUTED2, DANGER
        t = THEMES.get(name, THEMES["Waveline Dark"])
        BG      = t["BG"]
        SURFACE = t["SURFACE"]
        CARD    = t["CARD"]
        CARD2   = t["CARD2"]
        BORDER  = t["BORDER"]
        ACCENT  = t["ACCENT"]
        ACCENT2 = t["ACCENT2"]
        TEXT    = t["TEXT"]
        MUTED   = t["MUTED"]
        MUTED2  = t["MUTED2"]
        DANGER  = t["DANGER"]

        # Re-colour every widget by walking the widget tree
        self._recolour_widget(self.root)

        # Re-apply ttk styles (treeviews)
        style = ttk.Style()
        style.configure("W.Treeview", background=BG, foreground=TEXT,
                        fieldbackground=BG, font=FN)
        style.configure("W.Treeview.Heading", background=SURFACE, foreground=MUTED2)
        style.map("W.Treeview",
                  background=[("selected", CARD2)],
                  foreground=[("selected", ACCENT)])
        style.configure("D.Treeview", background=BG, foreground=TEXT,
                        fieldbackground=BG, font=FN_S)
        style.configure("D.Treeview.Heading", background=SURFACE, foreground=MUTED2)
        style.map("D.Treeview",
                  background=[("selected", CARD2)],
                  foreground=[("selected", ACCENT)])

        # Re-colour progress and vol bars
        try:
            self.prog_c.config(bg=BORDER)
            self.prog_c.itemconfig(self.prog_fill, fill=ACCENT)
            self.vol_c.config(bg=BORDER)
            self.vol_c.itemconfig(self.vol_fill, fill=TEXT)
            self.viz.config(bg=BG)
        except: pass

        # Re-colour lyrics panel
        try:
            self.lyrics_text.config(bg=SURFACE, fg=MUTED)
            self.lyrics_text.tag_configure("active",   foreground=ACCENT,
                                           font=("Segoe UI", 12, "bold"))
            self.lyrics_text.tag_configure("inactive", foreground=MUTED)
            self.lyrics_text.tag_configure("plain",    foreground=TEXT)
            # Re-colour all individual line tags
            for i in range(len(self._lrc_lines)):
                tag = f"line_{i}"
                fg = ACCENT if i == self._lyrics_cur_line else MUTED
                font = ("Segoe UI", 12, "bold") if i == self._lyrics_cur_line else ("Segoe UI", 11)
                self.lyrics_text.tag_configure(tag, foreground=fg, font=font)
        except: pass

        # Re-colour playing row in tree
        try:
            self.tree.tag_configure("playing", foreground=ACCENT)
        except: pass

        # Update accent on toggle buttons
        try:
            self.shuf_btn.config(fg=ACCENT if self.shuffle else MUTED)
            self.rep_btn.config(fg=ACCENT if self.repeat else MUTED)
            self.play_btn.config(bg=ACCENT, fg=BG, activeforeground=BG)
        except: pass

    def _recolour_widget(self, widget):
        """Recursively re-colour all widgets based on their current role."""
        cls = widget.winfo_class()
        try:
            cur_bg = widget.cget("bg")
        except: cur_bg = None

        # Map old theme colours → new colours based on role
        colour_map = {
            # old values don't matter — we classify by widget type & current bg
        }

        # Classify and recolour
        try:
            if cls in ("Frame", "Canvas"):
                if cur_bg not in (None, ""):
                    new = self._map_bg(cur_bg)
                    if new: widget.config(bg=new)
            elif cls == "Label":
                new_bg = self._map_bg(cur_bg)
                if new_bg: widget.config(bg=new_bg)
                try:
                    cur_fg = widget.cget("fg")
                    new_fg = self._map_fg(cur_fg)
                    if new_fg: widget.config(fg=new_fg)
                except: pass
            elif cls == "Button":
                try:
                    new_bg = self._map_bg(cur_bg)
                    if new_bg: widget.config(bg=new_bg, activebackground=self._map_bg(widget.cget("activebackground")) or CARD2)
                    cur_fg = widget.cget("fg")
                    new_fg = self._map_fg(cur_fg)
                    if new_fg: widget.config(fg=new_fg, activeforeground=new_fg)
                except: pass
            elif cls in ("Entry", "Text"):
                try:
                    widget.config(bg=CARD2, fg=TEXT, insertbackground=ACCENT)
                except: pass
            elif cls == "Listbox":
                try:
                    widget.config(bg=self._map_bg(cur_bg) or SURFACE, fg=TEXT,
                                  selectbackground=CARD2, selectforeground=ACCENT)
                    # Re-colour each item
                    for i in range(widget.size()):
                        try:
                            item_fg = widget.itemcget(i, "fg")
                            widget.itemconfig(i, fg=ACCENT if item_fg in ("#c8f135","#4fc3f7","#f48fb1","#69f0ae","#ff7043","#ce93d8","#5c35cc") else TEXT,
                                              bg=self._map_bg(widget.itemcget(i, "bg")) or SURFACE)
                        except: pass
                except: pass
            elif cls == "Checkbutton":
                try:
                    widget.config(bg=SURFACE, fg=ACCENT, activebackground=SURFACE,
                                  activeforeground=ACCENT, selectcolor=CARD2)
                except: pass
            elif cls == "Scale":
                try:
                    widget.config(bg=SURFACE, fg=TEXT, troughcolor=BORDER,
                                  activebackground=ACCENT)
                except: pass
            elif cls == "Scrollbar":
                try:
                    widget.config(bg=SURFACE, troughcolor=BORDER)
                except: pass
            elif cls == "OptionMenu":
                try:
                    widget.config(bg=CARD, fg=TEXT, activebackground=CARD2,
                                  activeforeground=ACCENT)
                    widget["menu"].config(bg=CARD2, fg=TEXT,
                                         activebackground=CARD, activeforeground=ACCENT)
                except: pass
        except: pass

        # Recurse into children
        try:
            for child in widget.winfo_children():
                self._recolour_widget(child)
        except: pass

    # Colour classification helpers
    _BG_COLOURS = None
    _FG_COLOURS = None

    def _map_bg(self, colour):
        """Map any recognised background colour to the current theme equivalent."""
        if not colour: return None
        # Build reverse lookup from all themes
        for theme in THEMES.values():
            if colour == theme["BG"]:      return BG
            if colour == theme["SURFACE"]: return SURFACE
            if colour == theme["CARD"]:    return CARD
            if colour == theme["CARD2"]:   return CARD2
            if colour == theme["BORDER"]:  return BORDER
            if colour == theme["ACCENT"]:  return ACCENT
            if colour == theme["ACCENT2"]: return ACCENT2
        return None

    def _map_fg(self, colour):
        """Map any recognised foreground colour to the current theme equivalent."""
        if not colour: return None
        for theme in THEMES.values():
            if colour == theme["TEXT"]:    return TEXT
            if colour == theme["MUTED"]:   return MUTED
            if colour == theme["MUTED2"]:  return MUTED2
            if colour == theme["ACCENT"]:  return ACCENT
            if colour == theme["ACCENT2"]: return ACCENT2
            if colour == theme["DANGER"]:  return DANGER
            if colour == theme["BG"]:      return BG
        return None

    def on_close(self):
        self._save_state()
        if self._duck_monitor:
            self._duck_monitor.stop()
        pygame.mixer.music.stop()
        pygame.quit()
        self.root.destroy()


# ══════════════════════════════════════════════════════════
# DISCOVER WINDOW — Free Music Archive + ccMixter
# ══════════════════════════════════════════════════════════
class DiscoverWindow:
    """
    Popup window that searches Internet Archive + ccMixter
    for free/legal tracks and downloads them into the library.
    """
    IA_API  = "https://archive.org/advancedsearch.php"
    CCM_API = "https://ccmixter.org/api/query"

    def __init__(self, parent, download_dir, on_import):
        self.download_dir = download_dir
        self.on_import    = on_import
        self._results     = []
        self._dl_thread   = None

        self.win = tk.Toplevel(parent)
        self.win.title("Discover Free Music")
        self.win.geometry("780x540")
        self.win.configure(bg=BG)
        self.win.grab_set()

        self._build()

    def _build(self):
        # ── Top bar ────────────────────────────────────────
        top = tk.Frame(self.win, bg=BG)
        top.pack(fill=tk.X, padx=20, pady=(16,8))

        tk.Label(top, text="🌐 Discover Free Music", bg=BG, fg=ACCENT,
                 font=("Segoe UI",13,"bold")).pack(side=tk.LEFT)

        tk.Label(top, text="Internet Archive  +  ccMixter  (Creative Commons)",
                 bg=BG, fg=MUTED, font=FN_S).pack(side=tk.LEFT, padx=12)

        # ── Search bar ─────────────────────────────────────
        sf = tk.Frame(self.win, bg=SURFACE)
        sf.pack(fill=tk.X, padx=20, pady=(0,8))

        tk.Label(sf, text="Search:", bg=SURFACE, fg=MUTED, font=FN_S).pack(side=tk.LEFT, padx=(10,6), pady=10)

        self.query_var = tk.StringVar()
        self.search_entry = tk.Entry(sf, textvariable=self.query_var,
                                     bg=CARD2, fg=TEXT, insertbackground=ACCENT,
                                     relief=tk.FLAT, font=FN, width=30,
                                     highlightthickness=1, highlightcolor=ACCENT,
                                     highlightbackground=BORDER)
        self.search_entry.pack(side=tk.LEFT, padx=(0,8), ipady=5)
        self.search_entry.bind("<Return>", lambda e: self._search())

        # Source selector
        self.source_var = tk.StringVar(value="Both")
        for src in ("Archive.org", "ccMixter", "Both"):
            tk.Radiobutton(sf, text=src, variable=self.source_var, value=src,
                           bg=SURFACE, fg=TEXT, selectcolor=CARD2,
                           activebackground=SURFACE, activeforeground=ACCENT,
                           font=FN_S, relief=tk.FLAT).pack(side=tk.LEFT, padx=4)

        self.search_btn = tk.Button(sf, text="Search", command=self._search,
                                    bg=ACCENT, fg=BG, activebackground=ACCENT2,
                                    activeforeground=BG, font=FN_B,
                                    relief=tk.FLAT, bd=0, cursor="hand2",
                                    padx=14, pady=6)
        self.search_btn.pack(side=tk.LEFT, padx=8)

        # ── Status label ───────────────────────────────────
        self.status_lbl = tk.Label(self.win, text="Enter a search term and hit Search.",
                                   bg=BG, fg=MUTED, font=FN_S, anchor="w")
        self.status_lbl.pack(fill=tk.X, padx=22, pady=(0,4))

        # ── Results table ──────────────────────────────────
        cols = ("source","title","artist","duration","license")
        style = ttk.Style()
        style.configure("D.Treeview", background=BG, foreground=TEXT,
                        fieldbackground=BG, rowheight=34, font=FN_S, borderwidth=0)
        style.configure("D.Treeview.Heading", background=SURFACE, foreground=MUTED2,
                        font=("Segoe UI",8), relief="flat")
        style.map("D.Treeview",
                  background=[("selected",CARD2)],
                  foreground=[("selected",ACCENT)])

        tf = tk.Frame(self.win, bg=BG)
        tf.pack(fill=tk.BOTH, expand=True, padx=16)
        ts = ttk.Scrollbar(tf, orient=tk.VERTICAL)
        self.tree = ttk.Treeview(tf, columns=cols, show="headings",
                                 style="D.Treeview", yscrollcommand=ts.set,
                                 selectmode="browse")
        ts.config(command=self.tree.yview)
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        ts.pack(side=tk.RIGHT, fill=tk.Y)

        self.tree.heading("source",   text="Source",   anchor="w")
        self.tree.heading("title",    text="Title",    anchor="w")
        self.tree.heading("artist",   text="Artist",   anchor="w")
        self.tree.heading("duration", text="Time",     anchor="center")
        self.tree.heading("license",  text="License",  anchor="w")

        self.tree.column("source",   width=80,  stretch=False, anchor="w")
        self.tree.column("title",    width=220, anchor="w")
        self.tree.column("artist",   width=160, anchor="w")
        self.tree.column("duration", width=55,  stretch=False, anchor="center")
        self.tree.column("license",  width=130, anchor="w")

        # ── Bottom bar ─────────────────────────────────────
        bot = tk.Frame(self.win, bg=SURFACE)
        bot.pack(fill=tk.X, side=tk.BOTTOM)
        tk.Frame(bot, bg=BORDER, height=1).pack(fill=tk.X)

        bf = tk.Frame(bot, bg=SURFACE)
        bf.pack(fill=tk.X, padx=16, pady=10)

        self.dl_btn = tk.Button(bf, text="⬇  Download & Add to Library",
                                command=self._download_selected,
                                bg=ACCENT, fg=BG, activebackground=ACCENT2,
                                activeforeground=BG, font=FN_B,
                                relief=tk.FLAT, bd=0, cursor="hand2",
                                padx=16, pady=7)
        self.dl_btn.pack(side=tk.LEFT)

        self.prog_lbl = tk.Label(bf, text="", bg=SURFACE, fg=ACCENT, font=FN_S)
        self.prog_lbl.pack(side=tk.LEFT, padx=12)

        tk.Button(bf, text="Close", command=self.win.destroy,
                  bg=CARD, fg=MUTED, activebackground=CARD2, activeforeground=TEXT,
                  font=FN_S, relief=tk.FLAT, bd=0, cursor="hand2",
                  padx=12, pady=7).pack(side=tk.RIGHT)

        self.search_entry.focus_set()

    # ── Search ─────────────────────────────────────────────
    def _search(self):
        q = self.query_var.get().strip()
        if not q:
            self.status_lbl.config(text="Please enter a search term.")
            return
        src = self.source_var.get()
        self.search_btn.config(state=tk.DISABLED)
        self.status_lbl.config(text="Searching…")
        self.tree.delete(*self.tree.get_children())
        self._results = []
        threading.Thread(target=self._do_search, args=(q, src), daemon=True).start()

    def _do_search(self, q, src):
        results = []
        errors  = []

        if src in ("Archive.org", "Both"):
            try:
                results += self._search_archive(q)
            except Exception as e:
                errors.append(f"Archive.org: {e}")

        if src in ("ccMixter", "Both"):
            try:
                results += self._search_ccmixter(q)
            except Exception as e:
                errors.append(f"ccMixter: {e}")

        self.win.after(0, lambda: self._show_results(results, errors))

    def _search_archive(self, q):
        """Search Internet Archive for freely downloadable audio."""
        params = urllib.parse.urlencode({
            "q":      f"({q}) AND mediatype:audio AND format:mp3",
            "fl[]":   "identifier,title,creator,licenseurl,length",
            "rows":   25,
            "page":   1,
            "output": "json",
        })
        url = f"{self.IA_API}?{params}"
        req = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            "Accept": "application/json, */*",
            "Accept-Language": "en-US,en;q=0.9",
            "Referer": "https://archive.org/search",
        })
        with urllib.request.urlopen(req, timeout=12) as r:
            data = json.loads(r.read().decode())

        out = []
        docs = data.get("response", {}).get("docs", [])
        for doc in docs:
            identifier = doc.get("identifier","")
            if not identifier: continue
            title   = doc.get("title","Unknown")
            artist  = doc.get("creator","Unknown")
            if isinstance(artist, list): artist = artist[0]
            if isinstance(title,  list): title  = title[0]
            length  = doc.get("length","") or ""
            dl_url = f"https://archive.org/download/{identifier}/{identifier}.mp3"
            license_url = doc.get("licenseurl","") or "CC"
            lic = "CC BY" if "by/" in license_url else "CC"
            out.append({
                "source":   "Archive.org",
                "title":    str(title),
                "artist":   str(artist),
                "duration": str(length)[:5] if length else "?",
                "license":  lic,
                "url":      dl_url,
                "identifier": identifier,
            })
        return out

    def _search_ccmixter(self, q):
        params = urllib.parse.urlencode({
            "search": q,
            "type":   "file",
            "format": "json",
            "limit":  25,
        })
        url = f"{self.CCM_API}?{params}"
        req = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            "Accept": "application/json, */*",
            "Referer": "https://ccmixter.org/",
        })
        with urllib.request.urlopen(req, timeout=10) as r:
            data = json.loads(r.read().decode())

        out = []
        for t in data:
            files = t.get("files", [])
            dl_url = ""
            for f in files:
                if f.get("download_url","").endswith(".mp3"):
                    dl_url = f["download_url"]; break
            if not dl_url and files:
                dl_url = files[0].get("download_url","")
            if not dl_url:
                dl_url = t.get("file_page_url","")
            if not dl_url:
                continue
            out.append({
                "source":   "ccMixter",
                "title":    t.get("upload_name","Unknown"),
                "artist":   t.get("user_real_name") or t.get("user_name","Unknown"),
                "duration": sec_to_str(int(t.get("duration", 0) or 0)),
                "license":  t.get("license_name","CC"),
                "url":      dl_url,
            })
        return out

    def _show_results(self, results, errors):
        self._results = results
        self.search_btn.config(state=tk.NORMAL)
        self.tree.delete(*self.tree.get_children())

        for i, r in enumerate(results):
            self.tree.insert("", "end", iid=str(i),
                             values=(r["source"], r["title"], r["artist"],
                                     r["duration"], r["license"]))

        msg = f"{len(results)} result(s) found."
        if errors:
            msg += "  ⚠ " + " | ".join(errors)
        self.status_lbl.config(text=msg, fg=ACCENT if results else DANGER)

    # ── Download ───────────────────────────────────────────
    def _download_selected(self):
        sel = self.tree.selection()
        if not sel:
            self.status_lbl.config(text="Select a track first.", fg=DANGER)
            return
        idx = int(sel[0])
        result = self._results[idx]
        self.dl_btn.config(state=tk.DISABLED)
        self.prog_lbl.config(text="Starting download…")
        threading.Thread(target=self._do_download, args=(result,), daemon=True).start()

    def _do_download(self, result):
        try:
            url = result["url"]

            # For Archive.org results, try to get the real MP3 URL first
            if result.get("source") == "Archive.org":
                url = self._resolve_ia_url(result) or url

            ext  = os.path.splitext(urllib.parse.urlparse(url).path)[1] or ".mp3"
            safe = "".join(c for c in f"{result['artist']} - {result['title']}"
                           if c not in r'\/:*?"<>|')
            fname = safe[:120] + ext
            dest  = os.path.join(self.download_dir, fname)

            req = urllib.request.Request(url, headers={"User-Agent": "Waveline/3"})
            with urllib.request.urlopen(req, timeout=30) as r:
                total = int(r.headers.get("Content-Length", 0))
                done  = 0
                with open(dest, "wb") as f:
                    while True:
                        buf = r.read(65536)
                        if not buf: break
                        f.write(buf)
                        done += len(buf)
                        if total:
                            pct = int(done / total * 100)
                            self.win.after(0, lambda p=pct: self.prog_lbl.config(
                                text=f"Downloading… {p}%"))

            self.win.after(0, lambda: self._dl_done(dest))
        except Exception as e:
            self.win.after(0, lambda: self._dl_error(str(e)))

    def _resolve_ia_url(self, result):
        """
        Ask Internet Archive for the actual file list for this item
        and return the first MP3 download URL found.
        """
        identifier = result.get("identifier","")
        if not identifier: return None
        try:
            meta_url = f"https://archive.org/metadata/{identifier}/files"
            req = urllib.request.Request(meta_url, headers={"User-Agent":"Waveline/3"})
            with urllib.request.urlopen(req, timeout=8) as r:
                data = json.loads(r.read().decode())
            for f in data.get("result", []):
                name = f.get("name","")
                if name.lower().endswith(".mp3"):
                    return f"https://archive.org/download/{identifier}/{urllib.parse.quote(name)}"
        except Exception:
            pass
        return None

    def _dl_done(self, path):
        self.dl_btn.config(state=tk.NORMAL)
        self.prog_lbl.config(text=f"✓ Saved to downloads/")
        self.status_lbl.config(text=f"Downloaded: {os.path.basename(path)}", fg=ACCENT)
        self.on_import(path)

    def _dl_error(self, msg):
        self.dl_btn.config(state=tk.NORMAL)
        self.prog_lbl.config(text="")
        self.status_lbl.config(text=f"Download failed: {msg}", fg=DANGER)


def isfinite_safe(v):
    try: return math.isfinite(v)
    except: return False


# ── Entry point ────────────────────────────────────────
if __name__ == "__main__":
    root = tk.Tk()
    app  = Waveline(root)
    root.mainloop()
