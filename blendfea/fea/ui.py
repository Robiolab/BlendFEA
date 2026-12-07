"""N-panel UI (tab 'FEA')."""

import json
import os

import bpy

from . import anim, core, ops
from . import materials as matlib
from ..mesh import operators as mesh_ops
from .. import compat
from .props import BC_TYPES
from ..uitext import wrap as _wrap

BC_ICON = {t[0]: t[3] for t in BC_TYPES}
STATE_ICON = {"done": "CHECKMARK", "failed": "ERROR", "error": "ERROR", "cancelled": "CANCEL",
              "running": "SORTTIME", "queued": "TIME", "uploading": "EXPORT", "loading": "IMPORT"}
VERDICT_ICON = {"PASS": "CHECKMARK", "MARGINAL": "ERROR", "FAIL": "CANCEL",
                "INCOMPLETE": "ERROR"}

# Colour swatch icons: STRIP_COLOR_* since Blender 4.4, SEQUENCE_COLOR_* before
_ICONS = bpy.types.UILayout.bl_rna.functions["label"].parameters["icon"].enum_items.keys()
_SW = "STRIP_COLOR_" if "STRIP_COLOR_01" in _ICONS else "SEQUENCE_COLOR_"
RED, ORANGE, YELLOW, GREEN, BLUE, GREY = (_SW + n for n in ("01", "02", "03", "04", "05", "09"))


def _step_icon(done):
    return "CHECKMARK" if done else "RADIOBUT_OFF"


_HAS_PLACEHOLDER = "placeholder" in bpy.types.UILayout.bl_rna.functions["prop"].parameters


def _planar_problems(p):
    """2D-only problems, found the way Solve finds them: ({index in p.bcs: [messages]},
    [messages not tied to one support/load]). Empty for a 3D mesh."""
    import copy
    info = core.planar_info(bpy.path.abspath(p.msh_path))
    if info is None:
        return {}, []
    try:
        spec = core.build_spec(p, {}, core.solve_analysis(p))
    except Exception:          # an incomplete setup: the checklist reports that
        return {}, []
    # build_spec writes one entry per enabled support/load that has a group, in order
    idx = [i for i, b in enumerate(p.bcs) if b.enabled and b.group]
    per_bc = {}
    for i, b in zip(idx, spec["bcs"]):
        one = {**spec, "bcs": [copy.deepcopy(b)], "acceleration_g": None}
        msgs = [e.split(": ", 1)[1] if e.startswith("'") else e
                for e in core.planar_spec(one, info, p.planar_mode)]
        if msgs:
            per_bc[i] = msgs
    rest = core.planar_spec({**spec, "bcs": []}, info, p.planar_mode)
    return per_bc, rest


def _fmt_size(b):
    return " x ".join(f"{c:.4g}" for c in b)


def part_size_mm(p):
    """([dx, dy, dz] in mm, mass_kg or None). The size comes from the .msh itself (always
    current) in the chosen units; the mass from the last server check, only while that
    check matches this file and units."""
    info = _json(p.mesh_info, {})
    local = _json(p.msh_bbox, None)
    if local:
        b = [c * core.UNIT_TO_MM[p.units] for c in local]
    elif info.get("bbox_size"):
        b = info["bbox_size"]
    else:
        return None, None
    sb = info.get("bbox_size")
    same = sb and all(abs(x - y) <= 0.01 * max(abs(y), 1e-9) for x, y in zip(sb, b))
    return b, (info.get("mass_kg") if same else None)


def _size_warning(L, p):
    """Run-panel box when the part size makes the units look wrong (doesn't block)."""
    b, _ = part_size_mm(p)
    if not b:
        return
    diag = sum(c * c for c in b) ** 0.5
    if 1.0 <= diag <= 1e5:
        return
    box = L.box()
    _wrap(box, f"Part is {diag:.3g} mm across ({_fmt_size(b)} mm) - check Mesh units",
          icon="ERROR", alert=True)
    local = _json(p.msh_bbox, None)
    u = core.suggest_units(local, p.units) if local else None
    if u:
        r = box.row(align=True)
        r.label(text=f"In {u}: {_fmt_size([c * core.UNIT_TO_MM[u] for c in local])} mm",
                icon="BLANK1")
        op = r.operator("wm.context_set_enum", text=f"Use {u}")
        op.data_path, op.value = "scene.fx_cae.units", u


