"""Draws the chalk outline of a gun from its own model, in the manner of the game's outlines, and stores it as a material."""
import math
import os
import random
import struct

from .config import in_game
from .mapfile import MapError

SCALE = 12        # picture points per unit, as in the game's outlines
AWAY = 0.75       # how far outside the gun the line runs, in units
WIDE = 0.75       # width of the line
CLOSE = 0.9       # gaps up to twice this are drawn over
TEMPLATES = ("mp40_chalk", "stg44_chalk", "mtl_anygun_chalk")


# ---- the model ----
def _read(*path):
    p = in_game("raw", *path)
    if not os.path.exists(p):
        raise MapError("%s is missing. Convert the model first." % p)
    with open(p, "rb") as f:
        return f.read()


def _text(b, o):
    e = b.index(0, o)
    return b[o:e].decode("latin-1"), e + 1


def _rotate(q, v):
    x, y, z = (a / 32768 for a in q)
    w = math.sqrt(max(0, 1 - x * x - y * y - z * z))
    a, b, c = v
    tx, ty, tz = 2 * (y * c - z * b), 2 * (z * a - x * c), 2 * (x * b - y * a)
    return a + w * tx + y * tz - z * ty, b + w * ty + z * tx - x * tz, c + w * tz + x * ty - y * tx


def triangles(model):
    """The triangles of a converted model (raw/xmodel, version 25), each as three points."""
    try:
        b = _read("xmodel", model)
        if struct.unpack_from("<H", b)[0] != 25:
            raise ValueError("version")
        o = _text(b, _text(b, 27)[1])[1] + 4
        lod = _text(b, o)[0]
        b = _read("xmodelparts", lod)
        _, count, roots = struct.unpack_from("<3H", b)
        bones = [(None, (0, 0, 0), (0, 0, 0))] * roots
        for i in range(count):
            r = struct.unpack_from("<B3f3h", b, 6 + 19 * i)
            if r[0] >= len(bones):
                raise ValueError("bones")
            bones.append((r[0], r[1:4], r[4:]))

        def place(i, v):
            while bones[i][0] is not None:
                v = tuple(p + q for p, q in zip(_rotate(bones[i][2], v), bones[i][1]))
                i = bones[i][0]
            return v

        b = _read("xmodelsurfs", lod)
        o, out = 4, []
        for _ in range(struct.unpack_from("<H", b, 2)[0]):
            verts, faces, rigid, bone = struct.unpack_from("<4H", b, o + 3)
            if rigid not in (0, verts):
                raise ValueError("partly weighted")
            o += 13 if rigid else 11
            points = []
            for _ in range(verts):
                more = 0
                o += 48
                if not rigid:
                    more, bone = struct.unpack_from("<BH", b, o)
                    o += 3
                points.append(place(bone, struct.unpack_from("<3f", b, o)))
                o += 12 + 4 * more
            index = struct.unpack_from("<%dH" % (faces * 3), b, o)
            o += faces * 6
            out += [(points[index[i]], points[index[i + 1]], points[index[i + 2]]) for i in range(0, len(index), 3)]
        if o != len(b) or not out:
            raise ValueError("length")
    except (ValueError, IndexError, struct.error) as e:
        raise MapError("The shape of the model %s cannot be read (%s)." % (model, e))
    return out


# ---- its outline ----
def _distance(mask, w, h):
    """Distance of every point to the nearest set one (exact, in two passes)."""
    far = float((w + h) ** 2)

    def line(f):
        n = len(f)
        v, z, k = [0] * n, [0.0] * (n + 1), 0
        z[0], z[1] = -math.inf, math.inf
        for q in range(1, n):
            while True:
                s = (f[q] + q * q - f[v[k]] - v[k] * v[k]) / (2 * (q - v[k]))
                if s > z[k]:
                    break
                k -= 1
            k += 1
            v[k], z[k], z[k + 1] = q, s, math.inf
        k, out = 0, [0.0] * n
        for q in range(n):
            while z[k + 1] < q:
                k += 1
            out[q] = (q - v[k]) ** 2 + f[v[k]]
        return out

    rows = [line([0.0 if x else far for x in mask[y * w:y * w + w]]) for y in range(h)]
    columns = [line(list(c)) for c in zip(*rows)]
    return [math.sqrt(x) for row in zip(*columns) for x in row]


