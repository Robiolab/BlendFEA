"""2D mesher for flat (prismatic) parts: the tagged 3D part in, a 2D .msh out.

The part must be an extrusion: flat parallel caps and side faces square to them
(a laser-cut or extruded shape). We find the extrusion axis and the thickness, take
the bottom cap as the cross-section, and give every boundary edge the groups of the
side faces it borders. The cross-section is meshed with triangles in the xy plane
of a local frame; physical *curves* carry the groups (as the server's 2D mode wants).

Input JSON (from BlendFEA, coordinates in Blender units):
  {"vertices": [[x, y, z], ...], "triangles": [[i, j, k], ...],
   "groups": {"name": [triangle index, ...], ...}, "mesh_size": null | float,
   "axis": null | [x, y, z]}         # extrusion direction; null = auto
Output: the .msh, and next to it <stem>.planar.json with the frame:
  {"origin", "e1", "e2", "axis": world vectors (2D x = (X - origin).e1, y = (X - origin).e2),
   "thickness": in the input units, "mesh_size", "wall", "n_triangles", "warnings"}
"""

from __future__ import annotations

import json
import math
import os

import numpy as np

CAP_TOL = 1e-3          # |n . axis| > 1 - CAP_TOL: a cap triangle
SLOPE = 0.5             # side triangles with |n . axis| above this count as sloped
MAX_SLOPED = 0.05       # share of the side area that may be sloped (curved-wall tessellation)
MAX_TRIANGLES = 300_000


class PlanarError(RuntimeError):
    pass


def sidecar_path(msh_path: str) -> str:
    return os.path.splitext(msh_path)[0] + ".planar.json"


def _merge(V, T, tol):
    key = np.round(V / tol).astype(np.int64)
    _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
    inv = inv.ravel()
    return V[first], inv[T]


def frame_for(axis):
    """Right-handed (e1, e2, axis) with the axis sign made positive along its largest
    world component; world axes are kept when the axis is one (Z -> X, Y)."""
    a = np.asarray(axis, float)
    a = a / np.linalg.norm(a)
    k = int(np.argmax(np.abs(a)))
    if a[k] < 0:
        a = -a
    e1 = np.eye(3)[(k + 1) % 3]                       # Z -> X, X -> Y, Y -> Z
    e1 = e1 - np.dot(e1, a) * a
    e1 /= np.linalg.norm(e1)
    e2 = np.cross(a, e1)
    return e1, e2, a


