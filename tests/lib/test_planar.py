"""2D mesher for flat extruded parts (matching_library.planar)."""

import json
import math

import gmsh
import numpy as np
import pytest

from matching_library import planar


def _prism(build, depth, rot=None, shift=(0, 0, 0)):
    """Surface triangulation (like a Blender object) of build(occ) extruded by depth
    along z, then rotated (axis, angle) and shifted. Returns V, T and the side surfaces'
    triangles keyed by a name from name_of(bbox)."""
    gmsh.initialize()
    gmsh.option.setNumber("General.Verbosity", 0)
    try:
        occ = gmsh.model.occ
        faces = build(occ)
        occ.extrude([(2, f) for f in faces], 0, 0, depth)
        if rot:
            occ.rotate(occ.getEntities(3), 0, 0, 0, *rot[0], rot[1])
        occ.translate(occ.getEntities(3), *shift)
        occ.synchronize()
        gmsh.option.setNumber("Mesh.MeshSizeMax", 0.5)
        gmsh.model.mesh.generate(2)
        tags, coords, _ = gmsh.model.mesh.getNodes()
        idx = {int(t): i for i, t in enumerate(tags)}
        V = coords.reshape(-1, 3)
        T, surf_of = [], []
        bbox = {}
        for _, s in gmsh.model.getEntities(2):
            _, _, en = gmsh.model.mesh.getElements(2, s)
            tri = np.vectorize(idx.get)(en[0].reshape(-1, 3))
            T.append(tri)
            surf_of += [s] * len(tri)
            bbox[s] = gmsh.model.getBoundingBox(2, s)
        return V, np.concatenate(T), np.array(surf_of), bbox
    finally:
        gmsh.finalize()


def _plate(occ):
    r = occ.addRectangle(0, 0, 0, 40, 10)
    h = occ.addDisk(30, 5, 0, 2, 2)
    out, _ = occ.cut([(2, r)], [(2, h)])
    return [t for _, t in out]


def _groups(V, T, surf_of, bbox, pick):
    g = {}
    for k, s in enumerate(surf_of):
        name = pick(bbox[s])
        if name:
            g.setdefault(name, []).append(k)
    return g


def _read(msh):
    gmsh.initialize()
    gmsh.option.setNumber("General.Verbosity", 0)
    try:
        gmsh.open(msh)
        names = {gmsh.model.getPhysicalName(d, t): d for d, t in gmsh.model.getPhysicalGroups()}
        tags, coords, _ = gmsh.model.mesh.getNodes()
        xyz = coords.reshape(-1, 3)
        idx = {int(t): i for i, t in enumerate(tags)}
        area = 0.0
        for _, s in gmsh.model.getEntities(2):
            _, _, en = gmsh.model.mesh.getElements(2, s)
            tri = np.vectorize(idx.get)(en[0].reshape(-1, 3))
            a, b, c = xyz[tri[:, 0]], xyz[tri[:, 1]], xyz[tri[:, 2]]
            area += 0.5 * np.abs(np.cross(b - a, c - a)[:, 2]).sum()
        lengths = {}
        for d, t in gmsh.model.getPhysicalGroups():
            if d == 1:
                L = 0.0
                for c in gmsh.model.getEntitiesForPhysicalGroup(1, t):
                    _, _, en = gmsh.model.mesh.getElements(1, c)
                    e = np.vectorize(idx.get)(en[0].reshape(-1, 2))
                    L += np.linalg.norm(xyz[e[:, 1]] - xyz[e[:, 0]], axis=1).sum()
                lengths[gmsh.model.getPhysicalName(1, t)] = L
        return names, xyz, area, lengths
    finally:
        gmsh.finalize()


def pick_plate(b):
    x0, y0, z0, x1, y1, z1 = b
    if abs(x1 - x0) < 1e-5 and abs(x0) < 1e-5:
        return "fixed"
    if abs(x1 - x0) < 1e-5 and abs(x0 - 40) < 1e-5:
        return "tip"
    if x0 > 27 and x1 < 33 and y0 > 2 and y1 < 8 and abs(z1 - z0) > 1:
        return "hole"
    return None


