"""A plan of the map as a PNG, drawn without any library."""
import math
import struct
import zlib

from . import geometry as geo

FONT = {"A": "75755", "B": "65656", "C": "74447", "D": "65556", "E": "74647", "F": "74644", "G": "74557", "H": "55755", "I": "72227", "J": "11157", "K": "55655",
             "L": "44447", "M": "57755", "N": "75555", "O": "75557", "P": "75744", "Q": "75573", "R": "75655", "S": "74717", "T": "72222", "U": "55557", "V": "55552",
             "W": "55775", "X": "55255", "Y": "55222", "Z": "71247", "0": "75557", "1": "26227", "2": "71747", "3": "71317", "4": "55711", "5": "74717", "6": "74757",
             "7": "71122", "8": "75757", "9": "75717", "-": "00700", "_": "00007", ".": "00002", "+": "02720", " ": "00000"}
COLOURS = [("info_player_start", (60, 220, 90), "START"), ("actor_", (230, 60, 60), "Z"), ("light", (250, 220, 90), ""), ("node_", (90, 120, 160), ""),
           ("reflection_probe", (170, 120, 230), "")]


class Picture:
    def __init__(self, w, h, back):
        self.w, self.h = w, h
        self.d = bytearray(bytes(back) * (w * h))

    def dot(self, x, y, c):
        if 0 <= x < self.w and 0 <= y < self.h:
            self.d[3 * (y * self.w + x):3 * (y * self.w + x) + 3] = bytes(c)

    def rect(self, x0, y0, x1, y1, c):
        x0, x1 = max(0, min(x0, x1)), min(self.w, max(x0, x1))
        for y in range(max(0, min(y0, y1)), min(self.h, max(y0, y1))):
            if x1 > x0:
                self.d[3 * (y * self.w + x0):3 * (y * self.w + x1)] = bytes(c) * (x1 - x0)

    def line(self, a, b, c):
        n = max(1, int(max(abs(b[0] - a[0]), abs(b[1] - a[1]))))
        for i in range(n + 1):
            self.dot(round(a[0] + (b[0] - a[0]) * i / n), round(a[1] + (b[1] - a[1]) * i / n), c)

    def poly(self, pts, c):
        ys = [p[1] for p in pts]
        for y in range(max(0, math.floor(min(ys))), min(self.h, math.ceil(max(ys)) + 1)):
            xs = []
            for i, p in enumerate(pts):
                q = pts[(i + 1) % len(pts)]
                if (p[1] <= y + 0.5) != (q[1] <= y + 0.5):
                    xs.append(p[0] + (y + 0.5 - p[1]) * (q[0] - p[0]) / (q[1] - p[1]))
            if len(xs) >= 2:
                self.rect(round(min(xs)), y, max(round(max(xs)), round(min(xs)) + 1), y + 1, c)

    def text(self, x, y, s, c, size=2):
        for ch in s.upper():
            for r, row in enumerate(FONT.get(ch, "77777").ljust(5, "0")[:5]):
                for k in range(3):
                    if int(row) >> (2 - k) & 1:
                        self.rect(x + k * size, y + r * size, x + (k + 1) * size, y + (r + 1) * size, c)
            x += 4 * size

    def png(self):
        rows = b"".join(b"\0" + bytes(self.d[3 * self.w * y:3 * self.w * (y + 1)]) for y in range(self.h))
        part = lambda t, b: struct.pack(">I", len(b)) + t + b + struct.pack(">I", zlib.crc32(t + b))
        return b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", self.w, self.h, 8, 2, 0, 0, 0)) + part(b"IDAT", zlib.compress(rows, 6)) + part(b"IEND", b"")


def section(brush, axis, at):
    """The outline of a brush where a plane cuts it."""
    pts = []
    for poly in geo.polygons(brush):
        for i, p in enumerate(poly):
            q = poly[(i + 1) % len(poly)]
            if (p[axis] - at) * (q[axis] - at) < 0:
                t = (at - p[axis]) / (q[axis] - p[axis])
                pts.append(tuple(p[k] + t * (q[k] - p[k]) for k in range(3) if k != axis))
    if len(pts) < 3:
        return []
    mx, my = sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)
    return sorted(set((round(x, 3), round(y, 3)) for x, y in pts), key=lambda p: math.atan2(p[1] - my, p[0] - mx))