def _json(s, default):
    try:
        return json.loads(s) if s else default
    except json.JSONDecodeError:
        return default


class BLENDFEA_UL_bcs(bpy.types.UIList):
    bl_idname = "BLENDFEA_UL_bcs"

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        row = layout.row(align=True)
        row.prop(item, "enabled", text="")
        sub = row.row()
        sub.active = item.enabled
        known = {g.name for g in data.groups}
        sub.alert = bool(item.group) and bool(known) and item.group not in known
        sub.label(text=item.group or "(pick a group)", icon=BC_ICON.get(item.type, "DOT"))
        sub.label(text=core.bc_label(item))


class _Base:
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "FEA"

    @classmethod
    def poll(cls, context):
        # While an old add-on owns the shared scene data, only the main panel draws (the warning)
        return not compat.old_addons_enabled(context)


class BLENDFEA_PT_main(_Base, bpy.types.Panel):
    bl_label = "FEA Job"
    bl_order = 10    # below "Mesh & Face Groups" (steps 1-3) in the same tab

    @classmethod
    def poll(cls, context):
        return True

    def draw(self, context):
        if compat.draw_conflict(self.layout, context):
            return
        p = context.scene.fx_cae
        L = self.layout
        self._connection(L)
        col = L.column(align=True)
        col.prop(p, "follow_blendgmsh")
        path = bpy.path.abspath(p.msh_path)
        if p.follow_blendgmsh:
            mesh_status = context.scene.fembc_main.mesh_status
            row = col.row(align=True)
            if mesh_ops.mesh_running():
                row.label(text="Generating the mesh (step 3) ...", icon="TIME")
            elif p.msh_path:
                row.label(text=os.path.basename(path), icon="MESH_DATA")
            else:
                row.label(text="Waiting for the step 3 mesh", icon="TIME")
            row.operator("blendfea.scan_groups", text="", icon="FILE_REFRESH")
            if "failed" in mesh_status:
                _wrap(col, "Step 3: " + mesh_status, icon="ERROR", alert=True)
        else:
            row = col.row(align=True)
            row.prop(p, "msh_path", text="")
            row.operator("blendfea.scan_groups", text="", icon="FILE_REFRESH")
        if p.msh_path and not os.path.isfile(path):
            col.label(text="Mesh file not found", icon="ERROR")

        if _HAS_PLACEHOLDER:
            L.prop(p, "job_name", text="Name", placeholder="e.g. spring 65 deg PETG")
        else:
            L.prop(p, "job_name", text="Name")
        row = L.row(align=True)
        row.prop(p, "units", text="Units")
        b, mass = part_size_mm(p)
        if b:
            row.label(text=_fmt_size(b) + " mm")
            if mass:
                L.label(text=f"Mass {mass * 1000:.3g} g (last check)", icon="BLANK1")


    @staticmethod
    def _connection(L):
        c = ops._conn
        st = c["state"]
        if not bpy.app.online_access:
            box = L.box()
            box.alert = True
            box.label(text="Online access is off", icon="ERROR")
            sub = box.column()
            sub.alert = False
            _wrap(sub, "BlendFEA needs it to reach the solver server: Preferences > System > "
                       "Network > Allow Online Access")
            box.operator("screen.userpref_show", text="Open Preferences",
                         icon="PREFERENCES").section = "SYSTEM"
            return
        if st == "ok":
            return       # shown compactly in the Run panel
        box = L.box()
        if st in ("unknown", "checking"):
            box.label(text="Checking server connection ...", icon="TIME")
            return
        box.alert = True
        title = {"auth": "Server rejected the API token",
                 "unreachable": "Can't reach the FEniCSx server"}.get(st, "Server problem")
        box.label(text=title, icon="ERROR")
        sub = box.column()
        sub.alert = False
        _wrap(sub, c["msg"], 44)
        row = box.row(align=True)
        row.operator("blendfea.open_prefs", icon="PREFERENCES")
        row.operator("blendfea.check_server", text="Retry", icon="FILE_REFRESH")


