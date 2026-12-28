"""The pieces a zombies map is made of. Sides are n (+y), e (+x), s (-y), w (-x); lengths are game units (a player is 72 high)."""
import math
import os

from . import geometry as geo, wallbuy
from .config import in_game
from .mapfile import MapError, MapFile, Entity

WALL = 16
SIDES = {"n": (1, 1), "e": (0, 1), "s": (1, -1), "w": (0, -1)}
SKY = "sky_hol3"
WALLS, FLOOR, CEILING = "berlin_wall_concrete_blocks_grungy2", "berlin_floors_concrete_tile_dirty3", "berlin_ceilings_plaster"
SPAWNER = "actor_axis_zombie_ger_ber_sshonor"
COSTS = (100, 200, 250, 500, 750, 1000, 1250, 1500, 1750, 2000)
PERKS = {
    "juggernaut": ("vending_juggernaut", 270, 24, 5), "doubletap": ("vending_doubletap", 270, 24, 5),
    "revive": ("vending_revive", 270, 24, 5), "sleight": ("vending_sleight", 270, 24, 5),
    "packapunch": ("vending_weapon_upgrade", 180, 29, 0),
}  # prefab, where its front looks at angle 0, distance of its middle from the wall, height above the floor
WORLD = [
    ("classname", "worldspawn"), ("northyaw", "90"), ("skyboxmodel", "skybox_zombie"), ("sundirection", "-40 38 0"), ("suncolor", "1 0.92 0.86"),
    ("sunlight", "1"), ("sundiffusecolor", "0.255 0.34 0.427"), ("diffusefraction", "0.175"), ("_color", "0.245 0.231 0.2135"), ("ambient", "0.15"),
    ("sunradiosity", "1.3"), ("radiosityscale", ".75"), ("contrastgain", ".8"),
]


def vec(p):
    return " ".join("%.1f" % c for c in p)


def direction(side):
    if side not in SIDES:
        raise MapError("A side is n, e, s or w.")
    axis, sign = SIDES[side]
    return tuple(float(sign) if i == axis else 0.0 for i in range(3))


def yaw_of(d):
    return math.degrees(math.atan2(d[1], d[0])) % 360


def blank():
    return MapFile(entities=[Entity(WORLD)])


def room(notes, name):
    if name not in notes["rooms"]:
        raise MapError("There is no room %s. Rooms: %s" % (name, ", ".join(notes["rooms"]) or "none"))
    return notes["rooms"][name]


def solids(m):
    """World brushes that close the map, with their extent."""
    for b in m.world.brushes:
        if geo.closes(b):
            bb = geo.bounds(b)
            if bb:
                yield b, bb


def overlap(a0, a1, b0, b1):
    return all(a0[i] < b1[i] - geo.EPS and b0[i] < a1[i] - geo.EPS for i in range(3))


def check_material(name):
    if not name or not os.path.exists(in_game("raw", "materials", name)) or any(c in name for c in '\\/:"'):
        raise MapError("There is no material %s. find_assets lists what the tools have." % name)
    return name


def check_prefab(path):
    if ".." in path or not os.path.exists(in_game("map_source", *path.split("/"))):
        raise MapError("There is no prefab %s. find_assets lists what the tools have." % path)
    return path


