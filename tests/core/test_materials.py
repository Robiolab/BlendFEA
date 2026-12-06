"""Material catalog (blendfea/fea/materials.py) and the hyperelastic / contact spec."""
import json
import os
import sys
from types import SimpleNamespace as NS

import pytest

from blendfea.fea import core
from blendfea.fea import materials as matlib

SERVER_REPO = os.environ.get("FENICSX_SERVER", os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "FeniCSx-server"))


@pytest.fixture(autouse=True)
def fresh_catalog(monkeypatch, tmp_path):
    """Each test starts offline: bundled snapshot, no cache, no server list."""
    monkeypatch.setattr(matlib, "_state", {"server": None, "cache": None, "snapshot": None,
                                           "cache_path": None})


def test_snapshot_has_the_old_presets_and_flags():
    cat = matlib.catalog()
    assert matlib.source() == "snapshot"
    assert set(matlib.LEGACY) <= set(cat)
    assert {n for n in cat if matlib.is_fdm(n)} == {"PLA", "PLA+", "PETG", "ABS", "ASA", "PA12-CF"}
    assert matlib.is_hyper("Ecoflex-00-30") and matlib.is_hyper("Elastosil-M4601")
    assert matlib.is_hyper("TPU-95A") and matlib.is_hyper("TPU-85A")     # TPU: elastomer
    for n in ("Ecoflex-00-10", "Ecoflex-00-20", "Ecoflex-00-50", "DragonSkin-10",
              "DragonSkin-20", "DragonSkin-30"):
        assert matlib.is_hyper(n), n
    assert not matlib.is_hyper("Resin-Tough") and not matlib.is_hyper("PMMA")
    assert not matlib.is_fdm("Resin-Tough") and not matlib.is_fdm("PMMA")
    assert not matlib.is_hyper("PLA")
    for n, m in cat.items():
        assert m.get("label") and m.get("analysis") in ("static", "hyperelastic"), n


@pytest.mark.skipif(not os.path.isfile(os.path.join(SERVER_REPO, "server", "fxserver", "materials.py")),
                    reason="no FeniCSx-server checkout next to this repo")
