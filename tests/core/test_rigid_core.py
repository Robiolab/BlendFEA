"""Rigid motion BC on the client: spec, labels, checks, 2D mapping, API version (bpy-free)."""

from types import SimpleNamespace as NS

import numpy as np

from blendfea.fea import core, fxclient
from test_materials import _props
from test_planar_core import FRAME_Y, _server_check

BASE = dict(enabled=True, disp=(0, 0, 0), disp_mask=(False,) * 3, force_dir="NEG_Z",
            force_mag=5.0, force=(0, 0, 0), rigid_point_mode="CENTROID",
            rigid_point=(0, 0, 0), rigid_axis="POS_Z", rigid_axis_vec=(0, 0, 1),
            rigid_angle=65.0, rigid_trans=(0, 0, 0))


def _bc(group, type_, **kw):
    d = dict(BASE)
    d.update(kw)
    return NS(group=group, type=type_, **d)


def test_rigid_spec_and_label():
    b = _bc("top", "rigid", rigid_point_mode="CUSTOM", rigid_point=(1, 2, 3),
            rigid_axis="NEG_X", rigid_angle=20.0, rigid_trans=(0, 0.5, 0))
    p = _props("PETG", [_bc("base", "fixed"), b], units="mm", element_order="2")
    spec = core.build_spec(p)
    r = spec["bcs"][1]
    assert r == {"group": "top", "type": "rigid", "point": [1, 2, 3],
                 "translation": [0, 0.5, 0], "rotation": [-20.0, 0.0, 0.0]}
    assert spec["api_version"] == 2
    assert core.bc_label(b) == "20 deg -X + (0, 0.5, 0) mm"
    assert core.validate_spec(spec, ["base", "top"]) == []
    _server_check(spec)
    # a rigid group alone supports the part; a turning one also loads it
    assert core.checklist(_props("PETG", [_bc("top", "rigid")]), True) == []
    probs = core.checklist(_props("PETG", [_bc("top", "rigid", rigid_angle=0.0)]), True)
    assert any("Add a load" in x for x in probs)
    # custom axis is normalised
    c = core.rigid_value(_bc("t", "rigid", rigid_axis="CUSTOM", rigid_axis_vec=(0, 3, 4),
                             rigid_angle=10.0))
    assert np.allclose(c["rotation"], [0, 6, 8]) and c["point"] is None


def test_v1_spec_unchanged():
    """A job without v2 features still goes out as API v1 (older servers accept it)."""
    p = _props("PLA", [_bc("base", "fixed"), _bc("top", "force")])
    spec = core.build_spec(p)
    assert spec["api_version"] == 1
    assert all(set(b) <= {"group", "type", "value", "obstacle"} for b in spec["bcs"])


def test_capabilities_gate():
    p = _props("PETG", [_bc("base", "fixed"), _bc("top", "rigid")])
    assert any("too old" in x for x in core.checklist(p, True, caps=fxclient.capabilities_for(1)))
    assert core.checklist(p, True, caps=fxclient.capabilities_for(2)) == []
    assert core.checklist(p, True, caps=None) == []          # unknown: don't block


def test_rigid_planar():
    """Part extruded along world Y: a turn about Y is the 2D z rotation; the point goes
    into the frame (origin in cm -> mm)."""
    ok = _bc("top", "rigid", rigid_axis="POS_Y", rigid_angle=30.0, rigid_point_mode="CUSTOM",
             rigid_point=(10.0, 20.0, 5.0), rigid_trans=(1.0, 0.0, 2.0))
    p = _props("PETG", [_bc("base", "fixed"), ok], units="cm")
    spec = core.build_spec(p)
    assert core.planar_spec(spec, FRAME_Y) == []
    r = spec["bcs"][1]
    assert np.allclose(r["rotation"], [0, 0, 30])
    assert np.allclose(r["translation"], [2, 1, 0])           # e1 = Z, e2 = X
    assert np.allclose(r["point"], [5, 10, 0])                # origin y = 2 cm = 20 mm
    _server_check(spec)
    bad = _bc("top", "rigid", rigid_axis="POS_Z", rigid_trans=(0, 1, 0))
    spec = core.build_spec(_props("PETG", [_bc("base", "fixed"), bad], units="cm"))
    errs = core.planar_spec(spec, FRAME_Y)
    assert any("turn about the extrusion axis" in e for e in errs)
    assert any("shift within the cross-section" in e for e in errs)


def test_spring_spec():
    b = _bc("base", "spring", k_normal=2.0, k_tangential=0.5)
    p = _props("PETG", [b, _bc("top", "force")], units="mm")
    spec = core.build_spec(p)
    assert spec["bcs"][0] == {"group": "base", "type": "spring", "k_normal": 2.0,
                              "k_tangential": 0.5}
    assert spec["api_version"] == 2 and core.validate_spec(spec, ["base", "top"]) == []
    assert core.checklist(p, True) == []                      # a spring is a support
    assert any("too old" in x for x in core.checklist(p, True, caps=fxclient.capabilities_for(1)))
    assert core.bc_label(b) == "k 2 / 0.5 N/mm³"
    _server_check(spec)