def add_room(m, notes, name, mins, maxs, wall=WALLS, floor=FLOOR, ceiling=CEILING, sky=False):
    if name in notes["rooms"]:
        raise MapError("There is a room %s already." % name)
    mins, maxs = [float(x) for x in mins], [float(x) for x in maxs]
    if any(maxs[i] - mins[i] < (96 if i == 2 else 64) for i in range(3)):
        raise MapError("A room is at least 64 x 64 and 96 high inside.")
    if any(abs(c) > 30000 for c in mins + maxs):
        raise MapError("Keep rooms within 30000 units of the middle.")
    ceiling = SKY if sky else ceiling
    for x in (wall, floor, ceiling):
        check_material(x)
    for other, r in notes["rooms"].items():
        if overlap(mins, maxs, r["mins"], r["maxs"]):
            raise MapError("The inside of %s would overlap the inside of %s (%s to %s)." % (name, other, r["mins"], r["maxs"]))
    (x0, y0, z0), (x1, y1, z1), t = mins, maxs, WALL
    slabs = [
        ((x0 - t, y0 - t, z0 - t), (x1 + t, y1 + t, z0), floor), ((x0 - t, y0 - t, z1), (x1 + t, y1 + t, z1 + t), ceiling),
        ((x0 - t, y0 - t, z0), (x0, y1 + t, z1), wall), ((x1, y0 - t, z0), (x1 + t, y1 + t, z1), wall),
        ((x0, y0 - t, z0), (x1, y0, z1), wall), ((x0, y1, z0), (x1, y1 + t, z1), wall),
    ]
    for a, b, _ in slabs:
        for other, r in notes["rooms"].items():
            if overlap(a, b, r["mins"], r["maxs"]):
                raise MapError("A wall of %s would stand inside %s. Leave %d units between two rooms: one wall then serves both." % (name, other, t))
    inside = [b for b, bb in solids(m) if overlap(mins, maxs, *bb)]
    if inside:
        raise MapError("%d solid pieces are in the way inside %s. Cut them away first (cut_box), or choose another place." % (len(inside), name))
    there = [bb for b, bb in solids(m) if geo.is_box(b)]
    for a, b, mat in slabs:  # walls that stand already are not built twice
        pieces = [geo.box(a, b, mat)]
        for bb in there:
            if overlap(a, b, *bb):
                pieces = [q for p in pieces for q in _minus(p, *bb)]
        m.world.brushes += pieces
    notes["rooms"][name] = {"mins": mins, "maxs": maxs, "sky": bool(sky)}
    m.add("reflection_probe", origin=vec(((x0 + x1) / 2, (y0 + y1) / 2, z0 + min(96, (z1 - z0) / 2))))


def _minus(p, lo, hi):
    b = geo.bounds(p)
    if all(lo[i] - geo.EPS <= b[0][i] and b[1][i] <= hi[i] + geo.EPS for i in range(3)):
        return []
    return geo.subtract(p, lo, hi)


def cut_box(m, mins, maxs, material=None):
    if any(maxs[i] - mins[i] < 1 for i in range(3)):
        raise MapError("The box to cut out is empty.")
    out, cut = [], 0
    for b in m.world.brushes:
        bb = None if b.is_patch else geo.bounds(b)
        if bb and overlap(mins, maxs, *bb):
            cut += 1
            out += _minus(b, mins, maxs) if material is None else ([] if all(mins[i] <= bb[0][i] and bb[1][i] <= maxs[i] for i in range(3)) else geo.subtract(b, mins, maxs, material))
        else:
            out.append(b)
    m.world.brushes = out
    return cut


def shared_wall(a, b):
    """Axis, where the wall begins and ends, and the part of it both rooms touch."""
    for axis in (0, 1):
        other = 1 - axis
        for lo, hi, sign in ((a, b, 1), (b, a, -1)):
            gap = hi["mins"][axis] - lo["maxs"][axis]
            if 1 <= gap <= 64:
                u0, u1 = max(a["mins"][other], b["mins"][other]), min(a["maxs"][other], b["maxs"][other])
                z0, z1 = max(a["mins"][2], b["mins"][2]), min(a["maxs"][2], b["maxs"][2])
                if u1 - u0 >= 40 and z1 - z0 >= 80:
                    return axis, sign, lo["maxs"][axis], hi["mins"][axis], u0, u1, z0, z1
    raise MapError("The two rooms do not share a wall: they must lie side by side, at most 64 units apart, and overlap by 40 units or more.")


def _box_on(axis, w0, w1, u0, u1, z0, z1):
    return ((w0, u0, z0), (w1, u1, z1)) if axis == 0 else ((u0, w0, z0), (u1, w1, z1))


def _place(u0, u1, width, offset, what):
    mid = (u0 + u1) / 2 + offset
    if mid - width / 2 < u0 - geo.EPS or mid + width / 2 > u1 + geo.EPS:
        raise MapError("%s of %g units at offset %g does not fit: there are %g units, the offset counts from their middle." % (what, width, offset, u1 - u0))
    return mid


