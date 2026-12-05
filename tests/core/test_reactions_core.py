"""Support reactions on the client: world mapping, panel text, graph series (bpy-free)."""

import numpy as np

from blendfea.fea import core

FRAME_Y = {"origin": [0, 2, 0], "e1": [0, 0, 1], "e2": [1, 0, 0], "axis": [0, 1, 0],
           "thickness": 0.5}


def _frames(groups, F, M):
    n = F.shape[0]
    return {"curve_load_factor": np.linspace(0, 1, n), "curve_drive_mm": np.linspace(0, 2, n),
            "curve_drive_N": np.linspace(0, 5, n), "curve_max_displacement_mm": np.zeros(n),
            "drive_units": np.array(["mm", "N"]), "frame_step": np.arange(n),
            "results_step": np.int32(n - 1), "reaction_groups": np.array(groups),
            "curve_reaction_force": F, "curve_reaction_moment": M,
            "curve_reaction_point": np.zeros_like(F)}


def test_reactions_world_2d():
    rx = {"clamp": {"force": [1.0, 2.0, 0.0], "moment": [0, 0, 30.0], "point": [1.0, 0, 0]}}
    w = core.reactions_world(rx, FRAME_Y, units="cm")
    assert np.allclose(w["clamp"]["force"], [2, 0, 1])          # x->Z, y->X
    assert np.allclose(w["clamp"]["moment"], [0, 30, 0])        # about the axis (Y)
    assert np.allclose(w["clamp"]["point"], [0, 20, 1])         # origin (cm) -> mm
    assert core.reactions_world(rx, None) == rx                 # 3D: unchanged


def test_reaction_lines():
    lines = core.reaction_lines({"a": {"force": [0, 0, 10], "moment": [0, -1000, 0]}})
    assert lines[0][0] == "a" and "F (0, 0, 10) N" in lines[0][1] and "M (0, -1e+03, 0)" in lines[0][1]


def test_series_and_choice():
    n = 4
    F = np.zeros((n, 1, 3))
    F[:, 0, 1] = np.arange(n)
    M = np.zeros((n, 1, 3))
    M[:, 0, 2] = 10 * np.arange(n)
    M[0] = np.nan
    c = core.curve_from_frames(_frames(["clamp"], F, M))
    ser = c["series"]
    assert set(ser) == {"clamp Fy [N]", "clamp |F| [N]", "clamp Mz [N mm]", "clamp |M| [N mm]"}
    assert ser["clamp Mz [N mm]"] == [0, 10, 20, 30]           # NaN start -> 0
    y, lab = core.curve_y(c, "clamp Mz [N mm]")
    assert y == ser["clamp Mz [N mm]"] and lab == "clamp Mz [N mm]"
    assert core.curve_y(c, None) == (c["y"], c["ylabel"])
    assert core.curve_y(c, "gone") == (c["y"], c["ylabel"])
    # 2D frame: z moment becomes a moment about world Y
    c2 = core.curve_from_frames(_frames(["clamp"], F, M), FRAME_Y)
    assert "clamp My [N mm]" in c2["series"] and "clamp Fx [N]" in c2["series"]


def test_old_server_frames():
    fr = _frames(["x"], np.zeros((2, 1, 3)), np.zeros((2, 1, 3)))
    for k in ("reaction_groups", "curve_reaction_force", "curve_reaction_moment"):
        fr.pop(k)
    assert core.curve_from_frames(fr)["series"] == {}
