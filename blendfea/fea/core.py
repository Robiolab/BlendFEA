"""bpy-free helpers (unit-testable outside Blender)."""

from __future__ import annotations

import re

import numpy as np

try:
    from . import fxclient
    from . import materials as matlib
except ImportError:          # imported as a plain module (tests)
    import fxclient
    import materials as matlib


def read_msh_groups(path: str) -> list[tuple[int, str]]:
    """Physical names from a Gmsh .msh ($PhysicalNames is ASCII even in binary files)."""
    out = []
    with open(path, "rb") as fh:
        inside = False
        for raw in fh:
            line = raw.strip()
            if line == b"$PhysicalNames":
                inside = True
                next(fh)  # count
                continue
            if line == b"$EndPhysicalNames":
                break
            if inside:
                m = re.match(rb'(\d+)\s+(\d+)\s+"(.*)"', line)
                if m:
                    out.append((int(m.group(1)), m.group(3).decode(errors="replace")))
            elif line.startswith(b"$Nodes"):
                break  # no names section before the mesh data
    return out


def boundary_groups(groups: list[tuple[int, str]]) -> list[str]:
    """Names of the BC groups: one dimension below the mesh (surfaces of a volume mesh,
    curves of a 2D mesh)."""
    dims = {d for d, _ in groups}
    bdim = 1 if 1 in dims and 3 not in dims else 2
    return [n for d, n in groups if d == bdim]


UNIT_TO_MM = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "in": 25.4}


def read_msh_bbox(path: str) -> list[float] | None:
    """Bounding-box size [dx, dy, dz] of an ASCII Gmsh .msh (v2 or v4), in the file's
    own units. None for binary files or anything unreadable."""
    try:
        with open(path, "rb") as fh:
            version, binary = None, False
            for raw in fh:
                line = raw.strip()
                if line == b"$MeshFormat":
                    fmt = next(fh).split()
                    version, binary = fmt[0].decode(), fmt[1] != b"0"
                    if binary:
                        return None
                elif line == b"$Nodes":
                    break
            else:
                return None
            body = []
            for raw in fh:
                if raw.startswith(b"$EndNodes"):
                    break
                body.append(raw)
    except (OSError, StopIteration, IndexError):
        return None
    try:
        if version and version.startswith("4"):
            # v4: header, then per entity block: "dim tag parametric n", n tag lines, n coord lines
            n_blocks = int(body[0].split()[0])
            coords, i = [], 1
            for _ in range(n_blocks):
                n = int(body[i].split()[3])
                i += 1 + n                      # skip the block header and the node tags
                coords.extend(r.split()[:3] for r in body[i:i + n])
                i += n
        else:
            coords = [r.split()[1:4] for r in body[1:]]   # v2: "tag x y z"
        if not coords:
            return None
        pts = np.asarray(coords, dtype=float)
        return (pts.max(axis=0) - pts.min(axis=0)).tolist()
    except (ValueError, IndexError):
        return None


def suggest_units(bbox_file_units, current: str) -> str | None:
    """A unit that makes the part a plausible 1 mm .. 5 m across, when the current one
    does not (e.g. a Blender model in metres read as mm). None if current is fine."""
    diag = float(np.linalg.norm(bbox_file_units))
    if diag <= 0:
        return None
    if 1.0 <= diag * UNIT_TO_MM[current] <= 5000.0:
        return None
    for u in ("m", "mm", "cm", "in"):
        if 1.0 <= diag * UNIT_TO_MM[u] <= 5000.0:
            return u
    return None


FORCE_DIRS = {"NEG_Z": (0, 0, -1), "POS_Z": (0, 0, 1), "NEG_X": (-1, 0, 0),
              "POS_X": (1, 0, 0), "NEG_Y": (0, -1, 0), "POS_Y": (0, 1, 0)}
DIR_LABEL = {"NEG_Z": "-Z", "POS_Z": "+Z", "NEG_X": "-X", "POS_X": "+X", "NEG_Y": "-Y",
             "POS_Y": "+Y", "NORMAL": "push", "CUSTOM": ""}


NONLINEAR = ("hyperelastic", "large_deflection")
LOAD_PATHS = {"OUT": [1.0], "OUT_BACK": [1.0, 0.0]}


def solve_analysis(p) -> str:
    """The analysis the Solve button runs: what the server says the material needs
    (hyperelastic for elastomers, else linear static), or large deflection for a stiff
    material when that option is on."""
    a = matlib.analysis_for(p.material)
    if a == "static" and getattr(p, "large_deflection", False):
        return "large_deflection"
    return a


def obstacle_value(bc, units="mm") -> dict:
    """Spec 'obstacle' dict for a contact BC (all lengths in mm).

    With bc.ob_object set, its world position and local Z axis are used
    (scene coordinates are in mesh units, hence the unit factor).
    """
    uf = UNIT_TO_MM.get(units, 1.0)
    obj = getattr(bc, "ob_object", None)
    if obj is not None:
        m = obj.matrix_world
        point = [float(c) * uf for c in m.translation]
        z = [float(m[i][2]) for i in range(3)]
        n = float(np.linalg.norm(z)) or 1.0
        direction = [c / n for c in z]
    else:
        point = [float(c) for c in bc.ob_point]
        direction = [float(c) for c in bc.ob_normal]
    ob = {"kind": bc.ob_kind, "point": point, "motion": [float(c) for c in bc.ob_motion]}
    if bc.ob_kind == "plane":
        ob["normal"] = direction
    else:
        ob["radius"] = float(bc.ob_radius)
        if bc.ob_kind == "cylinder":
            ob["axis"] = direction
    return ob