def _fill(faces, left, top, scale, w, h):
    """The gun's shadow on the wall: x to the right, z up."""
    mask = bytearray(w * h)
    for t in faces:
        p = [((v[0] - left) * scale, (top - v[2]) * scale) for v in t]
        y0, y1 = min(a[1] for a in p), max(a[1] for a in p)
        for y in range(max(0, round(y0)), min(h - 1, round(y1)) + 1):
            at = min(max(y, y0), y1)
            xs = []
            for (ax, ay), (bx, by) in zip(p, p[1:] + p[:1]):
                if min(ay, by) <= at <= max(ay, by):
                    xs += [ax, bx] if ay == by else [ax + (bx - ax) * (at - ay) / (by - ay)]
            if xs:
                a, b = max(0, round(min(xs))), min(w - 1, round(max(xs)))
                if a <= b:
                    mask[y * w + a:y * w + b + 1] = b"\1" * (b + 1 - a)
    return mask


def _outside(mask, w, h):
    """Everything that is reached from the border, so holes such as a trigger guard belong to the gun."""
    out, todo = bytearray(w * h), [0]
    out[0] = 1
    while todo:
        i = todo.pop()
        x = i % w
        for j, ok in ((i - 1, x > 0), (i + 1, x < w - 1), (i - w, i >= w), (i + w, i < w * (h - 1))):
            if ok and not out[j] and not mask[j]:
                out[j] = 1
                todo.append(j)
    return out


def outline(faces):
    """Signed distance to the line, at half the picture's size, with the picture's place and size in units."""
    lo = [min(v[k] for t in faces for v in t) for k in (0, 2)]
    hi = [max(v[k] for t in faces for v in t) for k in (0, 2)]
    if max(hi[0] - lo[0], hi[1] - lo[1]) < 1:
        raise MapError("The model is too small to draw.")
    room = 2 * (AWAY + WIDE + CLOSE)
    need = [hi[i] - lo[i] + room for i in (0, 1)]
    scale = min(SCALE, 1024 / need[0], 512 / need[1])
    size = [next(s for s in (64, 128, 256, 512, 1024) if s >= n * scale - 0.01) for n in need]
    w, h, s = size[0] // 2, size[1] // 2, scale / 2
    middle = [(lo[i] + hi[i]) / 2 for i in (0, 1)]
    mask = _fill(faces, middle[0] - w / 2 / s, middle[1] + h / 2 / s, s, w, h)
    near = _distance(mask, w, h)
    out = _outside(bytearray(d <= CLOSE * s for d in near), w, h)
    # Back to the gun's edge from the closed shape, then out again by AWAY: small gaps stay closed, corners get round.
    shape = bytearray(d > CLOSE * s for d in _distance(out, w, h))
    a, b = _distance(shape, w, h), _distance(bytearray(not x for x in shape), w, h)
    field = [(p - q) / s - AWAY for p, q in zip(a, b)]
    for _ in range(2):
        field = _soft(field, w, h)
    return field, (w, h), middle, (size[0] / scale, size[1] / scale), (lo, hi)


def _soft(f, w, h):
    """An average over 5 x 5 points."""
    def pass_(rows):
        out = []
        for r in rows:
            e = [r[0]] * 2 + list(r) + [r[-1]] * 2
            out.append([(e[i] + e[i + 1] + e[i + 2] + e[i + 3] + e[i + 4]) / 5 for i in range(len(r))])
        return out
    rows = pass_([f[y * w:y * w + w] for y in range(h)])
    return [v for row in zip(*pass_(zip(*rows))) for v in row]


# ---- chalk ----
def _noise(rnd, w, h, step):
    """Smooth noise between -1 and 1."""
    cw, ch = w // step + 2, h // step + 2
    grid = [[rnd.uniform(-1, 1) for _ in range(cw)] for _ in range(ch)]
    ease = [(i / step) ** 2 * (3 - 2 * i / step) for i in range(step)]

    def at(x, y):
        gx, gy, fx, fy = x // step, y // step, ease[x % step], ease[y % step]
        a, b = grid[gy], grid[gy + 1]
        return (a[gx] * (1 - fx) + a[gx + 1] * fx) * (1 - fy) + (b[gx] * (1 - fx) + b[gx + 1] * fx) * fy
    return at


