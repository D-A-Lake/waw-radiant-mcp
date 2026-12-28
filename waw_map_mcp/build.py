"""Runs the official tools and reads what they say: they report success even when a map is broken."""
import ctypes
import glob
import os
import re
import shutil
import subprocess
import threading
import time
import zipfile

from . import config, scripts
from .config import in_game
from .mapfile import MapError

QUIET = getattr(subprocess, "CREATE_NO_WINDOW", 0)
LOCK = threading.Lock()


def _log(project, step):
    folder = os.path.join(project.dir, "logs")
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, step + ".log")


def _tool(project, step, exe, args, cwd, timeout):
    path = in_game("bin", exe)
    if not os.path.exists(path):
        raise MapError("The mod tools are not installed: %s is missing." % path)
    began, log = time.time(), _log(project, step)
    with open(log, "wb") as f:
        p = subprocess.Popen([path] + args, cwd=cwd, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT, creationflags=QUIET)
        try:
            p.wait(timeout)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
            raise MapError("%s was not done after %d seconds and was stopped. Its output: %s" % (exe, timeout, log))
    with open(log, encoding="latin-1") as f:
        return f.read(), round(time.time() - began, 1), log


def _lines(text, pattern, most=8):
    seen = []
    for line in text.splitlines():
        if re.search(pattern, line, re.I) and line.strip() not in seen:
            seen.append(line.strip()[:220])
    return seen[:most]


def leak_points(name):
    """The line from an entity to the hole, as cod2map writes it."""
    path = in_game("map_source", name + ".lin")
    if not os.path.exists(path):
        return []
    pts = []
    with open(path, encoding="latin-1") as f:
        for line in f:
            v = re.findall(r"-?\d+(?:\.\d+)?", line)
            if len(v) >= 3:
                pts.append(tuple(float(x) for x in v[:3]))
    return pts


