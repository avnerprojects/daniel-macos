"""Follow osu!lazer on macOS through its own log and file store, without touching its memory."""

# macOS won't let another process read osu!'s memory (it is signed with the hardened runtime), and tosu
# has no macOS build. lazer does log every beatmap change and every gameplay clock start, stop and seek
# as they happen, which is enough for the map, the song time and pauses.
# mods are never logged. they come from the local feed lazer has for overlays and other tools, which is
# off unless osu! is started with OSU_WEBSOCKET_SERVER=1. without it the rate is set by hand in Daniel.

import ctypes
import json
import os
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import websocket

AVAILABLE = sys.platform == "darwin"

DEFAULT_DATA_DIR = "~/Library/Application Support/osu"
INDEX_CACHE = "~/Library/Caches/Daniel/lazer_index.json"
INDEX_VERSION = 1
SCAN_THREADS = 16

OSU_BUNDLE_ID = "sh.ppy.osu.lazer"
FEED_URL = f"ws://localhost:{os.environ.get('OSU_WEBSOCKET_SERVER_PORT', '49727')}/"
FEED_MESSAGE = "BeatmapStateWebSocketMessage"
FEED_RETRY_S = 1.0
# acronym -> (setting, default). the feed only sends settings that were changed from their default.
RATE_MODS = {
    "DT": ("speed_change", 1.5),
    "NC": ("speed_change", 1.5),
    "HT": ("speed_change", 0.75),
    "DC": ("speed_change", 0.75),
    # these change speed during the map, so take where they start, like osu! does.
    "WU": ("initial_rate", 1.0),
    "WD": ("initial_rate", 1.0),
    "AS": ("initial_rate", 1.0),
}

MIN_RATE = 0.5
MAX_RATE = 2.0

NEW_LOG_CHECK_S = 1.0
MISSING_RETRY_S = 2.0

LOG_LINE = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) \[\w+\]: (.*)$")
BEATMAP_PREFIX = "Game-wide working beatmap updated to "
CHANGED_PREFIX = "Invalidating working beatmap cache for "
NO_BEATMAP = "please select or load a beatmap! - no beatmap selected!"
CLOCK_PREFIX = "GameplayClockContainer "
# SoloPlayer, ReplayPlayer, MultiplayerPlayer... but not PlayerLoader.
PLAYER_ENTER = re.compile(r"\) entered [\w+]*Player#")
PLAYER_EXIT = re.compile(r"\) exit from [\w+]*Player#")
HOST_STOPPED = "Host execution state changed to Stopped"
# the screen now showing. spectating in multiplayer has a stack like this for each player inside the main one.
SCREEN = re.compile(r"OsuScreenStack#(\d+)\(depth:\d+\) (entered|resume to) ([^#\s]+)")

PLAY = "play"
SPECTATE = "spectate"
REPLAY = "replay"


# --- Locations ---

def data_dir():
    """Get lazer's data folder, following storage.ini if it was moved from the settings."""
    override = os.environ.get("DANIEL_OSU_DIR")
    if override:
        return os.path.expanduser(override)
    base = os.path.expanduser(DEFAULT_DATA_DIR)
    try:
        with open(os.path.join(base, "storage.ini"), encoding="utf-8", errors="replace") as f:
            for line in f:
                key, _, value = line.partition("=")
                if key.strip() == "FullPath" and value.strip():
                    return value.strip()
    except OSError:
        pass
    return base


def _latest_log(logs_dir):
    """Get the newest <unix time>.runtime.log; lazer starts one per launch."""
    best = None
    try:
        names = os.listdir(logs_dir)
    except OSError:
        return None
    for name in names:
        stamp, _, rest = name.partition(".")
        if rest == "runtime.log" and stamp.isdigit() and (best is None or int(stamp) > best[0]):
            best = (int(stamp), os.path.join(logs_dir, name))
    return best[1] if best else None


# --- Process ---

def _find_osu_pid():
    lib = ctypes.CDLL("/usr/lib/libproc.dylib")
    count = lib.proc_listallpids(None, 0)
    if count <= 0:
        return None
    pids = (ctypes.c_int * (count + 64))()
    count = lib.proc_listallpids(pids, ctypes.sizeof(pids))
    name = ctypes.create_string_buffer(64)
    for pid in pids[:max(count, 0)]:
        if pid > 0 and lib.proc_name(pid, name, len(name)) > 0 and name.value == b"osu!":
            return pid
    return None


def _pid_alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        pass
    return True


