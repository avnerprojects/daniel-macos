import os
import sys
import json
import math
import socket
import time
import threading
import ctypes
import tkinter as tk
import tkinter.font as tkfont

import numpy as np
import websocket

import algorithm
import macos_window
import open_with_osu
import osu_lazer
import osu_memory
import shortcut
from graph_fast import FastGraph
from settings import Settings


def resource_path(relative_path):
    """Get absolute path to resource — works for dev and when compiled with PyInstaller."""
    base_path = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base_path, relative_path)


# --- Constants ---

TOSU_HOST = "localhost"
TOSU_PORT = 24050
TOSU_WS = f"ws://{TOSU_HOST}:{TOSU_PORT}/websocket/v2"
# how often to look for tosu and for osu!, and how often to read osu! directly.
TOSU_RECHECK_S = 1.0
OSU_RECHECK_S = 0.5
NATIVE_POLL_S = 0.03

BREAK_ZERO_THRESHOLD_MS = 400
TIME_JUMP_THRESHOLD_MS = 2000
PAUSE_DETECT_S = 0.25
_OSU_TIMEOUT = 1.0

MODE_COMPACT = 0
MODE_STATISTICS = 1
MODE_FULL = 2
MODE_SETTINGS = 3  # opened from the other views, not part of the Tab cycle
MODE_NAMES = ["compact", "statistics", "full", "settings"]

GRAPH_HEIGHT = 250
BAR_HEIGHT = 120
WINDOW_WIDTH = 650

COMPACT_HEIGHT = 65
STATISTICS_HEIGHT = 120
FULL_HEIGHT = GRAPH_HEIGHT + BAR_HEIGHT
SETTINGS_HEIGHT = 430

COMPACT_WIDTH = 550
STATISTICS_WIDTH = 650
FULL_WIDTH = 650
SETTINGS_WIDTH = 650

MODE_HEIGHTS = {
    MODE_COMPACT: COMPACT_HEIGHT,
    MODE_STATISTICS: STATISTICS_HEIGHT,
    MODE_FULL: FULL_HEIGHT,
    MODE_SETTINGS: SETTINGS_HEIGHT,
}
MODE_WIDTHS = {
    MODE_COMPACT: COMPACT_WIDTH,
    MODE_STATISTICS: STATISTICS_WIDTH,
    MODE_FULL: FULL_WIDTH,
    MODE_SETTINGS: SETTINGS_WIDTH,
}

# the sizes above are what each view opens at; it can be resized down to this fraction of them.
MIN_VIEW_SCALE = 0.5
RESIZE_REDRAW_MS = 40
# how often to check whether the window should be hidden.
ACTIVITY_CHECK_MS = 50
ON_SCREEN_CHECK_S = 0.25
# how long Daniel gets to come to the front after being asked for.
SHOWN_BY_HAND_S = 1.0
RESIZE_SETTLE_S = 0.3

TITLE = "Daniel by TheBagelOfMan"
TITLE_NO_MODS = "Daniel - to detect mods, quit osu! then press O here"
# how long osu!'s local feed gets to answer before the title says it is off.
NO_MODS_AFTER_S = 5.0

BG_COLOR = "#000000"
PREFIX_FILL = "#FFFFFF"
RATE_FILL = "#FFD84D"
DIM_FILL = "#888888"
SWITCH_ON = "#34C759"
SWITCH_OFF = "#3A3A3C"

IS_MAC = sys.platform == "darwin"
FONT_SCALE = float(os.environ.get("DANIEL_FONT_SCALE", "1.0" if os.name == "nt" or IS_MAC else "0.67"))


def _font_size(size):
    # negative is pixels, which tk scaling never touches (Windows resets it on a display change).
    return -max(8, int(round(size * FONT_SCALE)))


# (family, size at 1x, weight)
if IS_MAC:
    # macOS has no Segoe UI; Avenir Next is the closest it ships with.
    FONT_SPECS = {
        "prefix": ("Avenir Next", 28, "bold"),
        "dan": ("Avenir Next", 42, "bold"),
        "skillset": ("Avenir Next", 27, "bold"),
        "connection": ("Avenir Next", 18, "bold"),
    }
else:
    FONT_SPECS = {
        "prefix": ("Segoe UI Semibold", 30, "normal"),
        "dan": ("Segoe UI Bold", 45, "normal"),
        "skillset": ("Segoe UI Semibold", 29, "normal"),
        "connection": ("Segoe UI Semibold", 18, "normal"),
    }

PREFIX_Y_OFFSET = 4.1
SKILLSET_RELEVANCE_FRACTION = 0.20

DAN_COLORS = {
    "4th":     "#FFFFFF",
    "5th":     "#FFFFFF",
    "6th":     "#FFFFFF",
    "7th":     "#FFFFFF",
    "8th":     "#FFFFFF",
    "9th":     "#FFFFFF",
    "10th":    "#FFFFFF",
    "Alpha":   "#ff5a5a",
    "Beta":    "#ffd84d",
    "Gamma":   "#00ffd5",
    "Delta":   "#ff7b00",
    "Epsilon": "#ff7a9e",
    "Zeta":    "#D7F7FF",
    "Eta":     "#ff2b2b",
    "Theta":   "#CC00FF",
    "Iota":    "#FFFFFF",
    "Kappa":   "#FFFFFF",
}

# mean XDC1 rating of each dan's Dan ~ REFORM ~ songs (skillset map packs, Finalmaps, FINAL Ext).
DAN_MEANS = {
    "4th":     3.74,
    "5th":     5.62,
    "6th":     6.54,
    "7th":     7.44,
    "8th":     9.00,
    "9th":     9.45,
    "10th":    10.30,
    "Alpha":   11.28,
    "Beta":    12.04,
    "Gamma":   13.11,
    "Delta":   13.97,
    "Epsilon": 15.12,
    "Zeta":    15.71,
    "Eta":     16.98,
    "Theta":   18.21,
    "Iota":    19.00,
    "Kappa":   19.60,
}
ORDER = list(DAN_MEANS.keys())
DAN_ORDER_START = 4


