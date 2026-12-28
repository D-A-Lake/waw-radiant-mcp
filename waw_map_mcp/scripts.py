"""The file lists and scripts every map needs besides its geometry."""
import hashlib
import os

from . import wallbuy
from .config import in_game
from .mapfile import MapError

# These two are in none of the tools' lists.
PATCH_TOO = ["rawfile,clientscripts/_zombie_mode.csc", "rawfile,shock/zombie_death.shock"]


def patch():
    """The newer zombies files that must be in X_patch.ff, or the game takes the old ones from its own archives.
    Read from the installed mod tools' own list for their newest zombies map."""
    path = in_game("zone_source", "nazi_zombie_factory_patch.csv")
    if not os.path.exists(path):
        raise MapError("The mod tools are not complete: %s is missing. It comes with version 1.4." % path)
    with open(path, encoding="latin-1") as f:
        lines = [l.strip() for l in f]
    return [l for l in lines if l and not l.startswith("//")] + PATCH_TOO


def patch_files():
    return [l.split(",")[1] for l in patch() if l.startswith("rawfile,")]


BOX = ["zombie_kar98k", "zombie_m1carbine", "zombie_thompson", "zombie_mp40", "zombie_shotgun", "ray_gun"]
POWERUPS = ["nuke", "insta_kill", "double_points", "full_ammo"]
ALWAYS = ["zombie_colt", "stielhandgranate"]
LOADOUT = ["colt", "napalmblob", "napalmbloblight", "molotov"]  # loaded by maps/_loadout.gsc in every nazi_zombie_ map
SOUNDS = ["common", "generic", "voiceovers", "character", "projectiles", "nazi_zombie_prototype", "physics", "destructibles"]


def weapon_exists(name):
    return bool(name) and all(c.isalnum() or c == "_" for c in name) and os.path.exists(in_game("raw", "weapons", "sp", name))


def missing_patch_files():
    return [n for n in patch_files() if not os.path.exists(in_game("raw", *n.split("/")))]


def content(mapfile, options):
    """Weapons (name: in the mystery box or not) and what else the map uses."""
    weapons = {w: False for w in ALWAYS}
    for w in options.get("box_weapons") or BOX:
        weapons[w] = True
    from .kit import wall_weapons
    by_prefab = {p: w for w, p in wall_weapons().items()}
    models = [e.get("model") for e in mapfile.entities if e.classname == "misc_prefab"]
    for p in models:
        if p in by_prefab:
            weapons.setdefault(by_prefab[p], False)
    for g in wallbuy.bought(mapfile):
        weapons.setdefault(g["weapon"], False)
    if any(p.endswith("vending_weapon_upgrade.map") for p in models):
        for w in list(weapons):
            if weapon_exists(w + "_upgraded"):
                weapons[w + "_upgraded"] = False
    bad = [w for w in weapons if not weapon_exists(w)]
    if bad:
        raise MapError("The tools have no such weapon: %s" % ", ".join(bad))
    return weapons, any("/vending_" in p for p in models)


