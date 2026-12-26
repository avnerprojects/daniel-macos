"""A keyboard shortcut that works while another app has the keyboard, on macOS."""

# osu! keeps the mouse to itself while it has focus (its high precision mouse), so clicking Daniel on top of
# it only clicks osu!. a system-wide shortcut still gets through, and Carbon's hot keys are the one way to
# have one without asking for accessibility access.

import ctypes
import sys

AVAILABLE = sys.platform == "darwin"

# Carbon's modifier flags
COMMAND = 0x0100
SHIFT = 0x0200
OPTION = 0x0800
CONTROL = 0x1000

# Tk's event.state flags on macOS
TK_MODIFIERS = ((0x4, CONTROL), (0x10, OPTION), (0x1, SHIFT), (0x8, COMMAND))
SYMBOLS = ((CONTROL, "⌃"), (OPTION, "⌥"), (SHIFT, "⇧"), (COMMAND, "⌘"))

# virtual key codes stand for places on the keyboard; these are the names on a US one.
KEY_NAMES = {
    0: "A", 1: "S", 2: "D", 3: "F", 4: "H", 5: "G", 6: "Z", 7: "X", 8: "C", 9: "V", 11: "B", 12: "Q", 13: "W",
    14: "E", 15: "R", 16: "Y", 17: "T", 18: "1", 19: "2", 20: "3", 21: "4", 22: "6", 23: "5", 24: "=", 25: "9",
    26: "7", 27: "-", 28: "8", 29: "0", 30: "]", 31: "O", 32: "U", 33: "[", 34: "I", 35: "P", 36: "Return",
    37: "L", 38: "J", 39: "'", 40: "K", 41: ";", 42: "\\", 43: ",", 44: "/", 45: "N", 46: "M", 47: ".",
    48: "Tab", 49: "Space", 50: "`", 123: "←", 124: "→", 125: "↓", 126: "↑",
}
FUNCTION_KEYS = {
    122: "F1", 120: "F2", 99: "F3", 118: "F4", 96: "F5", 97: "F6", 98: "F7", 100: "F8", 101: "F9", 109: "F10",
    103: "F11", 111: "F12", 105: "F13", 107: "F14", 113: "F15", 106: "F16", 64: "F17", 79: "F18", 80: "F19",
    90: "F20",
}

EVENT_CLASS_KEYBOARD = int.from_bytes(b"keyb", "big")
EVENT_HOT_KEY_PRESSED = 5


def from_event(keycode, state):
    """Get (key, modifiers) from a Tk key event, or None if it can't be a shortcut."""
    key = (keycode >> 24) & 0xFF
    modifiers = sum(carbon for tk, carbon in TK_MODIFIERS if state & tk)
    return (key, modifiers) if is_valid(key, modifiers) else None


def is_valid(key, modifiers):
    """A plain letter would be taken from every app, osu! included, so only function keys go without a modifier."""
    if key in FUNCTION_KEYS:
        return True
    return key in KEY_NAMES and bool(modifiers & (COMMAND | OPTION | CONTROL))


def describe(shortcut):
    if not shortcut:
        return "None"
    key, modifiers = shortcut
    return "".join(s for flag, s in SYMBOLS if modifiers & flag) + (KEY_NAMES.get(key) or FUNCTION_KEYS.get(key, "?"))


class _HotKeyID(ctypes.Structure):
    _fields_ = [("signature", ctypes.c_uint32), ("id", ctypes.c_uint32)]


class _EventType(ctypes.Structure):
    _fields_ = [("event_class", ctypes.c_uint32), ("kind", ctypes.c_uint32)]


class Shortcut:
    """Hold one system-wide shortcut. Call from the main thread only."""

    def __init__(self):
        self.current = None  # (key, modifiers) in effect
        self.failed = None  # one macOS refused, so it isn't tried over and over
        self._ref = ctypes.c_void_p()
        self._pressed = False

        carbon = ctypes.CDLL("/System/Library/Frameworks/Carbon.framework/Carbon")
        carbon.GetApplicationEventTarget.restype = ctypes.c_void_p
        carbon.RegisterEventHotKey.argtypes = (
            ctypes.c_uint32, ctypes.c_uint32, _HotKeyID, ctypes.c_void_p, ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_void_p),
        )
        carbon.UnregisterEventHotKey.argtypes = (ctypes.c_void_p,)
        handler = ctypes.CFUNCTYPE(ctypes.c_int32, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)
        carbon.InstallEventHandler.argtypes = (
            ctypes.c_void_p, handler, ctypes.c_ulong, ctypes.POINTER(_EventType), ctypes.c_void_p, ctypes.c_void_p,
        )
        self._carbon = carbon
        self._target = carbon.GetApplicationEventTarget()
        self._handler = handler(self._on_press)  # has to stay alive as long as it is installed
        kind = _EventType(EVENT_CLASS_KEYBOARD, EVENT_HOT_KEY_PRESSED)
        carbon.InstallEventHandler(self._target, self._handler, 1, ctypes.byref(kind), None, None)

    def _on_press(self, call, event, data):
        # this runs inside Tk's event loop, where calling Tk isn't safe. take() picks it up.
        self._pressed = True
        return 0

    def take(self):
        """Say whether the shortcut was pressed since the last call."""
        pressed, self._pressed = self._pressed, False
        return pressed

    def set(self, shortcut):
        """Put a shortcut in effect in place of the last one, or None for none."""
        if shortcut == self.current or (shortcut is not None and shortcut == self.failed):
            return
        if self.current is not None:
            self._carbon.UnregisterEventHotKey(self._ref)
            self.current = None
        self.failed = None
        self._pressed = False
        if shortcut is None:
            return
        self._ref = ctypes.c_void_p()
        status = self._carbon.RegisterEventHotKey(
            shortcut[0], shortcut[1], _HotKeyID(int.from_bytes(b"danl", "big"), 1), self._target, 0,
            ctypes.byref(self._ref),
        )
        if status == 0:
            self.current = shortcut
        else:
            self.failed = shortcut
            print(f"[Shortcut] macOS refused {describe(shortcut)} (error {status})")
