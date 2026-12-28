"""Guns to buy from a wall with a price and a name of one's own, also guns the game's zombies script does not know."""
import os
import re
import struct

from . import chalk as drawing
from . import geometry as geo
from .config import in_game
from .mapfile import Brush, MapError, MapFile, num

PATCH_V = re.compile(r"^(\s*v)\s+(\S+)\s+(\S+)\s+(\S+)(\s+.*)$")


def weapon_file(name):
    """Settings of a weapon, from raw/weapons/sp."""
    path = in_game("raw", "weapons", "sp", name)
    if not re.match(r"^\w+$", name or "") or not os.path.exists(path):
        raise MapError("The tools have no weapon %s (find_assets weapon). One of your own goes to raw/weapons/sp." % name)
    with open(path, encoding="latin-1") as f:
        part = f.read().split("\\")
    if part[0].strip() != "WEAPONFILE":
        raise MapError("%s is not a weapon file." % path)
    return dict(zip(part[1::2], part[2::2]))


def known():
    """Price of every weapon the game's zombies script knows."""
    path = in_game("raw", "maps", "_zombiemode_weapons.gsc")
    if not os.path.exists(path):
        return {}
    with open(path, encoding="latin-1") as f:
        return {n: int(c) for n, c in re.findall(r'^\s*add_zombie_weapon\(\s*"(\w+)"\s*,\s*&"\w+"\s*,\s*(\d+)', f.read(), re.M)}


def title_of(weapon, settings):
    """The name the game shows for it, or one made from the file's name."""
    ref = settings.get("displayName", "")
    file, _, key = ref.partition("_")
    path = in_game("raw", "english", "localizedstrings", file.lower() + ".str")
    if key and os.path.exists(path):
        with open(path, encoding="latin-1") as f:
            m = re.search(r'^REFERENCE\s+%s\s*\n(?:.*\n)*?LANG_ENGLISH\s+"([^"]*)"' % re.escape(key), f.read(), re.M)
        if m and re.search(r"\w", m[1]):
            return m[1]
    return re.sub(r"^zombie_|_zombie$", "", weapon).replace("_", " ").title()


def radius(model):
    """How far a model reaches from its origin."""
    path = in_game("raw", "xmodel", model)
    if not model or not os.path.exists(path):
        raise MapError("The model %s, which this weapon shows in the world, is not in raw/xmodel. Convert it first." % (model or "(none)"))
    with open(path, "rb") as f:
        head = f.read(27)
    if len(head) == 27 and struct.unpack_from("<H", head)[0] == 25:
        r = struct.unpack_from("<f", head, 15)[0]
        if 1 < r < 200:
            return r
    return 24.0


def turn(p, yaw, to):
    c, s = {0: (1, 0), 90: (0, 1), 180: (-1, 0), 270: (0, -1)}[int(yaw) % 360]
    return p[0] * c - p[1] * s + to[0], p[0] * s + p[1] * c + to[1], p[2] + to[2]


def turned(brush, yaw, to):
    """A curve of a prefab, at its place in the map."""
    out = []
    for line in brush.lines:
        m = PATCH_V.match(line)
        out.append(line if not m else "%s %s%s" % (m[1], " ".join(num(v) for v in turn([float(m[i]) for i in (2, 3, 4)], yaw, to)), m[5]))
    return Brush(lines=out)


def sheet(material, width, height):
    """A flat picture, facing -y, around the origin."""
    rows = []
    for i, x in enumerate((width / 2, 0, -width / 2)):
        rows.append("   (")
        for j, z in enumerate((height / 2, 0, -height / 2)):
            rows.append("    v %s 0 %s t %d %d %s %s" % (num(x), num(z), 1024 - i * 512, j * 512 - 1024, num(x / 10), num(-z / 24)))
        rows.append("   )")
    return Brush(lines=["  curve", "  {", "   " + material, "   lightmap_gray", "   3 3 16 8"] + rows + ["  }"])


def of_prefab(prefab):
    """Outline and gun of one of the game's own wall weapons."""
    m = MapFile.load(in_game("map_source", *prefab.split("/")))
    gun = next((e for e in m.entities if e.classname == "script_model"), None)
    chalk = next((b for e in m.entities if e.classname == "script_brushmodel" for b in e.brushes if b.is_patch), None)
    return gun, chalk


