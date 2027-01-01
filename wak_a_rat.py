"""
WAK-A-RAT HELPER  (Sam & Max Hit the Road, ScummVM on Windows)

Double-click to start. There is no setup: it knows where the holes are.

F8  = off / on            F6 = slower (safer)
F9  = quit                F7 = faster

It presses a number key ONLY when it sees a live rat in that hole, and
never faster than the anti-tilt delay.
"""

import ctypes
import io
import json
import queue
import sys
import threading
import time
import zipfile
import zlib
from pathlib import Path

WINDOWS = sys.platform == "win32"
if WINDOWS:
    # Use real screen pixels, even when Windows display scaling is on.
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except (AttributeError, OSError):
        ctypes.windll.user32.SetProcessDPIAware()

import mss
import numpy as np

HERE = Path(__file__).resolve().parent
SETTINGS_FILE = HERE / "wak_a_rat_settings.json"
RECORDING_FILE = HERE / "wak_a_rat_recording.zip"
TITLE = "Wak-A-Rat Helper"
FASTEST_ALLOWED = 0.25          # the delay can never go below this

# --- Where things are, on a picture 320 wide and 240 tall ---
# Hole 1 top-left, 2 top-right, 3 middle, 4 bottom-left, 5 bottom-right.
HOLES = [(104, 166), (195, 180), (126, 189), (58, 194), (147, 214)]
# Plain orange spots on the machine that rats and the mallet rarely cover.
MACHINE_SPOTS = [(28, 192), (88, 192), (88, 216), (108, 216),
                 (148, 228), (188, 204), (208, 192), (228, 180)]

# --- Timing, measured from a recording of the real game ---
LIFETIME = 1.25                 # a rat stays up this long
# A whack in a rat's first moment does not count.
DEFAULTS = {
    "min_delay": 0.55,          # anti-tilt: seconds between whacks (F6 / F7)
    "rat_ready": 0.28,          # wait this long after a rat appears
    "key_hold": 0.05,           # seconds the number key is held down
}
TOO_LATE = 1.10                 # older rats are already leaving
DEATH_TIME = 0.65               # a hit rat is gone by now; otherwise, retry
GONE_AFTER = 0.20               # not seen for this long = gone
MOST_TRIES = 3                  # whacks at one rat

LOG = []                        # goes into the recording


def log(text):
    line = f"{time.strftime('%H:%M:%S')}  {text}"
    LOG.append((time.perf_counter(), line))
    print(line, flush=True)


def beep(*notes):
    """Play notes without slowing down the main loop."""
    if WINDOWS:
        import winsound
        threading.Thread(
            target=lambda: [winsound.Beep(n, 130) for n in notes], daemon=True
        ).start()


# ---------------------------------------------------------------- settings

def load_settings():
    cfg = dict(DEFAULTS)
    try:
        saved = json.loads(SETTINGS_FILE.read_text())
        cfg.update({k: float(saved[k]) for k in DEFAULTS if k in saved})
    except (OSError, ValueError, TypeError):
        pass
    cfg["min_delay"] = max(FASTEST_ALLOWED, cfg["min_delay"])
    return cfg


def save_settings(cfg):
    SETTINGS_FILE.write_text(json.dumps(cfg, indent=2))


# ----------------------------------------------------------------- windows

def window_area(handle):
    """[x, y, w, h] of a window's picture area, without its title bar."""
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    rect, corner = wintypes.RECT(), wintypes.POINT(0, 0)
    user32.GetClientRect(wintypes.HWND(handle), ctypes.byref(rect))
    user32.ClientToScreen(wintypes.HWND(handle), ctypes.byref(corner))
    return [corner.x, corner.y, rect.right, rect.bottom]


def window_title(handle):
    from ctypes import wintypes
    text = ctypes.create_unicode_buffer(256)
    ctypes.windll.user32.GetWindowTextW(wintypes.HWND(handle), text, 256)
    return text.value


def front_window():
    """The id of the window in front."""
    if not WINDOWS:
        return 1
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.restype = wintypes.HWND
    return user32.GetForegroundWindow()


def open_windows():
    """(id, title, kind) for every window that is showing."""
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    found = []

    def add(handle, _extra):
        h = wintypes.HWND(handle)
        if user32.IsWindowVisible(h) and not user32.IsIconic(h):
            kind = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(h, kind, 256)
            found.append((handle, window_title(handle), kind.value))
        return True

    callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows(callback(add), 0)
    return found


def choose_game(windows):
    """Pick the game's own window, never ScummVM's black text window."""
    games = [(h, t.lower()) for h, t, kind in windows
             if kind == "SDL_app" and "status window" not in t.lower()]
    for words in (("sam", "max"), ("scummvm",)):
        for handle, title in games:
            if all(word in title for word in words):
                return handle
    return None