def add_doorway(m, notes, a, b, width=96, height=112, offset=0, cost=None, name=None, material="makin_door_wood2"):
    ra, rb = room(notes, a), room(notes, b)
    axis, _, w0, w1, u0, u1, z0, z1 = shared_wall(ra, rb)
    if abs(ra["mins"][2] - rb["mins"][2]) > 18:
        raise MapError("The floors of the rooms are %g units apart; a step may be 18 at most. Build stairs with add_box." % abs(ra["mins"][2] - rb["mins"][2]))
    if width < 48 or height < 80 or z0 + height > z1 + geo.EPS:
        raise MapError("A doorway is at least 48 wide and 80 high, and no higher than the rooms (%g)." % (z1 - z0))
    mid = _place(u0, u1, width, offset, "A doorway")
    for n, r in ((a, ra), (b, rb)):
        side = next(s for s, (ax, sign) in SIDES.items() if ax == axis and sign == (1 if r["mins"][axis] < w0 else -1))
        need_free(m, notes, n, side, mid - (r["mins"][1 - axis] + r["maxs"][1 - axis]) / 2, width)
    hole = _box_on(axis, w0, w1, mid - width / 2, mid + width / 2, z0, z0 + height)
    if not cut_box(m, *hole):
        raise MapError("There is an opening at this place already.")
    name = name or "%s_%s" % (a, b)
    if name in notes["doors"]:
        raise MapError("There is a door %s already; give this one a name of its own." % name)
    if cost is not None:
        if cost not in COSTS:
            raise MapError("The game has texts for these prices only: %s" % ", ".join(map(str, COSTS)))
        check_material(material)
        thin = min(4, (w1 - w0) / 4)
        leaf = _box_on(axis, w0 + thin, w1 - thin, mid - width / 2, mid + width / 2, z0, z0 + height)
        m.add("script_brushmodel", [geo.box(*leaf, material)], targetname=name + "_leaf", spawnflags=1, target=name + "_spawners",
              script_vector="0 0 -%g" % (height + 4))
        for near, far in ((w0 - 48, w0), (w1, w1 + 48)):  # one each side: the game wants to see the middle of a trigger, and the leaf would hide it
            use = _box_on(axis, near, far, mid - width / 2, mid + width / 2, z0, z0 + height)
            m.add("trigger_use", [geo.box(*use, "trigger")], targetname="zombie_door", target=name + "_leaf", zombie_cost=cost, script_flag="enter_" + name)
    notes["doors"][name] = {"rooms": [a, b], "cost": cost, "box": hole}
    step = [0, 0, 0]
    for k in (w0 - 32, (w0 + w1) / 2, w1 + 32):
        step[axis], step[1 - axis], step[2] = k, mid, z0 + 4
        add_node(m, step)
    return name


def wall_spot(notes, name, side, offset, away, width=0):
    """A place at a wall of a room, away from it, and the direction into the room."""
    r = room(notes, name)
    d = direction(side)
    axis = SIDES[side][0]
    mid = _place(r["mins"][1 - axis], r["maxs"][1 - axis], width, offset, "This")
    p = [0.0, 0.0, r["mins"][2]]
    p[axis] = (r["maxs"] if d[axis] > 0 else r["mins"])[axis] - d[axis] * away
    p[1 - axis] = mid
    return p, tuple(-x for x in d)


ON_WALLS = (("factory_barricade", "a window", 96), ("treasure_chest", "the mystery box", 96), ("/vending_", "a machine", 72),
            ("weapon_upgrade_", "a wall weapon", 64), ("zombie_power_lever_handle", "the power switch", 48))


def need_free(m, notes, name, side, offset, width):
    """Refuses a place on a wall where something is already, and says which places are free."""
    r, axis = room(notes, name), SIDES[side][0]
    face = (r["maxs"] if direction(side)[axis] > 0 else r["mins"])[axis]
    u0, u1 = r["mins"][1 - axis], r["maxs"][1 - axis]
    mid, taken = (u0 + u1) / 2, []
    for e in m.entities:
        for key, what, wide in ON_WALLS + (("wmm_buy_", "a wall weapon", 64),):
            if key in (e.get("wmm_id") if key == "wmm_buy_" else e.get("model")) and e.origin and abs(e.origin[axis] - face) <= 40 and u0 < e.origin[1 - axis] < u1 and r["mins"][2] - 1 <= e.origin[2] < r["maxs"][2]:
                taken.append((e.origin[1 - axis] - wide / 2, e.origin[1 - axis] + wide / 2, what))
    for d in notes["doors"].values():
        lo, hi = d["box"]
        if name in d["rooms"] and lo[axis] - 1 <= face <= hi[axis] + 1:
            taken.append((lo[1 - axis], hi[1 - axis], "a doorway"))
    at = mid + offset
    hit = [w for lo, hi, w in taken if lo < at + width / 2 - geo.EPS and hi > at - width / 2 + geo.EPS]
    if not hit:
        return
    free, k = [], u0 + width / 2
    for lo, hi, _ in sorted(taken) + [(u1 + width / 2, u1 + width / 2, "")]:
        until = min(lo, u1 + width / 2) - width / 2 if lo <= u1 else u1 - width / 2
        if until >= k:
            free.append("%g to %g" % (k - mid, until - mid))
        k = max(k, hi + width / 2)
    raise MapError("At offset %g of this wall there is %s already. Free offsets: %s." % (offset, " and ".join(hit), ", ".join(free) or "none, take another wall"))


