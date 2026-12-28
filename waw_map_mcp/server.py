"""The MCP server: JSON-RPC, one message a line, over standard input and output. No library needed."""
import base64
import json
import os
import re
import sys
import traceback

from . import __version__, build, checks, config, geometry as geo, kit, play, render, scripts, sounds
from .config import Project, in_game
from .mapfile import Entity, MapError

VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
TOOLS = {}
INSTRUCTIONS = """Makes Call of Duty: World at War zombies maps with the official mod tools.
Order that works: status; copy_game_files once if status counts none; new_map; add_room for every room (leave 16 units between two rooms, they then share one wall); add_doorway between rooms, with a cost to make it a door to buy; add_window (builds the yard outside with its zombies); set_start; add_mystery_box, add_perk, add_wall_weapon, add_power_switch; light_room and add_path_nodes for every room; check_map; render_map to look at it; build_map; play_map.
Units: a player is 72 high and 32 wide, a doorway 96 x 112, a comfortable room 600 to 1200 wide and 200 to 260 high. +x is east, +y north, z up. Offsets count from the middle of a wall, positive to the north or east.
Every change can be taken back with undo. The .map file can also be opened in Radiant; save there before going on here.
To let the person play a finished map, use play_map with leave_open.
build_map with connect_paths or reflections, and play_map, open a game window on the person's screen: ask them first."""

NUM, STR, BOOL, INT = {"type": "number"}, {"type": "string"}, {"type": "boolean"}, {"type": "integer"}
POINT = {"type": "array", "items": NUM, "minItems": 3, "maxItems": 3}
SIDE = {"type": "string", "enum": ["n", "e", "s", "w"], "description": "Wall of the room: n is +y, e is +x"}
MAP = {"type": "string", "description": "Name of the map, nazi_zombie_..."}
OFFSET = {"type": "number", "description": "Units from the middle of the wall, positive to the north or east"}


def described(kind, text):
    return dict(kind, description=text)


def tool(text, props, required=(), reads=False, opens=False):
    def add(f):
        TOOLS[f.__name__] = (f, {
            "name": f.__name__, "description": text,
            "inputSchema": {"type": "object", "properties": props, "required": list(required), "additionalProperties": False},
            "annotations": {"readOnlyHint": reads, "destructiveHint": False, "openWorldHint": opens},
        })
        return f
    return add


def image(png):
    return {"type": "image", "data": base64.b64encode(png).decode(), "mimeType": "image/png"}


def change(name, what, f):
    """Loads a map, changes it and keeps the version before. When f raises, nothing is written."""
    p = Project.open(name)
    m = p.load()
    r = f(p, m)
    p.save(m, what)
    return {"done": what, **(r or {})}


# ---- looking around ----
@tool("Whether the game, the mod tools and this program fit together, and which maps there are.", {}, reads=True)
def status():
    play.put_back_left()
    tools = {n: os.path.exists(in_game(*n.split("/"))) for n in ("bin/cod2map.exe", "bin/cod2rad.exe", "bin/linker_pc.exe", "sp_tool.exe", "bin/CoDWaWRadiant.exe", "zone_source/nazi_zombie_factory_patch.csv", config.program())}
    missing = scripts.missing_patch_files() if os.path.exists(in_game("zone_source", "nazi_zombie_factory_patch.csv")) else ["raw"]
    real = build.real_path(config.mods()) if os.name == "nt" and os.path.isdir(config.mods()) else config.mods()
    to_do = []
    if not os.path.exists(in_game(config.program())):
        to_do.append("The game is not in %s. Set WAW_GAME to its folder where this server is registered." % config.game())
    elif not all(tools.values()):
        to_do.append("The mod tools are not (all) in the game's folder. The person installs them: README.md, Setting it up, step 2.")
    elif missing:
        to_do.append("Run copy_game_files once.")
    return {"to_do": to_do, "version": __version__, "game": config.game(), "tools": tools, "missing_scripts": missing[:10], "game_files_copied": len(sounds.added()), "maps": Project.all(),
            "mods_folder": config.mods(), "mods_folder_is_private_copy": "\\packages\\" in real.lower(), "running": config.games_open(), "ready": all(tools.values()) and not missing}


@tool("Materials, models, prefabs, weapons for walls, or all weapons the tools have, by a part of the name.",
      {"kind": {"type": "string", "enum": ["material", "model", "prefab", "wall_weapon", "weapon"]}, "search": described(STR, "Part of the name; several words must all occur"),
       "limit": INT}, ["kind"], reads=True)