def find_extrusion(V, T, axis=None):
    """Axis, frame, thickness and the triangle classes of a prismatic part. axis: the
    extrusion direction, or None to take the normal holding the most flat area (for a
    plain block, where every axis is an extrusion, that is the largest face)."""
    V = np.asarray(V, float)
    T = np.asarray(T, np.int64)
    cr = np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]])
    area2 = np.linalg.norm(cr, axis=1)
    ok = area2 > 1e-14 * max(float(area2.max()), 1e-300)
    n = np.zeros_like(cr)
    n[ok] = cr[ok] / area2[ok, None]
    # the axis: the normal direction holding the most area (the two caps)
    order = np.argsort(-area2)
    best, best_a = None, -1.0
    for i in order[:64]:
        if not ok[i]:
            continue
        s = float(area2[np.abs(n @ n[i]) > 1 - CAP_TOL].sum())
        if s > best_a + 1e-12:
            best, best_a = n[i], s
    if axis is not None:
        best = np.asarray(axis, float) / np.linalg.norm(axis)
    if best is None:
        raise PlanarError("the part has no faces")
    e1, e2, axis = frame_for(best)
    h = V @ axis
    hmin, hmax = float(h.min()), float(h.max())
    thick = hmax - hmin
    size = float(np.ptp(V, axis=0).max()) or 1.0
    tol = 1e-6 * size
    if thick <= tol:
        raise PlanarError("the part has no thickness (a single sheet of faces)")
    c = np.abs(n @ axis)
    hc = h[T]
    flat = ok & (c > 1 - CAP_TOL)
    bottom = flat & np.all(np.abs(hc - hmin) < 1e3 * tol, axis=1)
    top = flat & np.all(np.abs(hc - hmax) < 1e3 * tol, axis=1)
    if (flat & ~bottom & ~top).any():
        raise PlanarError("not a single extrusion: there are flat faces at more than two "
                          "heights (steps, pockets or bosses). Use a 3D mesh for that part.")
    cap = bottom | top
    side = ok & ~cap
    # side faces of an unstructured surface mesh tilt a little on curved walls; a
    # chamfer, fillet or taper on the top/bottom edges tilts far more (or shrinks a cap)
    sloped = side & (c > SLOPE)
    frac = float(area2[sloped].sum() / max(float(area2[side].sum()), 1e-300))
    ab, at = float(area2[bottom].sum()), float(area2[top].sum())
    if not bottom.any() or frac > MAX_SLOPED or abs(ab - at) > 1e-3 * max(ab, at):
        raise PlanarError(
            "not a flat extruded part" + (" along the chosen axis" if axis is not None else "")
            + ": "
            + (f"{frac * 100:.0f}% of the side surface slopes " if frac > MAX_SLOPED
               else "the top and bottom faces differ " if bottom.any()
               else "no flat face square to the axis ")
            + "(fillets or chamfers on the top/bottom edges, tapers, holes at an angle?). "
            "2D mode needs a straight extrusion.")
    return {"axis": axis, "e1": e1, "e2": e2, "origin": axis * hmin, "thickness": thick,
            "bottom": np.flatnonzero(bottom), "side": np.flatnonzero(side),
            "cap": np.flatnonzero(cap)}


def boundary_edges(T, bottom):
    """Edges of the bottom cap used by one cap triangle: (E, 2) vertex pairs, sorted."""
    e = np.concatenate([T[bottom][:, [0, 1]], T[bottom][:, [1, 2]], T[bottom][:, [2, 0]]])
    es = np.sort(e, axis=1)
    u, cnt = np.unique(es, axis=0, return_counts=True)
    return u[cnt == 1]


def edge_groups(T, side, edges, tri_groups):
    """Group names per boundary edge: those of the side triangles holding both its ends."""
    vert_tris = {}
    for t in side:
        for v in T[t]:
            vert_tris.setdefault(int(v), set()).add(int(t))
    out = []
    for a, b in edges:
        tris = vert_tris.get(int(a), set()) & vert_tris.get(int(b), set())
        g = set()
        for t in tris:
            g |= tri_groups.get(t, set())
        out.append(g)
    return out


def loops(edges):
    """Closed loops of vertex indices from undirected boundary edges."""
    adj = {}
    for k, (a, b) in enumerate(edges):
        adj.setdefault(int(a), []).append((int(b), k))
        adj.setdefault(int(b), []).append((int(a), k))
    if any(len(v) != 2 for v in adj.values()):
        raise PlanarError("the outline of the flat face is not a set of simple closed loops "
                          "(touching corners or a non-manifold mesh)")
    used = np.zeros(len(edges), bool)
    out = []
    for k0 in range(len(edges)):
        if used[k0]:
            continue
        a, b = int(edges[k0][0]), int(edges[k0][1])
        loop, ks = [a], [k0]
        used[k0] = True
        cur = b
        while cur != a:
            loop.append(cur)
            nxt = [(w, k) for w, k in adj[cur] if not used[k]]
            if not nxt:
                raise PlanarError("open outline")
            w, k = nxt[0]
            used[k] = True
            ks.append(k)
            cur = w
        out.append((loop, ks))
    return out


def _signed_area(P):
    x, y = P[:, 0], P[:, 1]
    return 0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(np.roll(x, -1), y))