def force_value(bc):
    """Spec value for a force BC: vector [N], or scalar [N] for 'push on face'."""
    if bc.force_dir == "NORMAL":
        return float(bc.force_mag)
    if bc.force_dir == "CUSTOM":
        return [float(c) for c in bc.force]
    return [float(bc.force_mag) * c for c in FORCE_DIRS[bc.force_dir]]


def torque_value(bc) -> list[float]:
    """Spec value for a torque BC: moment vector [N mm]."""
    if bc.torque_axis == "CUSTOM":
        return [float(c) for c in bc.torque]
    return [float(bc.torque_mag) * c for c in FORCE_DIRS[bc.torque_axis]]


def rigid_value(bc) -> dict:
    """Spec fields of a rigid BC: point [mm] (None = centroid), translation [mm], rotation
    vector [deg]."""
    if bc.rigid_axis == "CUSTOM":
        a = np.asarray([float(c) for c in bc.rigid_axis_vec])
        n = float(np.linalg.norm(a))
        a = a / n if n > 0 else np.zeros(3)
    else:
        a = np.asarray(FORCE_DIRS[bc.rigid_axis], float)
    return {"point": ([float(c) for c in bc.rigid_point] if bc.rigid_point_mode == "CUSTOM"
                      else None),
            "translation": [float(c) for c in bc.rigid_trans],
            "rotation": (float(bc.rigid_angle) * a).tolist()}


SCHEDULED_TYPES = ("displacement", "force", "pressure", "contact", "torque", "rigid")


def parse_schedule(text: str) -> list[list[float]]:
    """'0 0; 0.3 1; 1 1' -> [[0, 0], [0.3, 1], [1, 1]]; ValueError with a reason."""
    pts = []
    for part in text.replace(",", " ").split(";"):
        if not part.strip():
            continue
        f = part.split()
        if len(f) != 2:
            raise ValueError(f"'{part.strip()}' is not an 's a' pair")
        pts.append([float(f[0]), float(f[1])])
    if not pts:
        raise ValueError("no points")
    s_ = [q[0] for q in pts]
    if any(not 0.0 <= x <= 1.0 for x in s_):
        raise ValueError("s must lie within 0 .. 1")
    if any(b <= a for a, b in zip(s_, s_[1:])):
        raise ValueError("s must increase from point to point")
    if any(abs(q[1]) > 10 for q in pts):
        raise ValueError("amplitudes must lie within -10 .. 10")
    return pts


def schedule_value(bc) -> list[list[float]] | None:
    """Spec 'schedule' of a BC, or None (follows the global load path)."""
    m = getattr(bc, "schedule_mode", "PATH")
    if bc.type not in SCHEDULED_TYPES or m == "PATH":
        return None
    t = round(float(bc.schedule_at), 4)
    return {"RAMP": [[0.0, 0.0], [1.0, 1.0]],
            "HOLD": [[0.0, 0.0], [t, 1.0], [1.0, 1.0]],
            "LATE": [[0.0, 0.0], [t, 0.0], [1.0, 1.0]],
            "OUT_BACK": [[0.0, 0.0], [0.5, 1.0], [1.0, 0.0]]}.get(m) or parse_schedule(
        bc.schedule_custom)


def schedule_label(bc) -> str:
    m = getattr(bc, "schedule_mode", "PATH")
    if bc.type not in SCHEDULED_TYPES or m == "PATH":
        return ""
    pct = f"{bc.schedule_at * 100:.0f}%"
    return {"RAMP": "ramp", "HOLD": f"hold after {pct}", "LATE": f"from {pct}",
            "OUT_BACK": "out & back", "CUSTOM": "custom"}[m]


def bc_label(bc) -> str:
    out = _bc_label(bc)
    sl = schedule_label(bc)
    return f"{out} · {sl}" if sl else out


def _bc_label(bc) -> str:
    if bc.type == "spring":
        return f"k {bc.k_normal:g} / {bc.k_tangential:g} N/mm³"
    if bc.type == "rigid":
        ax = "custom" if bc.rigid_axis == "CUSTOM" else DIR_LABEL[bc.rigid_axis]
        out = f"{bc.rigid_angle:g} deg {ax}"
        if any(abs(c) > 0 for c in bc.rigid_trans):
            out += " + (" + ", ".join(f"{c:g}" for c in bc.rigid_trans) + ") mm"
        return out
    if bc.type == "torque":
        if bc.torque_axis == "CUSTOM":
            return "(" + ", ".join(f"{c:g}" for c in bc.torque) + ") N mm"
        return f"{bc.torque_mag:g} N mm {DIR_LABEL[bc.torque_axis]}"
    if bc.type == "force":
        if bc.force_dir == "CUSTOM":
            return "(" + ", ".join(f"{c:g}" for c in bc.force) + ") N"
        return f"{bc.force_mag:g} N {DIR_LABEL[bc.force_dir]}"
    if bc.type == "pressure":
        return f"{bc.pressure:g} MPa"
    if bc.type == "contact":
        mv = ", ".join(f"{c:g}" for c in bc.ob_motion)
        return f"{bc.ob_kind} moves ({mv}) mm"
    if bc.type == "displacement":
        return " ".join(f"{'xyz'[i]}={bc.disp[i]:g}" if bc.disp_mask[i] else f"{'xyz'[i]} free"
                        for i in range(3))
    return "fixed"