def find_game():
    """(id, area) of the game window, or (None, None)."""
    if not WINDOWS:
        return 1, None
    handle = choose_game(open_windows())
    if handle is None:                  # not ScummVM: trust the front window
        handle = front_window()
        title = window_title(handle) if handle else TITLE
        if TITLE in title or "Status Window" in title:
            return None, None
    return handle, window_area(handle)


# ------------------------------------------------------------------ seeing

class Eyes:
    """Looks at the game and says which holes have a rat in them."""

    def __init__(self):
        self.mss = (getattr(mss, "MSS", None) or mss.mss)()
        self.area = None

    def aim(self, window):
        """Point at the game: the largest 4:3 picture in its window."""
        if window is None:
            m = self.mss.monitors[1]
            window = [m["left"], m["top"], m["width"], m["height"]]
        if window == self.area:
            return
        self.area = list(window)
        x, y, w, h = window
        size = min(w / 320, h / 240)
        left, top = (w - 320 * size) / 2, (h - 240 * size) / 2
        # The pixels that make up the 320 x 240 picture, one from each square.
        self.columns = (left + (np.arange(320) + 0.5) * size).astype(int)
        self.rows = (top + (np.arange(240) + 0.5) * size).astype(int)
        self.grid = np.ix_(self.rows, self.columns)

    def look(self):
        """The game as a small 320 x 240 picture (blue, green, red)."""
        x, y, w, h = self.area
        shot = self.mss.grab({"left": x, "top": y, "width": w, "height": h})
        pixels = np.frombuffer(shot.bgra, np.uint8)
        return pixels.reshape(shot.height, shot.width, 4)[self.grid][:, :, :3]


def machine_showing(picture):
    """True if the orange rat machine is on the screen."""
    spots = np.array([picture[y, x] for x, y in MACHINE_SPOTS], int)
    orange = np.abs(spots - (65, 177, 255)).max(axis=1) < 40
    return orange.sum() >= 5


def look_in_holes(picture):
    """(rats, covered): for each hole, is a rat in it, is the mallet on it.

    Rats are tall, so a rat in front can hide the hole behind it. That is
    why this only looks at a small patch at the bottom left of each hole,
    where a rat's neck comes out and other rats do not reach.
    """
    rats, covered = [], []
    for x, y in HOLES:
        patch = picture[y + 1:y + 5, x - 7:x].astype(float)
        blue, green, red = patch[:, :, 0], patch[:, :, 1], patch[:, :, 2]
        brown = ((red >= 45) & (red <= 112)
                 & (green > 0.45 * red) & (green < 0.70 * red)
                 & (blue > 0.18 * red) & (blue < 0.45 * red))
        mallet = (red >= 130) & (green < 0.32 * red) & (blue < 0.20 * red)
        rats.append(bool(brown.mean() >= 0.5))
        covered.append(bool(mallet.mean() >= 0.5))
    return rats, covered


# ------------------------------------------------------- deciding to whack

class Rat:
    def __init__(self, now):
        self.born = self.seen = now
        self.whacked_at = None
        self.tries = 0


class Whacker:
    """Takes what is in each hole; says which hole to whack, or None."""

    def __init__(self, cfg, last_whack=-1e9):
        self.cfg = cfg
        self.last_whack = last_whack
        self.detected = self.whacks = self.skipped = 0
        self.rats = [None] * 5
        self.streak = [0] * 5

    def step(self, now, rats, covered):
        for i in range(5):
            self.update(i, now, rats[i], covered[i])
        if now - self.last_whack < self.cfg["min_delay"]:
            return None
        ready = [i for i in range(5) if rats[i] and self.can_whack(i, now)]
        if not ready:
            return None
        # New rats before second tries; then the one that came up first.
        i = min(ready, key=lambda hole: (self.rats[hole].tries > 0,
                                         self.rats[hole].born))
        rat = self.rats[i]
        rat.tries += 1
        rat.whacked_at = self.last_whack = now
        self.whacks += 1
        return i

    def update(self, i, now, here, covered):
        rat = self.rats[i]
        self.streak[i] = self.streak[i] + 1 if here else 0
        if rat is None:
            if self.streak[i] >= 2:             # seen twice: really there
                self.rats[i] = Rat(now)
                self.detected += 1
                log(f"RAT in hole {i + 1}")
        elif here or covered:                   # the mallet may hide it
            rat.seen = now
        elif now - rat.seen > GONE_AFTER:
            self.rats[i] = None
            if not rat.tries:
                self.skipped += 1
                wait = self.last_whack + self.cfg["min_delay"] - rat.born
                why = ("left during the anti-tilt wait" if wait > 0
                       else "left before its turn")
                log(f"   SKIPPED hole {i + 1}: rat {why}")

    def can_whack(self, i, now):
        rat = self.rats[i]
        if rat is None or rat.tries >= MOST_TRIES:
            return False
        if rat.whacked_at is not None and now - rat.whacked_at < DEATH_TIME:
            return False                        # it is busy being squashed
        age = now - rat.born
        # Too late to hit, unless it is still there long after it should have
        # left (then the game was paused, and its age means nothing).
        return (self.cfg["rat_ready"] <= age <= TOO_LATE
                or age > LIFETIME + 0.25)