def find_assets(kind, search="", limit=80):
    words = search.lower().split()
    if kind == "wall_weapon":
        names = list(kit.wall_weapons())
    elif kind == "prefab":
        root = in_game("map_source")
        names = [os.path.relpath(os.path.join(d, f), root).replace("\\", "/") for d, _, fs in os.walk(os.path.join(root, "_prefabs")) for f in fs if f.endswith(".map")]
    else:
        folder = in_game("raw", *{"material": ("materials",), "model": ("xmodel",), "weapon": ("weapons", "sp")}[kind])
        names = os.listdir(folder) if os.path.isdir(folder) else []
    hits = sorted(n for n in names if all(w in n.lower() for w in words))
    return {"found": len(hits), "names": hits[:max(1, min(limit, 400))]}


@tool("Rooms, doors, options and a count of everything in a map.", {"map": MAP}, ["map"], reads=True)
def map_overview(map):
    p = Project.open(map)
    m = p.load()
    count = {}
    for e in m.entities:
        key = e.get("model").rsplit("/", 1)[-1] if e.classname == "misc_prefab" else e.classname
        count[key] = count.get(key, 0) + 1
    return {"file": p.files["map"], "rooms": p.notes["rooms"], "doors": p.notes["doors"], "options": p.notes["options"], "world_brushes": len(m.world.brushes),
            "entities": count, "paths_connected": bool(p.notes.get("paths")), "changes": p.notes["step"]}


@tool("Entities with their numbers and keys. Numbers change when something is added or deleted.",
      {"map": MAP, "search": described(STR, "Only entities with this text in a key or value"), "limit": INT}, ["map"], reads=True)
def list_entities(map, search="", limit=60):
    m, s, out = Project.open(map).load(), search.lower(), []
    for i, e in enumerate(m.entities):
        if not s or any(s in k.lower() or s in v.lower() for k, v in e.pairs):
            row = {"entity": i, **dict(e.pairs)}
            if e.brushes:
                bbs = [geo.bounds(b) for b in e.brushes[:200] if not b.is_patch]
                row["brushes"] = len(e.brushes)
                if any(bbs) and i:
                    bbs = [b for b in bbs if b]
                    row["extent"] = [[round(min(b[0][k] for b in bbs), 1) for k in range(3)], [round(max(b[1][k] for b in bbs), 1) for k in range(3)]]
            out.append(row)
    return {"found": len(out), "entities": out[:max(1, min(limit, 300))]}


@tool("A picture of the map: a plan from above, or a cut from the side. Grey is solid, orange a door or trigger, blue a room under the sky.",
      {"map": MAP, "view": {"type": "string", "enum": ["top", "side", "front"]}, "at": described(NUM, "Height of the cut (top), or its y (side) or x (front)"),
       "size": INT, "mark": {"type": "array", "items": POINT, "description": "Points to mark with a cross"}}, ["map"], reads=True)
def render_map(map, view="top", at=None, size=1000, mark=None):
    p = Project.open(map)
    png, where = render.draw(p.load(), p.notes, view, at, max(300, min(size, 1600)), mark)
    return [image(png), {"type": "text", "text": "Cut at %s = %d" % ({"top": "z", "side": "y", "front": "x"}[view], where)}]


@tool("Finds what would not work: holes, spawners without a way, missing materials, points that lead nowhere. Fast; the compiler has the last word.", {"map": MAP}, ["map"], reads=True)
def check_map(map):
    p = Project.open(map)
    found = checks.check(p, p.load())
    return {"result": checks.summary(found), "found": found}


# ---- making ----
@tool("Begins a map. With starter it has one room with a start, a window, a mystery box, lights and path nodes, and can be built at once.",
      {"map": MAP, "starter": BOOL}, ["map"])
def new_map(map, starter=False):
    p = Project.create(map)
    m = kit.blank()
    if starter:
        n = p.notes
        kit.add_room(m, n, "start", (-384, -320, 0), (384, 320, 224))
        kit.add_window(m, n, "start", "w")
        kit.set_start(m, n, "start", 180, (160, 0))
        kit.add_box(m, n, "start", "s", 120)
        kit.light_room(m, n, "start")
        kit.fill_nodes(m, n, "start")
    p.save(m, "new map")
    return {"map": map, "file": p.files["map"], "rooms": list(p.notes["rooms"])}


