"""Starts a map in a window, looks at it, reads the game's log, and closes the game again."""
import base64
import ctypes
import json
import math
import os
import re
import subprocess
import threading
import time
from ctypes import wintypes

from . import config
from .config import in_game
from .mapfile import MapError
from .render import Picture

SIZE = (1280, 720)


def _user32():
    u = ctypes.WinDLL("user32", use_last_error=True)
    u.GetDC.restype = u.GetWindowDC.restype = ctypes.c_void_p
    u.GetDC.argtypes = [ctypes.c_void_p]
    u.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    for f in (u.PostMessageW,):
        f.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
    return u


def windows(pid):
    u, found = _user32(), []
    kind = ctypes.WINFUNCTYPE(wintypes.BOOL, ctypes.c_void_p, ctypes.c_void_p)

    def each(h, _):
        p = wintypes.DWORD()
        u.GetWindowThreadProcessId(ctypes.c_void_p(h), ctypes.byref(p))
        if p.value == pid and u.IsWindowVisible(ctypes.c_void_p(h)):
            t, c = ctypes.create_unicode_buffer(200), ctypes.create_unicode_buffer(80)
            u.GetWindowTextW(ctypes.c_void_p(h), t, 200)
            u.GetClassNameW(ctypes.c_void_p(h), c, 80)
            found.append((h, t.value, c.value))
        return True
    u.EnumWindows(kind(each), None)
    return found