def add_window(m, notes, name, side, offset=0, outside=None, depth=320, width=384, spawners=2, door=None):
    """A boarded window. Zombies come from the room outside it, which is built when none is named."""
    r = room(notes, name)
    axis, sign = SIDES[side] if side in SIDES else direction(side)
    check_prefab("_prefabs/factory_barricade.map")
    if r["maxs"][2] - r["mins"][2] < 112:
        raise MapError("A window needs a room at least 112 high.")
    face, _ = wall_spot(notes, name, side, offset, 0, 96)
    need_free(m, notes, name, side, offset, 96)
    made = outside is None
    if made:
        n = 1
        while "%s_yard%d" % (name, n) in notes["rooms"]:
            n += 1
        outside = "%s_yard%d" % (name, n)
        lo, hi = list(r["mins"]), [0, 0, r["mins"][2] + max(256, r["maxs"][2] - r["mins"][2])]
        near = face[axis] + sign * WALL
        far = near + sign * depth
        lo[axis], hi[axis] = min(near, far), max(near, far)
        lo[1 - axis], hi[1 - axis] = face[1 - axis] - width / 2, face[1 - axis] + width / 2
        add_room(m, notes, outside, lo, hi, sky=True)
    o = room(notes, outside)
    ax, _, w0, w1, u0, u1, z0, z1 = shared_wall(r, o)
    if ax != axis or w1 - w0 != WALL or not u0 <= face[1 - axis] - 48 or not face[1 - axis] + 48 <= u1:
        raise MapError("%s is not behind this piece of wall, or the wall is not %d thick." % (outside, WALL))
    if abs(o["mins"][2] - r["mins"][2]) > 1:
        raise MapError("The floors on both sides of a window must be equally high.")
    c = face[1 - axis]
    if not cut_box(m, *_box_on(axis, w0, w1, c - 40, c + 40, z0, z0 + 96)):
        raise MapError("There is an opening at this place already.")
    out = direction(side)
    yaw = (yaw_of(out) - 90) % 360  # the boards look to +y
    m.add("misc_prefab", model="_prefabs/factory_barricade.map", origin=vec([face[i] + out[i] * 6 for i in range(3)]), angles="0 %g 0" % yaw)
    for away in (96, 40, -24, -80):
        add_node(m, [face[i] + out[i] * away + (4 if i == 2 else 0) for i in range(3)], near=12)
    if made or spawners:
        have = sum(1 for e in m.entities if e.classname.startswith("actor_") and inside(o, e.origin))
        spread = o["maxs"][1 - axis] - o["mins"][1 - axis]
        for i in range(max(0, spawners - have)):
            p = [0, 0, o["mins"][2]]
            p[axis] = (o["maxs"] if sign > 0 else o["mins"])[axis] - sign * 56
            p[1 - axis] = o["mins"][1 - axis] + spread * (i + 1) / (spawners + 1)
            add_spawner(m, notes, p, yaw_of([-x for x in out]), door)
    fill_nodes(m, notes, outside)
    return outside


def inside(r, p, slack=0):
    return p is not None and all(r["mins"][i] - slack <= p[i] <= r["maxs"][i] + slack for i in range(3))