@tool("A room: the inside from mins to maxs; floor, ceiling and walls 16 thick are built around it. Rooms next to each other leave 16 units between their insides and share that wall.",
      {"map": MAP, "name": STR, "mins": described(POINT, "Lowest corner inside; its z is the floor"), "maxs": described(POINT, "Highest corner inside"),
       "wall": described(STR, "Material (find_assets)"), "floor": STR, "ceiling": STR, "sky": described(BOOL, "Open to the sky instead of a ceiling")}, ["map", "name", "mins", "maxs"])
def add_room(map, name, mins, maxs, wall=kit.WALLS, floor=kit.FLOOR, ceiling=kit.CEILING, sky=False):
    if not re.fullmatch(r"[A-Za-z0-9_]{1,24}", name):
        raise MapError("Names of rooms have letters, digits and _ only.")
    return change(map, "room " + name, lambda p, m: kit.add_room(m, p.notes, name, mins, maxs, wall, floor, ceiling, sky))


@tool("An opening between two neighbouring rooms, with path nodes. With a cost it is closed by a door that players buy.",
      {"map": MAP, "a": STR, "b": STR, "width": NUM, "height": NUM, "offset": OFFSET, "cost": {"type": "integer", "enum": list(kit.COSTS)},
       "name": described(STR, "Name of the door, used by spawners behind it"), "material": STR}, ["map", "a", "b"])
def add_doorway(map, a, b, width=96, height=112, offset=0, cost=None, name=None, material="makin_door_wood2"):
    return change(map, "doorway %s to %s" % (a, b), lambda p, m: {"door": kit.add_doorway(m, p.notes, a, b, width, height, offset, cost, name, material)})


@tool("A boarded window zombies break through. Builds a yard outside it with spawners, or uses a room that is there. In a room behind a door name that door: its zombies then come only once it is bought.",
      {"map": MAP, "room": STR, "side": SIDE, "offset": OFFSET, "outside": described(STR, "Existing room outside the window"), "depth": NUM, "width": NUM,
       "spawners": INT, "door": described(STR, "Door that lets these zombies come")}, ["map", "room", "side"])
def add_window(map, room, side, offset=0, outside=None, depth=320, width=384, spawners=2, door=None):
    if not 0 <= spawners <= 8:
        raise MapError("0 to 8 spawners at a window.")
    return change(map, "window in " + room, lambda p, m: {"outside": kit.add_window(m, p.notes, room, side, offset, outside, depth, width, spawners, door)})


@tool("Where the four players start and come back, and the camera at the end.", {"map": MAP, "room": STR, "yaw": described(NUM, "Where they look: 0 east, 90 north"),
      "offset": {"type": "array", "items": NUM, "minItems": 2, "maxItems": 2, "description": "x, y from the middle of the room"}}, ["map", "room"])
def set_start(map, room, yaw=0, offset=(0, 0)):
    return change(map, "start in " + room, lambda p, m: kit.set_start(m, p.notes, room, yaw, offset))


@tool("The mystery box at a wall. One per map.", {"map": MAP, "room": STR, "side": SIDE, "offset": OFFSET}, ["map", "room", "side"])
def add_mystery_box(map, room, side, offset=0):
    return change(map, "mystery box in " + room, lambda p, m: kit.add_box(m, p.notes, room, side, offset) and None)


@tool("A perk machine or the Pack-a-Punch at a wall. They need power: on from the start unless there is a power switch.",
      {"map": MAP, "perk": {"type": "string", "enum": list(kit.PERKS)}, "room": STR, "side": SIDE, "offset": OFFSET}, ["map", "perk", "room", "side"])
def add_perk(map, perk, room, side, offset=0):
    return change(map, "%s in %s" % (perk, room), lambda p, m: kit.add_perk(m, p.notes, perk, room, side, offset) and None)


@tool("A gun to buy from a wall: any weapon of find_assets weapon, also one the person made (its file in raw/weapons/sp, its converted models in raw). With weapon and place alone, a gun of find_assets wall_weapon is the game's own, with the game's price. Ammo is sold there too, and the prompt is written for it.",
      {"map": MAP, "weapon": STR, "room": STR, "side": SIDE, "offset": OFFSET, "height": NUM, "cost": described(INT, "Points, a multiple of 10. Needed for guns the game has no price for"),
       "ammo_cost": described(INT, "Half the cost if left out"), "title": described(STR, "Name in the prompt; the weapon's own if left out"),
       "outline": described(STR, "Usually left out: guns the game has a chalk outline for get that, all others one drawn from their model. draw: always draw it from the model; own: the game's; gun: no chalk, the gun itself hangs there; or a chalk material: mtl_anygun_chalk is a question mark")},
      ["map", "weapon", "room", "side"])