def build_spec(p, client_info: dict | None = None, analysis: str | None = None) -> dict:
    """Job spec dict from an BlendFEAJobProps-like object (attribute access)."""
    axis = {"X": [1, 0, 0], "Y": [0, 1, 0], "Z": [0, 0, 1]}.get(p.build_axis)
    bd = axis or [float(c) for c in p.build_custom]
    bcs = []
    for bc in p.bcs:
        if not bc.enabled or not bc.group:
            continue
        if bc.type == "fixed":
            bcs.append({"group": bc.group, "type": "fixed"})
        elif bc.type == "displacement":
            val = [float(bc.disp[i]) if bc.disp_mask[i] else None for i in range(3)]
            bcs.append({"group": bc.group, "type": "displacement", "value": val})
        elif bc.type == "force":
            bcs.append({"group": bc.group, "type": "force", "value": force_value(bc)})
        elif bc.type == "pressure":
            bcs.append({"group": bc.group, "type": "pressure", "value": float(bc.pressure)})
        elif bc.type == "torque":
            bcs.append({"group": bc.group, "type": "torque", "value": torque_value(bc)})
        elif bc.type == "rigid":
            bcs.append({"group": bc.group, "type": "rigid", **rigid_value(bc)})
        elif bc.type == "spring":
            bcs.append({"group": bc.group, "type": "spring", "k_normal": float(bc.k_normal),
                        "k_tangential": float(bc.k_tangential)})
        elif bc.type == "contact":
            bcs.append({"group": bc.group, "type": "contact",
                        "obstacle": obstacle_value(bc, p.units)})
        try:
            sch = schedule_value(bc)
        except ValueError:
            sch = None          # the checklist reports it
        if sch is not None:
            bcs[-1]["schedule"] = sch
    overrides = {}
    if abs(p.stiffness_scale - 1.0) > 1e-9:
        overrides["stiffness_scale"] = float(p.stiffness_scale)
    if abs(p.strength_scale - 1.0) > 1e-9:
        overrides["strength_scale"] = float(p.strength_scale)
    fat = float(getattr(p, "fatigue_strain_pct", 0.0) or 0.0)
    if fat > 0 and (analysis or p.analysis) == "large_deflection":
        overrides["fatigue_strain"] = fat / 100.0
    spec = {
        # the lowest version the job needs, so older servers still take ordinary jobs
        "api_version": 1,            # set below from the whole spec
        "name": p.job_name or "blender job",
        "units": p.units,
        "analysis": analysis or p.analysis,
        "material": {"preset": p.material, "overrides": overrides},
        "build_direction": bd,
        "element_order": int(p.element_order),
        "bcs": bcs,
        "acceleration_g": [float(c) for c in p.gravity_vec] if p.gravity else None,
        "target_safety_factor": float(p.target_sf) if p.target_sf > 0 else None,
        "solver": {"type": p.solver, "np": int(p.np)},
        "client": client_info or {},
    }
    if spec["analysis"] in NONLINEAR or matlib.is_hyper(p.material):
        hs = {"load_steps": int(p.load_steps),
              "load_path": LOAD_PATHS.get(getattr(p, "load_path", "OUT"), [1.0])}
        if getattr(p, "control", "LOAD") == "ARC":
            hs["control"] = "arc_length"
        if spec["analysis"] == "large_deflection":
            hs["duty"] = "cyclic" if getattr(p, "duty", "SINGLE") == "CYCLIC" else "single"
        else:
            hs.update({"model": None if p.hyper_model == "MATERIAL" else p.hyper_model,
                       "formulation": p.hyper_formulation})
            if spec["element_order"] == 1 and p.hyper_formulation != "displacement":
                spec["element_order"] = 2      # mixed u-p needs P2/P1
        spec["hyperelastic"] = hs
    spec["api_version"] = fxclient.needed_api(spec)
    return spec


def validate_spec(spec: dict, mesh_groups: list[str] | None) -> list[str]:
    errs = []
    if spec["analysis"] == "static" or spec["analysis"] in NONLINEAR:
        if not any(b["type"] in SUPPORT_TYPES for b in spec["bcs"]):
            errs.append("Add at least one Fixed, Displacement, Rigid motion or Elastic support")
        if not _has_load(spec["bcs"], spec["acceleration_g"]):
            errs.append("No loads defined (force, pressure, self weight, contact or a "
                        "non-zero displacement)")
    if spec["analysis"] == "static" and any(b["type"] == "contact" for b in spec["bcs"]):
        errs.append("Contact needs a large-deformation solve (Large deflection, or an "
                    "elastomer material)")
    if mesh_groups is not None:
        for b in spec["bcs"]:
            if b["group"] not in mesh_groups:
                errs.append(f"Group '{b['group']}' is not in the mesh ({', '.join(mesh_groups)})")
    return errs


