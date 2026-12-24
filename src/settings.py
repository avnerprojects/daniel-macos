"""Daniel's settings, kept in a small JSON file."""

import json
import os

PATH = "~/Library/Application Support/Daniel/settings.json"

DEFAULTS = {
    "hide_play": False,
    "hide_spectate": False,
    "hide_replay": False,
}


class Settings:
    def __init__(self, path=PATH):
        self.path = os.path.expanduser(path)
        self.values = dict(DEFAULTS)
        try:
            with open(self.path, encoding="utf-8") as f:
                saved = json.load(f)
            self.values.update({k: bool(saved[k]) for k in DEFAULTS if k in saved})
        except (OSError, ValueError, TypeError):
            pass

    def __getitem__(self, key):
        return self.values[key]

    def toggle(self, key):
        self.values[key] = not self.values[key]
        tmp = f"{self.path}.tmp"
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.values, f, indent=2)
            os.replace(tmp, self.path)
        except OSError as e:
            print(f"[Settings] Could not save: {e}")