def _dev_game(project, step, extra, wanted, timeout=100):
    if config.games_open():
        raise MapError("Close %s first: it uses the same files." % ", ".join(config.games_open()))
    began, console = time.time(), in_game("main", "console.log")
    if os.path.exists(console):
        os.remove(console)
    args = ("allowdupe +set developer 1 +set logfile 2 +set thereisacow 1337 +set com_introplayed 1 +set r_fullscreen 0 +set r_mode 1280x720 +set fs_usedevdir 1 "
            "+set ui_autoContinue 1 +set sys_smp_allowed 0 +set useFastFile 0 +set com_hunkMegs 512 " + extra + " +devmap " + project.name).split()
    p = subprocess.Popen([in_game("sp_tool.exe")] + args, cwd=config.game(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        p.wait(timeout)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()
        raise MapError("sp_tool.exe was not done after %d seconds and was stopped." % timeout)
    text = ""
    if os.path.exists(console):
        with open(console, encoding="latin-1") as f:
            text = f.read()
        with open(_log(project, step), "w", encoding="latin-1") as f:
            f.write(text)
    if not re.search(wanted, text):
        raise MapError("%s did not finish. %s" % (step, " | ".join(_lines(text, r"error|couldn't|could not load map")) or "Log: " + _log(project, step)))
    return round(time.time() - began, 1), text


def pack(name, out):
    """The .iwd: weapons and pictures the map uses that the game's own archives lack."""
    stock = set()
    for f in glob.glob(in_game("main", "*.iwd")):
        with zipfile.ZipFile(f) as z:
            stock |= {n.lower() for n in z.namelist()}
    add = {}
    for zone in (name, name + "_patch"):
        path = in_game("zone_source", "english", "assetlist", zone + ".csv")
        if not os.path.exists(path):
            raise MapError("The linker wrote no list of its files: %s" % path)
        with open(path, encoding="latin-1") as f:
            for line in f:
                kind, _, asset = line.strip().partition(",")
                inner = {"weapon": "weapons/" + asset, "image": "images/" + asset + ".iwi"}.get(kind)
                if inner and inner.lower() not in stock and not asset.startswith(("$", ",")) and ".." not in asset:
                    source = in_game("raw", *inner.split("/"))
                    if os.path.exists(source):
                        add[inner] = source
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for inner in sorted(add):
            z.write(add[inner], inner)
    return len(add)


def real_path(path):
    """Where Windows really keeps a folder: an app from the Store gets a private copy of AppData."""
    k = ctypes.windll.kernel32
    k.CreateFileW.restype = ctypes.c_void_p
    h = k.CreateFileW(path, 0, 7, None, 3, 0x02000000, None)
    if h in (None, ctypes.c_void_p(-1).value):
        return path
    try:
        buf = ctypes.create_unicode_buffer(1024)
        k.GetFinalPathNameByHandleW(ctypes.c_void_p(h), buf, 1024, 0)
        return buf.value.removeprefix("\\\\?\\") or path
    finally:
        k.CloseHandle(ctypes.c_void_p(h))


def install(project):
    out = os.path.join(project.dir, "out")
    files = [project.name + ".ff", project.name + "_patch.ff", project.name + ".iwd"]
    for f in files:
        if not os.path.exists(os.path.join(out, f)):
            raise MapError("%s is not built yet (build_map)." % f)
    to = os.path.join(config.mods(), project.name)
    command = 'robocopy "%s" "%s" %s /NJH /NJS' % (out, to, " ".join(files))
    os.makedirs(to, exist_ok=True)
    for f in files:
        shutil.copyfile(os.path.join(out, f), os.path.join(to, f))
    real = real_path(to)
    if "\\packages\\" in real.lower():
        return {"installed": False, "why": "This program runs inside an app that has a private copy of AppData (%s); the game does not see it." % real,
                "do_this": "Run this in a normal terminal, then play_map: " + command}
    return {"installed": True, "folder": to}


def build(project, connect_paths=False, reflections=False, full_light=False, script_only=False):
    """All steps. Stops at the first that fails and says why."""
    if not LOCK.acquire(blocking=False):
        raise MapError("Another build is still running.")
    try:
        return _build(project, connect_paths, reflections, full_light, script_only)
    finally:
        LOCK.release()


def _build(project, connect_paths, reflections, full_light, script_only):
    name, steps = project.name, []
    m = project.load()
    missing = scripts.missing_patch_files()
    if missing:
        raise MapError("The tools lack %d script files the game needs, such as %s." % (len(missing), missing[0]))
    now = scripts.digest(m.text())
    if script_only and project.notes.get("built") != now:
        raise MapError("The map was changed since its geometry was last built, and script_only would leave those changes out. Build without script_only.")
    kept = scripts.write(project, m)
    result = {"map": name, "steps": steps}
    if kept:
        result["changed_by_hand_and_kept"] = kept

    def fail(step, why, log, **more):
        steps.append({"step": step, "ok": False})
        result.update(ok=False, failed=step, why=why, log=log, **more)
        return result

    bsp = in_game("raw", "maps", name)
    if not script_only:
        text, t, log = _tool(project, "cod2map", "cod2map.exe", ["-platform", "pc", "-loadFrom", project.files["map"], bsp], config.game(), 600)
        if "leaked" in text:
            pts = leak_points(name)
            return fail("cod2map", "The map is not closed (a leak). way_out is where the line starts outside and where it ends inside; the hole lies between, and check gives the place.", log, way_out=[pts[0], pts[-1]] if pts else [])
        bad = _lines(text, r"MatchToken|is missing|\berror\b|unexpected|exceeded|MAX_")
        if bad or "seconds elapsed" not in text:
            return fail("cod2map", bad or "It stopped early.", log)
        steps.append({"step": "geometry", "ok": True, "seconds": t})
        text, t, log = _tool(project, "cod2rad", "cod2rad.exe", ["-platform", "pc"] + ([] if full_light else ["-fast"]) + [bsp], config.game(), 3000 if full_light else 600)
        if "Entire light compile finished" not in text:
            return fail("cod2rad", _lines(text, r"\berror\b") or "It stopped early.", log)
        steps.append({"step": "light", "ok": True, "seconds": t})
        project.notes["paths"] = project.notes["reflections"] = False
        project.notes["built"] = now
        project.save_notes()
        if connect_paths:
            t, text = _dev_game(project, "paths", "+set g_connectpaths 2", r"Saving paths done")
            steps.append({"step": "paths", "ok": True, "seconds": t})
            project.notes["paths"] = True
        if reflections:
            t, text = _dev_game(project, "reflections", "+set r_reflectionProbeGenerateExit 1 +set r_reflectionProbeRegenerateAll 1 +set r_zFeather 1 "
                                "+set r_smp_backend_allowed 1 +set r_reflectionProbeGenerate 1", r"devmap|Server:")
            steps.append({"step": "reflections", "ok": True, "seconds": t})
            project.notes["reflections"] = True
        project.save_notes()
    elif not os.path.exists(project.files["bsp"]):
        raise MapError("The geometry was never built: leave script_only out.")
    out = os.path.join(project.dir, "out")
    os.makedirs(out, exist_ok=True)
    for zone in (name, name + "_patch"):
        text, t, log = _tool(project, "link_" + zone, "linker_pc.exe", ["-nopause", "-language", "english", zone], in_game("bin"), 900)
        bad = _lines(text, r"ERROR: Could not (find|open)(?!.*sound)|unrecoverable|failed loading")
        ff = in_game("zone", "english", zone + ".ff")
        if "save...done" not in text or not os.path.exists(ff):
            return fail("linker", bad or "It stopped early.", log)
        if bad:
            result.setdefault("linker_says", []).extend(bad)
        os.replace(ff, os.path.join(out, zone + ".ff")) if os.path.splitdrive(ff)[0].lower() == os.path.splitdrive(out)[0].lower() else shutil.move(ff, os.path.join(out, zone + ".ff"))
        steps.append({"step": "link " + zone, "ok": True, "seconds": t})
    steps.append({"step": "pack", "ok": True, "files": pack(name, os.path.join(out, name + ".iwd"))})
    result.update(ok=True, **install(project))
    todo = [t for k, t in (("paths", "connect_paths (zombies stand still without it)"), ("reflections", "reflections (metal and polished things glow red without it)")) if not project.notes.get(k)]
    if todo:
        result["next"] = "Not finished: build again with %s. This opens the tools' game window for a few seconds: ask the person first." % " and ".join(todo)
    return result