def _has_load(bcs, gravity) -> bool:
    """bcs: spec dicts. A non-zero prescribed displacement also loads the part."""
    for b in bcs:
        if b["type"] in ("force", "pressure", "contact", "torque"):
            return True
        if b["type"] == "displacement" and any(v for v in b["value"] if v is not None):
            return True
        if b["type"] == "rigid" and any(abs(v) > 0 for v in
                                        list(b.get("rotation") or []) + list(b.get("translation") or [])):
            return True
    return bool(gravity)


SUPPORT_TYPES = ("fixed", "displacement", "rigid", "spring")


def _prescribed(b) -> set[int]:
    """Displacement components a BC entry prescribes (fixed, displacement, rigid)."""
    if b.type in ("fixed", "rigid"):
        return {0, 1, 2}
    if b.type == "displacement":
        return {i for i in range(3) if b.disp_mask[i]}
    return set()


def _scheduled(b) -> bool:
    return b.type in SCHEDULED_TYPES and getattr(b, "schedule_mode", "PATH") != "PATH"


def kinematic_overlaps(bcs) -> list[str]:
    """Two entries on one group prescribing the same component, one of them scheduled:
    the server rejects it (one value would silently win along the path)."""
    probs = []
    names = {"fixed": "Fixed", "displacement": "Displacement", "rigid": "Rigid motion"}
    for i, a in enumerate(bcs):
        for b in bcs[i + 1:]:
            if not a.group or a.group != b.group or not (_scheduled(a) or _scheduled(b)):
                continue
            both = _prescribed(a) & _prescribed(b)
            if both:
                comp = "/".join("XYZ"[k] for k in sorted(both))
                probs.append(f"Group '{a.group}': {names[a.type]} and {names[b.type]} both set "
                             f"{comp} and one has a schedule; set each direction once "
                             "(split the group, or merge the entries)")
    return probs


def checklist(p, mesh_ok: bool, analysis="static", caps=None) -> list[str]:
    """Problems that block a submit (empty list = ready). Cheap: called from draw()."""
    probs = []
    if not mesh_ok:
        return ["No mesh yet - Generate Mesh in step 3 (or pick a tagged .msh file)"]
    groups = [g.name for g in p.groups]
    if not [g for g in groups if g != "_untagged"]:
        return ["No tagged face groups in the mesh - in step 2, select faces, "
                "'Assign Selected Faces' to a group, then Generate Mesh again"]
    active = [b for b in p.bcs if b.enabled]
    for b in active:
        if not b.group:
            probs.append(f"A {b.type} entry has no group")
        elif b.group not in groups:
            probs.append(f"Group '{b.group}' is not in this mesh")
    for t, name in (("rigid", "Rigid motion"), ("spring", "Elastic support")):
        if caps is not None and t not in caps and any(b.type == t for b in active):
            probs.append(f"This server is too old for {name} (needs API v2): update it")
    sched = [b for b in active if b.type in SCHEDULED_TYPES
             and getattr(b, "schedule_mode", "PATH") != "PATH"]
    if sched and caps is not None and "schedule" not in caps:
        probs.append("This server is too old for load schedules (needs API v3): update it, "
                     "or set the schedules back to 'Follow load path'")
    for b in sched:
        if b.schedule_mode == "CUSTOM":
            try:
                parse_schedule(b.schedule_custom)
            except ValueError as e:
                probs.append(f"Schedule of '{b.group}': {e}")
    probs += kinematic_overlaps(active)
    nl = analysis in NONLINEAR or matlib.is_hyper(p.material)
    if (nl and getattr(p, "control", "LOAD") == "ARC" and caps is not None
            and "arc_length" not in caps):
        probs.append("This server is too old for arc length (needs API v4): update it, or "
                     "set Stepping back to 'Load steps'")
    if matlib.missing(p.material):
        probs.append(f"Material '{p.material}' is not on this server: pick another one")
    nonlinear = analysis in NONLINEAR
    if any(b.type == "contact" for b in active) and not nonlinear:
        probs.append("Contact needs a large-deformation solve: turn on Large deflection in "
                     "step 4 (or use an elastomer such as Ecoflex)")
    if analysis == "static" or nonlinear:
        if not any(b.type in SUPPORT_TYPES for b in active):
            probs.append("Add a support (Fixed, Displacement, Rigid motion or Elastic support)")
        loads = [{"type": b.type, "value": [b.disp[i] if b.disp_mask[i] else None for i in range(3)],
                  **(rigid_value(b) if b.type == "rigid" else {})} for b in active]
        if not _has_load(loads, p.gravity):
            probs.append("Add a load (Force, Pressure, Self weight" +
                         (", Contact or a non-zero displacement)" if nonlinear else ")"))
    return probs


# ---------------------------------------------------------------- colormaps
def _ramp(t, stops):
    t = np.clip(np.asarray(t, float), 0.0, 1.0)
    xs = np.array([s[0] for s in stops])
    cols = np.array([s[1] for s in stops], float)
    return np.stack([np.interp(t, xs, cols[:, i]) for i in range(3)], axis=1)


