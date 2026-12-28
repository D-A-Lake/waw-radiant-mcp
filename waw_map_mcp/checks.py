"""What is wrong with a map, before the compilers are asked. "error": it will not work; "warning": have a look."""
import math
import os

from . import geometry as geo, kit, scripts
from .config import in_game
from .mapfile import MapError


def check(project, m):
    notes, out = project.notes, []

    def say(level, text, at=None):
        out.append({"level": level, "text": text, **({"at": [round(c) for c in at]} if at else {})})

    try:
        m.world
    except MapError as e:
        say("error", str(e))
        return out
    starts = m.find(classname="info_player_start")
    if len(starts) != 1:
        say("error", "There must be exactly one info_player_start, there are %d (set_start)." % len(starts))
    for t in ("initial_spawn_points", "respawn_spots"):
        have = sorted(e.get("script_int") for e in m.find(targetname=t))
        if have != ["1", "2", "3", "4"]:
            say("error", "%s must be there four times, script_int 1 to 4 (set_start)." % t)
    if not m.find(classname="info_intermission"):
        say("warning", "No camera for the end of the game (set_start).")

    # brushes
    flat, mats = 0, set()
    for i, e in enumerate(m.entities):
        for b in e.brushes:
            mats |= b.materials()
            if not b.is_patch and geo.bounds(b) is None:
                flat += 1
        if e.classname.startswith(("trigger_", "script_brushmodel")) and not e.brushes and e.classname != "trigger_radius":
            say("error", "Entity %d (%s) needs a brush." % (i, e.classname), e.origin)
    if flat:
        say("error", "%d brushes have no volume." % flat)
    for x in sorted(mats):
        if x and not os.path.exists(in_game("raw", "materials", x)):
            say("error", "Material %s is missing." % x)

    # names
    names = {}
    for e in m.entities:
        if e.get("targetname"):
            names.setdefault(e.get("targetname"), []).append(e)
    for i, e in enumerate(m.entities):
        t = e.get("target")
        if t and t not in names and not t.endswith("_spawners"):
            say("error", "Entity %d (%s) points at %s, which does not exist." % (i, e.classname, t), e.origin)
        p = e.get("model")
        if e.classname == "misc_prefab" and not os.path.exists(in_game("map_source", *p.split("/"))):
            say("error", "Prefab %s is missing." % p, e.origin)
        if e.classname in ("misc_model", "script_model") and p and not os.path.exists(in_game("raw", "xmodel", p)):
            say("error", "Model %s is missing." % p, e.origin)
        if e.classname != "worldspawn" and not e.brushes and e.origin is None:
            say("error", "Entity %d (%s) has no origin." % (i, e.classname))
        if e.get("targetname") == "zombie_door" and e.get("zombie_cost") not in map(str, kit.COSTS):
            say("error", "Entity %d: no text for a door at %s points." % (i, e.get("zombie_cost")))
        if e.get("targetname") == "zombie_door" and e.brushes and e.get("script_noteworthy") != "electric_door":
            bbs = [bb for bb in map(geo.bounds, e.brushes) if bb]
            mid = [(min(b[0][k] for b in bbs) + max(b[1][k] for b in bbs)) / 2 for k in range(3)] if bbs else None
            for leaf in names.get(t, []):
                for bb in (geo.bounds(b) for b in leaf.brushes if not b.is_patch):
                    if mid and bb and all(bb[0][k] < mid[k] < bb[1][k] for k in range(3)):
                        say("error", "Entity %d: the middle of this door's trigger is inside the door, where players cannot see it: no text comes and it cannot be bought. "
                            "Make one trigger on each side." % i, mid)

    # closed, and everything inside
    try:
        grid = geo.Grid(m)
    except MapError as e:
        say("error", str(e))
        return out
    reached = {}
    if starts and starts[0].origin:
        o = starts[0].origin
        reached, way = grid.flood((o[0], o[1], o[2] + 24))
        if way is None and not reached:
            say("error", "The player start is inside something solid.", o)
        elif way:
            say("error", "The map is not closed: there is a way out near this place. Its surroundings must be walls, floor or sky.", grid.leaves_at(way))
            reached = {}
    spawners = [e for e in m.entities if e.classname.startswith("actor_")]
    windows = [e for e in m.entities if e.get("model").endswith("barricade.map")]
    nodes = [e.origin for e in m.entities if e.classname.startswith("node_") and e.origin]
    first = [e for e in spawners if e.get("targetname") == "zombie_spawner_init"]
    if not first:
        say("error", "No zombies can come at the start: a spawner without a door is missing (add_window makes some).")
    if spawners and not windows:
        say("warning", "There is no window: zombies need a way in.")
    for what, things in (("Spawner", spawners), ("Light", m.find(classname="light")), ("Path node", m.find(classname="node_pathnode"))):
        for e in things:
            if not e.origin:
                continue
            p = (e.origin[0], e.origin[1], e.origin[2] + (24 if what != "Light" else 0))
            if reached and grid.at(p) not in reached:
                say("error" if what == "Spawner" else "warning", "%s is in a wall or in a part without a way to the players." % what, e.origin)
    for e in spawners:
        if e.origin and not any(math.dist(n, e.origin) < 200 for n in nodes):
            say("error", "No path node near this spawner: its zombies would stand still (add_path_nodes).", e.origin)
    if len(nodes) < 8:
        say("error", "Only %d path nodes: zombies find no way (add_path_nodes)." % len(nodes))
    for name, r in notes["rooms"].items():
        mid = tuple((r["mins"][i] + r["maxs"][i]) / 2 for i in range(3))
        if reached and grid.at(mid) not in reached and not grid.is_solid(mid):
            say("warning", "Nobody can get into the room %s." % name, mid)
        if not any(kit.inside(r, n, 4) for n in nodes):
            say("warning", "The room %s has no path nodes: zombies cannot follow there." % name, mid)
    if not m.find(classname="light"):
        say("warning", "No lights: only the sky lights the map (light_room).")
    if not m.find(classname="reflection_probe"):
        say("error", "At least one reflection_probe is needed.")
    if sum(1 for e in m.entities if e.get("model").endswith("/treasure_chest.map")) > 1:
        say("error", "More than one mystery box: the box would have to move, which the scripts made here do not do.")
    if len(m.entities) > 900:
        say("warning", "%d entities: the game takes 1024 at most, and some come while playing." % len([e for e in m.entities if not e.classname.startswith(("light", "node_"))]))
    try:
        scripts.content(m, notes["options"])
    except MapError as e:
        say("error", str(e))
    return out[:60]


def summary(found):
    e = sum(f["level"] == "error" for f in found)
    return "%d errors, %d warnings" % (e, len(found) - e) if found else "nothing found"