# --------------------------------------------------------------- recording

class Recorder:
    """A small film of one round, with every detection and whack."""

    EVERY = 0.05                # seconds between pictures
    LONGEST = 4000              # pictures

    def __init__(self, helper):
        self.info = {"version": 4, "settings": dict(helper.cfg),
                     "window": helper.eyes.area, "shape": [240, 320, 3]}
        self.log_start = len(LOG)
        self.next = 0.0
        self.last = None
        self.times, self.films = [], []
        self.looks, self.whacks = [], []

    def add(self, now, picture, rats, covered):
        self.looks.append((now, *rats, *covered))
        if now < self.next or len(self.films) >= self.LONGEST:
            return
        self.next = now + self.EVERY
        # Only what changed since the last picture is kept, so files stay small.
        change = picture if self.last is None else picture ^ self.last
        self.last = picture
        self.times.append(now)
        self.films.append(zlib.compress(change.tobytes(), 1))

    def save(self):
        """Add this round to the recording file, newest rounds kept."""
        self.info["log"] = LOG[self.log_start:]
        data = io.BytesIO()
        np.savez(data, info=json.dumps(self.info), times=self.times,
                 sizes=[len(f) for f in self.films],
                 film=np.frombuffer(b"".join(self.films), np.uint8),
                 looks=np.array(self.looks, np.float64),
                 whacks=np.array(self.whacks, np.float64).reshape(-1, 2))
        rounds = [(time.strftime("round_%Y%m%d_%H%M%S.npz"), data.getvalue())]
        try:
            with zipfile.ZipFile(RECORDING_FILE) as old:
                rounds += [(n, old.read(n)) for n in sorted(old.namelist())[::-1]]
        except (OSError, zipfile.BadZipFile):
            pass
        keep, total = [], 0
        for name, content in rounds[:3]:
            total += len(content)
            if keep and total > 11_000_000:             # must fit in an email
                break
            keep.append((name, content))
        temporary = RECORDING_FILE.with_suffix(".tmp")
        with zipfile.ZipFile(temporary, "w") as new:
            for name, content in keep:
                new.writestr(name, content)
        temporary.replace(RECORDING_FILE)


# -------------------------------------------------------------- main program