def sf_colors(sf, target):
    """Red below 1, orange to yellow up to target, green above 2*target."""
    sf = np.asarray(sf, float)
    t = np.where(sf < 1.0, 0.25 * sf,
                 np.where(sf < target, 0.25 + 0.35 * (sf - 1) / max(target - 1, 1e-9),
                          0.6 + 0.4 * (sf - target) / max(target, 1e-9)))
    stops = [(0.0, (0.55, 0.0, 0.0)), (0.249, (0.9, 0.05, 0.05)), (0.25, (0.95, 0.45, 0.05)),
             (0.6, (0.95, 0.85, 0.1)), (1.0, (0.1, 0.65, 0.2))]
    return _ramp(t, stops)


def seq_colors(v, vmax=None):
    v = np.asarray(v, float)
    vmax = vmax or (float(np.max(v)) if len(v) else 1.0) or 1.0
    stops = [(0.0, (0.05, 0.05, 0.45)), (0.25, (0.0, 0.45, 0.9)), (0.5, (0.1, 0.8, 0.4)),
             (0.75, (0.95, 0.8, 0.1)), (1.0, (0.85, 0.1, 0.05))]
    return _ramp(v / vmax, stops)


def bc_colors(bc):
    lut = np.array([(0.75, 0.75, 0.75), (0.15, 0.4, 0.9), (0.9, 0.2, 0.15)])
    return lut[np.clip(np.asarray(bc, int), 0, 2)]


def srgb_to_linear(c):
    c = np.asarray(c, float)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


# ---------------------------------------------------------------- motion (frames.npz)
def frame_to_world(vec, frame: dict | None, point=False, units="mm"):
    """A vector of a 2D job (cross-section frame: x, y, along the axis) in world axes.
    point=True: a position [mm] -> world [mm] (the frame origin is in mesh units).
    Without a frame (a 3D job) the vector is returned as it is."""
    v = np.asarray(vec, float)
    if frame is None:
        return v
    R = _frame_rows(frame)
    w = v @ R
    if point:
        w = w + np.asarray(frame["origin"], float) * UNIT_TO_MM.get(units, 1.0)
    return w


def reactions_world(rx: dict, frame: dict | None = None, units="mm") -> dict:
    """summary['reactions'] {group: {force, moment, point}} in world axes (2D jobs report
    them in the cross-section frame)."""
    out = {}
    for g, r in (rx or {}).items():
        out[g] = {k: (None if r.get(k) is None
                      else frame_to_world(r[k], frame, k == "point", units).tolist())
                  for k in ("force", "moment", "point")}
    return out


def reaction_lines(rx: dict) -> list[tuple[str, str]]:
    """(group, 'F (..) N  |F| ..  M (..) N mm') per support, for the Results panel."""
    def g3(v):
        big = max((abs(c) for c in v), default=0.0)
        return "(" + ", ".join(f"{(c if abs(c) > 1e-9 * big else 0.0):.3g}" for c in v) + ")"
    out = []
    for g, r in rx.items():
        f, m = r.get("force"), r.get("moment")
        txt = f"F {g3(f)} N" if f is not None else ""
        if m is not None:
            txt += f"   M {g3(m)} N mm"
        out.append((g, txt))
    return out


def reaction_series(fr, frame: dict | None = None) -> dict:
    """Per-step reaction components from frames.npz, keyed by a plot label such as
    'clamp Mz [N mm]' (world axes). Empty for an older server."""
    if "reaction_groups" not in fr:
        return {}
    groups = [str(g) for g in fr["reaction_groups"]]
    out = {}
    for key, arr, unit in (("F", fr["curve_reaction_force"], "N"),
                           ("M", fr["curve_reaction_moment"], "N mm")):
        A = np.asarray(arr, float)
        if A.ndim != 3 or A.shape[1] != len(groups):
            continue
        if frame is not None:
            A = A @ _frame_rows(frame)
        for j, g in enumerate(groups):
            for i, ax in enumerate("xyz"):
                col = A[:, j, i]
                if np.all(np.abs(np.nan_to_num(col)) < 1e-12):
                    continue                  # e.g. Fz / Mx / My of a 2D job
                out[f"{g} {key}{ax} [{unit}]"] = np.nan_to_num(col).tolist()
            out[f"{g} |{key}| [{unit}]"] = np.linalg.norm(np.nan_to_num(A[:, j]), axis=1).tolist()
    return out


def amplitude_series(fr) -> dict:
    """Per-step amplitude [%] of every BC with its own load schedule (frames.npz),
    keyed by a plot label such as 'clamp amplitude [%]'. Empty without schedules."""
    if "amplitude_groups" not in fr:
        return {}
    a = np.asarray(fr["curve_amplitude"], float)
    return {f"{g} amplitude [%]": (a[:, i] * 100.0).tolist()
            for i, g in enumerate(str(x) for x in fr["amplitude_groups"])}


def curve_x(c: dict, choice: str | None):
    """(x values, x label, turn index) of a viewport curve: the default (drive stroke or
    load), or the amplitude of a scheduled BC. turn: where the way back starts."""
    ser = c.get("xseries") or {}
    if choice and choice in ser:
        x = ser[choice]
        return x, choice, int(np.argmax(x)) if len(x) else 0
    return c["x"], c["xlabel"], c["turn"]


def curve_y(c: dict, choice: str | None):
    """(y values, y label) of a viewport curve: the default, or a reaction series."""
    ser = c.get("series") or {}
    if choice and choice in ser:
        return ser[choice], choice
    return c["y"], c["ylabel"]


