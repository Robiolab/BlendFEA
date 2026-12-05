"""2D (planar) helpers and the torque BC on the client side (bpy-free)."""

import json
import os
import sys
from types import SimpleNamespace as NS

import numpy as np
import pytest

from blendfea.fea import core
from test_materials import SERVER_REPO, _props

BASE = dict(enabled=True, disp=(0, 0, 0), disp_mask=(False,) * 3, ob_point=(0, 0, 0),
            ob_normal=(0, 0, -1), ob_motion=(0, 0, -2), ob_radius=1.0, force_dir="NEG_Y",
            force_mag=5.0, force=(0, 0, 0), torque_axis="POS_X", torque_mag=200.0,
            torque=(0, 0, 0))

# a part extruded along world Y (frame: e1 = Z, e2 = X), bottom face at y = 2 (cm)
FRAME_Y = {"origin": [0, 2, 0], "e1": [0, 0, 1], "e2": [1, 0, 0], "axis": [0, 1, 0],
           "thickness": 0.5}


def _server_check(spec):
    server = os.path.join(SERVER_REPO, "server")
    if os.path.isdir(server):
        pytest.importorskip("pydantic")
        sys.path.insert(0, server)
        from fxserver.spec import JobSpec
        JobSpec.model_validate(spec)


def test_torque_spec():
    bcs = [NS(group="base", type="fixed", **BASE),
           NS(group="top", type="torque", **BASE),
           NS(group="side", type="torque", **{**BASE, "torque_axis": "CUSTOM",
                                              "torque": (1.0, -2.0, 3.0)})]
    p = _props("PLA", bcs)
    assert core.checklist(p, True, "static") == []
    spec = core.build_spec(p)
    assert spec["bcs"][1] == {"group": "top", "type": "torque", "value": [200.0, 0.0, 0.0]}
    assert spec["bcs"][2]["value"] == [1.0, -2.0, 3.0]
    assert core.bc_label(bcs[1]) == "200 N mm +X"
    _server_check(spec)


def test_frame_for_matches_server_convention():
    from matching_library import planar
    for ax, e1 in (([0, 0, 1], [1, 0, 0]), ([0, 1, 0], [0, 0, 1]), ([1, 0, 0], [0, 1, 0]),
                   ([0, -1, 0], [0, 0, 1])):
        f = planar.frame_for(ax)
        assert np.allclose(f[0], e1) and np.allclose(np.cross(f[0], f[1]), f[2])


def test_planar_spec_maps_vectors():
    ob = {**BASE, "ob_point": (10.0, 25.0, 3.0), "ob_motion": (-1.0, 0.0, 0.0),
          "ob_normal": (1.0, 0.0, 0.0)}
    bcs = [NS(group="base", type="fixed", **BASE),
           NS(group="top", type="displacement", **{**BASE, "disp": (0.5, 0, -1.0),
                                                    "disp_mask": (True, False, True)}),
           NS(group="side", type="force", **{**BASE, "force_dir": "NEG_Z"}),
           NS(group="side", type="torque", **{**BASE, "torque_axis": "NEG_Y"}),
           NS(group="side", type="contact", ob_kind="plane", ob_object=None, **ob)]
    p = _props("PLA", bcs, large_deflection=True, gravity=True, gravity_vec=(0, 0, -1))
    spec = core.build_spec(p, analysis="large_deflection")
    assert core.planar_spec(spec, FRAME_Y, "plane_strain") == []
    b = spec["bcs"]
    assert b[1]["value"] == [-1.0, 0.5, None]            # (z, x) held, y (axis) free
    assert b[2]["value"] == [-5.0, 0.0, 0.0]             # -Z force -> -e1
    assert b[3]["value"] == [0.0, 0.0, -200.0]           # torque about -Y = about -axis
    o = b[4]["obstacle"]
    # point relative to the origin (2 cm = 20 mm along y) in mm, then (z, x, -)
    assert o["point"] == [3.0, 10.0, 0.0] and o["normal"] == [0.0, 1.0, 0.0]
    assert o["motion"] == [0.0, -1.0, 0.0]
    assert spec["acceleration_g"] == [-1.0, 0.0, 0.0]
    assert spec["build_direction"] == [1.0, 0.0, 0.0]    # Z -> e1
    assert spec["planar"] == {"mode": "plane_strain", "thickness": 5.0}   # 0.5 cm
    assert spec["client"]["planar_frame"]["axis"] == [0, 1, 0]
    _server_check(spec)