def open_osu():
    """Start osu!lazer with its local feed on, once it isn't running."""
    # `open` hands its environment to the app, so leave out what PyInstaller adds to Daniel's.
    keep = ("HOME", "USER", "LOGNAME", "PATH", "SHELL", "TMPDIR", "LANG")
    env = {k: os.environ[k] for k in keep if k in os.environ}
    for _ in range(20):  # it takes a moment to go after quitting
        if _find_osu_pid() is None:
            break
        time.sleep(0.25)
    else:
        print("[osu!] osu! is still running, quit it first.")
        return False
    print("[osu!] Opening osu! with its local feed on.")
    cmd = ["/usr/bin/open", "--env", "OSU_WEBSOCKET_SERVER=1", "-b", OSU_BUNDLE_ID]
    return subprocess.run(cmd, env=env, check=False).returncode == 0


def reopen_osu():
    """Bring osu! back when it is running with its window minimised or in another Space, like clicking it in the Dock."""
    subprocess.Popen(["/usr/bin/open", "-b", OSU_BUNDLE_ID])


# --- Mods ---

def rate_from_mods(mods):
    """Get the clock rate from the feed's list of mods."""
    rate = 1.0
    for mod in mods:
        if mod.get("acronym") in RATE_MODS:
            setting, default = RATE_MODS[mod["acronym"]]
            rate *= float((mod.get("settings") or {}).get(setting, default))
    return rate


class ModFeed:
    """Follow the mods from lazer's local feed for as long as osu! is running."""

    def __init__(self, reader):
        self.reader = reader
        self.connected = False

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while True:
            if self.reader.pid is not None:
                self._follow()
            time.sleep(FEED_RETRY_S)

    def _follow(self):
        try:
            ws = websocket.create_connection(FEED_URL, timeout=FEED_RETRY_S)
        except (OSError, websocket.WebSocketException):
            return
        try:
            ws.settimeout(None)
            self.connected = True
            print("[Mods] Connected to osu!'s local feed.")
            while True:
                msg = ws.recv()
                if not msg:
                    break
                self._handle(msg)
        except (OSError, websocket.WebSocketException):
            pass
        finally:
            self.connected = False
            ws.close()
            print("[Mods] Local feed closed.")

    def _handle(self, msg):
        try:
            d = json.loads(msg)
            if d.get("type") != FEED_MESSAGE:
                return
            rate = rate_from_mods(d["mods"])
        except (ValueError, KeyError, TypeError, AttributeError):
            return
        if round(rate, 2) != self.reader.rate:
            self.reader.set_rate(rate)
            print(f"[Mods] Rate is now {self.reader.rate:g}x")


# --- Beatmap index ---

def display_name(meta):
    """Build a beatmap's name the way lazer writes it in the log."""
    artist = meta.get("Artist") or "unknown artist"
    title = meta.get("Title") or "unknown title"
    creator = f" ({meta['Creator']})" if meta.get("Creator") else ""
    version = f" [{meta['Version']}]" if meta.get("Version") else ""
    return f"{artist} - {title}{creator}{version}".strip()


def _read_name(path):
    """Get the display name of a .osu file, or None if the file isn't one."""
    meta = {}
    inside = False
    try:
        with open(path, "rb") as f:
            if b"osu file format" not in f.read(64):
                return None
            f.seek(0)
            for raw in f:
                line = raw.decode("utf-8", errors="replace").strip()
                if line.startswith("["):
                    if inside:
                        break
                    inside = line == "[Metadata]"
                elif inside:
                    key, sep, value = line.partition(":")
                    if sep:
                        meta[key.strip()] = value.strip()
    except OSError:
        return None
    return display_name(meta)