# --- State ---

lock = threading.Lock()

current_map = None
current_rate = 1.0  # clock rate: 1.5 for DT, 0.75 for HT, anything on lazer
last_state = None
current_song_time_ms = 0

_ws_receive_time = 0.0
_ws_song_time_ms = 0
_prev_song_time_ms = 0
_prev_receive_time = 0.0
_last_message_time = 0.0

_paused = False
_pause_time_ms = 0
_frozen_interp_ms = 0.0
_time_changed_at = 0.0

loading = False
loading_step = 0
_last_loading_dot = 0.0

current_strain_data = None
current_skillset_data = None
connection_phase = "connecting"
source_name = "tosu"  # who is feeding map data: "tosu" or "osu!"

_last_dan_label = "."
_last_dan_numeric = ""
current_mode = MODE_FULL
ln_enabled = True


# --- Window setup ---

if os.name == "nt" and hasattr(ctypes, "windll"):
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def _skip_tk_console():
    """Opened from Finder, stdin is /dev/null and Tk answers that with a hidden console window, which
    can crash as it sets up its menu bar. Tk leaves a pipe alone."""
    try:
        if not os.isatty(0):
            os.dup2(os.pipe()[0], 0)
    except OSError:
        pass


if IS_MAC:
    _skip_tk_console()

root = tk.Tk()
root.tk.call("tk", "scaling", 1.0)
root.title(TITLE)
root.geometry(f"{WINDOW_WIDTH}x{FULL_HEIGHT}")
root.minsize(int(FULL_WIDTH * MIN_VIEW_SCALE), int(FULL_HEIGHT * MIN_VIEW_SCALE))
root.configure(bg=BG_COLOR)
root.attributes("-topmost", True)


def _set_dark_title_bar(window):
    if IS_MAC:
        for args in (
            ("wm", "attributes", window, "-appearance", "darkaqua"),  # Tk 9
            ("::tk::unsupported::MacWindowStyle", "appearance", window, "darkaqua"),  # Tk 8.6
        ):
            try:
                window.tk.call(*args)
                return
            except tk.TclError:
                pass
        return
    try:
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id())
        value = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(value), ctypes.sizeof(value))
    except Exception:
        pass
    try:
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id())
        value = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 19, ctypes.byref(value), ctypes.sizeof(value))
    except Exception:
        pass


def _float_over_full_screen():
    """Stay on top of osu! in full screen too."""
    try:
        macos_window.float_over_full_screen()
    except (AttributeError, OSError, ctypes.ArgumentError) as e:
        print(f"[Window] Can't float over full screen apps: {e}")
        return
    root.after(1000, _float_over_full_screen)


root.update_idletasks()
_set_dark_title_bar(root)
if macos_window.AVAILABLE:
    root.after(100, _float_over_full_screen)

_icon_path = resource_path("icon.ico")
if os.path.exists(_icon_path) and not IS_MAC:  # on macOS this shows as a file icon in the title bar
    try:
        root.iconbitmap(_icon_path)
    except Exception:
        pass

_icon_png_path = resource_path("icon.png")
if os.path.exists(_icon_png_path):
    try:
        _icon_img = tk.PhotoImage(file=_icon_png_path)
        root.iconphoto(True, _icon_img)
    except Exception:
        pass

canvas = tk.Canvas(root, width=WINDOW_WIDTH, height=FULL_HEIGHT, bg=BG_COLOR, highlightthickness=0)
canvas.pack(expand=True, fill="both")

graph = FastGraph(canvas, GRAPH_HEIGHT, WINDOW_WIDTH)

# text on the canvas follows these fonts, so resizing only has to change their size.
FONTS = {
    name: tkfont.Font(root=root, family=family, size=_font_size(size), weight=weight)
    for name, (family, size, weight) in FONT_SPECS.items()
}
FONT_PREFIX = FONTS["prefix"]
FONT_DAN = FONTS["dan"]
FONT_SKILLSET = FONTS["skillset"]
FONT_CONNECTION = FONTS["connection"]

# the size each view was last given, and what is drawn now.
view_sizes = {mode: (MODE_WIDTHS[mode], MODE_HEIGHTS[mode]) for mode in MODE_HEIGHTS}
view_w, view_h = view_sizes[current_mode]
view_scale = 1.0

text_items = []
skillset_items = []
current_color = "#333333"
_connection_items = []


# --- Drawing helpers ---

def rgb(hex_color):
    r, g, b = root.winfo_rgb(hex_color)
    return r // 256, g // 256, b // 256


def lerp_color(c1, c2, t):
    r1, g1, b1 = rgb(c1)
    r2, g2, b2 = rgb(c2)
    r = int(r1 + (r2 - r1) * t)
    g = int(g1 + (g2 - g1) * t)
    b = int(b1 + (b2 - b1) * t)
    return f"#{r:02x}{g:02x}{b:02x}"


def draw_text(x, y, text, fill, font, anchor="w"):
    return [canvas.create_text(x, y, text=text, fill=fill, font=font, anchor=anchor)]


def draw_outline_text(x, y, text, fill, outline, font):
    items = []
    d = max(1, round(view_scale))
    for ox, oy in [(-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1)]:
        items.append(canvas.create_text(x + ox * d, y + oy * d, text=text, fill=outline, font=font, anchor="w"))
    items.append(canvas.create_text(x, y, text=text, fill=fill, font=font, anchor="w"))
    return items


# drawn like "? ? ? ? ?": black text outlined in white.
OUTLINED_DANS = ("Iota", "Kappa")


def is_outlined_text(text):
    return text == "? ? ? ? ?" or text.split(" ")[0] in OUTLINED_DANS


def is_loading_text(text):
    return text in (".", "..", "...")


def scaled(size):
    return size * view_scale


def _get_text_y_offset():
    """Get the top of the text: under the graph, or centred when there is no graph."""
    if current_mode == MODE_FULL:
        return view_h - scaled(BAR_HEIGHT)
    return (view_h - scaled(MODE_HEIGHTS[current_mode])) / 2