def test_planar_spec_problems():
    bcs = [NS(group="base", type="fixed", **BASE),
           NS(group="top", type="force", **{**BASE, "force_dir": "NEG_Y"}),
           NS(group="side", type="torque", **{**BASE, "torque_axis": "POS_Z"})]
    spec = core.build_spec(_props("PLA", bcs))
    errs = core.planar_spec(spec, FRAME_Y)
    assert len(errs) == 2 and "cross-section" in errs[0] and "turn about" in errs[1]
    tilted = {**FRAME_Y, "e1": [0, 0.6, 0.8], "e2": [1, 0, 0], "axis": [0, 0.8, -0.6]}
    bcs = [NS(group="top", type="displacement", **{**BASE, "disp_mask": (True, False, False)})]
    spec = core.build_spec(_props("PLA", bcs))
    assert any("world axes" in e for e in core.planar_spec(spec, tilted))


def test_planar_to_3d_prism():
    # unit square from two triangles (one cw, one ccw), boundary edges, 2D displacement
    d = {"points": np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], float),
         "triangles": np.array([[0, 1, 2], [0, 3, 2]]), "bc": np.array([1, 2], np.uint8),
         "edges": np.array([[0, 1], [1, 2], [2, 3], [3, 0]]), "edge_entity": np.arange(4),
         "displacement": np.array([[0, 0, 0], [1, 0, 0], [1, 2, 0], [0, 2, 0]], float),
         "sf": np.arange(4.0), "unit_factor": 10.0, "dim": 2, "thickness": 5.0}
    out = core.planar_to_3d(d, FRAME_Y)
    P, T = out["points"], out["triangles"]
    assert P.shape == (8, 3) and T.shape == (4 + 8, 3)
    assert np.allclose(P[2], [1, 2, 1]) and np.allclose(P[6], [1, 2.5, 1])   # x->z, y->x
    # closed, outward: the signed volume equals thickness x area
    vol = np.einsum("ij,ij->i", P[T[:, 0]], np.cross(P[T[:, 1]], P[T[:, 2]])).sum() / 6
    assert abs(vol - 0.5) < 1e-12
    e = np.sort(np.concatenate([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]]), axis=1)
    assert np.all(np.unique(e, axis=0, return_counts=True)[1] == 2)      # watertight
    assert np.allclose(out["displacement"][6], [2, 0, 1])                 # (1, 2) -> 2 x + 1 z
    assert len(out["sf"]) == 8 and out["unit_factor"] == 10.0
    assert list(out["bc"][:4]) == [1, 2, 1, 2]
    U = np.zeros((3, 4, 3), np.float32)
    U[:, :, 0] = 1
    W = core.planar_frames_to_3d(U, FRAME_Y)
    assert W.shape == (3, 8, 3) and np.allclose(W[1, 5], [0, 0, 1])


def test_boundary_groups_and_sidecar(tmp_path):
    assert core.boundary_groups([(1, "a"), (1, "b"), (2, "domain")]) == ["a", "b"]
    assert core.boundary_groups([(2, "a"), (3, "domain")]) == ["a"]
    assert core.boundary_groups([(2, "a")]) == ["a"]
    msh = tmp_path / "p.msh"
    msh.write_text("x")
    assert core.planar_info(str(msh)) is None
    (tmp_path / "p.planar.json").write_text(json.dumps(FRAME_Y))
    assert core.planar_info(str(msh))["thickness"] == 0.5
