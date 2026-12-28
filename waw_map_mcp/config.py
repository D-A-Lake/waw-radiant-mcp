"""Where the game, its tools and our own notes are. Nothing here writes into the game folder."""
import json
import os
import re
import shutil
import subprocess
import time

from .mapfile import MapError, MapFile

DEFAULT_GAME = r"C:\Program Files (x86)\Steam\steamapps\common\Call of Duty World at War"
NAME = re.compile(r"^nazi_zombie_[a-z0-9_]{1,24}$")
KEEP = 60  # steps that can be undone, per map


def game():
    return os.environ.get("WAW_GAME") or DEFAULT_GAME


def work():
    return os.environ.get("WAW_MAP_WORK") or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "work")


def mods():
    return os.environ.get("WAW_MODS") or os.path.join(os.environ.get("LOCALAPPDATA", ""), "Activision", "CoDWaW", "mods")


def in_game(*parts):
    return os.path.join(game(), *parts)


def program():
    """The game itself. The split-screen mod renames it and puts its own starter in its place."""
    return next((n for n in ("CoDWaW_game.exe", "CoDWaW.exe") if os.path.exists(in_game(n))), "CoDWaW.exe")


def files_of(name):
    """Every file of a map inside the game folder, by what it is."""
    return {
        "map": in_game("map_source", name + ".map"),
        "gsc": in_game("raw", "maps", name + ".gsc"),
        "csc": in_game("raw", "clientscripts", name + ".csc"),
        "zone": in_game("zone_source", name + ".csv"),
        "patch": in_game("zone_source", name + "_patch.csv"),
        "str": in_game("raw", "english", "localizedstrings", name + ".str"),
        "bsp": in_game("raw", "maps", name + ".d3dbsp"),
        "ff": in_game("zone", "english", name + ".ff"),
        "patch_ff": in_game("zone", "english", name + "_patch.ff"),
    }


def check_name(name):
    if not NAME.match(name or ""):
        raise MapError('A map name starts with "nazi_zombie_" and goes on with small letters, digits or _ (24 at most): the game loads its zombies files by that name.')
    if name.endswith("_patch"):
        raise MapError('A map name cannot end with "_patch": that name is taken by the second file of a map.')
    return name


class Project:
    """One map: the .map file in map_source, and our notes about it (rooms, options, earlier versions)."""

    def __init__(self, name):
        self.name = check_name(name)
        self.dir = os.path.join(work(), "maps", name)
        self.notes_path = os.path.join(self.dir, "notes.json")
        self.files = files_of(name)
        self.notes = {}
        if os.path.exists(self.notes_path):
            with open(self.notes_path, encoding="utf-8") as f:
                self.notes = json.load(f)

    @classmethod
    def open(cls, name):
        p = cls(name)
        if not p.notes:
            raise MapError("%s was not made here, so it is left alone. Maps made here: %s. new_map makes one." % (name, ", ".join(cls.all()) or "none"))
        if not os.path.exists(p.files["map"]):
            raise MapError("The file of %s is gone: %s. undo brings the last version back." % (name, p.files["map"]))
        return p

    @staticmethod
    def all():
        folder = os.path.join(work(), "maps")
        return sorted(n for n in os.listdir(folder) if os.path.exists(os.path.join(folder, n, "notes.json"))) if os.path.isdir(folder) else []

    @classmethod
    def create(cls, name):
        p = cls(name)
        if p.notes:
            raise MapError("%s exists already. Choose another name, or go on with that one." % name)
        there = [f for f in p.files.values() if os.path.exists(f)] + [d for d in (os.path.join(mods(), name),) if os.path.exists(d)]
        if there:
            raise MapError("%s belongs to somebody else: %s is there already and is not overwritten. Choose another name." % (name, there[0]))
        for need in ("map_source", os.path.join("raw", "maps"), "zone_source"):
            if not os.path.isdir(in_game(need)):
                raise MapError("The mod tools are not installed: there is no %s." % in_game(need))
        p.notes = {"rooms": {}, "doors": {}, "options": {}, "written": {}, "step": 0}
        return p

    def load(self):
        return MapFile.load(self.files["map"])

    def save_notes(self):
        os.makedirs(self.dir, exist_ok=True)
        tmp = self.notes_path + ".new"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.notes, f, indent=1)
        os.replace(tmp, self.notes_path)

    def save(self, mapfile, what):
        """Keeps the version before, then writes the new one."""
        text = mapfile.text()
        MapFile.parse(text)  # never write what we could not read again
        history = os.path.join(self.dir, "history")
        os.makedirs(history, exist_ok=True)
        step = self.notes["step"]
        if os.path.exists(self.files["map"]):
            shutil.copyfile(self.files["map"], os.path.join(history, "%05d.map" % step))
            with open(os.path.join(history, "%05d.json" % step), "w", encoding="utf-8") as f:
                json.dump({"before": what, "time": time.strftime("%Y-%m-%d %H:%M:%S"), "notes": self._old_notes()}, f)
        for old in sorted(os.listdir(history))[:-2 * KEEP]:
            os.remove(os.path.join(history, old))
        self.notes["step"] = step + 1
        tmp = self.files["map"] + ".new"
        with open(tmp, "w", encoding="latin-1", newline="") as f:
            f.write(text)
        os.replace(tmp, self.files["map"])
        self.save_notes()

    def _old_notes(self):
        if not os.path.exists(self.notes_path):
            return self.notes
        with open(self.notes_path, encoding="utf-8") as f:
            return json.load(f)

    def undo(self):
        history = os.path.join(self.dir, "history")
        steps = sorted(f[:-5] for f in os.listdir(history) if f.endswith(".json")) if os.path.isdir(history) else []
        if not steps:
            raise MapError("There is nothing to undo.")
        with open(os.path.join(history, steps[-1] + ".json"), encoding="utf-8") as f:
            kept = json.load(f)
        shutil.copyfile(os.path.join(history, steps[-1] + ".map"), self.files["map"])
        stay = {k: self.notes[k] for k in ("written", "built", "paths", "reflections") if k in self.notes}  # about files, not about the map
        self.notes = {**kept["notes"], **stay}
        self.save_notes()
        for end in (".json", ".map"):
            os.remove(os.path.join(history, steps[-1] + end))
        return kept["before"], len(steps) - 1


def games_open():
    """Names of running games and tools that use the same files."""
    if os.name != "nt":
        return []
    r = subprocess.run(["tasklist", "/fo", "csv", "/nh"], capture_output=True, text=True, errors="replace", stdin=subprocess.DEVNULL,
                       creationflags=subprocess.CREATE_NO_WINDOW)
    return sorted({l.split('","')[0].strip('"') for l in r.stdout.splitlines() if re.match(r'"(CoDWaW|sp_tool|mp_tool)', l, re.I)})