def add_spawner(m, notes, origin, yaw=0, door=None):
    if door and not (notes["doors"].get(door) or {}).get("cost"):
        raise MapError("There is no door to buy named %s." % door)
    m.add(SPAWNER, origin=vec(origin), angles="0 %g 0" % yaw, targetname=door + "_spawners" if door else "zombie_spawner_init",
          script_noteworthy="zombie_spawner", script_forcespawn=1, count=9999, spawnflags=1, model="char_ger_wrmcht_fullbody1")


def set_start(m, notes, name, yaw=0, offset=(0, 0)):
    """Four players, where they come back, and the camera at the end."""
    r = room(notes, name)
    names = ("initial_spawn_points", "respawn_spots", "player_respawn_point", "intermission")
    m.entities = [e for e in m.entities if e.classname not in ("info_player_start", "info_intermission") and e.get("targetname") not in names]
    cx, cy = (r["mins"][0] + r["maxs"][0]) / 2 + offset[0], (r["mins"][1] + r["maxs"][1]) / 2 + offset[1]
    z = r["mins"][2] + 8
    a, ang = math.radians(yaw), "0 %g 0" % (yaw % 360)
    row = [(cx - math.sin(a) * s, cy + math.cos(a) * s, z) for s in (-72, -24, 24, 72)]
    if not all(r["mins"][i] + 20 <= p[i] <= r["maxs"][i] - 20 for p in row for i in (0, 1)):
        raise MapError("Four players side by side do not fit there: they need 184 units across and stay 20 away from the walls.")
    m.add("info_player_start", origin=vec((cx, cy, z)), angles=ang)
    for t in names[:2]:
        for i, p in enumerate(row, 1):
            m.add("script_struct", origin=vec(p), angles=ang, targetname=t, script_int=i)
    m.add("script_struct", origin=vec((cx, cy, z)), angles=ang, targetname=names[2], target=names[1])
    corner = (r["maxs"][0] - 24, r["maxs"][1] - 24, r["maxs"][2] - 32)
    look = "20 %g 0" % yaw_of((cx - corner[0], cy - corner[1], 0))
    m.add("script_struct", origin=vec(corner), angles=look, targetname=names[3])
    m.add("info_intermission", origin=vec(corner), angles=look)


def at_wall(m, notes, prefab, name, side, offset, away, height, front, width):
    check_prefab(prefab)
    p, into = wall_spot(notes, name, side, offset, away, width)
    need_free(m, notes, name, side, offset, width)
    p[2] += height
    return m.add("misc_prefab", model=prefab, origin=vec(p), angles="0 %g 0" % ((yaw_of(into) - front) % 360))


def add_perk(m, notes, perk, name, side, offset=0):
    if perk not in PERKS:
        raise MapError("Perks: %s" % ", ".join(PERKS))
    prefab, front, away, height = PERKS[perk]
    if any(e.get("model").endswith("/%s.map" % prefab) for e in m.entities):
        raise MapError("There is a %s already." % perk)
    return at_wall(m, notes, "_prefabs/zombiemode/%s.map" % prefab, name, side, offset, away, height, front, 72)


def add_box(m, notes, name, side, offset=0):
    if any(e.get("model").endswith("/treasure_chest.map") for e in m.entities):
        raise MapError("There is a mystery box already. More than one needs a script that moves it, which is not made here.")
    return at_wall(m, notes, "_prefabs/zombiemode/treasure_chest.map", name, side, offset, 28, 0, 0, 96)


def wall_weapons():
    """Weapon name by prefab, read from the installed prefabs."""
    out, folder = {}, in_game("map_source", "_prefabs", "zombiemode")
    for f in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if f.startswith("weapon_upgrade_") and f.endswith(".map"):
            try:
                names = [e.get("zombie_weapon_upgrade") for e in MapFile.load(os.path.join(folder, f)).entities if e.get("zombie_weapon_upgrade")]
            except MapError:
                continue
            for n in names:
                if len(names) == 1 or n.startswith("zombie_"):
                    out.setdefault(n, "_prefabs/zombiemode/" + f)
    return out