# --- Connection screen ---

def _draw_connection_screen():
    global _connection_items

    for item in _connection_items:
        canvas.delete(item)
    _connection_items.clear()

    if connection_phase == "ready" or current_mode == MODE_SETTINGS:
        return

    _connection_items += draw_gear(view_h - scaled(14))

    if connection_phase == "connecting":
        label = "Waiting for osu!..."
    else:
        label = f"{source_name} connected - waiting for map data"

    cx, cy = view_w // 2, view_h // 2
    note = None
    if connection_phase == "connecting":
        note = "Click or press O to open it with mods detected" if IS_MAC else "osu!lazer needs tosu running"
    gap = scaled(16) if note else 0
    title = canvas.create_text(
        cx, cy - gap,
        text=label, fill="#AAAAAA",
        font=FONT_CONNECTION, anchor="center",
    )
    _connection_items.append(title)
    if note:
        _connection_items.append(canvas.create_text(
            cx, cy + gap, text=note, fill="#AAAAAA", font=FONT_CONNECTION, anchor="center",
        ))


def _clear_connection_screen():
    global _connection_items

    for item in _connection_items:
        canvas.delete(item)
    _connection_items.clear()

    if current_mode == MODE_FULL and _last_dan_label not in ("Invalid Beatmap", ".", "..", "..."):
        graph.show()


def _clear_normal_ui():
    global text_items, skillset_items

    for item in text_items:
        canvas.delete(item)
    text_items.clear()

    for item in skillset_items:
        canvas.delete(item)
    skillset_items.clear()

    graph.hide()


def _clear_invalid_ui():
    global skillset_items
    for item in skillset_items:
        canvas.delete(item)
    skillset_items.clear()
    graph.hide()


# --- UI components ---

def get_relevant_skillsets(skillset_data):
    overall, skillsets = skillset_data
    threshold = overall * SKILLSET_RELEVANCE_FRACTION
    ranked = sorted(((k, v) for k, v in skillsets.items() if v > 0), key=lambda x: x[1], reverse=True)
    # skillsets within the threshold of overall, and always at least the top one.
    return [kv for i, kv in enumerate(ranked) if i == 0 or overall - kv[1] <= threshold][:3]


def draw_skillsets(skillset_data, color):
    global skillset_items
    for item in skillset_items:
        canvas.delete(item)
    skillset_items.clear()

    if current_mode == MODE_COMPACT or skillset_data is None:
        return

    top3 = get_relevant_skillsets(skillset_data)
    if not top3:
        return

    skillset_str = ", ".join(key.capitalize() for key, _ in top3)
    y = _get_text_y_offset() + scaled(80)
    skillset_items += draw_text(scaled(14), y, skillset_str, "#FFFFFF", FONT_SKILLSET)


def fade_items(text_item, start_color, end_color, steps=14):
    global current_color

    def _step(i):
        global current_color
        if i < steps:
            color = lerp_color(start_color, end_color, i / steps)
            canvas.itemconfig(text_item, fill=color)
            current_color = color
            root.after(15, lambda: _step(i + 1))
        else:
            canvas.itemconfig(text_item, fill=end_color)
            current_color = end_color
            if current_mode == MODE_FULL:
                graph.set_color(end_color)

    _step(0)


def update_dan_text(dan_label, dan_numeric, fade=True):
    global text_items, current_color

    if connection_phase != "ready" or current_mode == MODE_SETTINGS:
        return

    for item in text_items:
        canvas.delete(item)
    text_items.clear()

    if is_loading_text(dan_label):
        fill = "#888888"
        new_color = "#333333"
    else:
        if dan_label.startswith("<"):
            fill = "#7DF0FF"
            new_color = fill
        else:
            base = dan_label.split()[0]
            fill = DAN_COLORS.get(base, "#FFFFFF")
            new_color = fill

    y_off = _get_text_y_offset()
    y = y_off + scaled(28)
    prefix_y = y + scaled(PREFIX_Y_OFFSET)

    prefix = draw_text(scaled(14), prefix_y, "Est. Dan:", PREFIX_FILL, FONT_PREFIX)
    text_items.extend(prefix)

    bbox = canvas.bbox(prefix[-1])
    pw = bbox[2] - bbox[0] if bbox else 0
    xpos = scaled(14) + pw + scaled(8)

    if is_outlined_text(dan_label):
        dan_items = draw_outline_text(xpos, y, dan_label, fill="#000000", outline="#FFFFFF", font=FONT_DAN)
        new_color = "#FFFFFF"
    else:
        dan_items = draw_text(xpos, y, dan_label, current_color, FONT_DAN)

    text_items.extend(dan_items)

    if not is_loading_text(dan_label) and dan_numeric:
        dan_bbox = canvas.bbox(dan_items[-1])
        numeric_x = (dan_bbox[2] if dan_bbox else xpos) + scaled(10)
        text_items.extend(draw_text(numeric_x, prefix_y, f"({dan_numeric})", "#FFFFFF", FONT_PREFIX))

    text_items.extend(draw_ln_label())
    text_items.extend(draw_rate_label())
    text_items.extend(draw_gear(y_off + scaled(13 if current_mode == MODE_COMPACT else 107)))

    if current_mode != MODE_COMPACT:
        draw_skillsets(current_skillset_data, new_color if not is_loading_text(dan_label) else "#333333")
    else:
        for item in skillset_items:
            canvas.delete(item)
        skillset_items.clear()

    if current_mode == MODE_FULL:
        graph.set_color(
            new_color if (is_loading_text(dan_label) or is_outlined_text(dan_label)) else current_color
        )

    if not is_loading_text(dan_label) and not is_outlined_text(dan_label):
        fade_items(dan_items[-1], current_color, new_color, steps=14 if fade else 0)
    else:
        current_color = new_color
        if not is_outlined_text(dan_label):
            canvas.itemconfig(dan_items[-1], fill=fill)


