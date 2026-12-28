"""Brushes as convex solids: planes, corners, cutting, and a coarse grid that finds leaks before the compiler does."""
from collections import deque

from .mapfile import Brush, Face, MapError, TEXTURE

EPS = 0.02
LIMIT = 65536.0
# Materials that let light, players or the inside of the map through: they do not close a map.
OPEN = ("trigger", "clip", "portal", "lightgrid", "hint", "skip", "traverse", "ladder", "mantle", "volume", "light_grid")


def sub(a, b): return (a[0] - b[0], a[1] - b[1], a[2] - b[2])
def dot(a, b): return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
def cross(a, b): return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def plane(face):
    """Outward direction and distance; the game's order of points gives cross(p3 - p1, p2 - p1)."""
    a, b, c = face.points
    n = cross(sub(c, a), sub(b, a))
    size = dot(n, n) ** 0.5
    if size < 1e-9:
        return None
    n = (n[0] / size, n[1] / size, n[2] / size)
    return n, dot(n, a)


def _basis(n):
    axis = min(range(3), key=lambda i: abs(n[i]))
    u = cross(n, tuple(1.0 if i == axis else 0.0 for i in range(3)))
    size = dot(u, u) ** 0.5
    u = tuple(x / size for x in u)
    return u, cross(n, u)


def new_face(n, d, material, size=128):
    u, v = _basis(n)
    a = tuple(n[i] * d for i in range(3))
    b = tuple(a[i] + 64 * u[i] for i in range(3))
    c = tuple(a[i] + 64 * v[i] for i in range(3))
    axis = max(range(3), key=lambda i: abs(n[i]))
    mirrored = n[axis] < 0 if axis != 1 else n[axis] > 0  # seen from inside a room these sides would show writing the wrong way round
    face = Face([a, b, c], TEXTURE.format(material, -size if mirrored else size, size))
    if dot(plane(face)[0], n) < 0:
        face.points = [a, c, b]
    return face


def _clip(poly, n, d):
    out = []
    for i, p in enumerate(poly):
        q = poly[(i + 1) % len(poly)]
        dp, dq = dot(n, p) - d, dot(n, q) - d
        if dp <= EPS:
            out.append(p)
        if (dp < -EPS and dq > EPS) or (dp > EPS and dq < -EPS):
            t = dp / (dp - dq)
            out.append(tuple(p[k] + t * (q[k] - p[k]) for k in range(3)))
    return out