def _inside(pt, P):
    x, y = pt
    xs, ys = P[:, 0], P[:, 1]
    xs2, ys2 = np.roll(xs, -1), np.roll(ys, -1)
    cond = (ys > y) != (ys2 > y)
    xi = xs + (y - ys) * (xs2 - xs) / np.where(ys2 != ys, ys2 - ys, 1.0)
    return int(np.sum(cond & (x < xi))) % 2 == 1


def wall_thickness(P2, loops_):
    """Thin-wall estimate: from each boundary edge midpoint, the distance to the next
    boundary edge along the inward normal; the length-weighted 5th percentile."""
    segs, inward = [], []
    for loop, _, outer in loops_:
        Q = P2[loop]
        ccw = _signed_area(Q) > 0
        for i in range(len(Q)):
            a, b = Q[i], Q[(i + 1) % len(Q)]
            segs.append((a, b))
            d = b - a
            nrm = np.array([-d[1], d[0]])          # left of a->b: inside for a ccw loop
            if not ccw:
                nrm = -nrm
            if not outer:
                nrm = -nrm                          # a hole: the material is outside it
            inward.append(nrm / (np.linalg.norm(nrm) or 1.0))
    A = np.array([s[0] for s in segs])
    B = np.array([s[1] for s in segs])
    N = np.array(inward)
    M = 0.5 * (A + B)
    Ln = np.linalg.norm(B - A, axis=1)
    D = B - A
    dist = np.full(len(M), np.inf)
    for s in range(0, len(M), 512):              # ray M + t N against every segment
        m, nn = M[s:s + 512, None, :], N[s:s + 512, None, :]
        q = A[None] - m
        den = nn[..., 0] * D[None, :, 1] - nn[..., 1] * D[None, :, 0]
        with np.errstate(divide="ignore", invalid="ignore"):
            t = (q[..., 0] * D[None, :, 1] - q[..., 1] * D[None, :, 0]) / den
            u = (q[..., 0] * nn[..., 1] - q[..., 1] * nn[..., 0]) / den
        hit = (np.abs(den) > 1e-14) & (t > 1e-9 * Ln.max()) & (u >= 0) & (u <= 1)
        idx = np.arange(s, min(s + 512, len(M)))
        hit[np.arange(len(idx)), idx] = False
        dist[idx] = np.where(hit, t, np.inf).min(axis=1)
    fin = np.isfinite(dist)
    if not fin.any():
        return None
    d, w = dist[fin], Ln[fin]
    o = np.argsort(d)
    cw = np.cumsum(w[o]) / w.sum()
    return float(d[o][np.searchsorted(cw, 0.05)])