def curve_from_frames(fr, frame: dict | None = None) -> dict:
    """Plot data for the viewport graph from a frames.npz mapping: force vs stroke of the
    drive when there is one, else max displacement vs load; 'series' holds the support
    reactions per step (other y-axes to choose from). JSON-able."""
    lf = np.asarray(fr["curve_load_factor"], float)
    d = np.asarray(fr["curve_drive_mm"], float)
    f = np.asarray(fr["curve_drive_N"], float)
    if len(d) > 1 and np.all(np.isfinite(d)) and np.all(np.isfinite(f)):
        xu, fu = [str(v) for v in fr["drive_units"]] if "drive_units" in fr else ("mm", "N")
        rot = xu == "deg"
        x, y = d, f
        xl, yl = f"{'rotation' if rot else 'stroke'} [{xu}]", f"{'moment' if rot else 'force'} [{fu}]"
    else:
        x, y = lf * 100.0, np.asarray(fr["curve_max_displacement_mm"], float)
        xl, yl = "load [%]", "max |u| [mm]"
    return {"x": x.tolist(), "y": y.tolist(), "xlabel": xl, "ylabel": yl,
            "load": lf.tolist(), "turn": int(np.argmax(x)) if len(x) else 0,
            "frame_step": np.asarray(fr["frame_step"], int).tolist(),
            "results_step": int(fr["results_step"]),
            "series": reaction_series(fr, frame), "xseries": amplitude_series(fr)}


def frame_index(frame: float, start: int, spacing: int, n: int) -> float:
    """Fractional index into the stored frames at a timeline frame."""
    if n <= 1:
        return 0.0
    return min(max((frame - start) / max(spacing, 1), 0.0), n - 1)


def field_rgb(name: str, values, summ: dict, vmax: float | None = None):
    """Colours of a result field as on import (the same scales), or None for a field
    without a colour map. vmax overrides the scale of the sequential maps."""
    v = np.asarray(values, float)
    if name == "sf":
        return sf_colors(v, summ.get("target_safety_factor") or 2.0)
    if name == "von_mises":
        return seq_colors(v, vmax or summ.get("max_von_mises_excl_supports_MPa"))
    if name == "disp_magnitude":
        return seq_colors(v, vmax)
    if name == "strain_max":
        return seq_colors(np.maximum(v, 0.0), vmax or summ.get("max_strain_excl_supports"))
    return None


def frame_fields(fr, frame: dict | None = None) -> dict:
    """Per-frame values of the colour fields from frames.npz, (n_frames, n) each, in
    the point order of the result mesh (a 2D result: both caps of the extrusion).
    Empty for an older server (no per-frame stress)."""
    if "frame_von_mises" not in fr:
        return {}
    U = np.asarray(fr["displacement"], float) / float(fr["unit_factor"])
    out = {"von_mises": np.asarray(fr["frame_von_mises"], np.float32),
           "strain_max": np.asarray(fr["frame_strain"], np.float32)}
    if frame is not None:
        out = {k: np.concatenate([v, v], axis=1) for k, v in out.items()}
        U = planar_frames_to_3d(U, frame)
    out["disp_magnitude"] = np.linalg.norm(U, axis=2).astype(np.float32)
    return out


def field_at(F: np.ndarray, t: float) -> np.ndarray:
    """Frames F (n_frames, n) linearly interpolated at a fractional frame index."""
    i = min(int(t), len(F) - 2) if len(F) > 1 else 0
    if len(F) == 1:
        return F[0]
    a = t - i
    return (1 - a) * F[i] + a * F[i + 1]


def anim_spacing(n_frames: int) -> int:
    """Timeline frames per stored step: the whole stroke in about 4 s at 24 fps."""
    return int(max(1, min(6, round(96 / max(n_frames - 1, 1)))))


def frame_to_step(frame: float, start: int, spacing: int, frame_step) -> float:
    """Fractional curve step shown at a timeline frame (frames hold every stored step,
    `spacing` timeline frames apart, starting at `start`)."""
    n = len(frame_step)
    if n == 0:
        return 0.0
    t = min(max((frame - start) / max(spacing, 1), 0.0), n - 1)
    i = min(int(t), n - 2) if n > 1 else 0
    if n == 1:
        return float(frame_step[0])
    a = t - i
    return frame_step[i] + a * (frame_step[i + 1] - frame_step[i])


def value_at(values, s: float) -> float:
    """values[] linearly interpolated at a fractional index."""
    n = len(values)
    if n == 0:
        return float("nan")
    s = min(max(s, 0.0), n - 1)
    i = min(int(s), n - 2) if n > 1 else 0
    if n == 1:
        return float(values[0])
    return float(values[i] + (s - i) * (values[i + 1] - values[i]))


def axis_range(v) -> tuple[float, float]:
    """Plot range that includes 0 and the data, padded 5 %."""
    v = np.asarray(v, float)
    v = v[np.isfinite(v)]
    lo, hi = min(0.0, float(v.min()) if len(v) else 0.0), max(0.0, float(v.max()) if len(v) else 1.0)
    pad = 0.05 * ((hi - lo) or 1.0)
    return lo - (pad if lo < 0 else 0.0), hi + pad