def draw(m, notes, view="top", at=None, size=1000, mark=None):
    """view: "top" (cut at height at), "side" (seen along y, cut at y = at) or "front" (seen along x, cut at x = at)."""
    axis = {"top": 2, "side": 1, "front": 0}[view]
    flat = [k for k in range(3) if k != axis]
    everything = [(b, geo.bounds(b), e) for e in m.entities for b in e.brushes if not b.is_patch]
    everything = [x for x in everything if x[1]]
    pts = [p for _, bb, _ in everything for p in bb] or [(-256.0,) * 3, (256.0,) * 3]
    lo, hi = [min(p[k] for p in pts) for k in range(3)], [max(p[k] for p in pts) for k in range(3)]
    if at is None:
        starts = m.find(classname="info_player_start")
        o = starts[0].origin if starts and starts[0].origin else [(lo[k] + hi[k]) / 2 for k in range(3)]
        at = o[2] + 44 if view == "top" else o[axis]
    at += 0.013  # not exactly on a face
    u, v = flat
    scale = min((size - 60) / (hi[u] - lo[u] + 1), (size - 60) / (hi[v] - lo[v] + 1))
    w, h = int((hi[u] - lo[u]) * scale) + 60, int((hi[v] - lo[v]) * scale) + 60
    pic = Picture(max(w, 220), max(h, 120), (24, 27, 33))
    to = lambda p: (30 + (p[0] - lo[u]) * scale, pic.h - 30 - (p[1] - lo[v]) * scale)
    for name, r in notes["rooms"].items():
        if r["mins"][axis] <= at <= r["maxs"][axis]:
            a, b = to((r["mins"][u], r["mins"][v])), to((r["maxs"][u], r["maxs"][v]))
            pic.rect(round(a[0]), round(b[1]), round(b[0]), round(a[1]), (56, 72, 92) if r["sky"] else (60, 62, 68))
    step = 256 if 256 * scale > 24 else 1024
    for k, line in ((u, 0), (v, 1)):
        g = math.ceil(lo[k] / step) * step
        while g <= hi[k]:
            a, b = (to((g, lo[v])), to((g, hi[v]))) if line == 0 else (to((lo[u], g)), to((hi[u], g)))
            pic.line(a, b, (44, 48, 56))
            pic.text(round(a[0]) + 2, pic.h - 14, str(int(g)), (120, 126, 138), 2) if line == 0 else pic.text(1, round(a[1]) - 5, str(int(g)), (120, 126, 138), 1)
            g += step
    for b, bb, e in everything:
        if not bb[0][axis] < at < bb[1][axis]:
            continue
        s = section(b, axis, at)
        if len(s) < 3:
            continue
        door, trigger = e.classname == "script_brushmodel", e.classname.startswith("trigger")
        s = [to(p) for p in s]
        if trigger:
            for i, p in enumerate(s):
                pic.line(p, s[(i + 1) % len(s)], (240, 150, 60))
        else:
            pic.poly(s, (240, 150, 60) if door else (176, 180, 188) if geo.closes(b) else (100, 110, 124))
    for e in m.entities:
        o = e.origin
        if not o or e.brushes:
            continue
        x, y = map(round, to((o[u], o[v])))
        c, label = next(((c, l) for start, c, l in COLOURS if e.classname.startswith(start)), (None, ""))
        if e.classname == "misc_prefab":
            c, label = (90, 200, 240), e.get("model").rsplit("/", 1)[-1][:-4].replace("vending_", "").replace("weapon_upgrade_", "").replace("factory_barricade", "window")
        elif e.classname in ("script_model", "misc_model"):
            c, label = (200, 160, 220), e.get("model").replace("zombie_", "")
        if c is None:
            continue
        r = 1 if e.classname.startswith("node_") else 3
        pic.rect(x - r, y - r, x + r + 1, y + r + 1, c)
        if e.get("angles") and r > 1 and view == "top":
            p = e.get("model")
            front = 180 if "vending_weapon" in p else 270 if "vending" in p or "weapon_upgrade_" in p else 90 if "barricade" in p or "lever" in p else 0
            a = math.radians(float(e.get("angles").split()[1]) + front)
            pic.line((x, y), (x + 14 * math.cos(a), y - 14 * math.sin(a)), c)
        wide = 8 * len(label)
        pic.text(x + 6 if x + 6 + wide < pic.w else x - 6 - wide, y - 4, label, c, 2)
    for name, r in notes["rooms"].items():
        if r["mins"][axis] <= at <= r["maxs"][axis]:
            x, y = to((r["mins"][u], r["maxs"][v]))
            pic.text(round(x) + 6, round(y) + 6, name, (235, 238, 244), 2)
    for p in mark or []:
        x, y = map(round, to((p[u], p[v])))
        for d in range(-9, 10):
            for t in (-1, 0, 1):
                pic.dot(x + d + t, y + d, (255, 40, 90))
                pic.dot(x + d + t, y - d, (255, 40, 90))
    return pic.png(), round(at)