class BeatmapIndex:
    """Map display names to files. lazer stores every file as files/a/ab/<sha256> with no extension."""

    def __init__(self, files_dir, cache_path=None):
        self.files_dir = files_dir
        self.cache_path = cache_path or os.path.expanduser(INDEX_CACHE)
        self._folders = {}  # "a/ab" -> [mtime_ns, {hash: name}]
        self._by_name = {}  # name -> ["a/ab/hash", ...]
        self._load_cache()

    def _load_cache(self):
        try:
            with open(self.cache_path, encoding="utf-8") as f:
                data = json.load(f)
            if data["version"] == INDEX_VERSION and data["files_dir"] == self.files_dir:
                self._folders = data["folders"]
        except (OSError, ValueError, KeyError, TypeError):
            self._folders = {}

    def _save_cache(self):
        data = {"version": INDEX_VERSION, "files_dir": self.files_dir, "folders": self._folders}
        tmp = f"{self.cache_path}.{os.getpid()}.tmp"
        try:
            os.makedirs(os.path.dirname(self.cache_path), exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f)
            os.replace(tmp, self.cache_path)
        except OSError as e:
            print(f"[Index] Could not save the cache: {e}")

    def _list_folders(self):
        """Get every "a/ab" folder and its mtime, or None if the store can't be listed."""
        found = {}
        try:
            for top in os.scandir(self.files_dir):
                if not top.is_dir():
                    continue
                for sub in os.scandir(top.path):
                    if sub.is_dir():
                        found[f"{top.name}/{sub.name}"] = sub.stat().st_mtime_ns
        except OSError:
            return None
        return found

    def _scan_folder(self, rel, mtime):
        known = self._folders.get(rel, [0, {}])[1]
        names = {}
        try:
            for entry in os.scandir(os.path.join(self.files_dir, rel)):
                # files are named by their hash, so a known one never changes.
                name = known.get(entry.name) or _read_name(entry.path)
                if name:
                    names[entry.name] = name
        except OSError:
            mtime = 0  # look again next time
        return rel, [mtime, names]

    def refresh(self):
        """Rescan only the folders that changed since last time."""
        current = self._list_folders()
        if current is None:
            return
        changed = [(r, m) for r, m in current.items() if self._folders.get(r, [None])[0] != m]
        removed = [r for r in self._folders if r not in current]
        for rel in removed:
            del self._folders[rel]
        if changed:
            with ThreadPoolExecutor(SCAN_THREADS) as pool:
                self._folders.update(pool.map(lambda c: self._scan_folder(*c), changed))
        if changed or removed:
            self._save_cache()
        elif self._by_name:
            return
        by_name = {}
        for rel, (_, names) in self._folders.items():
            for file_hash, name in names.items():
                by_name.setdefault(name, []).append(f"{rel}/{file_hash}")
        self._by_name = by_name

    def __len__(self):
        return len(self._by_name)

    def find(self, name):
        """Get (folder, file) of a beatmap. An edited map can leave its old file behind, so take the newest."""
        best = None
        for rel in self._by_name.get(name, ()):
            try:
                mtime = os.stat(os.path.join(self.files_dir, rel)).st_mtime_ns
            except OSError:
                continue
            if best is None or mtime > best[0]:
                best = (mtime, rel)
        return os.path.split(best[1]) if best else None


# --- Gameplay clock ---

class GameplayClock:
    """Rebuild the song time (ms) from the starts, stops and seeks lazer logs."""

    def __init__(self):
        self.rate = 1.0
        self.reset()

    def reset(self):
        self._pos = 0.0
        self._since = None  # when it last started or was moved, None while stopped

    def time_at(self, now):
        if self._since is None:
            return self._pos
        return self._pos + max(0.0, now - self._since) * 1000.0 * self.rate

    def _move(self, pos, now):
        self._pos = pos
        if self._since is not None:
            self._since = now

    def start(self, now):
        self._pos = self.time_at(now)
        self._since = now

    def stop(self, now):
        self._pos = self.time_at(now)
        self._since = None

    def seek(self, pos, now):
        self._move(pos, now)

    def set_rate(self, rate, now):
        self._move(self.time_at(now), now)
        self.rate = rate


# --- Reader ---