def draw_ln_label():
    """Draw LN on/off on the skillset row, right-aligned; L toggles it."""
    if current_mode == MODE_COMPACT:
        return []
    label = "LN on" if ln_enabled else "LN off"
    fill = "#FFFFFF" if ln_enabled else "#888888"
    y = _get_text_y_offset() + scaled(80)
    return draw_text(view_w - scaled(14), y, label, fill, FONT_SKILLSET, anchor="e")


def toggle_ln(event=None):
    global ln_enabled
    if current_mode == MODE_SETTINGS:
        return
    ln_enabled = not ln_enabled
    print(f"[LN] {'On' if ln_enabled else 'Off'}")
    if connection_phase == "ready":
        update_dan_text(_last_dan_label, _last_dan_numeric)


# --- Rate and mods (macOS) ---

# mods come from osu!'s local feed when it is on, otherwise the rate is set with the keyboard.
lazer_reader = osu_lazer.LazerReader() if osu_lazer.AVAILABLE else None
mod_feed = osu_lazer.ModFeed(lazer_reader) if lazer_reader is not None else None


def _reading_lazer():
    return lazer_reader is not None and source_name == "osu!"


def _open_osu(event=None):
    if lazer_reader is not None and connection_phase == "connecting":
        threading.Thread(target=osu_lazer.open_osu, daemon=True).start()


def _update_title():
    """Say so in the title when osu! is running without its feed, as mods can't be seen then."""
    no_mods = (
        _reading_lazer() and lazer_reader.pid is not None and not mod_feed.connected
        and time.monotonic() - lazer_reader.attached_at > NO_MODS_AFTER_S
    )
    title = TITLE_NO_MODS if no_mods else TITLE
    if root.title() != title:
        root.title(title)
    root.after(1000, _update_title)


def draw_rate_label():
    """Draw the rate at the right while it isn't 1x: on the dan row, or small in the corner in compact."""
    if not _reading_lazer() or lazer_reader.rate == 1.0:
        return []
    label = f"{lazer_reader.rate:g}x"
    right = view_w - scaled(14)
    if current_mode == MODE_COMPACT:
        return draw_text(right, _get_text_y_offset() + scaled(53), label, RATE_FILL, FONT_CONNECTION, anchor="e")
    y = _get_text_y_offset() + scaled(28 + PREFIX_Y_OFFSET)
    return draw_text(right, y, label, RATE_FILL, FONT_PREFIX, anchor="e")


def set_rate(rate):
    if not _reading_lazer() or mod_feed.connected or current_mode == MODE_SETTINGS:
        return
    lazer_reader.set_rate(rate)
    print(f"[Rate] {lazer_reader.rate:g}x")
    if connection_phase == "ready":
        update_dan_text(_last_dan_label, _last_dan_numeric)


def _toggle_rate(rate):
    if lazer_reader is not None:
        set_rate(1.0 if lazer_reader.rate == rate else rate)


def _step_rate(step):
    if lazer_reader is not None:
        set_rate(lazer_reader.rate + step)


# --- Settings (macOS) ---

# hiding needs to know what osu! is showing, which only the lazer reader does.
settings = Settings() if lazer_reader is not None else None
SETTINGS_ROWS = [
    ("hide_play", "Playing a map"),
    ("hide_spectate", "Spectating"),
    ("hide_replay", "Watching a replay"),
    ("hide_away", "Using another app"),
]

AWAY = "away"

_settings_items = []
_settings_areas = []  # (left, top, right, bottom, action)
_gear_area = None
_mode_before_settings = MODE_FULL
_window_hidden = False
_hide_reason = None  # AWAY or the kind of gameplay, whether or not it is shown in spite of that
# the reason Daniel was asked for in spite of, and when. that counts for as long as Daniel is in front, and
# opening it is asking for it, unless macOS did that along with osu!.
_shown_despite = None if open_with_osu.OPENED_WITH_OSU in os.environ else AWAY
_shown_at = time.monotonic()
_osu_on_screen = True
_next_on_screen_check = 0.0

switch_shortcut = shortcut.Shortcut() if settings is not None else None
_recording = False  # waiting for the keys of a new shortcut


def draw_gear(y):
    """Draw the gear that opens the settings, against the right edge."""
    global _gear_area
    if settings is None:
        return []
    r = max(5, scaled(8))
    x = view_w - scaled(14) - r
    points = []
    for tooth in range(8):
        for offset, size in ((-0.27, 0.7), (-0.16, 1.0), (0.16, 1.0), (0.27, 0.7)):
            angle = tooth * math.pi / 4 + offset
            points += [x + r * size * math.cos(angle), y + r * size * math.sin(angle)]
    hole = r * 0.32
    margin = r * 0.7
    _gear_area = (x - r - margin, y - r - margin, x + r + margin, y + r + margin)
    return [
        canvas.create_polygon(*points, fill=DIM_FILL, outline=""),
        canvas.create_oval(x - hole, y - hole, x + hole, y + hole, fill=BG_COLOR, outline=""),
    ]


def _draw_switch(x, y, on):
    """Draw a switch with its right end at x."""
    h = scaled(26)
    left, right = x - scaled(46) + h / 2, x - h / 2
    knob_x, knob_r = (right if on else left), h / 2 - max(1, scaled(2.5))
    return [
        canvas.create_line(left, y, right, y, width=h, capstyle="round", fill=SWITCH_ON if on else SWITCH_OFF),
        canvas.create_oval(
            knob_x - knob_r, y - knob_r, knob_x + knob_r, y + knob_r, fill="#FFFFFF", outline=""
        ),
    ]


def _draw_button(x, y, label, fill):
    """Draw text on a rounded button with its right end at x."""
    text = canvas.create_text(x - scaled(14), y, text=label, fill=fill, font=FONT_CONNECTION, anchor="e")
    box = canvas.bbox(text) or (x, y, x, y)
    back = canvas.create_line(
        box[0], y, box[2], y, width=scaled(32), capstyle="round", fill=SWITCH_OFF,
    )
    canvas.tag_lower(back, text)
    return [back, text]


