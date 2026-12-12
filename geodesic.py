"""(12-05, approved) Distance ALONG the drawing, like Toon Boom's Shape-Aware deformation: a pin pulls what is
near it along the lines, not across empty space. Two eyelids that meet only at the eye's corners are far apart
for each other's pins (the way round the corner), so closing one doesn't drag the other.

The drawing's lines become a graph (points joined along each line, lines that touch or nearly touch joined,
separate pieces joined at their nearest points). Each pin's distance to every node = shortest path (Dijkstra).
Any point (a drawing point, a handle, a deformer mesh point) reaches the graph through its nearest nodes.
"""
import heapq
import numpy as np


class Graph:
    def __init__(self, nodes, adj):
        self.nodes = nodes                    # (M, 2)
        self.adj = adj                        # [[(j, length)]]
        self.span = float(np.ptp(nodes, axis=0).max()) if len(nodes) else 1.0
        self.span = self.span or 1.0


def _densify(P, closed, step):
    """points along the polyline P, at most `step` apart (12-11: all segments at once)"""
    P = np.asarray(P, float)
    if len(P) < 2:
        return P
    Q = np.vstack([P, P[:1]]) if closed else P
    a, b = Q[:-1], Q[1:]
    L = np.linalg.norm(b - a, axis=1)
    k = np.maximum(1, np.ceil(L / step).astype(np.int64))
    seg = np.repeat(np.arange(len(a)), k)
    t = (np.arange(len(seg)) - np.repeat(np.cumsum(k) - k, k) + 1) / np.repeat(k, k)
    out = np.vstack([Q[:1], a[seg] + (b[seg] - a[seg]) * t[:, None]])
    if closed:
        out = out[:-1]
    return out


def _bezier_poly(P, HL, HR, closed, per=6):
    """a Bezier line as a fine polyline"""
    n = len(P)
    segs = [(i, i + 1) for i in range(n - 1)] + ([(n - 1, 0)] if closed and n > 1 else [])
    out = [P[0]]
    t = np.linspace(0, 1, per + 1)[1:][:, None]
    for i, j in segs:
        c = ((1 - t) ** 3 * P[i] + 3 * t * (1 - t) ** 2 * HR[i] + 3 * t * t * (1 - t) * HL[j] + t ** 3 * P[j])
        out.extend(c)
    if closed:
        out = out[:-1]
    return np.array(out)


def build(lines, gap=0.03, cell=0.006):
    """lines: [(points (k, 2), closed, (handles left, right) or None)] in one 2D space -> Graph"""
    allp = np.vstack([np.asarray(p, float) for p, _c, _h in lines if len(p)]) if lines else np.zeros((0, 2))
    if len(allp) == 0:
        return Graph(np.zeros((0, 2)), [])
    span = float(np.ptp(allp, axis=0).max()) or 1.0
    step = span * 0.012
    snap = span * cell
    key_of, nodes, adj, comp_lines = {}, [], [], []

    def node(p):
        k = (int(round(p[0] / snap)), int(round(p[1] / snap)))
        i = key_of.get(k)
        if i is None:
            i = key_of[k] = len(nodes)
            nodes.append(np.asarray(p, float))
            adj.append({})
        return i

    def edge(a, b):
        if a == b:
            return
        L = float(np.linalg.norm(nodes[a] - nodes[b]))
        if L < adj[a].get(b, np.inf):
            adj[a][b] = L
            adj[b][a] = L
    ends = []
    for P, closed, H in lines:
        P = np.asarray(P, float)
        if len(P) == 0:
            continue
        if H is not None and len(P) > 1:
            P = _bezier_poly(P, np.asarray(H[0], float), np.asarray(H[1], float), closed)
        Q = _densify(P, closed, step)
        ids = [node(q) for q in Q]
        for a, b in zip(ids[:-1], ids[1:]):
            edge(a, b)
        if closed and len(ids) > 2:
            edge(ids[-1], ids[0])
        ends += [ids[0], ids[-1]] if not closed else []
    N = np.array(nodes)
    M = len(N)
    # lines that nearly touch: an open line's end joins the nearest node of another place within `gap`
    T = _kd(N) if len(set(ends)) > 64 else None
    for e_ in set(ends):
        if T is not None:                               # (12-11) KD-tree: the nearest node that isn't itself / a neighbour
            skip = set(adj[e_].keys()) | {e_}
            j, dj = e_, np.inf
            for _co, i_, d_ in T.find_range((float(N[e_][0]), float(N[e_][1]), 0.0), gap * span):
                if i_ not in skip and d_ < dj:
                    j, dj = i_, d_
            if dj < gap * span:
                edge(e_, j)
            continue
        d = np.linalg.norm(N - N[e_], axis=1)
        d[e_] = np.inf
        for j in list(adj[e_].keys()):
            d[j] = np.inf
        j = int(np.argmin(d)) if M > 1 else e_
        if d[j] < gap * span:
            edge(e_, j)
    # separate pieces: joined at their nearest points (the way between them is long, never shorter than the gap)
    lab = _components(adj)
    while len(set(lab)) > 1:
        labs = np.array(lab)
        sizes = {c: int((labs == c).sum()) for c in set(lab)}
        c = min(sizes, key=sizes.get)
        A = np.nonzero(labs == c)[0]
        B = np.nonzero(labs != c)[0]
        best = (np.inf, 0, 0)
        for a0 in range(0, len(A), 512):
            aa = A[a0:a0 + 512]
            d = np.linalg.norm(N[aa][:, None] - N[B][None], axis=2)
            k = np.unravel_index(int(np.argmin(d)), d.shape)
            if d[k] < best[0]:
                best = (float(d[k]), int(aa[k[0]]), int(B[k[1]]))
        edge(best[1], best[2])
        lab = _components(adj)
    return Graph(N, [list(a.items()) for a in adj])


