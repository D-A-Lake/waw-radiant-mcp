"""Needs neither the game nor the tools: a small stand-in for the game folder is made. python -m unittest discover tests"""
import json
import os
import struct
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from waw_map_mcp import build, checks, geometry as geo, kit, play, render, scripts, server  # noqa: E402
from waw_map_mcp.mapfile import MapError, MapFile  # noqa: E402

N = "nazi_zombie_unit"
LIST = ("zone_source", "nazi_zombie_factory_patch.csv")
PREFABS = ["factory_barricade"] + ["zombiemode/" + x for x in ("treasure_chest", "vending_juggernaut", "vending_doubletap", "vending_revive", "vending_sleight", "vending_weapon_upgrade", "weapon_upgrade_mp40")]
WEAPONS = scripts.BOX + scripts.ALWAYS + scripts.LOADOUT + ["zombie_mp40_upgraded"]


def touch(*parts, text=""):
    path = os.path.join(*parts)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def read(path):
    with open(path) as f:
        return f.read()


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.g = os.path.join(self.tmp.name, "game")
        os.environ.update(WAW_GAME=self.g, WAW_MAP_WORK=os.path.join(self.tmp.name, "work"), WAW_MODS=os.path.join(self.tmp.name, "mods"))
        for m in (kit.WALLS, kit.FLOOR, kit.CEILING, "sky_hol3", "trigger", "clip", "makin_door_wood2"):
            touch(self.g, "raw", "materials", m)
        for w in WEAPONS:
            touch(self.g, "raw", "weapons", "sp", w)
        for m in ("zombie_power_lever", "zombie_power_lever_short", "zombie_power_lever_handle"):
            touch(self.g, "raw", "xmodel", m)
        touch(self.g, *LIST, text="// a list\nmaterial,one\nrawfile,maps/one.gsc\n\nstringtable,mp/two.csv,,\n")
        for d in (("raw", "maps"), ("zone_source",)):
            os.makedirs(os.path.join(self.g, *d), exist_ok=True)
        for p in PREFABS:
            extra = '{\n"classname" "trigger_use"\n"zombie_weapon_upgrade" "zombie_mp40"\n}\n' if "mp40" in p else ""
            touch(self.g, "map_source", "_prefabs", p + ".map", text='iwmap 4\n{\n"classname" "worldspawn"\n}\n' + extra)

    def tearDown(self):
        self.tmp.cleanup()

    def do(self, name, /, **args):
        r = server.call(name, args)
        return json.loads(r[0]["text"]) if r[0]["type"] == "text" else r

    def full(self):
        self.do("new_map", map=N)
        self.do("add_room", map=N, name="start", mins=[0, 0, 0], maxs=[768, 640, 224])
        self.do("add_room", map=N, name="hall", mins=[784, 0, 0], maxs=[1500, 500, 224])
        self.do("add_doorway", map=N, a="start", b="hall", cost=750, name="d1")
        self.do("add_window", map=N, room="start", side="w", offset=50)
        self.do("add_window", map=N, room="hall", side="n", door="d1")
        self.do("set_start", map=N, room="start")
        self.do("add_mystery_box", map=N, room="hall", side="s")
        self.do("add_perk", map=N, perk="juggernaut", room="hall", side="e")
        self.do("add_perk", map=N, perk="packapunch", room="hall", side="e", offset=150)
        self.do("add_wall_weapon", map=N, weapon="zombie_mp40", room="start", side="n", offset=-200)
        self.do("add_power_switch", map=N, room="start", side="s", offset=100)
        for r in ("start", "hall"):
            self.do("light_room", map=N, room=r)
        self.do("add_path_nodes", map=N)