class BLENDFEA_PT_material(_Base, bpy.types.Panel):
    bl_label = "4. Material"
    bl_parent_id = "BLENDFEA_PT_main"

    def draw_header(self, context):
        p = context.scene.fx_cae
        self.layout.label(icon=_step_icon(bool(p.material) and not matlib.missing(p.material)))

    def draw(self, context):
        p = context.scene.fx_cae
        L = self.layout
        L.prop(p, "material", text="")
        m = matlib.get(p.material)
        if matlib.missing(p.material):
            _wrap(L, f"'{p.material}' is not in this server's material list", icon="ERROR",
                  alert=True)
        elif m:
            _wrap(L, self._summary(m), icon="INFO")
        if matlib.source() != "server":
            _wrap(L, "Material list from " + ("the last server" if matlib.source() == "cache"
                                              else "this add-on version") + " (offline)",
                  icon="BLANK1", active=False)
        if matlib.is_fdm(p.material):
            L.label(text="Layers stack along (print direction):")
            row = L.row()
            row.prop(p, "build_axis", expand=True)
            if p.build_axis == "CUSTOM":
                L.prop(p, "build_custom", text="")
        hyper = matlib.is_hyper(p.material)
        col = L.column(align=True)
        col.prop(p, "stiffness_scale", text="Stiffness x")
        col.prop(p, "strength_scale", text="Elongation x" if hyper else "Strength x")

    @staticmethod
    def _summary(m):
        """One line of key values; tolerant of fields a server may not send."""
        c = m.get("criterion")
        try:
            if c == "fdm":
                return f"E {m['E']:g} · along layers {m['Xt']:g} · across {m['Zt']:g} MPa"
            if c == "von_mises":
                return f"E {m['E']:g} · yield {m['Sy']:g} MPa"
            if c == "strain":
                e0 = m.get("E") or 6.0 * (m.get("C10", 0) + m.get("C01", 0))  # incompressible
                return (f"Initial E {e0:.3g} MPa · elongation at break "
                        f"{m['allow_strain'] * 100:.0f}%")
            return f"E {m['E']:g} · tensile {m['Xt']:g} MPa"
        except (KeyError, TypeError, ValueError):
            return m.get("description", "")


class BLENDFEA_PT_analysis(_Base, bpy.types.Panel):
    bl_label = "5. Analysis"
    bl_parent_id = "BLENDFEA_PT_main"

    def draw_header(self, context):
        self.layout.label(icon=_step_icon(True))

    def draw(self, context):
        p = context.scene.fx_cae
        L = self.layout
        m = matlib.get(p.material)
        hyper = matlib.is_hyper(p.material)
        pinfo = core.planar_info(bpy.path.abspath(p.msh_path))
        if pinfo is not None:
            box2 = L.box()
            box2.label(text=f"2D mesh, {pinfo['thickness']:.4g} thick", icon="MESH_GRID")
            box2.prop(p, "planar_mode", text="")
            _wrap(box2, "Loads lie in the cross-section; torques and rotations turn about "
                        "the extrusion axis", icon="INFO", active=False)
        if hyper:
            _wrap(L, "Elastomer: Solve runs a large-deformation hyperelastic analysis. "
                     "The check compares peak strain with the elongation at break.", icon="INFO")
            col = L.column(align=True)
            col.prop(p, "hyper_model", text="Model")
            col.prop(p, "hyper_formulation", text="")
            col.prop(p, "load_steps")
            col.prop(p, "load_path", text="")
            L.row(align=True).prop(p, "control", expand=True)
        else:
            L.prop(p, "large_deflection")
            if p.large_deflection:
                _wrap(L, "Nonlinear solve for flexures and snap-fits. To see a snap-through, "
                         "push with a Displacement, or use Arc length (then a Force works "
                         "too); the report shows the force-stroke curve.", icon="INFO",
                      active=False)
                col = L.column(align=True)
                col.prop(p, "load_steps")
                col.prop(p, "load_path", text="")
                L.row(align=True).prop(p, "control", expand=True)
                row = L.row(align=True)
                row.label(text="Flexed:")
                row.prop(p, "duty", expand=True)
                if p.duty == "CYCLIC":
                    fs = (m or {}).get("fatigue_strain")
                    L.prop(p, "fatigue_strain_pct",
                           text=f"Allowed strain % (0 = {fs * 100:.2g})" if fs
                           else "Allowed strain %")
                    if not fs and p.fatigue_strain_pct <= 0:
                        _wrap(L, "This material has no repeated-flexing limit: enter one",
                              icon="ERROR", alert=True)
        L.prop(p, "target_sf", text="Target SF (0 = default)")