def _clear_settings():
    for item in _settings_items:
        canvas.delete(item)
    _settings_items.clear()
    _settings_areas.clear()


def _draw_settings():
    _clear_settings()
    top = _get_text_y_offset()
    left, right = scaled(14), view_w - scaled(14)

    def text(x, y, label, fill, font, anchor="w"):
        _settings_items.extend(draw_text(x, top + scaled(y), label, fill, font, anchor))

    text(left, 30, "Settings", PREFIX_FILL, FONT_PREFIX)
    text(right, 30, "Done", RATE_FILL, FONT_CONNECTION, "e")
    _settings_areas.append((view_w - scaled(90), top, view_w, top + scaled(56), close_settings))
    text(left, 72, "Hide Daniel while", DIM_FILL, FONT_CONNECTION)

    def row(y, label, items, action):
        text(left, y, label, PREFIX_FILL, FONT_SKILLSET)
        _settings_items.extend(items)
        if action is not None:
            _settings_areas.append((0, top + scaled(y - 24), view_w, top + scaled(y + 24), action))

    for i, (key, label) in enumerate(SETTINGS_ROWS):
        y = 112 + i * 48
        row(y, label, _draw_switch(right, top + scaled(y), settings[key]), lambda key=key: _toggle_setting(key))

    text(left, 304, "With osu!", DIM_FILL, FONT_CONNECTION)
    y = top + scaled(344)
    if open_with_osu.app_path() is None:  # only Daniel.app can be opened by macOS
        row(344, "Open Daniel when osu! opens", draw_text(right, y, "Needs Daniel.app", DIM_FILL, FONT_CONNECTION, "e"), None)
    else:
        row(344, "Open Daniel when osu! opens", _draw_switch(right, y, open_with_osu.is_on()), _toggle_open_with_osu)

    if _recording:
        button = _draw_button(right, top + scaled(392), "Press the keys", RATE_FILL)
    else:
        label = shortcut.describe(settings["shortcut"])
        refused = settings["shortcut"] is not None and switch_shortcut.failed == settings["shortcut"]
        button = _draw_button(right, top + scaled(392), f"{label} won't work, pick another" if refused else label,
                              RATE_FILL if refused else PREFIX_FILL)
    row(392, "Switch to Daniel", button, _toggle_recording)


def _toggle_setting(key):
    settings[key] = not settings[key]
    print(f"[Settings] {key} {'on' if settings[key] else 'off'}")
    _draw_settings()


def _toggle_open_with_osu():
    def change():
        if open_with_osu.is_on():
            open_with_osu.turn_off()
        else:
            open_with_osu.turn_on(open_with_osu.app_path(), lazer_reader.logs_dir)
        root.after(0, lambda: _draw_settings() if current_mode == MODE_SETTINGS else None)

    threading.Thread(target=change, daemon=True).start()


def _toggle_recording():
    global _recording
    _recording = not _recording
    _draw_settings()


def _record_key(event):
    """Take the keys for the shortcut, before anything else gets to see them."""
    global _recording
    if not _recording:
        return None
    if event.keysym == "Escape":
        _recording = False
    elif event.keysym == "BackSpace":
        settings["shortcut"] = None
        _recording = False
    else:
        keys = shortcut.from_event(event.keycode, event.state)
        if keys is not None:  # otherwise a modifier on its way to a full shortcut, or a plain key
            settings["shortcut"] = keys
            _recording = False
    if not _recording:
        print(f"[Shortcut] {shortcut.describe(settings['shortcut'])}")
        _draw_settings()
    return "break"


def _watch_shortcut():
    """Keep the shortcut in effect while osu! is running, and act on it."""
    root.after(ACTIVITY_CHECK_MS, _watch_shortcut)
    in_effect = lazer_reader.pid is not None and not _recording
    failed = switch_shortcut.failed
    switch_shortcut.set(settings["shortcut"] if in_effect else None)
    if switch_shortcut.failed != failed and current_mode == MODE_SETTINGS:
        _draw_settings()
    if switch_shortcut.take():
        _switch_window()


def _switch_window():
    """Go to Daniel, wherever its window is, or back to osu! from it."""
    global _shown_despite
    if macos_window.is_active() and root.state() != "iconic" and not _window_hidden:
        _shown_despite = None
        if macos_window.is_on_screen(lazer_reader.pid):
            macos_window.activate_app(lazer_reader.pid)
        else:
            osu_lazer.reopen_osu()
        return
    _show_window()


def _show_window():
    """Bring Daniel up and give it the keyboard, whatever it was hidden for."""
    global _shown_despite, _shown_at
    _shown_despite, _shown_at = _hide_reason, time.monotonic()
    _update_window()
    if root.state() == "iconic":
        root.deiconify()
    macos_window.activate()
    root.focus_force()


def _return_focus():
    """Opened along with osu!, Daniel takes the keyboard as it starts, so give it back."""
    if lazer_reader.pid is None:
        root.after(200, _return_focus)
    else:
        macos_window.activate_app(lazer_reader.pid)


def open_settings(event=None):
    global current_mode, _mode_before_settings
    if settings is None or current_mode == MODE_SETTINGS:
        return
    _mode_before_settings = current_mode
    _clear_normal_ui()
    current_mode = MODE_SETTINGS
    _apply_mode()


def close_settings(event=None):
    global current_mode, _recording
    if current_mode != MODE_SETTINGS:
        return
    _recording = False
    _clear_settings()
    current_mode = _mode_before_settings
    _apply_mode()


def toggle_settings(event=None):
    if current_mode == MODE_SETTINGS:
        close_settings()
    else:
        open_settings()


def _on_click(event):
    def inside(area):
        return area[0] <= event.x <= area[2] and area[1] <= event.y <= area[3]

    if current_mode == MODE_SETTINGS:
        for area in _settings_areas:
            if inside(area):
                area[4]()
                return
    elif _gear_area is not None and inside(_gear_area):
        open_settings()
    else:
        _open_osu()


def _update_visibility():
    root.after(ACTIVITY_CHECK_MS, _update_visibility)
    _update_window()