def test_plate_with_hole(tmp_path):
    V, T, surf_of, bbox = _prism(_plate, 3.0)
    groups = _groups(V, T, surf_of, bbox, pick_plate)
    out = str(tmp_path / "plate.msh")
    info = planar.mesh_planar({"vertices": V.tolist(), "triangles": T.tolist(),
                               "groups": groups}, out)
    assert info["axis"] == [0, 0, 1] and info["e1"] == [1, 0, 0] and info["e2"] == [0, 1, 0]
    assert abs(info["thickness"] - 3.0) < 1e-9
    side = json.load(open(planar.sidecar_path(out)))
    assert side["thickness"] == info["thickness"]
    names, xyz, area, lengths = _read(out)
    assert names["fixed"] == 1 and names["tip"] == 1 and names["hole"] == 1
    assert names["_untagged"] == 1 and names["domain"] == 2
    assert np.all(xyz[:, 2] == 0)
    # the hole is a polygon of the 3D tessellation: area and perimeter within ~1 %
    assert abs(area / (400 - math.pi * 4) - 1) < 0.01
    assert abs(lengths["fixed"] - 10) < 1e-9 and abs(lengths["tip"] - 10) < 1e-9
    assert abs(lengths["hole"] / (4 * math.pi) - 1) < 0.01
    assert info["wall"] is not None and 2.5 < info["wall"] < 10.5


def test_tilted_part_and_thin_wall(tmp_path):
    """A 0.8 mm strip extruded 5 mm, then tilted and moved: same section, frame follows."""
    def strip(occ):
        return [occ.addRectangle(0, 0, 0, 30, 0.8)]
    rot = ((1, 1, 0), 0.7)
    V, T, surf_of, bbox = _prism(strip, 5.0, rot=rot, shift=(10, -3, 7))
    # tag the end face at x = 0 before the transform: the triangles whose points all lie
    # on the plane through the moved origin square to the rotated x axis
    c, s = math.cos(0.7), math.sin(0.7)
    k = np.array([1, 1, 0]) / math.sqrt(2)
    R = c * np.eye(3) + s * np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]]) \
        + (1 - c) * np.outer(k, k)
    xloc = (V - np.array([10, -3, 7])) @ R[:, 0]
    groups = {"end": [i for i in range(len(T)) if np.all(np.abs(xloc[T[i]]) < 1e-6)]}
    assert groups["end"]
    out = str(tmp_path / "strip.msh")
    # a lone strip is a block: by itself the largest face (30 x 5) would be the cap
    auto = planar.find_extrusion(V, T)
    assert abs(auto["thickness"] - 0.8) < 1e-6
    info = planar.mesh_planar({"vertices": V.tolist(), "triangles": T.tolist(),
                               "groups": groups, "axis": R[:, 2].tolist()}, out)
    assert abs(info["thickness"] - 5.0) < 1e-6
    assert abs(abs(np.dot(info["axis"], R[:, 2])) - 1) < 1e-9
    assert abs(info["wall"] - 0.8) < 1e-6
    assert info["mesh_size"] <= 0.2 + 1e-12        # 4 elements across the strip
    names, xyz, area, lengths = _read(out)
    assert abs(area - 24.0) < 1e-6 and abs(lengths["end"] - 0.8) < 1e-9


def test_chamfer_is_not_an_extrusion():
    """A disc chamfered top and bottom: equal caps, but the side slopes."""
    gmsh.initialize()
    gmsh.option.setNumber("General.Verbosity", 0)
    try:
        occ = gmsh.model.occ
        a = occ.addCone(0, 0, 0, 0, 0, 1.5, 5, 7)
        b = occ.addCone(0, 0, 1.5, 0, 0, 1.5, 7, 5)
        occ.fuse([(3, a)], [(3, b)])
        occ.synchronize()
        gmsh.option.setNumber("Mesh.MeshSizeMax", 1.0)
        gmsh.model.mesh.generate(2)
        tags, coords, _ = gmsh.model.mesh.getNodes()
        idx = {int(t): i for i, t in enumerate(tags)}
        T = np.concatenate([np.vectorize(idx.get)(gmsh.model.mesh.getElements(2, s)[2][0]
                                                  .reshape(-1, 3))
                            for _, s in gmsh.model.getEntities(2)])
        V = coords.reshape(-1, 3)
    finally:
        gmsh.finalize()
    with pytest.raises(planar.PlanarError, match="slopes"):
        planar.find_extrusion(V, T, axis=[0, 0, 1])


def test_not_extruded(tmp_path):
    V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], float)
    T = np.array([[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]])
    with pytest.raises(planar.PlanarError, match="not a flat extruded part"):
        planar.mesh_planar({"vertices": V.tolist(), "triangles": T.tolist(), "groups": {}},
                           str(tmp_path / "x.msh"))


def test_group_on_cap_only(tmp_path):
    V, T, surf_of, bbox = _prism(_plate, 3.0)
    top = [k for k, s in enumerate(surf_of) if abs(bbox[s][2] - 3) < 1e-5 and abs(bbox[s][5] - 3) < 1e-5]
    assert top
    with pytest.raises(planar.PlanarError, match="flat top/bottom"):
        planar.mesh_planar({"vertices": V.tolist(), "triangles": T.tolist(),
                            "groups": {"lid": top}}, str(tmp_path / "x.msh"))