def polygons(brush):
    """The visible outline of every face; an empty list for a face that does not count."""
    planes = [plane(f) for f in brush.faces]
    result = []
    for i, pl in enumerate(planes):
        if pl is None:
            result.append([])
            continue
        n, d = pl
        u, v = _basis(n)
        o = tuple(n[k] * d for k in range(3))
        poly = [tuple(o[k] + LIMIT * (su * u[k] + sv * v[k]) for k in range(3)) for su, sv in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        for j, other in enumerate(planes):
            if j == i or other is None or not poly:
                continue
            if dot(other[0], n) > 1 - 1e-6 and abs(other[1] - d) < EPS:
                if j < i:
                    poly = []  # the same plane twice
                continue
            poly = _clip(poly, *other)
        result.append(poly if len(poly) >= 3 else [])
    return result


def bounds(brush):
    pts = [p for poly in polygons(brush) for p in poly]
    if len(pts) < 4:
        return None
    lo, hi = tuple(min(p[i] for p in pts) for i in range(3)), tuple(max(p[i] for p in pts) for i in range(3))
    if min(hi[i] - lo[i] for i in range(3)) < EPS or max(hi) >= LIMIT or min(lo) <= -LIMIT:
        return None  # flat, or open to one side
    return lo, hi


def is_box(brush):
    return len(brush.faces) == 6 and all(pl and max(map(abs, pl[0])) > 1 - 1e-6 for pl in map(plane, brush.faces))


def box(mins, maxs, material, size=128, faces=None):
    """faces: other materials for single sides, keys "top", "bottom", "n", "s", "e", "w"."""
    if any(maxs[i] - mins[i] < 1 for i in range(3)):
        raise MapError("A box needs at least 1 unit on every side: %s to %s" % (mins, maxs))
    faces = faces or {}
    out = []
    for name, axis, sign in (("bottom", 2, -1), ("top", 2, 1), ("s", 1, -1), ("e", 0, 1), ("n", 1, 1), ("w", 0, -1)):
        n = tuple(float(sign) if i == axis else 0.0 for i in range(3))
        out.append(new_face(n, maxs[axis] if sign > 0 else -mins[axis], faces.get(name, material), size))
    return Brush(out)


def _tidy(brush):
    keep = [f for f, poly in zip(brush.faces, polygons(brush)) if poly]
    result = Brush(keep, list(brush.lines))
    return result if len(keep) >= 4 and bounds(result) else None


def subtract(brush, mins, maxs, material=None):
    """What is left of a brush when a box is cut out of it."""
    b = bounds(brush)
    if b is None or any(b[0][i] >= maxs[i] - EPS or b[1][i] <= mins[i] + EPS for i in range(3)):
        return [brush]
    material = material or brush.faces[0].material
    rest, out = brush, []
    for axis in range(3):
        for sign in (-1, 1):
            n = tuple(float(sign) if i == axis else 0.0 for i in range(3))
            d = maxs[axis] if sign > 0 else -mins[axis]
            back = tuple(-x for x in n)
            piece = _tidy(Brush(rest.faces + [new_face(back, -d, material)], list(rest.lines)))  # beyond this side
            if piece:
                out.append(piece)
            rest = _tidy(Brush(rest.faces + [new_face(n, d, material)], list(rest.lines)))
            if rest is None:
                return out if out else [brush]
    return out


def closes(brush):
    if brush.is_patch or "detail" in brush.contents or "nonColliding" in brush.contents:
        return False
    return not all(m.lower().startswith(OPEN) for m in brush.materials())


class Grid:
    """Which cells of the map are solid. Entities made of brushes (doors, triggers) do not close a map."""

    def __init__(self, mapfile, cell=16, most=5_000_000):
        self.brushes = []
        for e in mapfile.entities:
            if e.classname in ("worldspawn", "func_group"):
                for b in e.brushes:
                    if closes(b):
                        bb = bounds(b)
                        if bb:
                            self.brushes.append((b, bb))
        if not self.brushes:
            raise MapError("The map has no walls yet.")
        lo = [min(bb[0][i] for _, bb in self.brushes) for i in range(3)]
        hi = [max(bb[1][i] for _, bb in self.brushes) for i in range(3)]
        while True:
            self.cell = cell
            self.lo = [(int(lo[i] // cell) - 2) * cell for i in range(3)]
            self.n = [int((hi[i] - self.lo[i]) // cell) + 3 for i in range(3)]
            if self.n[0] * self.n[1] * self.n[2] <= most:
                break
            cell *= 2
        self.solid = bytearray(self.n[0] * self.n[1] * self.n[2])
        for b, bb in self.brushes:
            self._fill(b, bb)

    def index(self, i, j, k): return (k * self.n[1] + j) * self.n[0] + i
    def at(self, p): return tuple(int((p[i] - self.lo[i]) // self.cell) for i in range(3))
    def centre(self, c): return tuple(self.lo[i] + (c[i] + 0.5) * self.cell for i in range(3))
    def inside(self, c): return all(0 <= c[i] < self.n[i] for i in range(3))

    def _span(self, a, b, axis):
        first = int(-(-(a - self.lo[axis] - self.cell / 2 - EPS) // self.cell))
        last = int((b - self.lo[axis] - self.cell / 2 + EPS) // self.cell)
        if first > last:  # thinner than a cell: the one it stands in
            first = last = int(((a + b) / 2 - self.lo[axis]) // self.cell)
        return max(first, 0), min(last, self.n[axis] - 1)

    def _fill(self, brush, bb):
        (i0, i1), (j0, j1), (k0, k1) = (self._span(bb[0][a], bb[1][a], a) for a in range(3))
        planes = None if is_box(brush) else [plane(f) for f in brush.faces if plane(f)]
        slack = self.cell * 0.3
        for k in range(k0, k1 + 1):
            for j in range(j0, j1 + 1):
                start = self.index(i0, j, k)
                if planes is None:
                    self.solid[start:start + i1 - i0 + 1] = b"\1" * (i1 - i0 + 1)
                else:
                    for i in range(i0, i1 + 1):
                        c = self.centre((i, j, k))
                        if all(dot(n, c) - d <= slack for n, d in planes):
                            self.solid[start + i - i0] = 1

    def is_solid(self, p):
        c = self.at(p)
        return self.inside(c) and bool(self.solid[self.index(*c)])

    def flood(self, start):
        """All open cells that can be reached, and the way out if there is one (then the map leaks)."""
        c = self.at(start)
        if not self.inside(c):
            return {}, [tuple(start)]
        if self.solid[self.index(*c)]:
            return {}, None
        came, todo = {c: None}, deque([c])
        while todo:
            c = todo.popleft()
            if any(c[i] in (0, self.n[i] - 1) for i in range(3)):
                way = []
                while c is not None:
                    way.append(self.centre(c))
                    c = came[c]
                return came, way[::-1]
            for axis in range(3):
                for step in (-1, 1):
                    d = list(c)
                    d[axis] += step
                    d = tuple(d)
                    if d not in came and not self.solid[self.index(*d)]:
                        came[d] = c
                        todo.append(d)
        return came, None

    def leaves_at(self, way):
        """Where the way out goes through the shell: its last point that still has something solid above and below or on two sides."""
        best = way[-1]
        for p in way:
            c = self.at(p)
            walls = 0
            for axis in range(3):
                for step in (-1, 1):
                    d = list(c)
                    d[axis] += step
                    if self.inside(d) and self.solid[self.index(*d)]:
                        walls += 1
            if walls:
                best = p
        return best

    def floor(self, x, y, top, bottom, room=72, side=16):
        """Height of the highest floor between top and bottom where somebody can stand at x, y; None if there is none."""
        i, j, k = self.at((x, y, top))
        low = self.at((x, y, bottom))[2]
        need = max(1, int(room // self.cell))
        reach = int(-(-side // self.cell))
        k = min(k, self.n[2] - 1)
        free = 0
        while k >= max(low, 0):
            if not (0 <= i < self.n[0] and 0 <= j < self.n[1]):
                return None
            if self.solid[self.index(i, j, k)]:
                if free >= need:
                    z = max((bb[1][2] for _, bb in self.brushes if bb[0][0] - EPS <= x <= bb[1][0] + EPS and bb[0][1] - EPS <= y <= bb[1][1] + EPS
                             and abs(bb[1][2] - (self.lo[2] + (k + 1) * self.cell)) <= self.cell), default=self.lo[2] + (k + 1) * self.cell)
                    for di in range(-reach, reach + 1):
                        for dj in range(-reach, reach + 1):
                            c = (i + di, j + dj, k + 2)
                            if self.inside(c) and self.solid[self.index(*c)]:
                                return None
                    return z
                free = 0
            else:
                free += 1
            k -= 1
        return None