# ---------------------------------------------------------------- 2D (planar) parts
PLANAR_MODES = ("plane_stress", "plane_strain")


def planar_sidecar(msh_path: str) -> str:
    import os
    return os.path.splitext(msh_path)[0] + ".planar.json"


def planar_info(msh_path: str) -> dict | None:
    """The frame written by the 2D mesher next to a 2D .msh, or None (a 3D mesh)."""
    import json
    import os
    if not msh_path:
        return None
    path = planar_sidecar(msh_path)
    if not os.path.isfile(path) or (os.path.isfile(msh_path)
                                    and os.path.getmtime(path) < os.path.getmtime(msh_path) - 5):
        return None
    try:
        with open(path) as fh:
            info = json.load(fh)
    except (OSError, ValueError):
        return None
    return info if all(k in info for k in ("origin", "e1", "e2", "axis", "thickness")) else None


def _frame_rows(info):
    return np.array([info["e1"], info["e2"], info["axis"]], float)


def to_local(vec, info, allow_free=False):
    """World vector -> (x, y, along-axis) in the 2D frame. With allow_free, None entries
    (free components) stay None where they feed a local component."""
    R = _frame_rows(info)
    if not allow_free or all(v is not None for v in vec):
        return (R @ np.array([0.0 if v is None else float(v) for v in vec])).tolist()
    out = []
    for i in range(3):
        cols = [j for j in range(3) if abs(R[i, j]) > 1e-9]
        out.append(None if any(vec[j] is None for j in cols)
                   else float(sum(R[i, j] * vec[j] for j in cols)))
    return out


def planar_spec(spec: dict, info: dict, mode: str = "plane_stress") -> list[str]:
    """Turn a spec written in world coordinates into one for the 2D mesh (in place):
    vectors into the cross-section frame, 'planar' with the thickness in mm, the frame in
    spec['client'] (results are mapped back with it). Returns problems for the user."""
    uf = UNIT_TO_MM.get(spec.get("units", "mm"), 1.0)
    errs = []
    ax = np.asarray(info["axis"], float)
    axs = "(" + ", ".join(f"{c:.3g}" for c in ax) + ")"

    def small(x, ref):
        return abs(x) <= 1e-6 * max(ref, 1e-12)

    for b in spec["bcs"]:
        t, v = b["type"], b.get("value")
        if t == "displacement":
            loc = to_local(v, info, allow_free=True)
            if loc[2] is not None and abs(loc[2]) > 1e-12:
                errs.append(f"'{b['group']}': in 2D a displacement along the extrusion axis {axs} "
                            "must be free or 0")
            R = np.abs(_frame_rows(info))
            on_axes = bool(np.all((R < 1e-9) | (np.abs(R - 1) < 1e-9)))
            if any(c is None for c in v) and not on_axes:
                errs.append(f"'{b['group']}': free (unheld) directions only work in 2D when the "
                            "part's cross-section lies along world axes")
            loc[2] = None
            if all(c is None for c in loc):
                errs.append(f"'{b['group']}': no in-plane component is held")
            b["value"] = loc
        elif t in ("force", "torque") and isinstance(v, list):
            loc = to_local(v, info)
            ref = float(np.linalg.norm(v))
            if t == "force":
                if not small(loc[2], ref):
                    errs.append(f"'{b['group']}': in 2D a force must lie in the cross-section "
                                f"(no part along the extrusion axis {axs})")
                loc[2] = 0.0
            else:
                if not (small(loc[0], ref) and small(loc[1], ref)):
                    errs.append(f"'{b['group']}': in 2D a torque must turn about the extrusion "
                                f"axis {axs}")
                loc[0] = loc[1] = 0.0
            b["value"] = loc
        elif t == "rigid":
            rot = to_local(b["rotation"], info)
            ref = float(np.linalg.norm(b["rotation"]))
            if not (small(rot[0], ref) and small(rot[1], ref)):
                errs.append(f"'{b['group']}': in 2D a rigid motion may only turn about the "
                            f"extrusion axis {axs}")
            b["rotation"] = [0.0, 0.0, rot[2]]
            tr = to_local(b["translation"], info)
            if not small(tr[2], float(np.linalg.norm(b["translation"])) or 1.0):
                errs.append(f"'{b['group']}': in 2D a rigid motion must shift within the "
                            "cross-section (nothing along the extrusion axis)")
            b["translation"] = [tr[0], tr[1], 0.0]
            if b.get("point") is not None:
                o_mm = np.asarray(info["origin"], float) * uf
                pt = to_local((np.asarray(b["point"], float) - o_mm).tolist(), info)
                b["point"] = [pt[0], pt[1], 0.0]
        elif t == "contact":
            ob = b["obstacle"]
            o_mm = np.asarray(info["origin"], float) * uf
            ob["point"] = to_local((np.asarray(ob["point"], float) - o_mm).tolist(), info)
            ob["point"][2] = 0.0
            ob["motion"] = to_local(ob["motion"], info)
            if not small(ob["motion"][2], np.linalg.norm(ob["motion"]) or 1):
                errs.append(f"'{b['group']}': in 2D the obstacle must move within the "
                            "cross-section")
            ob["motion"][2] = 0.0
            if ob["kind"] == "plane":
                ob["normal"] = to_local(ob["normal"], info)
                if not small(ob["normal"][2], 1.0) and abs(ob["normal"][2]) > 1e-3:
                    errs.append(f"'{b['group']}': in 2D the obstacle plane must be square to the "
                                "cross-section (its normal in the cross-section plane)")
                ob["normal"][2] = 0.0
            elif ob["kind"] == "cylinder":
                a = np.asarray(to_local(ob["axis"], info), float)
                if np.linalg.norm(a[:2]) > 1e-3 * np.linalg.norm(a):
                    errs.append(f"'{b['group']}': in 2D a cylinder obstacle must run along the "
                                f"extrusion axis {axs}")
                ob["axis"] = [0.0, 0.0, 1.0]
    g = spec.get("acceleration_g")
    if g:
        loc = to_local(g, info)
        if not small(loc[2], float(np.linalg.norm(g))):
            errs.append("Self weight: in 2D gravity must lie in the cross-section plane (lay the "
                        "part so its extrusion axis is horizontal, or turn self weight off)")
        loc[2] = 0.0
        spec["acceleration_g"] = loc
    spec["build_direction"] = to_local(spec["build_direction"], info)
    spec["planar"] = {"mode": mode if mode in PLANAR_MODES else "plane_stress",
                      "thickness": float(info["thickness"]) * uf}
    spec.setdefault("client", {})["planar_frame"] = {
        k: info[k] for k in ("origin", "e1", "e2", "axis", "thickness")}
    return errs


