"""Open Daniel whenever osu! is opened, on macOS."""

# this is a launch agent: a small file that has macOS run a command, here each time osu!lazer's logs folder
# changes, as lazer makes a new log whenever it starts. nothing keeps running in between.

import os
import plistlib
import subprocess
import sys
import time

LABEL = "io.github.avnerprojects.daniel-macos.open-with-osu"
PLIST = f"~/Library/LaunchAgents/{LABEL}.plist"
# set for a Daniel opened this way, so it can hand the keyboard back to osu!.
OPENED_WITH_OSU = "DANIEL_OPENED_WITH_OSU"

# osu!'s mod feed is only on if osu! starts with this variable, so it is set for apps opened from now on.
# a log made in the last minute means osu! has just started: this also runs for later changes in the folder,
# and Daniel shouldn't come back after being closed by hand. the first change can come just before that log,
# and macOS waits 10 seconds before it runs this again, so give the log a moment to show up.
SCRIPT = f"""launchctl setenv OSU_WEBSOCKET_SERVER 1
pgrep -x 'osu!' >/dev/null || exit 0
pgrep -x Daniel >/dev/null && exit 0
for _ in 1 2 3 4 5 6; do
  if [ -n "$(find "$2" -maxdepth 1 -name '*.runtime.log' -Bmin -2)" ]; then
    exec /usr/bin/open -g --env {OPENED_WITH_OSU}=1 "$1"
  fi
  sleep 0.5
done
"""


def app_path():
    """Get the path of Daniel.app, or None when not running from it."""
    if not getattr(sys, "frozen", False):
        return None
    app = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(sys.executable))))
    # macOS runs apps fresh from a download from a temporary place, which won't be there next time.
    return app if app.endswith(".app") and "/AppTranslocation/" not in app else None


def _load():
    try:
        with open(os.path.expanduser(PLIST), "rb") as f:
            return plistlib.load(f)
    except (OSError, plistlib.InvalidFileException, ValueError):
        return None


def _agent(app, logs_dir):
    agent = {
        "Label": LABEL,
        "ProgramArguments": ["/bin/sh", "-c", SCRIPT, "daniel", app, logs_dir],
        "RunAtLoad": True,
        "WatchPaths": [logs_dir],
        "LimitLoadToSessionType": "Aqua",
    }
    try:
        with open(os.path.join(app, "Contents", "Info.plist"), "rb") as f:
            # shows it as Daniel, not "sh", in System Settings > Login Items.
            agent["AssociatedBundleIdentifiers"] = [plistlib.load(f)["CFBundleIdentifier"]]
    except (OSError, plistlib.InvalidFileException, ValueError, KeyError):
        pass
    return agent


def _launchctl(*args):
    try:
        result = subprocess.run(["/bin/launchctl", *args], capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError) as e:
        return False, str(e)
    return result.returncode == 0, result.stderr.strip()


def is_on():
    return _load() is not None


def turn_on(app, logs_dir):
    path = os.path.expanduser(PLIST)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            plistlib.dump(_agent(app, logs_dir), f)
    except OSError as e:
        print(f"[Open with osu!] Could not write the launch agent: {e}")
        return False
    domain = f"gui/{os.getuid()}"
    _launchctl("bootout", f"{domain}/{LABEL}")
    for _ in range(10):  # the last one can take a moment to go
        ok, error = _launchctl("bootstrap", domain, path)
        if ok:
            print("[Open with osu!] On")
            return True
        time.sleep(0.2)
    print(f"[Open with osu!] macOS refused the launch agent: {error}")
    os.remove(path)
    return False


def turn_off():
    _launchctl("bootout", f"gui/{os.getuid()}/{LABEL}")
    _launchctl("unsetenv", "OSU_WEBSOCKET_SERVER")
    try:
        os.remove(os.path.expanduser(PLIST))
    except FileNotFoundError:
        pass
    except OSError as e:
        print(f"[Open with osu!] Could not remove the launch agent: {e}")
        return False
    print("[Open with osu!] Off")
    return True


def keep_up_to_date(app, logs_dir):
    """Point the launch agent at this Daniel.app if it was moved or updated since."""
    current = _load()
    if current is not None and app is not None and current != _agent(app, logs_dir):
        turn_on(app, logs_dir)