class BLENDFEA_MT_bc_add(bpy.types.Menu):
    bl_idname = "BLENDFEA_MT_bc_add"
    bl_label = "Add support or load"

    def draw(self, context):
        L = self.layout
        for t, name, _desc, icon, _ in BC_TYPES:
            L.operator("blendfea.bc_add", text=name, icon=icon).type = t


class BLENDFEA_PT_bcs(_Base, bpy.types.Panel):
    bl_label = "6. Supports & Loads"
    bl_parent_id = "BLENDFEA_PT_main"

    def draw_header(self, context):
        self.layout.label(icon=_step_icon(any(b.enabled and b.group
                                              for b in context.scene.fx_cae.bcs)))

    def draw(self, context):
        p = context.scene.fx_cae
        L = self.layout
        groups = [g for g in p.groups if g.name != "_untagged"]
        if groups:
            box = L.box()
            box.label(text="Face groups - click to add:", icon="GROUP_VERTEX")
            on = {}
            for b in p.bcs:
                if b.enabled:
                    on.setdefault(b.group, []).append(b.type)
            for g in groups:
                row = box.row(align=True)
                used = on.get(g.name, [])
                icon = BC_ICON[used[0]] if used else "DOT"
                txt = g.name + (f"  ({g.area:.4g} mm²)" if g.area >= 0 else "")
                row.label(text=txt, icon=icon)
                quick = ("fixed", "force", "pressure") + (
                    ("contact",) if core.solve_analysis(p) in core.NONLINEAR else ())
                for t in quick:
                    op = row.operator("blendfea.bc_add", text="", icon=BC_ICON[t])
                    op.type, op.group = t, g.name
            if any(g.name == "_untagged" for g in p.groups):
                box.label(text="All other faces are free", icon="BLANK1")
        elif p.msh_path:
            _wrap(L, "The mesh has no tagged faces, so there is nothing to put supports or "
                     "loads on. In 'Mesh & Face Groups', assign faces to groups and "
                     "Generate Mesh again", icon="ERROR", alert=True)

        row = L.row()
        row.template_list("BLENDFEA_UL_bcs", "", p, "bcs", p, "bcs_index", rows=3)
        col = row.column(align=True)
        col.menu("BLENDFEA_MT_bc_add", text="", icon="ADD")
        col.operator("blendfea.bc_remove", text="", icon="REMOVE")
        if not p.bcs:
            _wrap(L, "Click an icon next to a group, or + for every kind (rigid motion, "
                     "torque, elastic support ...)", icon="INFO", active=False)

        if p.bcs and 0 <= p.bcs_index < len(p.bcs):
            bc = p.bcs[p.bcs_index]
            box = L.box()
            if p.groups:
                box.prop_search(bc, "group", p, "groups", text="Group")
            else:
                box.prop(bc, "group")
            box.prop(bc, "type", text="")
            for msg in _planar_problems(p)[0].get(p.bcs_index, []):
                _wrap(box, msg[0].upper() + msg[1:], icon="ERROR", alert=True)
            if bc.type == "force":
                box.prop(bc, "force_dir")
                if bc.force_dir == "CUSTOM":
                    box.prop(bc, "force", text="")
                else:
                    box.prop(bc, "force_mag")
                box.label(text="Total force, spread evenly over the group", icon="INFO")
            elif bc.type == "torque":
                box.prop(bc, "torque_axis")
                if bc.torque_axis == "CUSTOM":
                    box.prop(bc, "torque", text="")
                else:
                    box.prop(bc, "torque_mag")
                _wrap(box, "Turns the group about its centroid (right-hand rule), no net force. "
                           "1 N m = 1000 N mm. In a large-deflection solve it gives a "
                           "moment-rotation curve", icon="INFO", active=False)
                _wrap(box, "It keeps its direction as the part turns: past about 10 deg, use "
                           "Rigid motion (set the angle, read the moment)", icon="INFO",
                      active=False)
            elif bc.type == "spring":
                box.prop(bc, "k_normal")
                box.prop(bc, "k_tangential")
                _wrap(box, "Springs spread over the faces, per mm² of face and mm of motion. "
                           "A pad of modulus E and thickness h: k = E / h. The result lists "
                           "the force the springs carry", icon="INFO", active=False)
            elif bc.type == "rigid":
                row = box.row(align=True)
                row.prop(bc, "rigid_point_mode", expand=True)
                if bc.rigid_point_mode == "CUSTOM":
                    box.prop(bc, "rigid_point")
                box.prop(bc, "rigid_axis")
                if bc.rigid_axis == "CUSTOM":
                    box.prop(bc, "rigid_axis_vec", text="")
                box.prop(bc, "rigid_angle")
                box.prop(bc, "rigid_trans")
                _wrap(box, "The faces move as one rigid body, reached at the full load. The "
                           "result lists the moment and force it takes; with Large deflection "
                           "it gives a moment-angle curve (exact for any angle)", icon="INFO",
                      active=False)
                if core.solve_analysis(p) == "static" and abs(bc.rigid_angle) > 10:
                    _wrap(box, "Over 10 deg: turn on Large deflection (a linear solve uses the "
                               "small-angle motion)", icon="ERROR", alert=True)
            elif bc.type == "pressure":
                box.prop(bc, "pressure")
                box.label(text="1 MPa = 1 N/mm². Positive pushes in", icon="INFO")
            elif bc.type == "displacement":
                for i in range(3):
                    r = box.row(align=True)
                    r.prop(bc, "disp_mask", index=i, text=f"Hold {'XYZ'[i]}", toggle=True)
                    sub = r.row()
                    sub.enabled = bc.disp_mask[i]
                    sub.prop(bc, "disp", index=i, text="mm")
                box.label(text="Unheld directions slide freely", icon="INFO")
            elif bc.type == "contact":
                box.prop(bc, "ob_kind", expand=True)
                box.prop(bc, "ob_object")
                if bc.ob_object is None:
                    box.prop(bc, "ob_point")
                    if bc.ob_kind != "sphere":
                        box.prop(bc, "ob_normal",
                                 text="Normal (toward part)" if bc.ob_kind == "plane" else "Axis")
                else:
                    _wrap(box, "Position from the object, " + (
                        "local Z = normal toward the part" if bc.ob_kind == "plane" else
                        "local Z = axis" if bc.ob_kind == "cylinder" else "centre"), icon="INFO")
                if bc.ob_kind != "plane":
                    box.prop(bc, "ob_radius")
                box.prop(bc, "ob_motion")
                _wrap(box, "Rigid, frictionless. It moves from its start position by this amount "
                           "over the load steps. Lengths in mm.", icon="INFO")
            if bc.type in core.SCHEDULED_TYPES:
                _draw_schedule(box, p, bc)
        row = L.row(align=True)
        row.prop(p, "gravity")
        if p.gravity:
            row.prop(p, "gravity_vec", text="")