class LazerReader:
    """Find osu!lazer with attach(), then poll read(). Same interface as osu_memory.StableReader."""

    def __init__(self, root=None, index=None):
        self.root = root or data_dir()
        self.files_dir = os.path.join(self.root, "files")
        self.logs_dir = os.path.join(self.root, "logs")
        self.index = index or BeatmapIndex(self.files_dir)
        self.pid = None
        self.attached_at = 0.0
        self._lock = threading.Lock()  # the rate is set from other threads
        self._clock = GameplayClock()
        self._indexed = False
        self._open_log(None)

    # --- Rate ---

    @property
    def rate(self):
        return self._clock.rate

    def set_rate(self, rate):
        """Set the clock rate, within what lazer allows."""
        rate = round(max(MIN_RATE, min(rate, MAX_RATE)), 2)
        with self._lock:
            self._clock.set_rate(rate, time.monotonic())

    # --- Process ---

    def attach(self):
        if not AVAILABLE or not os.path.isdir(self.files_dir):
            return False
        # done before looking for osu!, so it is out of the way if Daniel is opened first.
        if not self._indexed:
            started = time.monotonic()
            self.index.refresh()
            self._indexed = True
            print(f"[osu!] Indexed {len(self.index)} beatmaps in {time.monotonic() - started:.1f}s")
        pid = _find_osu_pid()
        path = _latest_log(self.logs_dir) if pid else None
        if not path:
            return False
        self._open_log(path)
        self._poll_log()
        if self._stopped:  # still the last session's log: osu! hasn't started its new one yet
            self.detach()
            return False
        self.set_rate(1.0)  # osu! starts without mods
        self.attached_at = time.monotonic()
        self.pid = pid
        print(f"[osu!] Attached to osu!lazer (pid {pid}), log: {os.path.basename(path)}")
        return True

    def detach(self):
        self.pid = None
        self._open_log(None)

    # --- Log ---

    def _open_log(self, path):
        self._path = path
        self._offset = 0
        self._partial = b""
        self._stopped = False
        self._playing = False
        self._main_stack = None
        self.activity = None  # PLAY, SPECTATE or REPLAY during gameplay
        self._name = None
        self._file = None
        self._next_check = 0.0
        self._next_find = 0.0
        with self._lock:
            self._clock.reset()

    def _poll_log(self):
        """Handle whatever was logged since the last call."""
        try:
            if os.stat(self._path).st_size <= self._offset:
                return
            with open(self._path, "rb") as f:
                f.seek(self._offset)
                data = f.read()
        except OSError:
            return
        self._offset += len(data)
        *lines, self._partial = (self._partial + data).split(b"\n")
        now, wall = time.monotonic(), time.time()
        for raw in lines:
            self._handle_line(raw.decode("utf-8", errors="replace").rstrip("\r"), now, wall)

    @staticmethod
    def _event_time(stamp, now, wall):
        """Place a log line on the monotonic clock. The log only has whole seconds (UTC), so a line that
        could have been written just now is taken as now."""
        try:
            logged = datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            return now
        age = wall - logged
        return now if age < 1.1 else now - (age - 0.5)

    def _handle_line(self, line, now, wall):
        m = LOG_LINE.match(line)
        if not m:
            return
        stamp, msg = m.groups()

        screen = SCREEN.search(msg)
        if screen:
            self._handle_screen(*screen.groups())

        if msg.startswith(BEATMAP_PREFIX):
            name = msg[len(BEATMAP_PREFIX):].strip()
            if name != NO_BEATMAP:  # song select passes through this on the way to a real map
                self._name = name
                self._file = None
                self._next_find = 0.0
        elif msg.startswith(CHANGED_PREFIX):
            # logged when a map is saved in the editor, which gives it a new file under the same name.
            if msg[len(CHANGED_PREFIX):].strip() == self._name:
                self._file = None
                self._next_find = 0.0
        elif msg.startswith(CLOCK_PREFIX):
            if self._playing:
                self._handle_clock(msg[len(CLOCK_PREFIX):], self._event_time(stamp, now, wall))
        elif PLAYER_ENTER.search(msg) or PLAYER_EXIT.search(msg):
            self._playing = ") entered " in msg
            with self._lock:
                self._clock.reset()
        elif msg.startswith(HOST_STOPPED):
            self._stopped = True

    def _handle_screen(self, stack, action, name):
        """Follow what osu! is showing on its main stack of screens."""
        if self._main_stack is None:
            self._main_stack = stack  # the first one made
        if stack != self._main_stack or name.endswith("PlayerLoader"):
            return  # the loader is also passed through on a retry, so it changes nothing
        if name == "MultiSpectatorScreen":
            self.activity = SPECTATE
        elif action == "entered" and name.endswith("Player"):
            if "Spectator" in name:
                self.activity = SPECTATE
            elif "Replay" in name:
                self.activity = REPLAY
            else:
                self.activity = PLAY
        else:
            self.activity = None

    def _handle_clock(self, action, at):
        with self._lock:
            if action.startswith("seeking to "):
                try:
                    self._clock.seek(float(action[len("seeking to "):].replace(",", ".")), at)
                except ValueError:
                    pass
            elif action.startswith("started"):
                self._clock.start(at)
            elif action.startswith("stopped"):
                self._clock.stop(at)

    def _find_file(self, now):
        """Find the selected map's file; the refresh picks up new downloads and edits."""
        if self._name is None or self._file is not None or now < self._next_find:
            return
        first_try = self._next_find == 0.0
        self.index.refresh()
        self._file = self.index.find(self._name)
        self._next_find = time.monotonic() + MISSING_RETRY_S
        if self._file is None and first_try:
            print(f"[osu!] No file found for: {self._name}")

    # --- Snapshot ---

    def read(self):
        """Get the fields Daniel uses, shaped like tosu's v2 API, or None if osu! has gone."""
        if self.pid is None:
            return None
        self._poll_log()
        now = time.monotonic()
        if now >= self._next_check:
            self._next_check = now + NEW_LOG_CHECK_S
            # a newer log means osu! was restarted.
            if not _pid_alive(self.pid) or _latest_log(self.logs_dir) != self._path:
                self._stopped = True
        if self._stopped:
            self.detach()
            return None
        self._find_file(now)
        folder, file = self._file or (None, None)
        with self._lock:
            time_ms = int(self._clock.time_at(time.monotonic())) if self._playing else 0
            rate = self._clock.rate
        return {
            "folders": {"songs": self.files_dir, "beatmap": folder},
            "files": {"beatmap": file},
            "beatmap": {"time": {"live": time_ms}},
            "play": {"mods": {"rate": rate}},
        }