def mesh_planar(data: dict, output_msh: str) -> dict:
    import gmsh

    V = np.asarray(data["vertices"], float)
    T = np.asarray(data["triangles"], np.int64)
    if len(T) == 0:
        raise PlanarError("the part has no faces")
    size = float(np.ptp(V, axis=0).max()) or 1.0
    V, T = _merge(V, T, 1e-7 * size)
    ex = find_extrusion(V, T, data.get("axis"))
    tri_groups = {}
    for name, tris in data["groups"].items():
        for t in tris:
            tri_groups.setdefault(int(t), set()).add(name)
    warnings = []
    side = set(ex["side"].tolist())
    for name, tris in data["groups"].items():
        n_side = sum(1 for t in tris if int(t) in side)
        if tris and n_side == 0:
            raise PlanarError(f"group '{name}' is only on the flat top/bottom faces: in 2D "
                              "supports and loads go on the side faces (the outline)")
        if n_side < len(tris):
            warnings.append(f"group '{name}': its faces on the flat top/bottom are ignored in 2D")
    edges = boundary_edges(T, ex["bottom"])
    egroups = edge_groups(T, ex["side"], edges, tri_groups)
    P2 = np.stack([V @ ex["e1"], V @ ex["e2"]], axis=1)
    lp = loops(edges)
    polys = [P2[loop] for loop, _ in lp]
    depth = []
    for i, Pi in enumerate(polys):
        depth.append(sum(_inside(Pi[0], Pj) for j, Pj in enumerate(polys) if j != i))
    loops_ = [(loop, ks, depth[i] % 2 == 0) for i, (loop, ks) in enumerate(lp)]
    wall = wall_thickness(P2, loops_)
    area = sum(abs(_signed_area(polys[i])) * (1 if loops_[i][2] else -1) for i in range(len(lp)))
    h = data.get("mesh_size")
    if not h:
        h = (wall / 4.0) if wall else size / 50.0
        h = min(max(h, size / 1000.0), size / 30.0)
        h = max(h, math.sqrt(2.3 * area / MAX_TRIANGLES))   # equilateral: area h^2 sqrt3/4
    h = float(h)

    gmsh.initialize()
    gmsh.option.setNumber("General.Verbosity", 0)
    try:
        gmsh.model.add("planar")
        geo = gmsh.model.geo
        ptag = {}
        for loop, _, _ in loops_:
            for v in loop:
                if v not in ptag:
                    ptag[v] = geo.addPoint(float(P2[v, 0]), float(P2[v, 1]), 0.0, h)
        group_lines, untagged, loop_tag = {}, [], {}
        for i, (loop, ks, outer) in enumerate(loops_):
            lines = []
            for j, k in enumerate(ks):
                a, b = loop[j], loop[(j + 1) % len(loop)]
                ln = geo.addLine(ptag[a], ptag[b])
                lines.append(ln)
                if egroups[k]:
                    for g in egroups[k]:
                        group_lines.setdefault(g, []).append(ln)
                else:
                    untagged.append(ln)
            loop_tag[i] = geo.addCurveLoop(lines)
        # each outer loop with the holes directly inside it
        for i, (_, _, outer) in enumerate(loops_):
            if not outer:
                continue
            holes = [loop_tag[j] for j in range(len(loops_))
                     if not loops_[j][2] and depth[j] == depth[i] + 1
                     and _inside(polys[j][0], polys[i])]
            geo.addPlaneSurface([loop_tag[i]] + holes)
        geo.synchronize()
        for g, lines in sorted(group_lines.items()):
            gmsh.model.addPhysicalGroup(1, lines, name=g)
        if untagged:
            gmsh.model.addPhysicalGroup(1, untagged, name="_untagged")
        gmsh.model.addPhysicalGroup(2, [s for _, s in gmsh.model.getEntities(2)], name="domain")
        missing = [g for g in data["groups"] if data["groups"][g] and g not in group_lines]
        if missing:
            raise PlanarError(f"groups {missing} touch no edge of the outline")
        gmsh.option.setNumber("Mesh.MeshSizeMax", h)
        gmsh.option.setNumber("Mesh.MeshSizeFromPoints", 1)
        gmsh.option.setNumber("Mesh.Algorithm", 6)
        gmsh.model.mesh.generate(2)
        n_tri = sum(len(t) for t in gmsh.model.mesh.getElements(2)[1])
        gmsh.option.setNumber("Mesh.MshFileVersion", 4.1)
        gmsh.write(output_msh)
    finally:
        gmsh.finalize()
    info = {"origin": ex["origin"].tolist(), "e1": ex["e1"].tolist(), "e2": ex["e2"].tolist(),
            "axis": ex["axis"].tolist(), "thickness": ex["thickness"], "mesh_size": h,
            "wall": wall, "n_triangles": int(n_tri), "groups": sorted(group_lines),
            "warnings": warnings}
    with open(sidecar_path(output_msh), "w") as fh:
        json.dump(info, fh, indent=1)
    print(f"[BlendFEA] 2D: thickness {ex['thickness']:.4g}, axis "
          f"{np.round(ex['axis'], 4).tolist()}, wall ~{wall if wall else float('nan'):.3g}, "
          f"mesh size {h:.3g}, {n_tri} triangles")
    for w in warnings:
        print(f"[BlendFEA] warning: {w}")
    return info


def run_planar(json_path: str, output_msh: str) -> dict:
    with open(json_path) as fh:
        data = json.load(fh)
    return mesh_planar(data, output_msh)