def add_wall_weapon(map, weapon, room, side, offset=0, height=52, cost=None, ammo_cost=None, title=None, outline=None):
    return change(map, "%s in %s" % (weapon, room), lambda p, m: kit.add_wall_weapon(m, p.notes, weapon, room, side, offset, height, cost, ammo_cost, title, outline))


@tool("A switch at a wall that turns on the power for the perk machines.", {"map": MAP, "room": STR, "side": SIDE, "offset": OFFSET}, ["map", "room", "side"])
def add_power_switch(map, room, side, offset=0):
    return change(map, "power switch in " + room, lambda p, m: kit.add_power(m, p.notes, room, side, offset))


@tool("Lamps spread evenly under the ceiling of a room.", {"map": MAP, "room": STR, "intensity": described(NUM, "Brightness, not watts: 1.5 is normal, 0.5 gloomy, 3 very bright"), "color": described(POINT, "Red, green, blue, 0 to 1")}, ["map", "room"])
def light_room(map, room, intensity=1.5, color=(1, 0.93, 0.8)):
    return change(map, "lights in " + room, lambda p, m: {"lights": kit.light_room(m, p.notes, room, intensity, color)})


@tool("Path nodes on the floors of a room, so that zombies can walk there. Call it again after building obstacles; nodes that would stand in something are left out.",
      {"map": MAP, "room": described(STR, "Leave it out for all rooms"), "every": NUM}, ["map"])
def add_path_nodes(map, room=None, every=128):
    if not 48 <= every <= 240:
        raise MapError("48 to 240 units between nodes.")

    def f(p, m):
        grid = geo.Grid(m)
        in_the_way = [e for e in m.find(classname="node_pathnode") if e.origin and grid.is_solid((e.origin[0], e.origin[1], e.origin[2] + 24))]
        m.entities = [e for e in m.entities if not any(e is x for x in in_the_way)]
        return {"added": {r: kit.fill_nodes(m, p.notes, r, every, grid) for r in ([room] if room else p.notes["rooms"])}, "removed": len(in_the_way)}
    return change(map, "path nodes", f)


@tool("A solid block: a pillar, a step, a crate, a floor above. Material clip makes an invisible wall for players.",
      {"map": MAP, "mins": POINT, "maxs": POINT, "material": STR}, ["map", "mins", "maxs"])
def add_box(map, mins, maxs, material=kit.WALLS):
    kit.check_material(material)
    return change(map, "block", lambda p, m: m.world.brushes.append(geo.box(mins, maxs, material)))


@tool("Cuts a box out of all solid world brushes: an opening, a hole in a floor. May open the map to the outside; check_map tells.",
      {"map": MAP, "mins": POINT, "maxs": POINT, "material": described(STR, "For the new surfaces")}, ["map", "mins", "maxs"])
def cut_box(map, mins, maxs, material=None):
    if material:
        kit.check_material(material)
    return change(map, "cut", lambda p, m: {"brushes_cut": kit.cut_box(m, mins, maxs, material)})


@tool("Any other entity: a model (misc_model), a prefab (misc_prefab), a light, a script_struct. brush gives it a box, as triggers need.",
      {"map": MAP, "keys": {"type": "object", "additionalProperties": {"type": ["string", "number"]}, "description": 'Such as {"classname": "misc_model", "model": "...", "origin": "0 0 0"}'},
       "brush": {"type": "object", "properties": {"mins": POINT, "maxs": POINT, "material": STR}, "required": ["mins", "maxs"]}}, ["map", "keys"])
def add_entity(map, keys, brush=None):
    if not keys.get("classname") or keys["classname"] == "worldspawn":
        raise MapError("An entity needs a classname, other than worldspawn.")
    if keys["classname"] == "misc_prefab":
        kit.check_prefab(str(keys.get("model", "")))
    if brush:
        kit.check_material(brush.get("material", "trigger"))

    def f(p, m):
        e = Entity([], [geo.box(brush["mins"], brush["maxs"], brush.get("material", "trigger"))] if brush else [])
        for k, v in keys.items():
            e.set(k, v)
        m.entities.append(e)
        return {"entity": len(m.entities) - 1}
    return change(map, "entity " + str(keys["classname"]), f)