def _is_away(pid, front, now):
    """Say whether the player has gone from osu! to something else, or minimised it."""
    global _osu_on_screen, _next_on_screen_check
    if front not in (pid, os.getpid(), None):
        return True
    if now >= _next_on_screen_check:
        _next_on_screen_check = now + ON_SCREEN_CHECK_S
        _osu_on_screen = macos_window.is_on_screen(pid)
    return not _osu_on_screen


def _update_window():
    """Hide the window during what is picked in the settings: gameplay, or being away from osu!."""
    global _window_hidden, _shown_despite, _hide_reason
    pid, activity, now = lazer_reader.pid, lazer_reader.activity, time.monotonic()
    front = macos_window.front_pid()
    if front != os.getpid() and now - _shown_at > SHOWN_BY_HAND_S:
        _shown_despite = None

    _hide_reason = None
    if pid is not None and settings["hide_away"] and _is_away(pid, front, now):
        _hide_reason = AWAY
    elif activity is not None and settings[f"hide_{activity}"]:
        _hide_reason = activity
    hide = _hide_reason is not None and _hide_reason != _shown_despite
    if hide != _window_hidden:
        _window_hidden = hide
        print(f"[Window] {'Hidden' if hide else 'Shown'}")
        if hide:
            macos_window.hide()
        else:
            macos_window.show()


def set_dan_text(label, numeric):
    root.after(0, lambda: update_dan_text(label, numeric))


# --- Mode switching and resizing ---

_resize_job = None
_settled_at = 0.0  # until then, sizes reported by the window can still be from before a switch


def _layout(fade=False):
    """Fit the current view to its size: text scales with the window, the graph gets the rest."""
    global view_w, view_h, view_scale
    view_w, view_h = view_sizes[current_mode]
    view_scale = min(view_w / MODE_WIDTHS[current_mode], view_h / MODE_HEIGHTS[current_mode])
    for name, font in FONTS.items():
        size = _font_size(FONT_SPECS[name][1] * view_scale)
        if font.cget("size") != size:
            font.configure(size=size)

    if current_mode == MODE_FULL:
        graph.resize(view_w, view_h - scaled(BAR_HEIGHT))

    if current_mode == MODE_SETTINGS:
        _draw_connection_screen()  # clears it
        _draw_settings()
    elif connection_phase != "ready":
        _draw_connection_screen()
    else:
        update_dan_text(_last_dan_label, _last_dan_numeric, fade)


def _apply_mode():
    global _settled_at
    w, h = view_sizes[current_mode]
    root.minsize(
        int(MODE_WIDTHS[current_mode] * MIN_VIEW_SCALE), int(MODE_HEIGHTS[current_mode] * MIN_VIEW_SCALE)
    )
    root.geometry(f"{w}x{h}")
    _settled_at = time.monotonic() + RESIZE_SETTLE_S
    # check afterwards, in case the window couldn't be made that size.
    root.after(int(RESIZE_SETTLE_S * 1000) + 50, _follow_window_size)

    if current_mode == MODE_FULL and connection_phase == "ready" and current_strain_data is not None:
        graph.show()
    else:
        graph.hide()
    _layout(fade=True)


def _follow_window_size():
    global _resize_job
    _resize_job = None
    size = (root.winfo_width(), root.winfo_height())
    if time.monotonic() < _settled_at or min(size) < 20 or size == (view_w, view_h):
        return
    view_sizes[current_mode] = size
    _layout()


def _on_configure(event):
    """Redraw while the window is being dragged, but not for every pixel of it."""
    global _resize_job
    if event.widget is root and _resize_job is None:
        _resize_job = root.after(RESIZE_REDRAW_MS, _follow_window_size)


def cycle_mode(event=None):
    global current_mode
    if current_mode == MODE_SETTINGS:
        close_settings()
        return
    current_mode = (current_mode + 1) % 3
    _apply_mode()
    print(f"[Mode] Switched to {MODE_NAMES[current_mode]}")


root.bind("<Configure>", _on_configure)
root.bind("<Tab>", cycle_mode)
root.bind("<l>", toggle_ln)
root.bind("<L>", toggle_ln)
if lazer_reader is not None:
    for _key in ("d", "D"):
        root.bind(f"<{_key}>", lambda e: _toggle_rate(1.5))
    for _key in ("h", "H"):
        root.bind(f"<{_key}>", lambda e: _toggle_rate(0.75))
    root.bind("<Up>", lambda e: _step_rate(0.05))
    root.bind("<Down>", lambda e: _step_rate(-0.05))
    root.bind("<Key-0>", lambda e: set_rate(1.0))
    for _key in ("o", "O"):
        root.bind(f"<{_key}>", _open_osu)
    for _key in ("s", "S"):
        root.bind(f"<{_key}>", toggle_settings)
    root.bind("<Escape>", close_settings)
    root.bind("<Button-1>", _on_click)
    # ahead of the keys above, which would otherwise act while a shortcut is being picked.
    root.bindtags(("Recorder", *root.bindtags()))
    root.bind_class("Recorder", "<KeyPress>", _record_key)
    root.createcommand("::tk::mac::ShowPreferences", open_settings)  # Cmd+,
    root.createcommand("::tk::mac::ReopenApplication", _show_window)  # opened again while running


# --- Tick loop ---

def _tick():
    global loading_step, _last_loading_dot

    if connection_phase != "ready":
        root.after(16, _tick)
        return

    now = time.monotonic()

    if loading and now - _last_loading_dot >= 0.4:
        dots = [".", "..", "..."]
        update_dan_text(dots[loading_step % 3], "")
        loading_step += 1
        _last_loading_dot = now

    if current_mode == MODE_FULL:
        with lock:
            ws_time = _ws_song_time_ms
            ws_recv = _ws_receive_time
            prev_time = _prev_song_time_ms
            prev_recv = _prev_receive_time
            md = current_rate
            paused = _paused
            frozen_ms = _frozen_interp_ms

        if paused:
            graph.update_position(frozen_ms, md)
        else:
            real_dt = ws_recv - prev_recv
            rate = (ws_time - prev_time) / real_dt if real_dt > 0.01 and ws_time > prev_time else 1000.0
            rate = max(0.0, min(rate, 5000.0))
            interpolated_ms = ws_time + rate * (now - ws_recv)
            graph.update_position(interpolated_ms, md)

    root.after(16, _tick)