class Files(Case):
    TEXT = ('iwmap 4\r\n"000_Global" flags  active\r\n// entity 0\r\n{\r\n"classname" "worldspawn"\r\n// brush 0\r\n{\r\n  contents nonColliding;\r\n'
            ' ( 0 0 8 ) ( 0 8 8 ) ( 8 8 8 ) mat 64 64 0.5 0 6.7835863e-005 0 lightmap_gray 16384 16384 0 0 0 0\r\n}\r\n// brush 1\r\n{\r\n {\r\n  curve\r\n  {\r\n   chalk\r\n   lightmap_gray\r\n   3 3 16 8\r\n'
            '   (\r\n    v 1 0 4 t 0 -1024\r\n   )\r\n  }\r\n }\r\n}\r\n}\r\n// entity 1\r\n{\r\nlayer "Nodes/x"\r\n"origin " "1 2 3"\r\n"classname" "node_pathnode"\r\n}\r\n')

    def test_untouched_text_stays(self):
        self.assertEqual(MapFile.parse(self.TEXT).text(), self.TEXT)

    def test_curves_and_materials(self):
        w = MapFile.parse(self.TEXT).world
        self.assertEqual([b.is_patch for b in w.brushes], [False, True])
        self.assertEqual(w.brushes[1].materials(), {"chalk"})

    def test_broken_files_are_refused(self):
        for bad in ("", "hello", 'iwmap 4\n{\n"a" "b"\n', "iwmap 4\n}\n", "iwmap 4\n{\n(what\n}\n"):
            self.assertRaises(MapError, MapFile.parse, bad)


class Shapes(unittest.TestCase):
    def test_box_faces_look_outwards(self):
        b = geo.box((0, 0, 0), (128, 16, 96), "m")
        self.assertEqual(geo.bounds(b), ((0, 0, 0), (128, 16, 96)))
        for f in b.faces:
            n, d = geo.plane(f)
            self.assertLess(geo.dot(n, (64, 8, 48)), d)

    def test_cutting_keeps_the_volume(self):
        def volume(b):
            lo, hi = geo.bounds(b)
            return (hi[0] - lo[0]) * (hi[1] - lo[1]) * (hi[2] - lo[2])
        b = geo.box((0, 0, 0), (128, 128, 128), "m")
        for lo, hi, gone in (((32, 32, 32), (64, 64, 64), 32 ** 3), ((-9, -9, 100), (200, 200, 200), 128 * 128 * 28), ((40, -5, 0), (80, 300, 96), 40 * 128 * 96)):
            self.assertAlmostEqual(sum(map(volume, geo.subtract(b, lo, hi))), 128 ** 3 - gone, places=3)
        self.assertIs(geo.subtract(b, (128, 0, 0), (200, 9, 9))[0], b)

    def test_slanted_brush(self):
        b = geo.box((0, 0, 0), (64, 64, 64), "m")
        s = 2 ** -0.5
        b.faces.append(geo.new_face((s, 0.0, s), 64 * s, "m"))
        self.assertEqual(geo.bounds(b)[1], (64, 64, 64))
        self.assertFalse(geo.is_box(b))
        self.assertEqual(len(geo.polygons(b)[-1]), 4)