@tool("Changes keys of an entity; an empty text removes a key. Entity 0 is the world: sky, sun and ambient light.",
      {"map": MAP, "entity": INT, "keys": {"type": "object", "additionalProperties": {"type": ["string", "number"]}}}, ["map", "entity", "keys"])
def set_entity(map, entity, keys):
    def f(p, m):
        e = _entity(m, entity)
        for k, v in keys.items():
            if k == "classname" and (entity == 0 or v == "worldspawn"):
                raise MapError("The world stays the world.")
            e.set(k, v) if v != "" else e.unset(k)
        return {"now": dict(e.pairs)}
    return change(map, "keys of entity %d" % entity, f)


@tool("Deletes entities by number (list_entities). Several in one call, as the numbers change afterwards.", {"map": MAP, "entities": {"type": "array", "items": INT}}, ["map", "entities"])
def delete_entities(map, entities):
    def f(p, m):
        gone = [_entity(m, i) for i in sorted(set(entities))]
        if any(e.classname == "worldspawn" for e in gone):
            raise MapError("The world cannot be deleted.")
        m.entities = [e for e in m.entities if not any(e is x for x in gone)]
        return {"deleted": [e.classname for e in gone]}
    return change(map, "delete %d entities" % len(set(entities)), f)


def _entity(m, i):
    if not 0 <= i < len(m.entities):
        raise MapError("There is no entity %d; the last is %d." % (i, len(m.entities) - 1))
    return m.entities[i]


@tool("What the map's scripts use: weapons in the mystery box, power-ups, further lines for the zone file.",
      {"map": MAP, "box_weapons": {"type": "array", "items": STR}, "powerups": {"type": "array", "items": {"type": "string", "enum": scripts.POWERUPS + ["carpenter"]}},
       "zone_extra": {"type": "array", "items": STR, "description": "Such as xmodel,name or fx,path"}}, ["map"])
def set_options(map, box_weapons=None, powerups=None, zone_extra=None):
    bad = [w for w in box_weapons or [] if not scripts.weapon_exists(w)]
    if bad:
        raise MapError("No such weapons: %s (find_assets weapon)." % ", ".join(bad))
    if any("\n" in x or not re.match(r"^[a-z_]+,", x) for x in zone_extra or []):
        raise MapError("A line of the zone file looks like xmodel,name.")

    def f(p, m):
        for k, v in (("box_weapons", box_weapons), ("powerups", powerups), ("zone_extra", zone_extra)):
            if v is not None:
                p.notes["options"][k] = v
        return {"options": p.notes["options"]}
    return change(map, "options", f)


@tool("Takes back the last change of a map.", {"map": MAP}, ["map"])
def undo(map):
    p = Project(map)
    if not p.notes:
        Project.open(map)
    what, left = p.undo()
    return {"taken_back": what, "more": left}


# ---- building and playing ----
@tool("Copies the sounds (boards, footsteps, machines) and scripts the mod tools lack out of the person's own copy of the game into raw, once for all maps. Nothing is replaced. remove takes away exactly what was added.",
      {"remove": BOOL})
def copy_game_files(remove=False):
    return sounds.remove() if remove else sounds.copy(scripts.patch_files())


@tool("Compiles the map with the official tools and installs it, 10 to 20 seconds for a small one. connect_paths and reflections are both needed after every change of the geometry before the map is played: without the first zombies stand still, without the second metal glows red. They open the tools' game window for some seconds: ask the person first.",
      {"map": MAP, "connect_paths": BOOL, "reflections": BOOL, "full_light": described(BOOL, "Better light, much slower"), "script_only": described(BOOL, "Only scripts changed: links again")}, ["map"], opens=True)
def build_map(map, connect_paths=False, reflections=False, full_light=False, script_only=False):
    p = Project.open(map)
    found = checks.check(p, p.load())
    r = build.build(p, connect_paths, reflections, full_light, script_only)
    if found:
        r["check"] = found[:15]
    return r