def _components(adj):
    M = len(adj)
    lab = [-1] * M
    c = 0
    for s in range(M):
        if lab[s] >= 0:
            continue
        stack = [s]
        lab[s] = c
        while stack:
            u = stack.pop()
            for v in adj[u]:
                if lab[v] < 0:
                    lab[v] = c
                    stack.append(v)
        c += 1
    return lab


def _kd(N):
    """(12-11) a KD-tree of the nodes (Blender's, in C): the nearest-node lookups were 0.8 s each on a dense drawing"""
    try:
        from mathutils.kdtree import KDTree
    except ImportError:
        return None
    T = KDTree(len(N))
    for i, p in enumerate(N):
        T.insert((float(p[0]), float(p[1]), 0.0), i)
    T.balance()
    return T


def _nearest(G, Q, k=3):
    """for each Q: its k nearest nodes and the straight distances to them"""
    N = G.nodes
    k = min(k, len(N))
    Q = np.asarray(Q, float).reshape(-1, 2)
    idx = np.zeros((len(Q), k), np.int64)
    dist = np.zeros((len(Q), k))
    if k == 0:
        return idx, dist
    T = getattr(G, "_kd", None)
    if T is None and len(Q) * len(N) > 200000:
        T = G._kd = _kd(N)
    if T is not None:
        for a, q in enumerate(Q):
            r = T.find_n((float(q[0]), float(q[1]), 0.0), k)
            for b, (_co, j, d) in enumerate(r[:k]):
                idx[a, b] = j
                dist[a, b] = d
            for b in range(len(r), k):               # (fewer found: repeat the last)
                idx[a, b], dist[a, b] = idx[a, len(r) - 1], dist[a, len(r) - 1]
        return idx, dist
    for a in range(0, len(Q), 1024):
        d = np.linalg.norm(Q[a:a + 1024][:, None] - N[None], axis=2)
        j = np.argpartition(d, k - 1, axis=1)[:, :k] if len(N) > k else np.tile(np.arange(len(N)), (len(d), 1))
        idx[a:a + 1024] = j
        dist[a:a + 1024] = np.take_along_axis(d, j, 1)
    return idx, dist


def from_sources(G, S):
    """(K, M): each source point's distance along the drawing to every node"""
    M = len(G.nodes)
    out = np.full((len(S), M), np.inf)
    if M == 0:
        return out
    si, sd = _nearest(G, np.asarray(S, float).reshape(-1, 2))
    for k in range(len(S)):
        D = out[k]
        h = []
        for j, d0 in zip(si[k], sd[k]):
            if d0 < D[j]:
                D[j] = d0
                heapq.heappush(h, (d0, int(j)))
        while h:
            d, u = heapq.heappop(h)
            if d > D[u]:
                continue
            for v, L in G.adj[u]:
                nd = d + L
                if nd < D[v]:
                    D[v] = nd
                    heapq.heappush(h, (nd, v))
    return out


def query(G, Dsrc, Q):
    """(m, K): the distance along the drawing from each point Q to each source (through Q's nearest nodes; a point
    sitting right next to a source but off the lines still counts the straight way: min with the straight
    distance only within a small reach, so empty space is never a shortcut)"""
    Q = np.asarray(Q, float).reshape(-1, 2)
    if len(G.nodes) == 0:
        return np.zeros((len(Q), len(Dsrc)))
    ni, nd = _nearest(G, Q, k=8)
    vals = nd[:, :, None] + np.transpose(Dsrc[:, ni], (1, 2, 0))       # (m, k, K)
    # a smooth minimum (no kinks where the nearest node changes: dragging stays exact)
    tau = 0.006 * G.span
    mn = vals.min(1, keepdims=True)
    out = mn[:, 0] - tau * np.log(np.exp(-(vals - mn) / tau).sum(1))
    return np.maximum(out, 0.0)