def draw(field, size, seed):
    """Opacity (0 to 15) of every point of the picture."""
    w, h = size
    rnd = random.Random(seed)
    W, H = 2 * w, 2 * h
    wave, thick, worn = _noise(rnd, W, H, 56), _noise(rnd, W, H, 40), _noise(rnd, W, H, 28)
    out = bytearray(W * H)
    for y in range(2, H - 2):
        for x in range(2, W - 2):
            d = field[(y >> 1) * w + (x >> 1)]
            if abs(d) > WIDE:
                continue
            x1, y1 = min(w - 1, (x >> 1) + (x & 1)), min(h - 1, (y >> 1) + (y & 1))
            d = (d + field[(y >> 1) * w + x1] + field[y1 * w + (x >> 1)] + field[y1 * w + x1]) / 4
            d = abs(d + 0.12 * wave(x, y)) - WIDE / 2 * (1 + 0.2 * thick(x, y)) + rnd.uniform(-0.07, 0.07)
            v = min(1, max(0, 0.5 - d * SCALE / 2.2))
            if v:
                v *= rnd.uniform(0.82, 1)
                if rnd.random() < 0.08 + 0.12 * worn(x, y):
                    v *= rnd.uniform(0, 0.6)
                out[y * W + x] = round(15 * v)
    return out, W, H


def iwi(alpha, w, h):
    """The game's picture format (IWi 6, DXT3) with all smaller sizes: white, with the drawing as opacity."""
    levels = []
    while True:
        data = bytearray()
        for by in range(0, max(h, 4), 4):
            for bx in range(0, max(w, 4), 4):
                bits = 0
                for i in range(16):
                    x, y = bx + i % 4, by + i // 4
                    if x < w and y < h:
                        bits |= alpha[y * w + x] << 4 * i
                data += struct.pack("<QHHI", bits, 0xF7BE, 0xF7BE, 0)
        levels.append(bytes(data))
        if w == h == 1:
            break
        nw, nh = max(1, w // 2), max(1, h // 2)
        sx, sy = w // nw, h // nh
        alpha = bytearray(round(sum(alpha[(y * sy + j) * w + x * sx + i] for j in range(sy) for i in range(sx)) / (sx * sy)) for y in range(nh) for x in range(nw))
        w, h = nw, nh
    levels.reverse()  # the smallest comes first
    ends = [28 + sum(map(len, levels[:len(levels) - k])) for k in range(4)]
    return ends, b"".join(levels)


def picture(alpha, w, h):
    ends, data = iwi(alpha, w, h)
    return b"IWi\x06" + struct.pack("<BB3H4I", 12, 0, w, h, 1, *ends) + data


def material(name):
    """A material like the game's outlines, read from one of the installed tools, with our name and picture."""
    for t in TEMPLATES:
        try:
            b, p = _read("materials", t), _read("material_properties", t)
        except MapError:
            continue
        spots = (0, 4, 0x34, 0x40, 0x48, 0x4C)
        if len(b) > 0x60 and struct.unpack_from("<I", b, 0x34)[0] == 0x60:
            words = [_text(b, struct.unpack_from("<I", b, s)[0])[0] for s in spots]
            if words[0] == t and words[1] == words[4] and words[2:4] + words[5:] == ["unlit", "colorMap", "colorTint"]:
                head, pool, where = bytearray(b[:0x60]), b"", {}
                for s, word in zip(spots, (name, name + "_c", "unlit", "colorMap", name + "_c", "colorTint")):
                    if word not in where:
                        where[word] = 0x60 + len(pool)
                        pool += word.encode("ascii") + b"\0"
                    struct.pack_into("<I", head, s, where[word])
                return bytes(head) + pool, p
    raise MapError("None of the tools' outlines (%s) is there to take the material's settings from." % ", ".join(TEMPLATES))


def make(model):
    """Draws the outline and stores it in raw. Returns the material, the middle and size of the picture and the gun's edges."""
    field, half, middle, size, edges = outline(triangles(model))
    name = "wmm_%s_chalk" % model.lower()
    if len(name) > 60:
        raise MapError("The model's name %s is too long for an outline." % model)
    mtl, properties = material(name)
    for folder, file, data in (("materials", name, mtl), ("material_properties", name, properties), ("images", name + "_c.iwi", picture(*draw(field, half, model)))):
        path = in_game("raw", folder, file)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
    return name, middle, size, edges