def planar_to_3d(d, frame: dict | None) -> dict:
    """A 2D surface_results mapping -> the same keys for a 3D prism (world coordinates,
    mesh-file units): bottom cap, top cap, side walls along the boundary edges. Point
    fields are repeated on both caps; 'displacement' is turned into world axes."""
    pts2 = np.asarray(d["points"], float)
    tri = np.asarray(d["triangles"], np.int64)
    n = len(pts2)
    if frame is None:      # no frame (e.g. a CLI job): the xy plane, z up
        frame = {"origin": [0, 0, 0], "e1": [1, 0, 0], "e2": [0, 1, 0], "axis": [0, 0, 1],
                 "thickness": float(d["thickness"]) / float(d["unit_factor"])}
    o = np.asarray(frame["origin"], float)
    e1, e2, ax = (np.asarray(frame[k], float) for k in ("e1", "e2", "axis"))
    th = float(frame["thickness"])
    bot = o + pts2[:, :1] * e1 + pts2[:, 1:2] * e2
    P = np.concatenate([bot, bot + th * ax])
    # caps: bottom faces -axis, top +axis
    u_, v_ = pts2[tri[:, 1], :2] - pts2[tri[:, 0], :2], pts2[tri[:, 2], :2] - pts2[tri[:, 0], :2]
    a2 = u_[:, 0] * v_[:, 1] - u_[:, 1] * v_[:, 0]
    ccw = a2 > 0
    tb = np.where(ccw[:, None], tri[:, ::-1], tri)
    tt = np.where(ccw[:, None], tri, tri[:, ::-1]) + n
    # sides from the boundary edges, outward = away from the triangle that holds the edge
    edges = np.asarray(d["edges"], np.int64) if "edges" in d else np.zeros((0, 2), np.int64)
    owner = {}
    for k, t in enumerate(tri):
        for a, b in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0])):
            owner[(min(a, b), max(a, b))] = k
    sides, sbc = [], []
    bc = np.asarray(d["bc"]) if "bc" in d else np.zeros(len(tri), np.uint8)
    for a, b in edges:
        k = owner.get((min(a, b), max(a, b)))
        if k is None:
            continue
        c = pts2[tri[k], :2].mean(axis=0)
        dvec = pts2[b, :2] - pts2[a, :2]
        out = np.array([dvec[1], -dvec[0]])          # right of a->b
        if np.dot(out, 0.5 * (pts2[a, :2] + pts2[b, :2]) - c) < 0:
            a, b = b, a
        sides += [[a, b, b + n], [a, b + n, a + n]]
        sbc += [bc[k], bc[k]]
    T = np.concatenate([tb, tt] + ([np.asarray(sides, np.int64)] if sides else []))
    out = {"points": P, "triangles": T.astype(np.int32),
           "bc": np.concatenate([bc, bc, np.asarray(sbc, bc.dtype)]),
           "entity": np.zeros(len(T), np.int32), "n_2d": n}
    for k in d:
        if k in out or k in ("edges", "edge_entity", "dim", "thickness", "planar_mode", "entity"):
            continue
        v = np.asarray(d[k])
        if v.ndim >= 1 and len(v) == n:
            if k == "displacement":
                v = v[:, :1] * e1 + v[:, 1:2] * e2
            out[k] = np.concatenate([v, v])
        else:
            out[k] = v
    return out


def planar_frames_to_3d(U, frame: dict) -> np.ndarray:
    """frames.npz displacement (n_frames, n, 3) in the 2D frame -> (n_frames, 2 n, 3)
    world, in the point order of planar_to_3d."""
    U = np.asarray(U)
    e1, e2 = (np.asarray(frame[k], U.dtype) for k in ("e1", "e2"))
    W = U[..., :1] * e1 + U[..., 1:2] * e2
    return np.concatenate([W, W], axis=1)