def _draw_schedule(box, p, bc):
    sub = box.box()
    row = sub.split(factor=0.38, align=True)
    row.label(text="Schedule")
    row.prop(bc, "schedule_mode", text="")
    m = bc.schedule_mode
    if m in ("HOLD", "LATE"):
        sub.prop(bc, "schedule_at", slider=True)
    elif m == "CUSTOM":
        sub.prop(bc, "schedule_custom")
    if m == "PATH":
        return
    try:
        pts = core.schedule_value(bc)
        _wrap(sub, "Factor along the solve: " + " → ".join(
            f"{a * 100:g}% at {s * 100:g}%" for s, a in pts), icon="INFO", indent=3)
    except ValueError as e:
        _wrap(sub, f"Schedule: {e}", icon="ERROR", alert=True)
    if core.solve_analysis(p) == "static":
        _wrap(sub, "A linear solve only uses the end value; turn on Large deflection to "
                   "follow the schedule", icon="ERROR")


class BLENDFEA_PT_run(_Base, bpy.types.Panel):
    bl_label = "7. Run"
    bl_parent_id = "BLENDFEA_PT_main"

    def draw_header(self, context):
        self.layout.label(icon=_step_icon(context.scene.fx_cae.job_state == "done"))

    def draw(self, context):
        p = context.scene.fx_cae
        L = self.layout
        probs = core.checklist(p, os.path.isfile(bpy.path.abspath(p.msh_path)),
                               core.solve_analysis(p), ops._conn.get("caps"))
        per_bc, rest = _planar_problems(p)
        for i, msgs in per_bc.items():
            probs += [f"'{p.bcs[i].group}' ({p.bcs[i].type}): {m}" for m in msgs]
        probs += rest
        if probs:
            box = L.box()
            for pr in probs:
                _wrap(box, pr, icon="ERROR")
        _size_warning(L, p)
        if not bpy.app.online_access:
            _wrap(L, "Online access is off (see the top of this panel)", icon="ERROR",
                  alert=True)

        if ops._conn["state"] == "ok":
            host = ops._conn.get("server", "").split("://")[-1]
            L.label(text=f"Server: {host}", icon="LINKED")
        row = L.row(align=True)
        row.scale_y = 1.5
        row.operator("blendfea.check", icon="HIDE_OFF")
        row.operator("blendfea.submit", icon="PLAY")
        if p.job_state in ("queued", "running"):
            row.operator("blendfea.cancel", text="", icon="CANCEL")

        if p.job_state:
            stage = p.job_stage if p.job_state == "running" and p.job_stage else ""
            kind = {"mesh_check": "check", "hyperelastic": "hyperelastic solve",
                    "large_deflection": "large-deflection solve"}.get(
                p.last_analysis, "solve")
            row = L.row(align=True)
            row.label(text=f"{kind}: {p.job_state}" + (f" · {stage}" if stage else ""),
                      icon=STATE_ICON.get(p.job_state, "INFO"))
            if p.job_id and p.job_state not in ("uploading",):
                row.label(text=p.job_id[-6:])
        if p.transfer:
            L.label(text=p.transfer, icon="SORTTIME")
        if p.job_error:
            box = L.box()
            _wrap(box, p.job_error, alert=True)
            r = box.row(align=True)
            r.operator("blendfea.open_log", icon="TEXT")
            if p.job_state == "error" and p.job_id:
                r.operator("blendfea.load_job", text="Retry status", icon="FILE_REFRESH").job_id = p.job_id
        elif p.job_state in ("queued", "running") and not ops.busy():
            # e.g. the .blend was reopened while the job ran
            L.operator("blendfea.load_job", text="Resume status updates", icon="FILE_REFRESH").job_id = p.job_id

        L.prop(p, "show_advanced", text="Solver options", emboss=False,
               icon="DISCLOSURE_TRI_DOWN" if p.show_advanced else "DISCLOSURE_TRI_RIGHT")
        if p.show_advanced:
            col = L.column(align=True)
            col.prop(p, "element_order", text="")
            col.prop(p, "solver", text="")
            col.prop(p, "np")