# --- Source callbacks ---

def on_open(ws_app, name="tosu"):
    global connection_phase, last_state, source_name
    print(f"[Source] Connected to {name}.")
    source_name = name
    last_state = None
    connection_phase = "waiting_map"
    root.after(0, _draw_connection_screen)


def on_message(ws_app, msg):
    try:
        handle_state(json.loads(msg))
    except ValueError:
        pass


def handle_state(d):
    """Handle one update from tosu's v2 API, or the memory reader in the same shape."""
    global current_map, current_rate, current_song_time_ms
    global _ws_receive_time, _ws_song_time_ms, _prev_song_time_ms, _prev_receive_time
    global connection_phase, last_state, _last_message_time
    global _paused, _pause_time_ms, _frozen_interp_ms, _time_changed_at

    _last_message_time = time.monotonic()

    try:
        folder = d.get("folders", {}).get("beatmap")
        file = d.get("files", {}).get("beatmap")

        if not folder or not file:
            if connection_phase == "ready":
                print("[WS] osu closed — no map data.")
                last_state = None
                connection_phase = "waiting_map"
                root.after(0, _clear_normal_ui)
                root.after(0, _draw_connection_screen)
            return

        songs = d["folders"]["songs"]
        new_map = os.path.join(songs, folder, file)
        new_rate = read_rate(d)
        new_time = d.get("beatmap", {}).get("time", {}).get("live", 0)
        now = time.monotonic()

        with lock:
            prev_ws_time = _ws_song_time_ms
            current_map = new_map
            current_rate = new_rate
            current_song_time_ms = new_time
            # a repeated time is just a sample between osu! frames (fewer when tabbed out).
            if new_time != _ws_song_time_ms:
                _prev_song_time_ms = _ws_song_time_ms
                _prev_receive_time = _ws_receive_time
                _ws_song_time_ms = new_time
                _ws_receive_time = now
                _time_changed_at = now

        sd = current_strain_data
        t_max_ms = float(sd[0][-1]) if (sd is not None and len(sd[0]) > 0) else None
        at_end = (t_max_ms is not None) and (new_time >= t_max_ms - 500)

        time_delta = new_time - prev_ws_time
        jumped = abs(time_delta) > TIME_JUMP_THRESHOLD_MS and not (0 < time_delta < TIME_JUMP_THRESHOLD_MS)

        if jumped and not at_end:
            if _paused:
                _paused = False
                _pause_time_ms = 0
            print(f"[Jump] Time jumped {time_delta:+.0f} ms — clearing pause markers")
            root.after(0, graph.clear_all_pause_markers)

        elif new_time == prev_ws_time:
            # paused only once the time has held still for PAUSE_DETECT_S.
            if not _paused and not at_end and now - _time_changed_at >= PAUSE_DETECT_S:
                _paused = True
                _pause_time_ms = new_time
                _frozen_interp_ms = float(new_time)
                print(f"[Pause] Detected at {new_time} ms")
                root.after(0, lambda t=new_time, r=new_rate: graph.add_pause_marker(t, r))

        else:
            if _paused:
                _paused = False
                _pause_time_ms = 0
                print(f"[Pause] Resumed at {new_time} ms")

        if connection_phase != "ready":
            connection_phase = "ready"
            print("[WS] Map data received. Entering normal operation.")
            root.after(0, _clear_connection_screen)

    except Exception:
        pass


def on_close(ws_app, close_status_code, close_msg):
    global connection_phase, last_state, _paused
    print(f"[Source] Disconnected from {source_name}.")
    last_state = None
    _paused = False
    connection_phase = "connecting"
    root.after(0, _clear_normal_ui)
    root.after(0, _draw_connection_screen)


def on_error(ws_app, error):
    print(f"[WS] Error: {error}")


def read_rate(d):
    """Get the clock rate of the current mods, including lazer's custom speeds."""
    try:
        rate = float(d.get("play", {}).get("mods", {}).get("rate") or 1.0)
    except (TypeError, ValueError):
        return 1.0
    # lazer stores rates as floats (1.2 reads as 1.2000000477).
    return round(rate, 3) if rate > 0 else 1.0


# --- Calculation loop ---

def calculation_loop():
    global last_state, loading, loading_step
    global current_strain_data, current_skillset_data
    global _last_dan_label, _last_dan_numeric

    while True:
        if connection_phase != "ready":
            time.sleep(0.1)
            continue

        with lock:
            state = (current_map, current_rate, ln_enabled)

        mp, rate, ln = state

        if not mp or not os.path.exists(mp):
            time.sleep(0.1)
            continue

        if state == last_state:
            time.sleep(0.1)
            continue

        try:
            loading = True
            loading_step = 0

            import osu_file_parser as osu_parser
            _p = osu_parser.parser(mp)
            _p.process()
            if _p.mode != 3:
                raise ValueError(f"Not an osu!mania map (mode={_p.mode})")
            if _p.get_parsed_data()[0] != 4:
                raise ValueError(f"Not a 4k map (keycount={_p.get_parsed_data()[0]})")

            rating, times, strain, details = algorithm.calculate(mp, rate, ln)

            t_arr = np.asarray(times, dtype=float)
            d_arr = np.asarray(strain, dtype=float)
            current_strain_data = (t_arr, d_arr)

            with lock:
                current_skillset_data = (details["rating_raw"], details["skillsets_raw"])

            dan_label, dan_numeric = get_dan_from_diff(rating)

            _last_dan_label = dan_label
            _last_dan_numeric = dan_numeric

            print(f"\n[XDC1 Skillsets] {os.path.basename(mp)} [{rate:g}x] [LN {'on' if ln else 'off'}]")
            for k, v in details["skillsets"].items():
                print(f"{k:<10}: {v:.2f}")
            print(f"Rating    : {rating:.4f}")
            print(f"Rice      : {details['rice']:.4f}")
            print(f"Dan       : {dan_label} ({dan_numeric})\n")

            loading = False
            last_state = state

            # also while the graph isn't showing, so that it is right when it comes back.
            root.after(0, lambda _t=t_arr, _d=d_arr: graph.set_data(_t, _d))
            root.after(0, lambda: graph.set_color(current_color))
            if current_mode == MODE_FULL:
                root.after(0, graph.show)
            set_dan_text(dan_label, dan_numeric)

        except Exception as e:
            loading = False
            last_state = state
            print("Calculation error:", e)
            _last_dan_label = "Invalid Beatmap"
            _last_dan_numeric = ""
            with lock:
                current_skillset_data = None
                current_strain_data = None
            root.after(0, _clear_invalid_ui)
            set_dan_text("Invalid Beatmap", "")

        time.sleep(0.1)