def test_snapshot_matches_server_repo():
    """Fails when materials.py changed: run scripts/build.py --fxclient <server repo>."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "_fx_materials", os.path.join(SERVER_REPO, "server", "fxserver", "materials.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert json.loads(json.dumps(mod.MATERIALS)) == json.load(open(matlib.SNAPSHOT))


def test_numbers_are_stable_and_unique():
    # old .blend files stored the position in the fixed list
    assert [matlib.number(n) for n in matlib.LEGACY] == list(range(len(matlib.LEGACY)))
    nums = [matlib.number(n) for n in matlib.catalog()]
    assert len(set(nums)) == len(nums)
    assert all(0 <= v < 2**31 for v in nums)
    items = matlib.enum_items()
    assert [i[3] for i in items] == nums and items[0][1] == "PLA (FDM)"


def test_server_list_wins_and_is_cached(tmp_path):
    matlib.set_cache_path(str(tmp_path / "materials.json"))
    srv = {"PLA": {"label": "PLA", "criterion": "fdm", "analysis": "static"},
           "Rubber-X": {"label": "Rubber X", "criterion": "strain"}}   # older server: no analysis
    matlib.set_from_server(srv)
    assert matlib.source() == "server" and set(matlib.catalog()) == {"PLA", "Rubber-X"}
    assert matlib.is_hyper("Rubber-X")
    assert matlib.missing("PETG") and not matlib.missing("PLA")
    items = matlib.enum_items("PETG")                 # a saved choice the server lacks
    assert items[-1][0] == "PETG" and "not on this server" in items[-1][1]
    assert items[-1][3] == matlib.number("PETG")
    matlib.reset()                                    # offline again: last list from disk
    matlib.set_cache_path(str(tmp_path / "materials.json"))
    assert matlib.source() == "cache" and "Rubber-X" in matlib.catalog()
    assert not matlib.missing("PETG")                 # can't tell while offline


def _props(material, bcs, **kw):
    p = NS(build_axis="Z", build_custom=(0, 0, 1), bcs=bcs, stiffness_scale=1.0,
           strength_scale=1.0, job_name="t", units="cm", analysis="static",
           material=material, element_order="1", gravity=False, gravity_vec=(0, 0, -1),
           target_sf=0.0, solver="auto", np=1, hyper_model="MATERIAL",
           hyper_formulation="auto", load_steps=7,
           groups=[NS(name=n) for n in ("base", "top", "side")])
    p.__dict__.update(kw)
    return p


def test_hyper_spec_with_contact():
    """Elastomer -> hyperelastic block, contact obstacles from typed values or an object."""
    rot = [[1, 0, 0, 0], [0, -1, 0, 0], [0, 0, -1, 0], [0, 0, 0, 1]]   # flipped: local Z = -Z

    class M(list):
        translation = (1.0, 2.0, 3.0)
    empty = NS(matrix_world=M(rot))
    base = dict(enabled=True, disp=(0, 0, 0), disp_mask=(False, False, False),
                ob_point=(0, 0, 0), ob_normal=(0, 0, 1), ob_radius=4.0, ob_motion=(0, 0, -2))
    bcs = [NS(group="base", type="fixed", ob_object=None, **base),
           NS(group="top", type="contact", ob_kind="plane", ob_object=empty, **base),
           NS(group="side", type="contact", ob_kind="cylinder", ob_object=None, **base)]
    p = _props("Ecoflex-00-30", bcs)
    assert core.solve_analysis(p) == "hyperelastic"
    spec = core.build_spec(p, analysis=core.solve_analysis(p))
    assert spec["element_order"] == 2 and spec["hyperelastic"]["load_steps"] == 7
    top = spec["bcs"][1]["obstacle"]
    assert top["point"] == [10.0, 20.0, 30.0] and top["normal"] == [0.0, 0.0, -1.0]
    side = spec["bcs"][2]["obstacle"]
    assert side["axis"] == [0.0, 0.0, 1.0] and side["radius"] == 4.0
    assert core.validate_spec(spec, ["base", "top", "side"]) == []
    assert core.checklist(p, True, "hyperelastic") == []
    p.material = "PLA"
    assert core.solve_analysis(p) == "static" and "hyperelastic" not in core.build_spec(p)
    assert any("Contact needs" in m for m in core.checklist(p, True, "static"))

    server = os.path.join(SERVER_REPO, "server")
    if os.path.isdir(server):          # the server accepts the spec (needs pydantic)
        pytest.importorskip("pydantic")
        sys.path.insert(0, server)
        from fxserver.spec import JobSpec
        JobSpec.model_validate(spec)


def test_missing_material_blocks_submit():
    matlib.set_from_server({"PLA": {"label": "PLA", "criterion": "fdm", "analysis": "static"}})
    bcs = [NS(group="base", type="fixed", enabled=True, disp=(0, 0, 0), disp_mask=(False,) * 3),
           NS(group="top", type="force", enabled=True, disp=(0, 0, 0), disp_mask=(False,) * 3)]
    assert core.checklist(_props("PLA", bcs), True) == []
    assert any("not on this server" in m for m in core.checklist(_props("PETG", bcs), True))


def test_large_deflection_spec():
    """Stiff material + Large deflection -> 'large_deflection' with a load path, contact
    allowed; switched off it is linear static again."""
    base = dict(enabled=True, disp=(0, 0, 0), disp_mask=(False,) * 3, ob_point=(0, 0, 0),
                ob_normal=(0, 0, -1), ob_motion=(0, 0, -2), ob_radius=1.0)
    bcs = [NS(group="base", type="fixed", **base),
           NS(group="top", type="displacement", **{**base, "disp": (0, -3, 0),
                                                    "disp_mask": (True, True, True)}),
           NS(group="side", type="contact", ob_kind="plane", ob_object=None, **base)]
    p = _props("PETG", bcs, large_deflection=True, load_path="OUT_BACK", element_order="2")
    assert core.solve_analysis(p) == "large_deflection"
    assert core.checklist(p, True, "large_deflection") == []
    spec = core.build_spec(p, analysis=core.solve_analysis(p))
    assert spec["hyperelastic"] == {"load_steps": 7, "load_path": [1.0, 0.0], "duty": "single"}
    assert "fatigue_strain" not in spec["material"]["overrides"]
    assert matlib.get("PETG")["fatigue_strain"] == 0.008        # offline snapshot
    assert core.validate_spec(spec, ["base", "top", "side"]) == []
    server = os.path.join(SERVER_REPO, "server")
    if os.path.isdir(server):
        pytest.importorskip("pydantic")
        sys.path.insert(0, server)
        from fxserver.spec import JobSpec
        JobSpec.model_validate(spec)
    p.duty, p.fatigue_strain_pct = "CYCLIC", 1.2
    spec = core.build_spec(p, analysis=core.solve_analysis(p))
    assert spec["hyperelastic"]["duty"] == "cyclic"
    assert spec["material"]["overrides"]["fatigue_strain"] == 0.012
    if os.path.isdir(server):
        JobSpec.model_validate(spec)
    p.large_deflection = False
    assert "fatigue_strain" not in core.build_spec(p, analysis="static")["material"]["overrides"]
    assert core.solve_analysis(p) == "static"
    assert any("Large deflection" in m for m in core.checklist(p, True, "static"))
    p.material, p.large_deflection = "Ecoflex-00-30", True     # elastomers stay hyperelastic
    assert core.solve_analysis(p) == "hyperelastic"
    p.material = "TPU-95A"
    assert core.solve_analysis(p) == "hyperelastic"