def drawings():
    """The game's own outlines by material. They are drawn mirrored, to match the guns, so their curves are taken over."""
    folder, out = in_game("map_source", "_prefabs", "zombiemode"), {}
    for f in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if f.startswith("weapon_upgrade_") and f.endswith(".map"):
            chalk = of_prefab("_prefabs/zombiemode/" + f)[1]
            for material in chalk.materials() if chalk else ():
                out.setdefault(material, chalk)
    return out


def price(what, v):
    if v != int(v) or v % 10 or not 0 <= v <= 100000:
        raise MapError("%s must be a multiple of 10, up to 100000: the game counts points in tens." % what)
    return int(v)


def add(m, weapon, p, yaw, prefab=None, cost=None, ammo_cost=None, title=None, outline=None):
    """Trigger, outline and gun at p. The entities carry all that scripts.py needs for the map's script."""
    settings = weapon_file(weapon)
    if cost is None:
        cost = known().get(weapon)
        if cost is None:
            raise MapError("The game has no price for %s: give a cost." % weapon)
    cost = price("The cost", cost)
    grenade = settings.get("weaponType") == "grenade"
    ammo_cost = price("The cost of ammo", ammo_cost) if ammo_cost is not None else cost if grenade else -(-cost // 20) * 10
    title = title or title_of(weapon, settings)
    if len(title) > 40 or not re.match(r"^[A-Za-z0-9 .,'()+/-]+$", title):
        raise MapError("A name has up to 40 plain letters, digits and .,'()+/-")
    model = settings.get("worldModel", "")
    r = min(radius(model), 40)
    n = 1
    while any(e.get("wmm_id") == "wmm_buy_%d" % n for e in m.entities):
        n += 1
    name = "wmm_buy_%d" % n
    gun, chalk = of_prefab(prefab) if prefab else (None, None)
    asked, note = outline, None
    outline = outline or ("own" if chalk else "draw")
    if outline == "own" and not chalk:
        raise MapError("%s has no outline in the game. Leave it to draw, which makes one from the gun's model." % weapon)
    at, angle = p, yaw
    if gun is not None and gun.origin:
        model, at = gun.get("model"), turn(gun.origin, yaw, p)
        angle = (yaw + float((gun.get("angles") or "0 0 0").split()[1])) % 360
    if outline == "draw":
        try:
            material, middle, size, edges = drawing.make(model)
            chalk, at, angle = sheet(material, *size), turn((-middle[0], 0, -middle[1]), yaw, p), yaw
            r = (edges[1][0] - edges[0][0]) / 2
        except MapError as e:
            if asked:
                raise
            outline, note = "gun", "No outline could be drawn, so the gun itself hangs there. %s" % e
    if outline == "gun":
        m.add("misc_model", wmm_id=name, model=model, origin=" ".join(map(num, turn((0, -1, 0), yaw, at))), angles="0 %g 0" % angle)
    else:
        if outline not in ("own", "draw"):
            if not os.path.exists(in_game("raw", "materials", outline)):
                raise MapError("There is no material %s for the outline (find_assets material, chalk)." % outline)
            chalk = drawings().get(outline) or sheet(outline, 2 * r, r)
        m.add("script_brushmodel", [turned(chalk, yaw, p)], wmm_id=name, targetname=name + "_chalk")
        m.add("script_model", wmm_id=name, targetname=name + "_gun", model=model, origin=" ".join(map(num, at)), angles="0 %g 0" % angle)
    half = max(14, min(r, 30))
    a, b = turn((-half, -5, -9), yaw, p), turn((half, 0, 7), yaw, p)
    m.add("trigger_use", [geo.box([min(x) for x in zip(a, b)], [max(x) for x in zip(a, b)], "trigger")], wmm_id=name, targetname=name,
          zombie_weapon_upgrade=weapon, zombie_cost=cost, wmm_ammo_cost=ammo_cost, wmm_title=title)
    return {"weapon": weapon, "name": title, "cost": cost, "ammo_cost": ammo_cost, "outline": outline, **({"note": note} if note else {})}


def redraw(m):
    """Drawn outlines that are missing here, for instance because the map came from another computer."""
    models = {e.get("wmm_id"): e.get("model") for e in m.entities if e.classname == "script_model" and e.get("wmm_id")}
    for e in m.entities:
        model = models.get(e.get("wmm_id"))
        if model and e.classname == "script_brushmodel" and any(x.startswith("wmm_") and not os.path.exists(in_game("raw", "materials", x)) for b in e.brushes for x in b.materials()):
            drawing.make(model)


def bought(m):
    """Every such gun of a map."""
    return [{"id": e.get("wmm_id"), "weapon": e.get("zombie_weapon_upgrade"), "cost": int(e.get("zombie_cost")), "ammo_cost": int(e.get("wmm_ammo_cost")),
             "title": e.get("wmm_title")} for e in m.entities if e.get("wmm_id").startswith("wmm_buy_") and e.classname == "trigger_use"]


def texts(name, guns, weapons):
    """The prompts, as a text file of the map's own."""
    out = ['VERSION             "1"', 'CONFIG              "none"', 'FILENOTES           ""', ""]
    for g in guns:
        ref = g["id"][4:].upper()
        more = ", Upgraded Ammo [Cost: 4500]" if g["weapon"] + "_upgraded" in weapons else ""
        out += ["REFERENCE           " + ref, 'LANG_ENGLISH        "Press & hold &&1 to buy %s [Cost: %d]"' % (g["title"], g["cost"]), "",
                "REFERENCE           " + ref + "_AMMO",
                'LANG_ENGLISH        "Press & hold &&1 to buy %s [Cost: %d], Ammo [Cost: %d]%s"' % (g["title"], g["cost"], g["ammo_cost"], more), ""]
    return "\n".join(out + ["ENDMARKER", ""])


def script(name, guns, weapons):
    """What main() does before and after the game's own zombies script, and the function behind a gun."""
    if not guns and all(w in known() for w in weapons):
        return "", "", ""
    ref = lambda g, more="": '&"%s_%s%s"' % (name.upper(), g["id"][4:].upper(), more)
    stock, by = known(), {g["weapon"]: g for g in reversed(guns)}
    before = ["\tprecachestring( %s );" % ref(g, x) for g in guns for x in ("", "_AMMO")]
    for w in sorted(weapons):
        if stock and w not in stock:
            g = by.get(w) or by.get(w[:-9] if w.endswith("_upgraded") else w)
            before.append('\tmaps\\_zombiemode_weapons::add_zombie_weapon( "%s", %s, %d, "", 0, %d );'
                          % (w, ref(g) if g else '&"ZOMBIE_WEAPONCOSTAMMO"', g["cost"] if g else 1000, g["ammo_cost"] if g else 500))
    after = ['\tlevel thread wall_buy( "%s", "%s", %d, %d, %s, %s );' % (g["id"], g["weapon"], g["cost"], g["ammo_cost"], ref(g), ref(g, "_AMMO")) for g in guns]
    return "\n".join(before) + "\n", "\n".join(after) + "\n" if after else "", BUY if guns else ""


BUY = """
// A gun on a wall with a price of its own. The game's own functions hand over the gun and the ammo.
wall_buy( id, weapon, cost, ammo_cost, hint, hint_ammo )
{
	trig = getent( id, "targetname" );
	if( !isdefined( trig ) )
	{
		return;
	}
	gun = getent( id + "_gun", "targetname" );
	if( isdefined( gun ) )
	{
		gun hide();
	}
	trig sethintstring( hint );
	trig setcursorhint( "HINT_NOICON" );
	trig usetriggerrequirelookat();
	trig thread maps\\_zombiemode_weapons::decide_hide_show_hint();
	sold = false;
	while( 1 )
	{
		trig waittill( "trigger", player );
		if( !is_player_valid( player ) || !( player maps\\_zombiemode_weapons::can_buy_weapon() ) )
		{
			wait( 0.1 );
			continue;
		}
		has = player maps\\_zombiemode_weapons::has_weapon_or_upgrade( weapon );
		upgraded = player maps\\_zombiemode_weapons::has_upgrade( weapon );
		price = cost;
		if( has )
		{
			price = ammo_cost;
			if( upgraded )
			{
				price = 4500;
			}
		}
		if( player.score < price )
		{
			trig play_sound_on_ent( "no_purchase" );
			wait( 0.5 );
			continue;
		}
		if( has )
		{
			if( upgraded && !( player hasweapon( weapon ) ) )
			{
				given = player maps\\_zombiemode_weapons::ammo_give( weapon + "_upgraded" );
			}
			else
			{
				given = player maps\\_zombiemode_weapons::ammo_give( weapon, upgraded );
			}
			if( !given )
			{
				wait( 0.1 );
				continue;
			}
		}
		player maps\\_zombiemode_score::minus_to_player_score( price );
		if( !sold )
		{
			sold = true;
			trig sethintstring( hint_ammo );
			if( isdefined( gun ) )
			{
				gun thread maps\\_zombiemode_weapons::weapon_show( player );
			}
		}
		if( !has )
		{
			player maps\\_zombiemode_weapons::weapon_give( weapon );
		}
	}
}
"""