# --- Dan boundary tables ---

def _precompute_dan_boundaries():
    means = [DAN_MEANS[d] for d in ORDER]
    boundaries = []
    for i in range(len(ORDER)):
        mean = means[i]
        lower = (means[i - 1] + mean) / 2 if i > 0 else mean - ((means[1] + mean) / 2 - mean)
        upper = (mean + means[i + 1]) / 2 if i < len(means) - 1 else mean + (mean - means[i - 1]) / 2
        boundaries.append((lower, upper))
    return boundaries


_DAN_BOUNDARIES = _precompute_dan_boundaries()


def get_dan_from_diff(diff):
    if diff < _DAN_BOUNDARIES[0][0]:
        return f"<{ORDER[0]} Low", "N/A"
    if diff >= _DAN_BOUNDARIES[-1][1]:
        return "? ? ? ? ?", "N/A"

    for i, dan in enumerate(ORDER):
        lower, upper = _DAN_BOUNDARIES[i]
        if lower <= diff < upper:
            # half a tier either side of its mean, so the mean is always Mid.
            mean = DAN_MEANS[dan]
            if diff < mean:
                t = 0.5 * (diff - lower) / (mean - lower)
            else:
                t = 0.5 + 0.5 * (diff - mean) / (upper - mean)
            t = max(0.0, min(t, 1.0))
            numeric = round(DAN_ORDER_START + i + t, 2)
            if t < 1 / 3:
                label = f"{dan} Low"
            elif t < 2 / 3:
                label = f"{dan} Mid"
            else:
                label = f"{dan} High"
            return label, numeric

    return "? ? ? ? ?", "N/A"


# --- Data sources ---

def _tosu_running():
    # 127.0.0.1, not localhost: Windows tries ::1 first and each refused try costs time.
    try:
        with socket.create_connection(("127.0.0.1", TOSU_PORT), timeout=0.3):
            return True
    except OSError:
        return False


_tosu_up = threading.Event()


def _tosu_watcher():
    """Check for tosu off the reading thread, as a refused connect blocks on Windows."""
    while True:
        if _tosu_running():
            _tosu_up.set()
        else:
            _tosu_up.clear()
        time.sleep(TOSU_RECHECK_S)


def _run_tosu():
    print("[WS] Connecting to tosu...")
    ws = websocket.WebSocketApp(
        TOSU_WS,
        on_open=on_open,
        on_message=on_message,
        on_close=on_close,
        on_error=on_error,
    )
    ws.run_forever()


def _run_native(reader):
    """Read osu! until it closes or tosu starts."""
    on_open(None, "osu!")
    while True:
        d = reader.read()
        if d is None:
            print("[osu!] osu! closed.")
            break
        handle_state(d)
        if _tosu_up.is_set():
            print("[osu!] tosu started, switching to it.")
            reader.detach()
            break
        time.sleep(NATIVE_POLL_S)
    on_close(None, None, None)


def _source_loop():
    """Use tosu when it is running, otherwise read osu! directly: stable on Windows, lazer on macOS."""
    global connection_phase
    reader = osu_memory.StableReader() if osu_memory.AVAILABLE else lazer_reader
    _tosu_up.wait(timeout=1.0)  # let the watcher's first check land
    while True:
        if _tosu_up.is_set():
            _run_tosu()
            _tosu_up.clear()  # the watcher sets it again if tosu is still there
        elif reader is not None and reader.attach():
            _run_native(reader)
            continue
        if connection_phase != "connecting":
            connection_phase = "connecting"
            root.after(0, _clear_normal_ui)
            root.after(0, _draw_connection_screen)
        time.sleep(OSU_RECHECK_S)


# --- Boot ---

root.after(100, _draw_connection_screen)


def _message_timeout_watcher():
    global connection_phase, last_state
    while True:
        time.sleep(1)
        if connection_phase != "ready":
            continue
        elapsed = time.monotonic() - _last_message_time
        if elapsed > _OSU_TIMEOUT:
            print(f"[Watcher] No message for {elapsed:.1f}s — osu likely closed.")
            last_state = None
            connection_phase = "waiting_map"
            root.after(0, _clear_normal_ui)
            root.after(0, _draw_connection_screen)


def _start():
    """Start everything else once Tk's loop is running: until then, the other threads can't use Tk."""
    for loop in (calculation_loop, _tosu_watcher, _source_loop, _message_timeout_watcher):
        threading.Thread(target=loop, daemon=True).start()
    if mod_feed is not None:
        mod_feed.start()
        _update_title()
        _update_visibility()
        _watch_shortcut()
        # this can wait on macOS for a few seconds after Daniel.app was moved.
        threading.Thread(
            target=open_with_osu.keep_up_to_date, args=(open_with_osu.app_path(), lazer_reader.logs_dir), daemon=True
        ).start()
        if os.environ.pop(open_with_osu.OPENED_WITH_OSU, None):
            root.after(200, _return_focus)


root.after(0, _start)
root.after(16, _tick)
root.mainloop()