@tool("Starts the installed map in a window of 1280 x 720, takes pictures, reads the game's log for script errors and closes the game. It opens on the person's screen: only with their agreement. leave_open: for them to play; nothing is closed then. views: places to stand and look from, one picture each; with use, the use key is pressed there, to buy a door or turn on the power (the player then has points, cannot die and is ignored by zombies).",
      {"map": MAP, "person_agreed": described(BOOL, "The person said yes to opening the game"), "seconds": INT, "pictures": INT, "leave_open": BOOL,
       "views": {"type": "array", "maxItems": 16, "items": {"type": "object", "properties": {"stand": described(POINT, "Where the feet are"), "look_at": POINT, "use": BOOL}, "required": ["stand", "look_at"]}}}, ["map", "person_agreed"], opens=True)
def play_map(map, person_agreed, seconds=45, pictures=3, leave_open=False, views=None):
    if person_agreed is not True:
        raise MapError("Ask the person first: this opens the game on their screen.")
    r, shots = play.play(Project.open(map), max(15, min(seconds, 240)), max(1, min(pictures, 6)), leave_open, views)
    return [{"type": "text", "text": json.dumps(r, indent=1)}] + [image(s) for s in shots]


# ---- protocol ----
def check_args(schema, args):
    props = schema["properties"]
    for k in args:
        if k not in props:
            raise MapError("%s is not known here. Known: %s" % (k, ", ".join(props) or "nothing"))
    for k in schema["required"]:
        if k not in args:
            raise MapError("%s is missing." % k)
    for k, v in args.items():
        _type(k, v, props[k])


def _type(k, v, s):
    t = s.get("type")
    number = isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and abs(v) < 1e9
    ok = {"number": number, "integer": number and v == int(v), "string": isinstance(v, str), "boolean": isinstance(v, bool), "array": isinstance(v, (list, tuple)),
          "object": isinstance(v, dict)}.get(t, True) if isinstance(t, str) else True
    if not ok:
        raise MapError("%s must be of type %s." % (k, t))
    if "enum" in s and v not in s["enum"]:
        raise MapError("%s must be one of: %s" % (k, ", ".join(map(str, s["enum"]))))
    if t == "array":
        if len(v) < s.get("minItems", 0) or len(v) > s.get("maxItems", 10000):
            raise MapError("%s needs %s values." % (k, s.get("minItems")))
        for x in v:
            _type(k, x, s.get("items", {}))
    if t == "object":
        for need in s.get("required", ()):
            if need not in v:
                raise MapError("%s needs %s." % (k, need))
        for name, x in v.items():
            if name in s.get("properties", {}):
                _type("%s.%s" % (k, name), x, s["properties"][name])


def call(name, args):
    if name not in TOOLS:
        raise MapError("There is no tool %s." % name)
    f, about = TOOLS[name]
    args = {k: v for k, v in (args or {}).items() if v is not None}
    check_args(about["inputSchema"], args)
    r = f(**args)
    return r if isinstance(r, list) else [{"type": "text", "text": json.dumps(r, indent=1)}]


def answer(message):
    method, params = message.get("method"), message.get("params") or {}
    if method == "initialize":
        asked = params.get("protocolVersion")
        return {"protocolVersion": asked if asked in VERSIONS else VERSIONS[0], "capabilities": {"tools": {}}, "serverInfo": {"name": "waw-map", "version": __version__}, "instructions": INSTRUCTIONS}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [about for _, about in TOOLS.values()]}
    if method == "tools/call":
        try:
            return {"content": call(params.get("name"), params.get("arguments"))}
        except MapError as e:
            return {"content": [{"type": "text", "text": str(e)}], "isError": True}
        except Exception as e:  # a fault of ours: say so, and keep the details for whoever looks for it
            traceback.print_exc(file=sys.stderr)
            return {"content": [{"type": "text", "text": "Fault in waw-radiant-mcp: %s: %s" % (type(e).__name__, e)}], "isError": True}
    return None


def main():
    play.put_back_left()
    inp, out = sys.stdin.buffer, sys.stdout.buffer
    sys.stdout = sys.stderr  # nothing but messages may go out
    for line in inp:
        if not line.strip():
            continue
        try:
            message = json.loads(line)
        except ValueError:
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Not JSON"}}
        else:
            if not isinstance(message, dict) or "id" not in message or "method" not in message:
                continue  # a notification, or an answer to nothing we asked
            r = answer(message)
            reply = {"jsonrpc": "2.0", "id": message["id"]}
            reply.update({"result": r} if r is not None else {"error": {"code": -32601, "message": "Unknown: %s" % message["method"]}})
        out.write(json.dumps(reply).encode() + b"\n")
        out.flush()
