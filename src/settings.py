"""Daniel's settings, kept in a small JSON file."""

import json
import os

import shortcut

PATH = "~/Library/Application Support/Daniel/settings.json"

DEFAULTS = {
    "hide_play": False,
    "hide_spectate": False,
    "hide_replay": False,
    "hide_away": True,
    "shortcut": (2, shortcut.CONTROL | shortcut.OPTION),  # control-option-D; None for no shortcut
}


def _read_shortcut(value):
    if value is None:
        return None
    key, modifiers = (int(v) for v in value)
    return (key, modifiers) if shortcut.is_valid(key, modifiers) else DEFAULTS["shortcut"]


class Settings:
    def __init__(self, path=PATH):
        self.path = os.path.expanduser(path)
        self.values = dict(DEFAULTS)
        try:
            with open(self.path, encoding="utf-8") as f:
                saved = json.load(f)
            for key in DEFAULTS:
                if key in saved:
                    self.values[key] = _read_shortcut(saved[key]) if key == "shortcut" else bool(saved[key])
        except (OSError, ValueError, TypeError):
            pass

    def __getitem__(self, key):
        return self.values[key]

    def __setitem__(self, key, value):
        self.values[key] = value
        tmp = f"{self.path}.tmp"
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.values, f, indent=2)
            os.replace(tmp, self.path)
        except OSError as e:
            print(f"[Settings] Could not save: {e}")