def add_wall_weapon(m, notes, weapon, name, side, offset=0, height=52, cost=None, ammo_cost=None, title=None, outline=None):
    """The game's own prefab when nothing about it is to be different, else one made here."""
    prefab = wall_weapons().get(weapon)
    if prefab and cost is None and ammo_cost is None and not title and not outline:
        at_wall(m, notes, prefab, name, side, offset, 1, height, 270, 64)
        return {"weapon": weapon, "cost": "the game's own"}
    p, into = wall_spot(notes, name, side, offset, 1, 64)
    need_free(m, notes, name, side, offset, 64)
    r = room(notes, name)
    if not 20 <= height <= r["maxs"][2] - r["mins"][2] - 20:
        raise MapError("The height counts from the floor and must stay 20 away from floor and ceiling; 52 is usual.")
    p[2] += height
    return wallbuy.add(m, weapon, p, (yaw_of(into) - 270) % 360, prefab, cost, ammo_cost, title, outline)


def add_power(m, notes, name, side, offset=0):
    if m.find(targetname="wmm_power_use"):
        raise MapError("There is a power switch already.")
    p, into = wall_spot(notes, name, side, offset, 1, 48)
    need_free(m, notes, name, side, offset, 48)
    axis = SIDES[side][0]
    lo, hi = [0, 0, p[2] + 24], [0, 0, p[2] + 80]
    lo[axis], hi[axis] = sorted((p[axis], p[axis] + into[axis] * 28))
    lo[1 - axis], hi[1 - axis] = p[1 - axis] - 20, p[1 - axis] + 20
    yaw, r = (yaw_of(into) - 270) % 360, room(notes, name)
    panel = "zombie_power_lever" if r["maxs"][2] - r["mins"][2] >= 128 else "zombie_power_lever_short"
    m.add("misc_model", model=panel, origin=vec((p[0], p[1], p[2] + 6)), angles="0 %g 0" % yaw)
    # as in the official maps: the handle 7.6 in front of the panel and 46 above its foot, rolled out until it is used
    m.add("script_model", model="zombie_power_lever_handle", targetname="wmm_power_lever", angles="0 %g 90" % yaw,
          origin=vec((p[0] + into[0] * 7.6, p[1] + into[1] * 7.6, p[2] + 52)))
    m.add("trigger_use", [geo.box(lo, hi, "trigger")], targetname="wmm_power_use")


def add_light(m, origin, radius=600, intensity=1.5, color=(1, 0.93, 0.8)):
    m.add("light", **{"origin": vec(origin), "def": "light_point_linear", "radius": "%g" % radius, "_color": "%g %g %g" % tuple(color), "intensity": "%g" % intensity})


def light_room(m, notes, name, intensity=1.5, color=(1, 0.93, 0.8), every=400):
    if not 0 < intensity <= 5:
        raise MapError("Brightness goes from above 0 to 5: 1.5 is normal, 0.5 gloomy, 3 very bright. More turns everything white.")
    r = room(notes, name)
    spots = []
    for axis in (0, 1):
        size = r["maxs"][axis] - r["mins"][axis]
        n = max(1, math.ceil(size / every))
        spots.append([r["mins"][axis] + size * (i + 0.5) / n for i in range(n)])
    z = min(r["maxs"][2] - 40, r["mins"][2] + 240)
    for x in spots[0]:
        for y in spots[1]:
            add_light(m, (x, y, z), every * 1.5, intensity, color)
    return len(spots[0]) * len(spots[1])


def add_node(m, origin, near=48):
    for e in m.entities:
        if e.classname == "node_pathnode" and e.origin and math.dist(e.origin, origin) < near:
            return False
    m.add("node_pathnode", origin=vec(origin))
    return True


def fill_nodes(m, notes, name, every=128, grid=None):
    """Path nodes on every floor of a room, where there is space to stand."""
    r = room(notes, name)
    grid = grid or geo.Grid(m)
    n = 0
    xs, ys = ([r["mins"][a] + 48 + i * (r["maxs"][a] - r["mins"][a] - 96) / max(1, math.ceil((r["maxs"][a] - r["mins"][a] - 96) / every))
               for i in range(max(1, math.ceil((r["maxs"][a] - r["mins"][a] - 96) / every)) + 1)] if r["maxs"][a] - r["mins"][a] > 100
              else [(r["mins"][a] + r["maxs"][a]) / 2] for a in (0, 1))
    for x in xs:
        for y in ys:
            z = grid.floor(x, y, r["maxs"][2] - 1, r["mins"][2] - 17)
            if z is not None and add_node(m, (x, y, z + 4), near=min(56, every * 0.45)):
                n += 1
    return n
