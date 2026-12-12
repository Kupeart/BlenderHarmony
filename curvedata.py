"""Read a whole Grease Pencil drawing into numpy arrays, rebuild it, write it back.

Used by Symmetrize, Hide Line and the shape library: they add / merge / split curves, which is far simpler
on plain arrays than through Blender's operators. Every attribute is carried along (also ones we don't know).
"""
import numpy as np

# data_type -> (foreach key, components, numpy dtype)
_KINDS = {
    'FLOAT': ("value", 1, np.float32),
    'INT': ("value", 1, np.int32),
    'INT8': ("value", 1, np.int8),
    'BOOLEAN': ("value", 1, bool),
    'FLOAT_VECTOR': ("vector", 3, np.float32),
    'FLOAT2': ("vector", 2, np.float32),
    'FLOAT_COLOR': ("color", 4, np.float32),
    'BYTE_COLOR': ("color", 4, np.float32),
    'INT32_2D': ("value", 2, np.int32),
    'QUATERNION': ("value", 4, np.float32),
}


class Drawing:
    """offs: curve offsets; point / curve: {name: (data_type, array)} — arrays are (n,) or (n, k)."""

    def __init__(self):
        self.offs = np.zeros(1, dtype=np.int32)
        self.point = {}
        self.curve = {}

    # ---------------------------------------------------------------- sizes
    @property
    def n_curves(self):
        return len(self.offs) - 1

    @property
    def n_points(self):
        return int(self.offs[-1])

    def curve_range(self, c):
        return int(self.offs[c]), int(self.offs[c + 1])

    # ---------------------------------------------------------------- access
    def p(self, name, default=None, data_type='FLOAT'):
        """Point attribute array (created with `default` if missing)."""
        if name not in self.point:
            if default is None:
                return None
            kind = _KINDS[data_type]
            shape = (self.n_points,) if kind[1] == 1 else (self.n_points, kind[1])
            self.point[name] = (data_type, np.full(shape, default, dtype=kind[2]))
        return self.point[name][1]

    def c(self, name, default=None, data_type='INT'):
        if name not in self.curve:
            if default is None:
                return None
            kind = _KINDS[data_type]
            shape = (self.n_curves,) if kind[1] == 1 else (self.n_curves, kind[1])
            self.curve[name] = (data_type, np.full(shape, default, dtype=kind[2]))
        return self.curve[name][1]

    def set_p(self, name, arr, data_type=None):
        dt = data_type or (self.point[name][0] if name in self.point else 'FLOAT')
        self.point[name] = (dt, np.asarray(arr, dtype=_KINDS[dt][2]))

    def set_c(self, name, arr, data_type=None):
        dt = data_type or (self.curve[name][0] if name in self.curve else 'INT')
        self.curve[name] = (dt, np.asarray(arr, dtype=_KINDS[dt][2]))

    # ---------------------------------------------------------------- building
    def take(self, pieces):
        """New Drawing from pieces: a list of (curve_index, point_indices) — every curve of the result copies the
        curve attributes of `curve_index` and the point attributes at `point_indices` (in that order)."""
        out = Drawing()
        sizes = [len(p) for c, p in pieces]
        out.offs = np.r_[0, np.cumsum(sizes)].astype(np.int32)
        cidx = np.array([c for c, p in pieces], dtype=np.int64)
        pidx = np.concatenate([np.asarray(p, dtype=np.int64) for c, p in pieces]) if pieces else np.zeros(0, np.int64)
        for name, (dt, arr) in self.point.items():
            out.point[name] = (dt, arr[pidx].copy())
        for name, (dt, arr) in self.curve.items():
            out.curve[name] = (dt, arr[cidx].copy())
        return out

    def append(self, other):
        """Add all curves of `other` after ours (attributes missing on one side get zeros)."""
        out = Drawing()
        out.offs = np.r_[self.offs, self.offs[-1] + other.offs[1:]].astype(np.int32)
        for dom in ("point", "curve"):
            a, b, o = getattr(self, dom), getattr(other, dom), getattr(out, dom)
            na = self.n_points if dom == "point" else self.n_curves
            nb = other.n_points if dom == "point" else other.n_curves
            for name in list(a) + [n for n in b if n not in a]:
                dt = a[name][0] if name in a else b[name][0]
                kind = _KINDS[dt]
                tail = () if kind[1] == 1 else (kind[1],)
                xa = a[name][1] if name in a else np.zeros((na,) + tail, dtype=kind[2])
                xb = b[name][1].astype(kind[2]) if name in b else np.zeros((nb,) + tail, dtype=kind[2])
                if name == "radius" and name not in b:
                    xb = np.full((nb,), 0.01, dtype=np.float32)
                if name == "opacity" and name not in b:
                    xb = np.ones((nb,), dtype=np.float32)
                o[name] = (dt, np.concatenate([xa, xb]))
        return out