def make(name, mapfile, options):
    weapons, perks = content(mapfile, options)
    powerups = options.get("powerups") or POWERUPS
    guns = wallbuy.bought(mapfile)
    before, after, function = wallbuy.script(name, guns, weapons)
    gsc = """// Written by waw-radiant-mcp. Change it as you like: a file changed by hand is no longer written over.
#include common_scripts\\utility;
#include maps\\_utility;
#include maps\\_zombiemode_utility;

main()
{
%s
%s
	// One mystery box: the game's script counts its uses only with several, and would send it away with nowhere to go.
	level.chest_accessed = 0;
	level.chest_min_move_usage = 1000000;
%s
	maps\\_zombiemode::main();
	level thread power();
	level thread views();
%s}

// For the pictures of play_map: visits places given on the command line. Does nothing in a normal game.
views()
{
	count = getdvarint( "wmm_views" );
	if( count < 1 )
	{
		return;
	}
	flag_wait( "all_players_connected" );
	wait( 5 );
	players = get_players();
	players[0] enableinvulnerability();
	players[0].ignoreme = true;
	players[0].score = 50000;
	for( i = 0; i < count; i++ )
	{
		v = strtok( getdvar( "wmm_view_" + i ), "," );
		players[0] setorigin( ( int( v[0] ), int( v[1] ), int( v[2] ) ) );
		players[0] setplayerangles( ( int( v[3] ), int( v[4] ), 0 ) );
		setdvar( "wmm_at", i + 1 );
		wait( 4 );
	}
}

// Perk machines and electric doors wait for the power. Without a switch in the map it is on from the start.
power()
{
	flag_wait( "all_players_connected" );
	wait( 3 );
	trig = getent( "wmm_power_use", "targetname" );
	if( isdefined( trig ) )
	{
		trig sethintstring( &"ZOMBIE_ELECTRIC_SWITCH" );
		trig setcursorhint( "HINT_NOICON" );
		trig waittill( "trigger" );
		trig delete();
		lever = getent( "wmm_power_lever", "targetname" );
		if( isdefined( lever ) )
		{
			lever notsolid();
			lever rotateroll( -90, 0.3 );
			lever playsound( "switch_flip" );
		}
	}
	flag_set( "electricity_on" );
	names = strtok( "sleight_on,revive_on,doubletap_on,juggernog_on,Pack_A_Punch_on,specialty_armorvest_power_on,specialty_rof_power_on,specialty_quickrevive_power_on,specialty_fastreload_power_on", "," );
	for( i = 0; i < names.size; i++ )
	{
		level notify( names[i] );
		wait( 0.05 );
	}
}
""" % ("\n".join('\tmaps\\_zombiemode_weapons::include_zombie_weapon( "%s", %s );' % (w, "true" if b else "false") for w, b in sorted(weapons.items())),
       "\n".join('\tmaps\\_zombiemode_powerups::include_zombie_powerup( "%s" );' % p for p in powerups), before, after) + function
    csc = """// Written by waw-radiant-mcp.
#include clientscripts\\_utility;

main()
{
	clientscripts\\_load::main();
	thread clientscripts\\_audio::audio_init( 0 );
	thread waitforclient( 0 );
}
"""
    zone = ["// Written by waw-radiant-mcp", "ignore,code_post_gfx", "ignore,common", "include,zombiemode", "include,zombiemode_dogs", "include,common_player_us",
            "localize,zombie", "col_map_sp,maps/%s.d3dbsp" % name, "gfx_map,maps/%s.d3dbsp" % name, "rawfile,maps/%s.gsc" % name,
            "rawfile,clientscripts/%s.csc" % name]
    zone += ["sound,%s,nazi_zombie_prototype,all_sp" % s for s in SOUNDS] + ["sound,weapons,audio_test_tuey,all_sp"]
    # machines, switch and box; and what the players say: the game's scripts stop with an error when they find no line to pick from
    zone += ["sound,dlc_share,nazi_zombie_factory,all_sp", "sound,dlc3_vox,nazi_zombie_factory,all_sp"]
    zone += ["weapon,sp/" + w for w in list(sorted(weapons)) + LOADOUT]
    zone += ["xmodel,viewmodel_usa_marine_arms", "xmodel,viewmodel_usa_marine_player", "xmodel," + (mapfile.world.get("skyboxmodel") or "skybox_zombie"),
             "xmodel,zombie_teddybear"]
    if perks:
        zone += ["fx,misc/fx_zombie_cola_on", "fx,misc/fx_zombie_cola_dtap_on", "fx,misc/fx_zombie_cola_jugg_on", "fx,misc/fx_zombie_cola_revive_on",
                 "fx,maps/zombie/fx_zombie_packapunch"]
        zone += ["material,specialty_%s_zombies" % p for p in ("juggernaut", "fastreload", "doubletap", "quickrevive")]
    zone += sorted({"xmodel," + e.get("model") for e in mapfile.entities if e.classname == "script_model" and e.get("model")[:1] not in ("", "*")})
    zone += options.get("zone_extra") or []
    if guns:
        zone.insert(zone.index("localize,zombie") + 1, "localize," + name)
    return {"gsc": gsc, "csc": csc, **({"str": wallbuy.texts(name, guns, weapons)} if guns else {}), "zone": "\n".join(zone) + "\n", "patch": "\n".join(["// Written by waw-radiant-mcp"] + patch()) + "\n"}


def digest(text):
    return hashlib.sha1(text.encode("latin-1", "replace")).hexdigest()


def write(project, mapfile):
    """Writes the files that differ. One that was changed by hand stays; its name is returned."""
    wallbuy.redraw(mapfile)
    kept = []
    written = project.notes.setdefault("written", {})
    for kind, text in make(project.name, mapfile, project.notes["options"]).items():
        path = project.files[kind]
        if os.path.exists(path):
            with open(path, encoding="latin-1") as f:
                now = f.read()
            if now == text:
                written[kind] = digest(text)
                continue
            if digest(now) != written.get(kind):
                kept.append(path)
                continue
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="latin-1", newline="\r\n") as f:
            f.write(text)
        written[kind] = digest(text)
    project.save_notes()
    return kept
