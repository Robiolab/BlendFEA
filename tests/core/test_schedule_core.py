"""Per-BC load schedules on the client: presets, custom points, spec, checks (bpy-free)."""

import pytest

from blendfea.fea import core, fxclient
from test_materials import _props
from test_planar_core import _server_check
from test_rigid_core import _bc


def _sched(mode, **kw):
    return dict(schedule_mode=mode, schedule_at=0.3, schedule_custom="0 0; 0.3 1; 1 1", **kw)


@pytest.mark.parametrize("mode, pts", [
    ("RAMP", [[0, 0], [1, 1]]),
    ("HOLD", [[0, 0], [0.3, 1], [1, 1]]),
    ("LATE", [[0, 0], [0.3, 0], [1, 1]]),
    ("OUT_BACK", [[0, 0], [0.5, 1], [1, 0]]),
    ("CUSTOM", [[0, 0], [0.3, 1], [1, 1]]),
])
def test_presets(mode, pts):
    assert core.schedule_value(_bc("top", "rigid", **_sched(mode))) == pts


def test_spec_preload_then_stroke():
    """Hold a rigid preload, then stroke a force: v3 spec the server accepts."""
    pre = _bc("top", "rigid", **_sched("HOLD"))
    stroke = _bc("side", "force", **_sched("LATE"))
    p = _props("PETG", [_bc("base", "fixed", **_sched("HOLD")), pre, stroke],
               analysis="large_deflection", load_path="OUT", duty="SINGLE",
               element_order="2", units="mm")
    spec = core.build_spec(p)
    assert spec["api_version"] == 3
    b = {x["group"]: x for x in spec["bcs"]}
    assert "schedule" not in b["base"]          # a fixed support has none
    assert b["top"]["schedule"] == [[0, 0], [0.3, 1], [1, 1]]
    assert b["side"]["schedule"] == [[0, 0], [0.3, 0], [1, 1]]
    assert core.bc_label(pre).endswith("· hold after 30%")
    assert core.bc_label(stroke).endswith("· from 30%")
    _server_check(spec)


def test_follow_path_is_unchanged():
    p = _props("PLA", [_bc("base", "fixed"), _bc("top", "force", **_sched("PATH"))])
    spec = core.build_spec(p)
    assert spec["api_version"] == 1 and "schedule" not in spec["bcs"][1]
    assert "·" not in core.bc_label(p.bcs[1])


@pytest.mark.parametrize("text, why", [
    ("0 0; 0.5", "pair"), ("0 0; 0.5 1; 0.5 0", "increase"), ("0 0; 2 1", "0 .. 1"),
    ("", "no points"), ("0 0; 1 50", "-10 .. 10")])
def test_custom_errors(text, why):
    with pytest.raises(ValueError, match=why):
        core.parse_schedule(text)
    p = _props("PLA", [_bc("base", "fixed"),
                       _bc("top", "force", **{**_sched("CUSTOM"), "schedule_custom": text})])
    assert any("Schedule of 'top'" in x for x in core.checklist(p, True))
    assert "schedule" not in core.build_spec(p)["bcs"][1]


def test_capabilities_gate():
    p = _props("PLA", [_bc("base", "fixed"), _bc("top", "force", **_sched("HOLD"))])
    caps2 = fxclient.capabilities_for(2)
    assert any("load schedules" in x for x in core.checklist(p, True, caps=caps2))
    assert core.checklist(p, True, caps=caps2 + ["schedule"]) == []


def test_needed_api():
    """The CLI and the add-on send the lowest API version a spec needs."""
    assert fxclient.needed_api({"bcs": [{"type": "fixed"}, {"type": "force"}]}) == 1
    assert fxclient.needed_api({"bcs": [{"type": "spring"}]}) == 2
    assert fxclient.needed_api({"bcs": [{"type": "rigid", "schedule": [[0, 0], [1, 1]]}]}) == 3
    assert fxclient.needed_api({}) == 1


def test_kinematic_overlap():
    """Same direction prescribed twice on one group with a schedule: the checklist says
    so (the server rejects it); different directions or no schedule pass."""
    def disp(mask, mode):
        return _bc("top", "displacement", disp=(1, -1, 0), disp_mask=mask, **_sched(mode))

    def probs(*bcs):
        return [x for x in core.checklist(_props("PLA", [_bc("base", "fixed"), *bcs]), True)
                if "both set" in x]

    assert probs(disp((False, True, False), "HOLD"), disp((True, True, False), "LATE")) == [
        "Group 'top': Displacement and Displacement both set Y and one has a schedule; "
        "set each direction once (split the group, or merge the entries)"]
    assert "X/Y/Z" in probs(_bc("top", "rigid", **_sched("HOLD")), _bc("top", "fixed"))[0]
    assert probs(disp((False, True, False), "HOLD"), disp((True, False, False), "LATE")) == []
    assert probs(disp((False, True, False), "PATH"), _bc("top", "fixed")) == []
    assert probs(disp((False, True, False), "HOLD"), _bc("top", "force", **_sched("LATE"))) == []
    # the server agrees (when its repo is next to this one)
    import os
    from test_planar_core import SERVER_REPO
    if not os.path.isdir(os.path.join(SERVER_REPO, "server")):
        return
    bad = _props("PLA", [_bc("base", "fixed"), _bc("top", "rigid", **_sched("HOLD")),
                         _bc("top", "fixed")], analysis="large_deflection", load_path="OUT",
                 duty="SINGLE", element_order="2", units="mm")
    with pytest.raises(Exception, match="both prescribe"):
        _server_check(core.build_spec(bad))