class BLENDFEA_PT_results(_Base, bpy.types.Panel):
    bl_label = "8. Results"
    bl_parent_id = "BLENDFEA_PT_main"

    @classmethod
    def poll(cls, context):
        return _Base.poll.__func__(cls, context) and context.scene.fx_cae.job_state == "done"

    def draw(self, context):
        p = context.scene.fx_cae
        L = self.layout
        d = _json(p.job_summary, {})
        s, warns = d.get("summary") or {}, d.get("warnings") or []
        if p.last_analysis == "mesh_check":
            _wrap(L, "BC check: blue = supports, red = loads, grey = free. "
                     "Check the size above is right, then Solve.", icon="HIDE_OFF")
        if s:
            box = L.box()
            v = s.get("verdict", "")
            r = box.row()
            r.alert = v in ("FAIL", "INCOMPLETE")
            r.label(text=v, icon=VERDICT_ICON.get(v, "INFO"))
            if s.get("headline"):
                _wrap(box, s["headline"], 46)

        if s or p.last_analysis == "mesh_check":
            self._legend(L, p, s)
        rx = dict(s.get("reactions") or d.get("reactions") or {})
        rx.update({f"{g} (springs)": v for g, v in (s.get("springs") or {}).items()})
        if rx:
            box = L.box()
            _wrap(box, "Support reactions (on the part, world axes)", icon="PINNED")
            for g, txt in core.reaction_lines(rx):
                col = box.column(align=True)
                col.label(text=g, icon="DOT")
                for part in txt.split("   "):
                    col.label(text=part, icon="BLANK1")
        for w in warns:
            _wrap(L, w, 46, icon="ERROR")

        res = [o for o in ops._result_objects() if o.name in context.view_layer.objects]
        newest = max(res, key=lambda o: o["fea_job"]) if res else None
        if newest is not None and newest.data.shape_keys and "Deformed" in newest.data.shape_keys.key_blocks:
            col = L.column(align=True)
            col.prop(p, "deform_scale")
            row = col.row(align=True)
            for label, v in (("Off", 0.0), ("True", 1.0),
                             (f"Auto ×{newest.get('fea_auto_scale', 1.0):g}",
                              float(newest.get("fea_auto_scale", 1.0)))):
                op = row.operator("wm.context_set_float", text=label, depress=p.deform_scale == v)
                op.data_path, op.value = "scene.fx_cae.deform_scale", v
            umax = s.get("max_displacement_mm")
            if isinstance(umax, (int, float)):
                shown = (f"shown ×{p.deform_scale:g}" if p.deform_scale > 0 else "not shown")
                L.label(text=f"Max displacement {umax:.3g} mm ({shown})", icon="INFO")
            if anim.has_motion(newest):
                box = L.box()
                row = box.row(align=True)
                row.prop(p, "animate", icon="PLAY" if not p.animate else "PAUSE", toggle=True)
                if p.animate:
                    row.operator("screen.animation_play", text="", icon="PLAY")
                    box.prop(context.scene, "frame_current", text="Frame")
                    if p.deform_scale <= 0:
                        box.label(text="Deformation is 0: nothing moves", icon="ERROR")
                box.prop(p, "show_curve")
                c = anim.curve_of(newest)
                if c.get("xseries"):
                    box.prop(p, "curve_x")
                if c.get("series"):
                    box.prop(p, "curve_y")
                xv, xl, _ = core.curve_x(c, anim.x_choice(p))
                yv, yl = core.curve_y(c, anim.y_choice(p))
                s_ = anim.current_step(newest, context.scene, p.animate and p.deform_scale > 0)
                if p.animate and p.color_field == "sf":
                    box.label(text="Safety factor colours stay those of the result step",
                              icon="INFO")
                box.label(text=f"{xl.split(' [')[0]} {core.value_at(xv, s_):.3g}, "
                               f"{yl.split(' [')[0]} {core.value_at(yv, s_):.3g}"
                               f"  (load {core.value_at(c['load'], s_) * 100:.0f}%)",
                          icon="GRAPH")
        box = L.box()
        box.label(text="View", icon="HIDE_OFF")
        col = box.column(align=True)
        if bpy.data.objects.get(p.source_object):
            col.operator("blendfea.toggle_original", icon="HIDE_OFF")
        row = col.row(align=True)
        row.operator("blendfea.open_report", text="Report", icon="TEXT")
        row.operator("blendfea.open_paraview", text="ParaView", icon="VIEW3D")

        box = L.box()
        box.label(text="Files", icon="FILE_FOLDER")
        col = box.column(align=True)
        row = col.row(align=True)
        row.operator("blendfea.open_folder", text="Open folder", icon="FILE_FOLDER")
        row.operator("blendfea.download", text="Download again", icon="IMPORT")
        row = col.row(align=True)
        row.operator("blendfea.import_results", text="Re-import into scene", icon="MESH_DATA")
        col.operator("blendfea.keep", text="Kept on server" if p.job_keep else "Keep on server",
                     icon="SOLO_ON" if p.job_keep else "SOLO_OFF", depress=p.job_keep)

    def _legend(self, L, p, s):
        if p.last_analysis != "mesh_check":
            row = L.row(align=True)
            fields = [("sf", "Safety"), ("von_mises", "Stress"), ("disp_magnitude", "Displ."),
                      ("bc", "BCs")]
            if p.last_analysis in core.NONLINEAR:
                fields.insert(1, ("strain_max", "Strain"))
            for f, lab in fields:
                row.operator("blendfea.color_by", text=lab, depress=p.color_field == f).field = f
        field = "bc" if p.last_analysis == "mesh_check" else p.color_field
        col = L.column(align=True)
        if field == "sf":
            t = s.get("target_safety_factor") or 2.0
            items = [(RED, "below 1: fails"), (ORANGE, f"1 - {t:g}: below target"),
                     (YELLOW, f"about {t:g}: at target"), (GREEN, f"{2 * t:g}+: comfortable")]
        elif field == "von_mises":
            vm = s.get("max_von_mises_excl_supports_MPa") or s.get("max_von_mises_MPa") or 0
            items = [(BLUE, "0 MPa"), (GREEN, f"{vm / 2:.3g}"),
                     (RED, f"{vm:.3g} MPa and above")]
        elif field == "disp_magnitude":
            u = s.get("max_displacement_mm") or 0
            items = [(BLUE, "0 mm"), (GREEN, f"{u / 2:.3g}"),
                     (RED, f"{u:.3g} mm (max)")]
        elif field == "strain_max":
            e = s.get("max_strain_excl_supports") or s.get("max_strain") or 0
            a = s.get("allow_strain")
            items = [(BLUE, "0%"), (GREEN, f"{e * 50:.0f}%"), (RED, f"{e * 100:.0f}% (peak)")]
            if a:
                items.append(("INFO", f"elongation at break {a * 100:.0f}%"))
        else:
            items = [(BLUE, "support"), (RED, "load"),
                     (GREY, "free")]
        for icon, text in items:
            col.label(text=text, icon=icon)


class BLENDFEA_PT_jobs(_Base, bpy.types.Panel):
    bl_label = "Job history"
    bl_parent_id = "BLENDFEA_PT_main"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        p = context.scene.fx_cae
        L = self.layout
        L.operator("blendfea.fetch_jobs", icon="FILE_REFRESH")
        for j in _json(p.jobs_cache, []):
            s = j.get("summary") or {}
            row = L.row(align=True)
            row.label(text=f"{j.get('name', '')[:18]}" + (" ★" if j.get("keep") else ""),
                      icon=STATE_ICON.get(j["state"], "INFO"))
            sf = s.get("min_safety_factor_excl_supports")
            row.label(text=(f"SF {sf:.2f}" if isinstance(sf, (int, float))
                            else ("check" if j.get("analysis") == "mesh_check" else j["state"])))
            op = row.operator("blendfea.load_job", text="", icon="IMPORT")
            op.job_id = j["id"]


classes = (BLENDFEA_UL_bcs, BLENDFEA_MT_bc_add, BLENDFEA_PT_main, BLENDFEA_PT_material,
           BLENDFEA_PT_analysis, BLENDFEA_PT_bcs, BLENDFEA_PT_run, BLENDFEA_PT_results,
           BLENDFEA_PT_jobs)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