class Helper:
    def __init__(self):
        from pynput import keyboard
        self.keyboard = keyboard
        self.keys = keyboard.Controller()
        self.cfg = load_settings()
        self.eyes = Eyes()
        self.whacker = Whacker(self.cfg)
        self.on = True                  # waiting for, or playing, a round
        self.running = False            # a round is being played right now
        self.note = None                # the last "waiting" message shown
        self.recorder = None
        self.commands = queue.Queue()
        self.held, self.last_press = set(), {}

    # Hotkeys. Holding a key down, or a shaky double tap, counts as one press.
    def on_press(self, key):
        name = getattr(key, "name", None)
        if name not in ("f6", "f7", "f8", "f9") or name in self.held:
            return
        self.held.add(name)
        now = time.perf_counter()
        gap = 0.25 if name in ("f6", "f7") else 0.7
        if now - self.last_press.get(name, -1e9) >= gap:
            self.last_press[name] = now
            self.commands.put(name)

    def on_release(self, key):
        self.held.discard(getattr(key, "name", None))

    def press_number(self, hole):
        # Real key codes, held briefly: old games miss instant taps.
        key = (self.keyboard.KeyCode.from_vk(0x31 + hole) if WINDOWS
               else self.keyboard.KeyCode.from_char(str(hole + 1)))
        self.keys.press(key)
        try:
            time.sleep(self.cfg["key_hold"])
        finally:
            self.keys.release(key)

    def waiting(self, text):
        """Say what we are waiting for, but only once."""
        if text != self.note:
            self.note = text
            log(text)
        time.sleep(0.03)

    def game_picture(self):
        """The game's picture, or None if it is not the front window."""
        handle, window = find_game()
        if handle is None or front_window() != handle:
            return None
        if window and min(window[2:]) < 240:
            return None
        self.eyes.aim(window)
        return self.eyes.look()

    def try_start(self):
        """Start as soon as the rat machine is showing."""
        picture = self.game_picture()
        if picture is None:
            return self.waiting("WAITING: click on the game.")
        if not machine_showing(picture):
            return self.waiting("WAITING for the rat machine to show.")
        self.whacker = Whacker(self.cfg, self.whacker.last_whack)
        self.recorder = Recorder(self)
        self.running = True
        self.paused = False
        self.note = self.lost_since = None
        self.began = time.perf_counter()
        log("ROUND STARTED. Watching for rats.")
        beep(700, 1000)

    def watch_once(self):
        picture = self.game_picture()
        if picture is None:             # never type into another program
            if not self.paused:
                log("PAUSED: the game is not the front window. Click on it.")
                self.paused = True
            time.sleep(0.03)
            return
        if self.paused:
            self.paused = False
            self.whacker.rats = [None] * 5
            log("The game is back. Watching again.")

        now = time.perf_counter()
        if not machine_showing(picture):
            self.lost_since = self.lost_since or now
            if now - self.lost_since > 1.0:
                self.end_round("ROUND OVER.")
            return
        self.lost_since = None
        rats, covered = look_in_holes(picture)
        self.recorder.add(now, picture, rats, covered)
        hole = self.whacker.step(now, rats, covered)
        if hole is not None:
            self.recorder.whacks.append((now, hole + 1))
            self.press_number(hole)
            log(f"   WHACK hole {hole + 1}   (whack number {self.whacker.whacks})")
        time.sleep(0.002)

    def end_round(self, why):
        self.running = False
        w = self.whacker
        log(f"{why}  Rats seen: {w.detected}   Whacks: {w.whacks}   "
            f"Skipped: {w.skipped}")
        # Very short bits of a round are not worth keeping.
        if time.perf_counter() - self.began > 10 and self.recorder.films:
            try:
                self.recorder.save()
                log(f"RECORDING SAVED: {RECORDING_FILE.name}")
            except OSError as error:
                log(f"The recording could not be saved: {error}")
        self.recorder = None
        beep(1000, 500)

    def switch(self):
        if self.running:
            self.end_round("STOPPED.")
        self.on = not self.on
        self.note = None
        log("The helper is ON." if self.on else "The helper is OFF.")
        beep(*((700, 1000) if self.on else (500,)))

    def change_delay(self, amount):
        delay = max(FASTEST_ALLOWED, round(self.cfg["min_delay"] + amount, 2))
        self.cfg["min_delay"] = delay
        save_settings(self.cfg)
        log(f"Anti-tilt delay is now {delay:.2f} seconds (saved)")

    def command(self, name):
        """Returns False when it is time to quit."""
        if name == "f9":
            if self.running:
                self.end_round("STOPPED.")
            return False
        if name == "f8":
            self.switch()
        elif name == "f6":
            self.change_delay(+0.05)
        elif name == "f7":
            self.change_delay(-0.05)
        return True

    def run(self):
        listener = self.keyboard.Listener(on_press=self.on_press,
                                          on_release=self.on_release)
        listener.start()
        print("\n  The helper is ON. No setup needed.\n\n"
              "  Click on the game and play the rat game.\n"
              "  It whacks by itself, every round.\n\n"
              "  F8 off/on   F6 slower   F7 faster   F9 quit\n"
              f"  Anti-tilt delay: {self.cfg['min_delay']:.2f} seconds\n",
              flush=True)
        try:
            while True:
                try:
                    # Wait for a key when off; only check for one when on.
                    name = (self.commands.get_nowait() if self.on
                            else self.commands.get(timeout=0.2))
                except queue.Empty:
                    name = None
                if name and not self.command(name):
                    break
                if self.running:
                    self.watch_once()
                elif self.on:
                    self.try_start()
        except KeyboardInterrupt:
            pass
        finally:
            listener.stop()
        log("Goodbye.")


if __name__ == "__main__":
    if WINDOWS:
        ctypes.windll.kernel32.SetConsoleTitleW(TITLE)
        ctypes.windll.winmm.timeBeginPeriod(1)      # accurate short waits
        # Stop an accidental click in the black window from freezing it.
        from ctypes import wintypes
        console = wintypes.HANDLE(ctypes.windll.kernel32.GetStdHandle(-10))
        mode = wintypes.DWORD()
        if ctypes.windll.kernel32.GetConsoleMode(console, ctypes.byref(mode)):
            ctypes.windll.kernel32.SetConsoleMode(
                console, (mode.value & ~0x40) | 0x80)
    print("=" * 60 + "\n  WAK-A-RAT HELPER   (VERSION 4)\n" + "=" * 60)
    Helper().run()
