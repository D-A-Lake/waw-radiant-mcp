"""Sounds and scripts the mod tools lack, taken from the packed files of the person's own copy of the game.

They are copied into raw for the linker. A file that exists is never replaced, and what was added is listed,
so that it can be taken away again. These are the game's own files: they must not be passed on."""
import json
import os
import re
import zlib

from . import config
from .config import in_game
from .mapfile import MapError

SOURCES = ("nazi_zombie_factory", "nazi_zombie_sumpf", "nazi_zombie_asylum", "nazi_zombie_prototype",
           "localized_nazi_zombie_factory", "localized_nazi_zombie_sumpf", "localized_nazi_zombie_asylum", "common")
NAME = re.compile(rb"^[A-Za-z0-9_\-\\/ !.&'()#+]+\.wav$", re.I)


def unpack(path):
    with open(path, "rb") as f:
        data = f.read()
    if data[:8] != b"IWffu100":
        raise MapError("%s is not a packed file of this game." % path)
    return zlib.decompressobj().decompress(data[12:])


def find(raw):
    """Name and content of every sound: four bytes of length, the name, a zero, then the file itself."""
    at = raw.find(b"RIFF")
    while at >= 0:
        begin = raw.rfind(b"\0", max(0, at - 260), at - 1) + 1
        name, size = raw[begin:at - 1], int.from_bytes(raw[at + 4:at + 8], "little") + 8
        if raw[at - 1:at] == b"\0" and NAME.match(name) and int.from_bytes(raw[begin - 4:begin], "little") == size:
            yield name.decode("latin-1").replace("\\", "/"), raw[at:at + size]
            at = raw.find(b"RIFF", at + size)
        else:
            at = raw.find(b"RIFF", at + 4)


SCRIPT = re.compile(rb"\xff{4}(.{4})\xff{4}([A-Za-z0-9_\-/\\]+\.(?:gsc|csc|shock))\0", re.S)
SCRIPT_SOURCES = ("nazi_zombie_factory_patch", "nazi_zombie_factory", "nazi_zombie_sumpf_patch", "nazi_zombie_sumpf")  # the newest first
ALWAYS = ("common", "patch", "code_post_gfx")  # the game loads these with every map


def find_scripts(raw):
    for m in SCRIPT.finditer(raw):
        size = int.from_bytes(m[1], "little")
        body = raw[m.end():m.end() + size]
        if len(body) == size and b"\0" not in body and raw[m.end() + size:m.end() + size + 1] == b"\0":
            yield m[2].decode("latin-1").replace("\\", "/").lower(), body


def copy_scripts(wanted):
    """Scripts and screen effects that later zombies maps bring along and the tools lack; not the levels' own, nor what is always loaded
    (unless wanted: then the newer one must come with the map)."""
    def packed(names):
        for n in names:
            path = in_game("zone", "english", n + ".ff")
            if os.path.exists(path):
                yield from find_scripts(unpack(path))
    skip = {n for n, _ in packed(ALWAYS)} - set(wanted)
    new = []
    for name, body in packed(SCRIPT_SOURCES):
        path = in_game("raw", *name.split("/"))
        if name in skip or "nazi_zombie_" in name or ".." in name or os.path.exists(path):
            continue
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "xb") as f:
            f.write(body)
        new.append(name)
    return new


def listing():
    return os.path.join(config.work(), "files-added.json")


def added():
    if not os.path.exists(listing()):
        return []
    with open(listing(), encoding="utf-8") as f:
        return json.load(f)


def copy(wanted=()):
    root = in_game("raw", "sound")
    if not os.path.isdir(root):
        raise MapError("The mod tools are not installed: there is no %s." % root)
    have = {os.path.relpath(os.path.join(d, f), root).replace("\\", "/").lower() for d, _, fs in os.walk(root) for f in fs}
    new, used, size = [], [], 0
    before = added()
    try:
        for source in SOURCES:
            path = in_game("zone", "english", source + ".ff")
            if not os.path.exists(path):
                continue
            used.append(source)
            for name, data in find(unpack(path)):
                name = name.strip("/")
                parts = name.split("/")
                if name.lower() in have or any(p in ("", ".", "..") or p != p.strip(" .") for p in parts):
                    continue
                to = os.path.join(root, *parts)
                os.makedirs(os.path.dirname(to), exist_ok=True)
                with open(to, "xb") as f:  # x: never replaces a file
                    f.write(data)
                have.add(name.lower())
                new.append("sound/" + name)
                size += len(data)
        count = len(new)
        new += copy_scripts(wanted)
    finally:
        os.makedirs(config.work(), exist_ok=True)
        with open(listing(), "w", encoding="utf-8") as f:
            json.dump(before + new, f, indent=0)
    return {"sounds_added": count, "scripts_added": new[count:], "megabytes": round(size / 2 ** 20, 1), "from": used, "folder": in_game("raw"), "list_of_added": listing(),
            "note": "Taken from this copy of the game, for maps made on this computer. Do not pass the files on."}


def remove():
    """Takes away exactly what copy() added."""
    root, gone = in_game("raw"), 0
    for name in added():
        path = os.path.join(root, *name.split("/"))
        if os.path.exists(path):
            os.remove(path)
            gone += 1
    if os.path.exists(listing()):
        os.remove(listing())
    return {"removed": gone}