def screenshot(pid):
    """What the game's window shows, half as large; None when it is not to be seen."""
    u, g = _user32(), ctypes.WinDLL("gdi32")
    for f in ("CreateCompatibleDC", "CreateCompatibleBitmap", "SelectObject"):
        getattr(g, f).restype = ctypes.c_void_p
    main = [h for h, _, c in windows(pid) if c != "#32770"]
    if not main:
        return None
    u.SetProcessDPIAware()
    r = wintypes.RECT()
    u.GetClientRect(ctypes.c_void_p(main[0]), ctypes.byref(r))
    w, h = r.right, r.bottom
    if w < 64 or h < 64:
        return None
    screen = u.GetDC(None)
    pair = []
    for size in ((w, h), (w // 2, h // 2)):  # the window alone, never what lies over it; then half as large
        dc = g.CreateCompatibleDC(ctypes.c_void_p(screen))
        bmp = g.CreateCompatibleBitmap(ctypes.c_void_p(screen), *size)
        pair.append((dc, bmp, g.SelectObject(ctypes.c_void_p(dc), ctypes.c_void_p(bmp))))
    u.PrintWindow(ctypes.c_void_p(main[0]), ctypes.c_void_p(pair[0][0]), 3)
    g.SetStretchBltMode(ctypes.c_void_p(pair[1][0]), 4)
    g.StretchBlt(ctypes.c_void_p(pair[1][0]), 0, 0, w // 2, h // 2, ctypes.c_void_p(pair[0][0]), 0, 0, w, h, 0x00CC0020)
    for dc, bmp, old in pair:
        g.SelectObject(ctypes.c_void_p(dc), ctypes.c_void_p(old))
    head = (ctypes.c_uint32 * 10)(40, w // 2, (-(h // 2)) & 0xFFFFFFFF, 1 | 32 << 16)
    data = ctypes.create_string_buffer((w // 2) * (h // 2) * 4)
    g.GetDIBits(ctypes.c_void_p(pair[1][0]), ctypes.c_void_p(pair[1][1]), 0, h // 2, data, head, 0)
    for dc, bmp, _ in pair:
        g.DeleteObject(ctypes.c_void_p(bmp))
        g.DeleteDC(ctypes.c_void_p(dc))
    u.ReleaseDC(None, ctypes.c_void_p(screen))
    pic = Picture(w // 2, h // 2, (0, 0, 0))
    if not any(data.raw[::97]):
        return None  # the game was not done drawing
    pic.d[0::3], pic.d[1::3], pic.d[2::3] = data.raw[2::4], data.raw[1::4], data.raw[0::4]
    return pic.png()


def _kept_file():
    return os.path.join(config.work(), "player-settings.json")


def put_back_left():
    """If an earlier run was cut off, the player's settings are still waiting here."""
    if not os.path.exists(_kept_file()) or config.games_open():
        return False
    with open(_kept_file(), encoding="utf-8") as f:
        kept = {p: base64.b64decode(d) for p, d in json.load(f).items()}
    _put_back(kept)
    return True


def _profiles():
    """The game writes the window's size into the player's settings: keep them, on disk too in case we are stopped."""
    root = os.path.join(os.path.dirname(config.mods()), "players")
    kept = {}
    for folder, _, files in os.walk(root):
        if "config.cfg" in files and "\\mods\\" not in folder.lower() + "\\":
            path = os.path.join(folder, "config.cfg")
            with open(path, "rb") as f:
                kept[path] = f.read()
    os.makedirs(config.work(), exist_ok=True)
    with open(_kept_file(), "w", encoding="utf-8") as f:
        json.dump({p: base64.b64encode(d).decode() for p, d in kept.items()}, f)
    return kept


def _put_back(kept):
    for path, data in kept.items():
        for _ in range(10):
            try:
                with open(path, "rb") as f:
                    if f.read() == data:
                        break
                with open(path, "wb") as f:
                    f.write(data)
                break
            except OSError:
                time.sleep(0.5)
        else:
            return  # still in use: the copy on disk stays for the next time
    if os.path.exists(_kept_file()):
        os.remove(_kept_file())


def close(p):
    u = _user32()
    for h, _, c in windows(p.pid):
        if c != "#32770":
            u.PostMessageW(h, 0x0010, None, None)
    try:
        p.wait(8)
        return "closed"
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()
        return "ended by force"


def problems(text):
    lines, out = text.splitlines(), []
    for i, line in enumerate(lines):
        if re.search(r"script (compile|runtime) error", line, re.I):
            out.append("\n".join(x[:200] for x in lines[max(0, i - 1):i + 9]))
    for pattern in (r"weapon file", r"Could not find script", r"Could not load rawfile", r"couldn't load|can't find map", r"find path to goal", r"unknown function"):
        hits = [l.strip()[:200] for l in lines if re.search(pattern, l, re.I)]
        if hits:
            out.append("%d x %s" % (len(hits), hits[0]))
    return out[:12]


def angles(view):
    """Feet, and where to look: what the script wants."""
    d = [b - a for a, b in zip(view["stand"], view["look_at"])]
    d[2] -= 60  # from the eyes
    return [round(x) for x in view["stand"]] + [round(-math.degrees(math.atan2(d[2], math.hypot(d[0], d[1])))) , round(math.degrees(math.atan2(d[1], d[0])))]


def use_key(kept):
    for data in kept.values():
        m = re.search(rb'^bind (\S) "\+(?:activate|usereload)"', data, re.M)
        if m:
            return m[1].decode("latin-1").upper()
    return "F"


def press(pid, key, seconds=0.6):
    """Sends a key to the game's window alone, wherever the person is typing."""
    u = _user32()
    for h, _, c in windows(pid):
        if c != "#32770":
            scan = u.MapVirtualKeyW(ord(key), 0) << 16 | 1
            u.PostMessageW(h, 0x0100, ord(key), scan)
            time.sleep(seconds)
            u.PostMessageW(h, 0x0101, ord(key), scan | 0xC0000000)
            return


def play(project, seconds=45, shots=3, leave_open=False, views=None):
    if config.games_open():
        raise MapError("%s is running already. Close it first." % ", ".join(config.games_open()))
    put_back_left()
    folder = os.path.join(config.mods(), project.name)
    if not os.path.exists(os.path.join(folder, project.name + "_patch.ff")):
        raise MapError("The map is not installed in %s (build_map does that)." % folder)
    console = in_game("mods", project.name, "console.log")
    if os.path.exists(console):
        os.remove(console)
    kept = _profiles()
    env = dict(os.environ, SteamAppId="10090", SteamGameId="10090")
    args = ("+set fs_game mods/%s +set r_fullscreen 0 +set r_mode %dx%d +set com_maxfps 60 +set com_introPlayed 1 +set developer 1 +set logfile 2 +devmap %s"
            % (project.name, *SIZE, project.name)).split()
    views = [] if leave_open else views or []
    if views:
        args = ["+set", "wmm_at", "0", "+set", "wmm_views", str(len(views))] + [a for i, v in enumerate(views) for a in ("+set", "wmm_view_%d" % i, ",".join(map(str, angles(v))))] + args
        seconds = 45 + 5 * len(views)
    p = subprocess.Popen([in_game(config.program())] + args, cwd=config.game(), env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def read():
        if not os.path.exists(console):
            return ""
        with open(console, encoding="latin-1") as f:
            return f.read()

    if leave_open:
        def later():
            p.wait()
            _put_back(kept)
        threading.Thread(target=later, daemon=False).start()
        return {"started": True, "note": "The game stays open. The player's settings are put back when it closes."}, []
    pictures, began = [], time.time()
    times = [seconds * (i + 1) / shots - 1 for i in range(shots)]
    ended = "closed"
    try:
        while time.time() - began < seconds and p.poll() is None:
            time.sleep(0.5)
            for h, title, _ in windows(p.pid):
                if title == "Run In Safe Mode?":
                    _user32().PostMessageW(h, 0x0111, 7, None)  # No: Yes would change the player's settings
            if views:
                now = read()
                if re.search(r"dvar set wmm_at %d\b" % (len(pictures) + 1), now) and len(pictures) < len(views):
                    if views[len(pictures)].get("use"):
                        time.sleep(0.4)
                        press(p.pid, use_key(kept))
                        time.sleep(1.3)
                    else:
                        time.sleep(0.8)
                    for _ in range(4):
                        shot = screenshot(p.pid)
                        if shot:
                            break
                    pictures.append(shot)
                if len(pictures) == len(views):
                    break
            elif times and time.time() - began >= times[0]:
                times.pop(0)
                shot = screenshot(p.pid)
                if shot:
                    pictures.append(shot)
            if re.search(r"script (compile|runtime) error", read(), re.I):
                time.sleep(1)
                break
        ended = close(p) if p.poll() is None else "the game ended by itself (code %s)" % p.returncode
    finally:
        if p.poll() is None:
            close(p)
        _put_back(kept)
    text = read()
    with open(os.path.join(project.dir, "logs", "play.log"), "w", encoding="latin-1", errors="replace") as f:
        f.write(text)
    pictures = [x for x in pictures if x]
    return {"seconds": round(time.time() - began), "ended": ended, "problems": [x for x in problems(text) if not (views and "path to goal" in x)], "log": os.path.join(project.dir, "logs", "play.log"), "log_lines": len(text.splitlines())}, pictures