class Maps(Case):
    def test_whole_map_has_no_fault(self):
        self.full()
        self.assertEqual(self.do("check_map", map=N), {"result": "nothing found", "found": []})

    def test_starter(self):
        self.do("new_map", map=N, starter=True)
        self.assertEqual(self.do("check_map", map=N)["found"], [])

    def test_leak_is_found_where_it_is(self):
        self.full()
        self.do("cut_box", map=N, mins=[96, 96, 200], maxs=[144, 144, 260])
        f = [x for x in self.do("check_map", map=N)["found"] if "not closed" in x["text"]]
        self.assertEqual(len(f), 1)
        self.assertTrue(abs(f[0]["at"][0] - 120) < 40 and abs(f[0]["at"][1] - 120) < 40 and f[0]["at"][2] > 200, f)

    def test_shared_wall_stands_once(self):
        self.full()
        m = MapFile.load(os.path.join(self.g, "map_source", N + ".map"))
        bbs = [geo.bounds(b) for b in m.world.brushes]
        for i, a in enumerate(bbs):
            for b in bbs[i + 1:]:
                self.assertFalse(kit.overlap(*a, *b), (a, b))

    def test_door_leads_to_its_spawners(self):
        self.full()
        m = MapFile.load(os.path.join(self.g, "map_source", N + ".map"))
        t = m.find(targetname="zombie_door")[0]
        leaf = m.find(targetname=t.get("target"))[0]
        self.assertEqual(len(m.find(targetname=leaf.get("target"))), 2)
        self.assertEqual(len(m.find(targetname="zombie_spawner_init")), 2)
        self.assertEqual(len(m.find(targetname="zombie_door")), 2)

    def test_door_trigger_that_nobody_can_see_is_found(self):
        self.full()
        self.do("add_entity", map=N, keys={"classname": "trigger_use", "targetname": "zombie_door", "target": "d1_leaf", "zombie_cost": 750},
                brush={"mins": [728, 202, 0], "maxs": [824, 298, 112]})
        self.assertIn("inside the door", str(self.do("check_map", map=N)))

    def test_machines_and_textures_look_into_the_room(self):
        self.full()
        m = MapFile.load(os.path.join(self.g, "map_source", N + ".map"))
        yaw = {e.get("model").rsplit("/", 1)[-1]: e.get("angles") for e in m.find(classname="misc_prefab")}
        self.assertEqual(yaw["vending_juggernaut.map"], "0 270 0")  # its front is -y; the room lies to -x
        self.assertEqual(yaw["vending_weapon_upgrade.map"], "0 0 0")  # its front is -x
        for n, sign in (((0, 1, 0), -1), ((0, -1, 0), 1), ((1, 0, 0), 1), ((-1, 0, 0), -1), ((0, 0, 1), 1), ((0, 0, -1), -1)):
            self.assertEqual(float(geo.new_face(tuple(map(float, n)), 8, "m").rest.split()[1]) * sign, 128)

    def test_window_looks_outside_on_every_side(self):
        for side, yaw in (("n", "0"), ("w", "90"), ("s", "180"), ("e", "270")):
            notes, m = {"rooms": {}, "doors": {}}, kit.blank()
            kit.add_room(m, notes, "r", (0, 0, 0), (512, 512, 200))
            kit.add_window(m, notes, "r", side)
            e = [e for e in m.entities if e.get("model").endswith("barricade.map")][0]
            self.assertEqual(e.get("angles"), "0 %s 0" % yaw)
            self.assertFalse(geo.Grid(m).is_solid((e.origin[0], e.origin[1], 40)))

    def test_nothing_is_put_where_something_is_already(self):
        notes, m = {"rooms": {}, "doors": {}}, kit.blank()
        kit.add_room(m, notes, "r", (0, 0, 0), (800, 600, 200))
        kit.add_room(m, notes, "s", (816, 0, 0), (1200, 600, 200))
        kit.add_window(m, notes, "r", "w")
        with self.assertRaisesRegex(MapError, r"a window already\. Free offsets: -264 to -84, 84 to 264\."):
            kit.add_perk(m, notes, "juggernaut", "r", "w")
        kit.add_perk(m, notes, "juggernaut", "r", "w", 84)
        with self.assertRaisesRegex(MapError, "a machine"):
            kit.add_power(m, notes, "r", "w", 100)
        kit.add_doorway(m, notes, "r", "s")
        for name, side in (("r", "e"), ("s", "w")):
            with self.assertRaisesRegex(MapError, "a doorway"):
                kit.add_box(m, notes, name, side)
        kit.add_box(m, notes, "s", "w", 150)
        with self.assertRaisesRegex(MapError, "the mystery box"):
            kit.add_doorway(m, notes, "s", "r", offset=150, name="second")
        kit.add_power(m, notes, "r", "n")

    def test_lamps_cannot_be_blinding(self):
        notes, m = {"rooms": {}, "doors": {}}, kit.blank()
        kit.add_room(m, notes, "r", (0, 0, 0), (512, 512, 200))
        with self.assertRaisesRegex(MapError, "1.5 is normal"):
            kit.light_room(m, notes, "r", 120)
        self.assertEqual(kit.light_room(m, notes, "r"), 4)

    def test_power_handle_is_on_its_panel(self):
        for side, into in (("n", (0, -1)), ("s", (0, 1)), ("e", (-1, 0)), ("w", (1, 0))):
            notes, m = {"rooms": {}, "doors": {}}, kit.blank()
            kit.add_room(m, notes, "r", (0, 0, 0), (512, 512, 200))
            kit.add_power(m, notes, "r", side, 40)
            panel, handle = m.find(classname="misc_model")[0], m.find(targetname="wmm_power_lever")[0]
            self.assertEqual([round(h - p, 1) for h, p in zip(handle.origin, panel.origin)], [7.6 * into[0], 7.6 * into[1], 46])
            self.assertEqual(handle.get("angles").split()[1], panel.get("angles").split()[1])

    def test_undo_brings_all_back(self):
        self.do("new_map", map=N, starter=True)
        path = os.path.join(self.g, "map_source", N + ".map")
        first, notes = read(path), self.do("map_overview", map=N)["rooms"]
        self.do("add_room", map=N, name="x", mins=[1000, 0, 0], maxs=[1200, 200, 200])
        self.do("set_entity", map=N, entity=0, keys={"ambient": "0.3"})
        self.assertEqual(self.do("undo", map=N)["taken_back"], "keys of entity 0")
        self.do("undo", map=N)
        self.assertEqual(read(path), first)
        self.assertEqual(self.do("map_overview", map=N)["rooms"], notes)
        self.assertRaises(MapError, server.call, "undo", {"map": N})

    def test_refused_change_writes_nothing(self):
        self.do("new_map", map=N, starter=True)
        path = os.path.join(self.g, "map_source", N + ".map")
        first = read(path)
        for name, args in (("add_room", dict(name="y", mins=[0, 0, 0], maxs=[200, 200, 200])), ("add_room", dict(name="start", mins=[2000, 0, 0], maxs=[2200, 200, 200])),
                           ("add_window", dict(room="start", side="w")), ("add_perk", dict(perk="juggernaut", room="start", side="n", offset=900)),
                           ("delete_entities", dict(entities=[0])), ("add_room", dict(name="z", mins=[2000, 0, 0], maxs=[2200, 200, 200], wall="none_such")),
                           ("add_entity", dict(keys={"classname": "misc_prefab", "model": "../x.map"})), ("set_entity", dict(entity=1, keys={"a": 'b" "c'}))):
            self.assertRaises(MapError, server.call, name, dict(args, map=N))
        self.assertEqual(read(path), first)

    def test_other_peoples_maps_are_left_alone(self):
        touch(self.g, "zone_source", "nazi_zombie_factory.csv", text="theirs")
        self.assertRaises(MapError, server.call, "new_map", {"map": "nazi_zombie_factory"})
        for bad in ("nazi_zombie_", "mp_x", "nazi_zombie_a/../b", "nazi_zombie_x_patch", "nazi_zombie_A"):
            self.assertRaises(MapError, server.call, "new_map", {"map": bad})
        self.assertRaises(MapError, server.call, "add_path_nodes", {"map": "nazi_zombie_other"})

    def test_scripts(self):
        self.full()
        p = server.Project.open(N)
        self.assertEqual(scripts.write(p, p.load()), [])
        gsc = read(p.files["gsc"])
        self.assertIn('include_zombie_weapon( "zombie_mp40_upgraded", false )', gsc)
        self.assertEqual(gsc.count("{"), gsc.count("}"))
        self.assertLess(gsc.index("level.chest_accessed = 0;"), gsc.index("_zombiemode::main()"))
        self.assertIn("weapon,sp/zombie_mp40\n", read(p.files["zone"]))
        self.assertIn("material,specialty_juggernaut_zombies\n", read(p.files["zone"]))
        self.assertIn("sound,dlc_share,", read(p.files["zone"]))
        self.assertIn("sound,dlc3_vox,", read(p.files["zone"]))
        self.assertEqual(read(p.files["patch"]).splitlines()[1:], ["material,one", "rawfile,maps/one.gsc", "stringtable,mp/two.csv,,"] + scripts.PATCH_TOO)
        with open(p.files["gsc"], "a") as f:
            f.write("// mine\n")
        self.do("set_options", map=N, box_weapons=["ray_gun"])
        p = server.Project.open(N)
        self.assertEqual(scripts.write(p, p.load()), [p.files["gsc"]])
        self.assertIn("// mine", read(p.files["gsc"]))

    def gun(self, name, model="gun_model", **more):
        settings = {"displayName": "", "weaponType": "bullet", "worldModel": model, **more}
        touch(self.g, "raw", "weapons", "sp", name, text="WEAPONFILE" + "".join("\\%s\\%s" % kv for kv in settings.items()))
        touch(self.g, "raw", "xmodel", model)

    def test_any_gun_can_be_sold_on_a_wall(self):
        touch(self.g, "raw", "maps", "_zombiemode_weapons.gsc", text='\tadd_zombie_weapon( "zombie_big", \t&"ZOMBIE_WEAPON_BIG_900", \t\t900,\t"" );\n')
        touch(self.g, "raw", "english", "localizedstrings", "weapon.str", text='REFERENCE           BIG\nLANG_ENGLISH        "Big Gun"\n')
        touch(self.g, "raw", "materials", "mtl_anygun_chalk")
        self.gun("zombie_big", displayName="WEAPON_BIG")
        self.gun("my_gun")
        self.do("new_map", map=N)
        self.do("add_room", map=N, name="r", mins=[0, 0, 0], maxs=[800, 640, 200])
        self.do("set_start", map=N, room="r")
        r = self.do("add_wall_weapon", map=N, weapon="zombie_big", room="r", side="e", outline="mtl_anygun_chalk")
        self.assertEqual((r["name"], r["cost"], r["ammo_cost"]), ("Big Gun", 900, 450))
        for wrong, why in ((dict(), "give a cost"), (dict(cost=55), "multiple of 10"), (dict(cost=100, outline="own"), "no outline"), (dict(cost=100, title='a"b'), "plain letters")):
            with self.assertRaisesRegex(MapError, why):
                server.call("add_wall_weapon", {"map": N, "weapon": "my_gun", "room": "r", "side": "n", **wrong})
        r = self.do("add_wall_weapon", map=N, weapon="my_gun", room="r", side="n", cost=1500)
        self.assertEqual((r["name"], r["outline"]), ("My Gun", "gun"))
        with self.assertRaisesRegex(MapError, "a wall weapon already"):
            server.call("add_wall_weapon", {"map": N, "weapon": "my_gun", "room": "r", "side": "n", "cost": 10, "offset": 40})
        p = server.Project.open(N)
        m = p.load()
        for e in m.entities:  # everything is inside the room, close to its wall
            if e.get("wmm_id") == "wmm_buy_1" and e.classname == "trigger_use":
                lo, hi = geo.bounds(e.brushes[0])
                self.assertTrue(794 <= lo[0] < hi[0] <= 799 and hi[1] - lo[1] >= 28, (lo, hi))
        self.assertEqual(scripts.write(p, m), [])
        gsc, texts = read(p.files["gsc"]), read(p.files["str"])
        self.assertLess(gsc.index('add_zombie_weapon( "my_gun", &"NAZI_ZOMBIE_UNIT_BUY_2", 1500, "", 0, 750 );'), gsc.index("_zombiemode::main()"))
        self.assertNotIn('add_zombie_weapon( "zombie_big"', gsc)
        self.assertGreater(gsc.index('wall_buy( "wmm_buy_1", "zombie_big", 900, 450,'), gsc.index("_zombiemode::main()"))
        self.assertEqual(gsc.count("{"), gsc.count("}"))
        self.assertLess(gsc.index("minus_to_player_score( price )"), gsc.index("weapon_give( weapon )"))
        self.assertIn('"Press & hold &&1 to buy My Gun [Cost: 1500]"', texts)
        self.assertIn("localize,%s\n" % N, read(p.files["zone"]))
        self.assertIn("weapon,sp/my_gun\n", read(p.files["zone"]))

    def model(self, name, boxes, bone=None, weighted=False):
        """A converted model of flat boxes (x0, z0, x1, z1), as the tools write it."""
        def put(folder, file, data):
            touch(self.g, "raw", folder, file)
            with open(os.path.join(self.g, "raw", folder, file), "wb") as f:
                f.write(data)
        put("xmodel", name, struct.pack("<HB6f", 25, 0, *[-20] * 3, *[20] * 3) + b"\0\0" + struct.pack("<f", 0) + name.encode() + b"_LOD0\0\0\0\0\0")
        put("xmodelparts", name + "_LOD0", struct.pack("<3H", 25, 1 if bone else 0, 1) + (struct.pack("<B3f3h", 0, *bone, 0, 0, 0) if bone else b""))
        n, b = 4 * len(boxes), 1 if bone else 0
        data = struct.pack("<HHBHHHH", 25, 1, 0, 0, n, 2 * len(boxes), 0 if weighted else n) + (struct.pack("<H", n) if weighted else struct.pack("<HH", b, 0))
        for x0, z0, x1, z1 in boxes:
            for x, z in ((x0, z0), (x1, z0), (x1, z1), (x0, z1)):
                data += bytes(48) + (struct.pack("<BH", 1, b) if weighted else b"") + struct.pack("<3f", x, 0, z) + (bytes(4) if weighted else b"")
        for i in range(0, n, 4):
            data += struct.pack("<6H", i, i + 1, i + 2, i, i + 2, i + 3)
        put("xmodelsurfs", name + "_LOD0", data)

    def template(self):
        pool = b"unlit\0mp40_chalk\0mp40_chalk_c\0colorMap\0colorTint\0"
        at = lambda w: 0x60 + pool.index(w + b"\0")
        head = bytearray(0x60)
        for spot, word in ((0, b"mp40_chalk"), (4, b"mp40_chalk_c"), (0x34, b"unlit"), (0x40, b"colorMap"), (0x48, b"mp40_chalk_c"), (0x4C, b"colorTint")):
            struct.pack_into("<I", head, spot, at(word))
        for folder, data in (("materials", bytes(head) + pool), ("material_properties", b"props")):
            touch(self.g, "raw", folder, "mp40_chalk")
            with open(os.path.join(self.g, "raw", folder, "mp40_chalk"), "wb") as f:
                f.write(data)

    def test_the_shape_of_a_model_is_read(self):
        from waw_map_mcp import chalk
        self.model("plain", [(-10, 0, 10, 4)])
        self.model("on_bone", [(-10, 0, 10, 4)], bone=(5, 0, 2))
        self.model("weighted", [(-10, 0, 10, 4)], bone=(5, 0, 2), weighted=True)
        size = lambda m: [(min(v[k] for t in chalk.triangles(m) for v in t), max(v[k] for t in chalk.triangles(m) for v in t)) for k in (0, 2)]
        self.assertEqual(size("plain"), [(-10, 10), (0, 4)])
        self.assertEqual(size("on_bone"), [(-5, 15), (2, 6)])
        self.assertEqual(size("weighted"), [(-5, 15), (2, 6)])
        with open(os.path.join(self.g, "raw", "xmodelsurfs", "plain_LOD0"), "ab") as f:
            f.write(b"more")
        with self.assertRaisesRegex(MapError, "cannot be read"):
            chalk.triangles("plain")

    def test_an_outline_goes_around_the_gun(self):
        from waw_map_mcp import chalk
        # a barrel with a grip and a guard: the hole in the guard is not drawn, the picture is not mirrored
        self.model("gun", [(-12, 0, 12, 3), (-10, -8, -7, 0), (-7, -4, -1, -3), (-2, -3, -1, 0)])
        field, half, middle, size, edges = chalk.outline(chalk.triangles("gun"))
        def at(x, z):
            return field[int((middle[1] + size[1] / 2 - z) / size[1] * half[1]) * half[0] + int((x - middle[0] + size[0] / 2) / size[0] * half[0])]
        self.assertEqual(edges, ([-12, -8], [12, 3]))
        self.assertLess(abs(at(5, 3 + chalk.AWAY)), 0.3)
        self.assertLess(at(-4, -1.5), -chalk.WIDE)
        self.assertGreater(at(8, -5), chalk.WIDE)
        self.assertLess(at(-8.5, -5), 0)
        alpha, w, h = chalk.draw(field, half, "gun")
        self.assertEqual((alpha, w, h), chalk.draw(field, half, "gun"))
        self.assertFalse(any(alpha[:w]) or any(alpha[-w:]) or any(alpha[y * w] or alpha[y * w + w - 1] for y in range(h)))
        self.assertTrue(0.02 < sum(a > 7 for a in alpha) / (w * h) < 0.3)
        data = chalk.picture(alpha, w, h)
        ends = struct.unpack_from("<4I", data, 12)
        self.assertEqual((ends[0], ends[0] - ends[1], ends[1] - ends[2]), (len(data), w * h, w * h // 4))
        first = int.from_bytes(data[ends[1]:ends[1] + 8], "little")
        self.assertEqual([first >> 4 * i & 15 for i in range(16)], [alpha[i // 4 * w + i % 4] for i in range(16)])

    def test_a_gun_without_outline_gets_one_drawn(self):
        self.template()
        self.gun("my_gun", model="My_Model")
        self.model("My_Model", [(-4, 0, 20, 3), (-2, -8, 1, 0)])
        self.gun("odd_gun", model="odd_model")
        self.do("new_map", map=N)
        self.do("add_room", map=N, name="r", mins=[0, 0, 0], maxs=[800, 640, 200])
        self.do("set_start", map=N, room="r")
        self.assertEqual(self.do("add_wall_weapon", map=N, weapon="my_gun", room="r", side="n", cost=500)["outline"], "draw")
        r = self.do("add_wall_weapon", map=N, weapon="odd_gun", room="r", side="e", cost=500)
        self.assertEqual(r["outline"], "gun")
        self.assertIn("cannot be read", r["note"])
        with self.assertRaisesRegex(MapError, "cannot be read"):
            server.call("add_wall_weapon", {"map": N, "weapon": "odd_gun", "room": "r", "side": "s", "cost": 500, "outline": "draw"})
        p = server.Project.open(N)
        m = p.load()
        gun = next(e for e in m.entities if e.get("targetname") == "wmm_buy_1_gun")
        self.assertEqual([round(v) for v in gun.origin], [392, 639, 54])  # its middle, not its handle, is at the place
        files = [os.path.join(self.g, "raw", *f) for f in (("materials", "wmm_my_model_chalk"), ("material_properties", "wmm_my_model_chalk"), ("images", "wmm_my_model_chalk_c.iwi"))]
        with open(files[0], "rb") as f:
            self.assertIn(b"wmm_my_model_chalk\0wmm_my_model_chalk_c\0", f.read())
        for f in files:
            os.remove(f)
        scripts.write(p, m)  # a map from another computer: drawn again
        self.assertTrue(all(map(os.path.exists, files)))

    def test_curves_keep_their_shape_when_turned(self):
        from waw_map_mcp import wallbuy
        flat = wallbuy.sheet("chalk", 30, 16)
        self.assertEqual(flat.materials(), {"chalk"})
        self.assertEqual(sum(l.strip() == "(" for l in flat.lines), 3)
        left = next(l.split() for l in flat.lines if l.split()[:2] == ["v", "-15"])
        self.assertEqual(left[5], "0")  # seen from the front the picture starts on the left: not mirrored
        points = [tuple(map(float, l.split()[1:4])) for l in wallbuy.turned(flat, 90, (100, 200, 50)).lines if l.strip().startswith("v ")]
        self.assertEqual({p[0] for p in points}, {100})
        self.assertEqual((min(p[1] for p in points), max(p[1] for p in points), min(p[2] for p in points), max(p[2] for p in points)), (185, 215, 42, 58))

    def test_scripts_alone_are_not_built_for_a_changed_map(self):
        self.do("new_map", map=N, starter=True)
        for f in scripts.patch_files():
            touch(self.g, "raw", *f.split("/"))
        with self.assertRaisesRegex(MapError, "script_only"):
            server.call("build_map", {"map": N, "script_only": True})

    def test_the_game_is_found_with_and_without_the_split_screen_mod(self):
        touch(self.g, "CoDWaW.exe")
        self.assertEqual(play.config.program(), "CoDWaW.exe")
        touch(self.g, "CoDWaW_game.exe")
        self.assertEqual(play.config.program(), "CoDWaW_game.exe")

    def test_status_says_what_is_left_to_set_up(self):
        left = lambda: self.do("status")["to_do"]
        self.assertIn("WAW_GAME", left()[0])
        touch(self.g, "CoDWaW.exe")
        self.assertIn("mod tools", left()[0])
        for t in ("cod2map", "cod2rad", "linker_pc", "CoDWaWRadiant"):
            touch(self.g, "bin", t + ".exe")
        touch(self.g, "sp_tool.exe")
        os.remove(os.path.join(self.g, *LIST))
        self.assertIn("mod tools", left()[0])
        touch(self.g, *LIST, text="rawfile,maps/one.gsc\n")
        self.assertIn("copy_game_files", left()[0])
        for f in scripts.patch_files():
            touch(self.g, "raw", *f.split("/"))
        self.assertEqual(left(), [])

    def test_pictures(self):
        self.full()
        for v in ("top", "side", "front"):
            r = server.call("render_map", {"map": N, "view": v, "mark": [[10, 10, 10]]})
            self.assertEqual(r[0]["mimeType"], "image/png")

    def test_log_reading(self):
        self.assertEqual(play.problems("all\nis well\nCould not load xanim x"), [])
        self.assertTrue(play.problems("x\n******* script runtime error *******\nundefined is not a thing"))
        self.assertTrue(build._lines("File X.map, line 22: MatchToken: got 'a'", r"MatchToken|is missing"))


class Settings(Case):
    def test_settings_come_back_after_a_run_that_was_cut_off(self):
        path = os.path.join(self.tmp.name, "players", "profiles", "x", "config.cfg")
        touch(path, text="mine")
        play._profiles()
        touch(path, text="changed by the game")
        with mock.patch.object(play.config, "games_open", return_value=["CoDWaW_game.exe"]):
            self.assertFalse(play.put_back_left())
        self.assertEqual(read(path), "changed by the game")
        with mock.patch.object(play.config, "games_open", return_value=[]):
            self.assertTrue(play.put_back_left())
            self.assertEqual(read(path), "mine")
            self.assertFalse(play.put_back_left())


class Protocol(Case):
    def test_over_the_wire(self):
        ask = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}}, {"jsonrpc": "2.0", "method": "notifications/initialized"},
               {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "new_map", "arguments": {"map": N}}},
               {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "add_room", "arguments": {"map": N, "name": "a", "mins": [0, 0], "maxs": [9, 9, 9]}}},
               {"jsonrpc": "2.0", "id": 5, "method": "nothing/here"}, {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "play_map", "arguments": {"map": N, "person_agreed": False}}}]
        r = subprocess.run([sys.executable, "-m", "waw_map_mcp"], input="\n".join(map(json.dumps, ask)).encode() + b"\nnot json\n", capture_output=True, cwd=ROOT, timeout=60)
        got = {x["id"]: x for x in map(json.loads, r.stdout.splitlines())}
        self.assertEqual(len(got), 7, r.stderr)
        self.assertEqual(got[1]["result"]["protocolVersion"], "2025-03-26")
        self.assertGreater(len(got[2]["result"]["tools"]), 20)
        self.assertNotIn("isError", got[3]["result"])
        self.assertTrue(got[4]["result"]["isError"])
        self.assertEqual(got[5]["error"]["code"], -32601)
        self.assertTrue(got[6]["result"]["isError"])
        self.assertEqual(r.stderr, b"")


if __name__ == "__main__":
    unittest.main()