def read(d):
    out = Drawing()
    n = len(d.curve_offsets)
    offs = np.zeros(max(n, 1), dtype=np.int32)
    if n > 1:                                   # (an empty drawing reports 1 offset but has none to read)
        d.curve_offsets.foreach_get("value", offs)
    out.offs = offs
    for a in d.attributes:
        kind = _KINDS.get(a.data_type)
        if kind is None or a.domain not in {'POINT', 'CURVE'}:
            continue
        n = len(a.data)
        buf = np.zeros(n * kind[1], dtype=kind[2])
        a.data.foreach_get(kind[0], buf)
        if kind[1] > 1:
            buf = buf.reshape(n, kind[1])
        (out.point if a.domain == 'POINT' else out.curve)[a.name] = (a.data_type, buf)
    return out


def write(d, data):
    """Replace everything in drawing `d` with `data`."""
    n_old = len(d.curve_offsets) - 1
    if n_old:
        d.remove_strokes()
    sizes = np.diff(data.offs).tolist()
    if sizes:
        d.add_strokes(sizes)
        # Blender keeps a count of each curve type next to the attribute: writing "curve_type" as a plain
        # attribute leaves that count stale (Bezier curves then draw straight, ignore their handles, and the
        # Pen crashes inserting a point). set_types() updates both, and creates the handle attributes.
        ct = data.curve.get("curve_type")
        if ct is not None:
            for v, name in ((0, 'CATMULL_ROM'), (1, 'POLY'), (2, 'BEZIER'), (3, 'NURBS')):
                idx = np.nonzero(ct[1] == v)[0]
                if len(idx):
                    d.set_types(type=name, indices=idx.tolist())
    for dom, store in (('POINT', data.point), ('CURVE', data.curve)):
        for name, (dt, arr) in store.items():
            if name == "curve_type":
                continue
            kind = _KINDS[dt]
            a = d.attributes.get(name)
            if a is not None and (a.domain != dom or a.data_type != dt):
                try:
                    d.attributes.remove(a)
                except RuntimeError:
                    continue
                a = None
            if a is None:
                try:
                    a = d.attributes.new(name, dt, dom)
                except RuntimeError:
                    continue
            if len(a.data) != (len(arr)):
                continue
            a.data.foreach_set(kind[0], np.ascontiguousarray(arr, dtype=kind[2]).ravel())
    if hasattr(d, "tag_positions_changed"):
        d.tag_positions_changed()


# ---------------------------------------------------------------- geometry helpers
def world_matrix_np(ob, layer):
    from . import core
    return np.array(core.layer_world_matrix(ob, layer))


def to_world(m, pts):
    return (np.c_[pts, np.ones(len(pts))] @ m.T)[:, :3]


def to_local(m, pts):
    return to_world(np.linalg.inv(m), pts)


def split_bezier(p0, h0, h1, p1, t):
    """de Casteljau: one bezier segment p0..p1 (handles h0 out of p0, h1 into p1) split at t.
    Returns (new h0, (left handle, point, right handle) of the new point, new h1)."""
    a = p0 + (h0 - p0) * t
    b = h0 + (h1 - h0) * t
    c = h1 + (p1 - h1) * t
    ab = a + (b - a) * t
    bc = b + (c - b) * t
    m = ab + (bc - ab) * t
    return a, (ab, m, bc), c


AUTO_HANDLE = 0.390464          # Blender's auto-handle length factor (a 4-point circle comes out round)


def bake_auto_handles(data):
    """Give AUTO / VECTOR handles their real positions (as Blender computes them) and make them FREE / ALIGN, so
    the shape looks the same wherever it is copied to — stored values of automatic handles can be stale."""
    pos, hl, hr = data.p("position"), data.p("handle_left"), data.p("handle_right")
    tl, tr = data.p("handle_type_left"), data.p("handle_type_right")
    if hl is None or hr is None or tl is None or tr is None:
        return
    cyc = data.c("cyclic", False, 'BOOLEAN')
    ctype = data.c("curve_type", 0, 'INT8')
    for c in range(data.n_curves):
        if ctype[c] != 2:
            continue
        a, b = data.curve_range(c)
        n = b - a
        for j in range(n):
            i = a + j
            prv = a + (j - 1) % n if (j > 0 or cyc[c]) else None
            nxt = a + (j + 1) % n if (j < n - 1 or cyc[c]) else None
            p = pos[i]
            P = pos[prv] if prv is not None else p - (pos[nxt] - p)
            N = pos[nxt] if nxt is not None else p + (p - pos[prv])
            if tl[i] == 1 or tr[i] == 1:                       # AUTO: smooth, tangent along next - prev
                t = N - P
                ln = np.linalg.norm(t)
                t = t / ln if ln > 1e-9 else t
                if tl[i] == 1:
                    hl[i] = p - t * np.linalg.norm(p - P) * AUTO_HANDLE
                    tl[i] = 3
                if tr[i] == 1:
                    hr[i] = p + t * np.linalg.norm(N - p) * AUTO_HANDLE
                    tr[i] = 3
            if tl[i] == 2:                                     # VECTOR: a third of the way to the neighbour
                hl[i] = p + (P - p) / 3
                tl[i] = 0
            if tr[i] == 2:
                hr[i] = p + (N - p) / 3
                tr[i] = 0
