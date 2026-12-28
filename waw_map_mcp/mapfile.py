"""Reads and writes "iwmap 4" text files. What nobody changed is written back as it was read."""
import re

HEAD = ["iwmap 4", '"000_Global" flags  active', '"The Map" flags ']
_KV = re.compile(r'^\s*"([^"]*)"\s*"([^"]*)"\s*$')
_POINT = r"\(\s*(\S+)\s+(\S+)\s+(\S+)\s*\)\s*"
_FACE = re.compile(r"^\s*" + _POINT * 3 + r"(.*)$")
TEXTURE = "{} {} {} 0 0 0 0 lightmap_gray 16384 16384 0 0 0 0"


class MapError(Exception):
    """Something the caller can put right; the text says what."""


def num(v):
    r = round(v, 4)
    return str(int(r)) if r == int(r) else repr(r)


class Face:
    __slots__ = ("points", "rest", "raw")

    def __init__(self, points, rest, raw=None):
        self.points, self.rest, self.raw = points, rest, raw

    @property
    def material(self):
        return self.rest.split(None, 1)[0] if self.rest.split() else ""

    def text(self):
        if self.raw is not None:
            return self.raw
        return " " + " ".join("( %s %s %s )" % tuple(map(num, p)) for p in self.points) + " " + self.rest


class Brush:
    """A convex solid (faces), or a curve or mesh, kept as text (faces is empty)."""
    __slots__ = ("lines", "faces")

    def __init__(self, faces=None, lines=None):
        self.faces, self.lines = faces or [], lines or []

    @property
    def is_patch(self):
        return not self.faces

    @property
    def contents(self):
        return " ".join(l.strip() for l in self.lines if l.strip().startswith("contents")) if self.faces else ""

    def materials(self):
        if self.faces:
            return {f.material for f in self.faces}
        body = [l.strip() for l in self.lines]
        for i, l in enumerate(body):
            if l in ("curve", "mesh"):
                for m in body[i + 1:]:
                    if m and m != "{" and not m.startswith(("contents", "toolFlags", "smoothing")):
                        return {m.split()[0]}
        return set()

    def out(self):
        return ["{"] + self.lines + [f.text() for f in self.faces] + ["}"]


class Entity:
    def __init__(self, keys=None, brushes=None):
        self.pairs = list(keys.items()) if isinstance(keys, dict) else list(keys or [])
        self.brushes = brushes or []
        self.other = []  # the editor's own lines, such as the layer

    def get(self, key, default=""):
        for k, v in self.pairs:
            if k == key:
                return v
        return default

    def set(self, key, value):
        for text in (key, str(value)):
            if '"' in text or "\n" in text or "\r" in text:
                raise MapError("Keys and values cannot contain quotes or line breaks.")
        for i, (k, _) in enumerate(self.pairs):
            if k == key:
                self.pairs[i] = (k, str(value))
                return
        self.pairs.append((key, str(value)))

    def unset(self, key):
        self.pairs = [(k, v) for k, v in self.pairs if k != key]

    @property
    def classname(self):
        return self.get("classname")

    @property
    def origin(self):
        try:
            o = tuple(float(x) for x in self.get("origin").split())
        except ValueError:
            return None
        return o if len(o) == 3 else None


class MapFile:
    def __init__(self, head=None, entities=None):
        self.head, self.entities = head or list(HEAD), entities or []

    @property
    def world(self):
        for e in self.entities:
            if e.classname == "worldspawn":
                return e
        raise MapError("The map has no worldspawn entity.")

    def find(self, **keys):
        return [e for e in self.entities if all(e.get(k) == v for k, v in keys.items())]

    def add(self, classname, brushes=None, **keys):
        e = Entity([], brushes)
        for k, v in keys.items():
            if v is not None:
                e.set(k, v)
        e.set("classname", classname)
        self.entities.append(e)
        return e

    @classmethod
    def parse(cls, text):
        lines = text.splitlines()
        head, entities, entity, block, depth = [], [], None, None, 0
        for n, line in enumerate(lines, 1):
            s = line.strip()
            if depth >= 2:  # inside a brush
                if s == "}":
                    depth -= 1
                    if depth == 1:
                        entity.brushes.append(cls._brush(block))
                        block = None
                        continue
                elif s == "{":
                    depth += 1
                block.append(line)
            elif s == "{":
                depth += 1
                if depth == 1:
                    entity = Entity()
                    entities.append(entity)
                else:
                    block = []
            elif s == "}":
                if depth == 0:
                    raise MapError("Line %d: a closing brace too many." % n)
                depth -= 1
            elif depth == 1:
                m = _KV.match(line)
                if m:
                    entity.pairs.append((m[1], m[2]))
                elif re.match(r"[A-Za-z]", s):
                    entity.other.append(line)
                elif s and not s.startswith("//"):
                    raise MapError("Line %d is neither a key nor a brush: %s" % (n, s[:80]))
            elif not entities and s and not s.startswith("//"):
                head.append(line)
        if depth:
            raise MapError("The file ends in the middle of an entity or brush.")
        if not head or not head[0].strip().startswith("iwmap"):
            raise MapError('Not a Call of Duty map: the first line must be "iwmap 4".')
        return cls(head, entities)

    @staticmethod
    def _brush(block):
        block = [l for l in block if l.strip() and not l.strip().startswith("//")]
        faces, other = [], []
        nested = any(l.strip() == "{" for l in block)
        for l in block:
            m = None if nested else _FACE.match(l)
            if m:
                v = [float(x) for x in m.groups()[:9]]
                faces.append(Face([tuple(v[0:3]), tuple(v[3:6]), tuple(v[6:9])], m[10], l))
            else:
                other.append(l)
        return Brush(faces, other)

    def text(self):
        out = list(self.head)
        for i, e in enumerate(self.entities):
            out += ["// entity %d" % i, "{"] + e.other + ['"%s" "%s"' % p for p in e.pairs]
            for j, b in enumerate(e.brushes):
                out += ["// brush %d" % j] + b.out()
            out.append("}")
        return "\r\n".join(out) + "\r\n"

    @classmethod
    def load(cls, path):
        with open(path, encoding="latin-1", newline="") as f:
            return cls.parse(f.read())

    def save(self, path):
        with open(path, "w", encoding="latin-1", newline="") as f:
            f.write(self.text())
