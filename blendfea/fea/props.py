"""Add-on preferences and scene properties for steps 4-7 (formerly the FEniCSx CAE add-on).

Scene data keeps the old name (scene.fx_cae) so existing .blend files open unchanged."""

import bpy
from bpy.props import (BoolProperty, BoolVectorProperty, CollectionProperty, EnumProperty,
                       FloatProperty, FloatVectorProperty, IntProperty, PointerProperty,
                       StringProperty)

from . import materials as matlib


def _material_items(self, context):
    # The server's list (see materials.py); keeps the current choice even if unknown
    try:
        cur = self.get("material")
        name = next((n for n, m in matlib.catalog().items() if matlib.number(n) == cur), None)
        if name is None and self.material_name and matlib.number(self.material_name) == cur:
            name = self.material_name       # a preset this server doesn't list
        if name is None and isinstance(cur, int) and cur < len(matlib.LEGACY):
            name = matlib.LEGACY[cur]
    except Exception:
        name = None
    return matlib.enum_items(name)


def _material_changed(self, context):
    self.material_name = self.material


BC_TYPES = [
    ("fixed", "Fixed", "All displacements zero", "PINNED", 0),
    ("displacement", "Displacement / roller",
     "Prescribe chosen components (others free). Use 0 for a roller/symmetry", "CON_LOCLIKE", 1),
    ("force", "Force", "Total force [N] spread uniformly over the faces", "FORCE_FORCE", 2),
    ("pressure", "Pressure", "Pressure [MPa], positive pushes into the surface", "FORCE_WIND", 3),
    ("contact", "Contact (rigid obstacle)",
     "These faces may touch a rigid plane / sphere / cylinder that moves into the part "
     "(elastomers, or Large deflection on)", "MOD_PHYSICS", 4),
    ("torque", "Torque", "Moment [N mm] that turns the faces about their centroid "
     "(right-hand rule, no net force)", "FILE_REFRESH", 5),
    ("rigid", "Rigid motion", "The faces move as one rigid body: turned about a point by an "
     "angle and shifted. Reports the moment / force it takes (e.g. turning a spring's hub)",
     "ORIENTATION_GIMBAL", 6),
    ("spring", "Elastic support", "The faces rest on springs (a soft pad, a foundation, a "
     "fixture that gives): stiffness per area along and across the faces", "MOD_SOFT", 7),
]

TORQUE_AXIS_ITEMS = [
    ("POS_Z", "+Z", "Turns counter-clockwise seen from +Z", "SORT_DESC", 0),
    ("NEG_Z", "-Z", "", "SORT_ASC", 1),
    ("POS_X", "+X", "", "FORWARD", 2), ("NEG_X", "-X", "", "BACK", 3),
    ("POS_Y", "+Y", "", "FORWARD", 4), ("NEG_Y", "-Y", "", "BACK", 5),
    ("CUSTOM", "Custom vector", "Enter Mx, My, Mz", "EMPTY_ARROWS", 6),
]

OBSTACLE_KINDS = [
    ("plane", "Plane", "Infinite rigid plane (a plate)", "MESH_PLANE", 0),
    ("sphere", "Sphere", "Rigid sphere (an indenter or ball)", "MESH_UVSPHERE", 1),
    ("cylinder", "Cylinder", "Infinite rigid cylinder (a pin or roller)", "MESH_CYLINDER", 2),
]


def _conn_changed(self, context):
    from .ops import check_connection
    check_connection(context)


# Preferences belong to the extension itself (e.g. "bl_ext.user_default.blendfea"),
# not to this sub-package.
ADDON_ID = __package__.rpartition(".")[0]


class BlendFEAPreferences(bpy.types.AddonPreferences):
    bl_idname = ADDON_ID

    server_url: StringProperty(name="Server URL", default="https://fea.roboticos.co", update=_conn_changed,
                               description="FEniCSx server, e.g. https://fea.roboticos.co or "
                                           "http://192.168.1.20:8010 on the LAN")
    token: StringProperty(name="API token", default="", subtype="PASSWORD", update=_conn_changed,
                          description="FX_TOKEN from the server's .env file")
    results_dir: StringProperty(name="Results folder", default="//fea_results", subtype="DIR_PATH",
                                description="Where downloaded results go (// = next to the .blend)")
    paraview_path: StringProperty(name="ParaView executable", default="", subtype="FILE_PATH",
                                  description="Leave empty to find ParaView automatically (PATH, "
                                              r"C:\Program Files\ParaView *\bin, /Applications, /opt)")
    auto_download: BoolProperty(name="Download when finished", default=True)
    auto_import: BoolProperty(name="Import result surface when finished", default=True)

    def draw(self, context):
        col = self.layout.column()
        row = col.row(align=True)
        row.prop(self, "server_url")
        row.operator("blendfea.check_server", text="Test", icon="URL")
        from .ops import _conn
        if _conn["msg"]:
            r = col.row()
            r.alert = _conn["state"] not in ("ok", "checking")
            r.label(text=_conn["msg"][:120],
                    icon="CHECKMARK" if _conn["state"] == "ok" else ("TIME" if _conn["state"] == "checking" else "ERROR"))
        col.prop(self, "token")
        col.prop(self, "results_dir")
        col.prop(self, "paraview_path")
        if not self.paraview_path:
            from .ops import find_paraview
            exe = find_paraview()
            r = col.row()
            r.alert = not exe
            r.label(text=f"Auto-detected: {exe}" if exe else "ParaView not found automatically; set it above",
                    icon="CHECKMARK" if exe else "ERROR")
        col.prop(self, "auto_download")
        col.prop(self, "auto_import")


FORCE_DIR_ITEMS = [
    ("NEG_Z", "-Z (down)", "", "SORT_ASC", 0), ("POS_Z", "+Z (up)", "", "SORT_DESC", 1),
    ("NEG_X", "-X", "", "BACK", 2), ("POS_X", "+X", "", "FORWARD", 3),
    ("NEG_Y", "-Y", "", "BACK", 4), ("POS_Y", "+Y", "", "FORWARD", 5),
    ("NORMAL", "Push on face", "Along the faces' mean inward normal (flat-ish faces)", "ORIENTATION_NORMAL", 6),
    ("CUSTOM", "Custom vector", "Enter Fx, Fy, Fz", "EMPTY_ARROWS", 7),
]


def _msh_changed(self, context):
    from .ops import scan_groups
    try:
        scan_groups(self)
    except Exception:
        pass


def _animate_changed(self, context):
    from . import anim, ops
    for o in ops._result_objects():
        try:
            anim.set_animate(o, self.animate, self.deform_scale)
            o.data.update()
        except Exception as e:    # never break the property update
            print("[BlendFEA] animate:", e)
    anim.on_frame_change(context.scene)        # colours of this frame, or back to the result
    anim.tag_redraw()


def _redraw(self, context):
    from . import anim
    anim.tag_redraw()


def _deform_changed(self, context):
    from .ops import deform_scale_changed
    deform_scale_changed(self, context)


SCHEDULE_ITEMS = [
    ("PATH", "Follow load path", "Ramped with every other load (the global Load path)"),
    ("RAMP", "Ramp", "0 to 100 % over the whole solve, even when the load path goes out and back"),
    ("HOLD", "Ramp, then hold", "A preload: 0 to 100 % until 'Until', then held"),
    ("LATE", "Start after", "Waits at 0 until 'Until', then 0 to 100 % (the stroke after a "
                            "preload)"),
    ("OUT_BACK", "Out and back", "0 to 100 % at mid-solve, back to 0 at the end"),
    ("CUSTOM", "Custom", "Your own s a points"),
]


class BlendFEAMshGroup(bpy.types.PropertyGroup):
    """A surface physical group found in the .msh (name is inherited)."""
    dim: IntProperty(default=2)
    area: FloatProperty(default=-1.0)   # mm^2, known after a mesh check


class BlendFEABC(bpy.types.PropertyGroup):
    group: StringProperty(name="Group", description="Physical group (face set) in the mesh")
    type: EnumProperty(name="Type", items=BC_TYPES, default="fixed")
    force_mag: FloatProperty(name="Force [N]", default=10.0, min=0.0,
                             description="Total force on the group, spread evenly over its area")
    force_dir: EnumProperty(name="Direction", items=FORCE_DIR_ITEMS, default="NEG_Z")
    force: FloatVectorProperty(name="Force [N]", size=3, default=(0.0, 0.0, -10.0), subtype="XYZ")
    pressure: FloatProperty(name="Pressure [MPa]", default=0.1, step=1, precision=4)
    torque_mag: FloatProperty(name="Torque [N mm]", default=100.0, min=0.0,
                              description="Moment about the axis (1 N m = 1000 N mm)")
    torque_axis: EnumProperty(name="Axis", items=TORQUE_AXIS_ITEMS, default="POS_Z",
                              description="Right-hand rule: thumb along the axis, fingers "
                                          "turn the way the faces are twisted")
    torque: FloatVectorProperty(name="Torque [N mm]", size=3, default=(0.0, 0.0, 100.0),
                                subtype="XYZ")
    k_normal: FloatProperty(name="Normal [N/mm³]", default=1.0, min=0.0, precision=4,
                            description="Force per area per mm of motion into / out of the "
                                        "faces (e.g. a rubber pad: its E / its thickness)")
    k_tangential: FloatProperty(name="Along [N/mm³]", default=0.0, min=0.0, precision=4,
                                description="Force per area per mm of sliding along the faces")
    rigid_point_mode: EnumProperty(name="About", default="CENTROID", items=[
        ("CENTROID", "Centroid", "The centre of the group's faces"),
        ("CUSTOM", "Point", "A point you give [mm], e.g. the axis of a bore")])
    rigid_point: FloatVectorProperty(name="Point [mm]", size=3, default=(0.0, 0.0, 0.0),
                                     subtype="XYZ", precision=3)
    rigid_axis: EnumProperty(name="Axis", items=TORQUE_AXIS_ITEMS, default="POS_Z",
                             description="Right-hand rule: thumb along the axis, fingers turn "
                                         "the way the faces turn")
    rigid_axis_vec: FloatVectorProperty(name="Axis vector", size=3, default=(0.0, 0.0, 1.0),
                                        subtype="XYZ")
    rigid_angle: FloatProperty(name="Angle [deg]", default=10.0, soft_min=-360.0,
                               soft_max=360.0, precision=2)
    rigid_trans: FloatVectorProperty(name="Shift [mm]", size=3, default=(0.0, 0.0, 0.0),
                                     subtype="XYZ", precision=4)
    schedule_mode: EnumProperty(name="Schedule", default="PATH", items=SCHEDULE_ITEMS,
                                description="How this BC is applied over the solve")
    schedule_at: FloatProperty(name="Until", default=0.3, min=0.01, max=0.99, subtype="FACTOR",
                               description="Share of the solve at which the preload is "
                                           "complete (hold) or the ramp starts (start after)")
    schedule_custom: StringProperty(
        name="Points", default="0 0; 0.3 1; 1 1",
        description="s a pairs separated by ';': s = share of the solve (0..1), a = factor "
                    "on the value. Linear in between, held flat outside")
    disp: FloatVectorProperty(name="Displacement [mm]", size=3, default=(0.0, 0.0, 0.0),
                              subtype="XYZ", precision=4)
    disp_mask: BoolVectorProperty(name="Constrain", size=3, default=(False, False, True),
                                  subtype="XYZ")
    enabled: BoolProperty(name="Enabled", default=True)
    # contact obstacle (lengths in mm, like all BC values)
    ob_kind: EnumProperty(name="Obstacle", items=OBSTACLE_KINDS, default="plane")
    ob_object: PointerProperty(
        name="Place from object", type=bpy.types.Object,
        description="Take the obstacle position (and its local Z axis as plane normal / "
                    "cylinder axis) from this object, e.g. an Empty. Leave empty to type values")
    ob_point: FloatVectorProperty(name="Point [mm]", size=3, default=(0.0, 0.0, 0.0),
                                  subtype="XYZ", precision=3,
                                  description="Plane: a point on it. Sphere: centre. "
                                              "Cylinder: a point on the axis")
    ob_normal: FloatVectorProperty(name="Normal / axis", size=3, default=(0.0, 0.0, -1.0),
                                   subtype="XYZ",
                                   description="Plane: normal pointing from the plate TOWARD "
                                               "the part. Cylinder: axis direction")
    ob_radius: FloatProperty(name="Radius [mm]", default=5.0, min=1e-6, precision=3)
    ob_motion: FloatVectorProperty(name="Moves by [mm]", size=3, default=(0.0, 0.0, -1.0),
                                   subtype="XYZ", precision=3,
                                   description="Rigid translation reached at the full load")


class BlendFEAJobProps(bpy.types.PropertyGroup):
    planar_mode: EnumProperty(
        name="2D model", default="plane_stress",
        items=[("plane_stress", "Plane stress", "Thin plate, free to get thinner (most flat "
                "flexures, laser-cut and printed parts)"),
               ("plane_strain", "Plane strain", "Long prismatic part held at both ends along "
                "the extrusion (no thickness change)")],
        description="How the 2D cross-section stands for the real part (2D meshes only)")
    msh_path: StringProperty(name="Mesh (.msh)", subtype="FILE_PATH", update=_msh_changed,
                             description="Tagged Gmsh volume mesh (normally the one made in step 3)")
    msh_mtime: StringProperty(default="")       # repr(os.path.getmtime) when last read
    msh_scanned_path: StringProperty(default="")   # file the groups/size were read from
    msh_bbox: StringProperty(default="")           # JSON [dx, dy, dz] in file units, read locally
    follow_blendgmsh: BoolProperty(
        name="Use the mesh from step 3", default=True,
        description="Use (and re-read) the mesh each time 'Generate Mesh' makes one. "
                    "Off: pick any tagged .msh file")
    source_object: StringProperty(default="", description="Object hidden while results show")
    mesh_info: StringProperty(default="")      # JSON from the last mesh check
    jobs_cache: StringProperty(default="")     # JSON list from the server
    last_analysis: StringProperty(default="static")
    job_name: StringProperty(name="Job name", default="")
    units: EnumProperty(name="Mesh units", default="mm", items=[
        ("mm", "mm", ""), ("cm", "cm", ""), ("m", "m", ""), ("in", "inch", "")],
        description="Length unit of the mesh coordinates. Loads are always N / MPa / mm")
    analysis: EnumProperty(name="Analysis", default="static", items=[
        ("static", "Linear static", "Solve and check failure"),
        ("hyperelastic", "Hyperelastic", "Large deformation (elastomers)"),
        ("large_deflection", "Large deflection", "Geometrically nonlinear, stiff materials"),
        ("mesh_check", "Mesh check only", "Load mesh, report groups/areas/mass - no solve")])
    # Items come from the server (materials.py); stored numbers are stable per name
    material: EnumProperty(name="Material", items=_material_items, default=0,
                           update=_material_changed,
                           description="Material preset from the server's library")
    material_name: StringProperty(default="")   # the chosen name, kept for unknown presets
    hyper_model: EnumProperty(name="Model", default="MATERIAL", items=[
        ("MATERIAL", "Material default", "Use the model the material was fitted with"),
        ("neo_hookean", "Neo-Hookean", "C10"),
        ("mooney_rivlin", "Mooney-Rivlin", "C10, C01"),
        ("yeoh", "Yeoh", "C10, C20, C30 (good for silicones at large stretch)")])
    hyper_formulation: EnumProperty(name="Formulation", default="auto", items=[
        ("auto", "Auto", "Mixed u-p for nearly incompressible materials"),
        ("mixed_up", "Mixed u-p", "Displacement + pressure (no locking)"),
        ("displacement", "Displacement only", "Faster; only for compressible materials")])
    load_steps: IntProperty(name="Load steps", default=10, min=1, max=500,
                            description="Increments from 0 to the full load (more = more robust; "
                                        "20-40 to resolve a snap-through curve)")
    large_deflection: BoolProperty(
        name="Large deflection", default=False,
        description="Geometrically nonlinear solve for flexures, compliant mechanisms, snap-fits "
                    "and bistable parts: large rotations, the material's E and nu, and its stress "
                    "check. Drive the part with a prescribed displacement to follow a snap-through")
    load_path: EnumProperty(name="Load path", default="OUT", items=[
        ("OUT", "Out", "0 to the full load / stroke"),
        ("OUT_BACK", "Out and back", "0 to the full load / stroke and back to 0: the whole "
                                     "actuation cycle, shows whether the part returns the same way")],
        description="How the loads and prescribed displacements are stepped")
    control: EnumProperty(name="Stepping", default="LOAD", items=[
        ("LOAD", "Load steps", "Step the loads and strokes from 0 to full. A Force or Torque "
                               "cannot be followed past a force peak: the solve stops there"),
        ("ARC", "Arc length", "Follow the curve through force peaks and snap-back: a Force or "
                              "Torque drive shows the whole snap-through too (server API v4)")],
        description="How the nonlinear solve steps along the load path")
    duty: EnumProperty(name="Duty", default="SINGLE", items=[
        ("SINGLE", "Single", "A few actuations: checked against the material strength"),
        ("CYCLIC", "Repeated", "Flexed many times (flexures, living hinges, snap-fits in daily "
                               "use): the peak strain is also checked against the material's "
                               "repeated-flexing limit")],
        description="How often the part is flexed")
    fatigue_strain_pct: FloatProperty(
        name="Allowed strain [%]", default=0.0, min=0.0, soft_max=5.0, precision=2, step=5,
        description="Peak strain allowed for repeated flexing (0 = the material's typical "
                    "value). Use your own cyclic test data when you have it")
    stiffness_scale: FloatProperty(name="Stiffness scale", default=1.0, min=0.01, max=2.0,
                                   description="Multiply E (e.g. 0.7-0.9 for partial infill)")
    strength_scale: FloatProperty(name="Strength scale", default=1.0, min=0.01, max=2.0,
                                  description="Multiply all strengths")
    target_sf: FloatProperty(name="Target SF", default=0.0, min=0.0,
                             description="Required safety factor (0 = material default)")
    build_axis: EnumProperty(name="Build direction", default="Z", items=[
        ("X", "X", ""), ("Y", "Y", ""), ("Z", "Z", ""), ("CUSTOM", "Custom", "")],
        description="Layer stacking direction when printed (FDM materials)")
    build_custom: FloatVectorProperty(name="Build vector", size=3, default=(0, 0, 1), subtype="XYZ")
    element_order: EnumProperty(name="Elements", default="2", items=[
        ("2", "Quadratic (accurate)", ""), ("1", "Linear (fast, stiff)", "")])
    gravity: BoolProperty(name="Self weight", default=False)
    gravity_vec: FloatVectorProperty(name="Acceleration [g]", size=3, default=(0, 0, -1),
                                     subtype="XYZ")
    np: IntProperty(name="MPI processes", default=1, min=1, max=64)
    solver: EnumProperty(name="Solver", default="auto", items=[
        ("auto", "Auto", ""), ("direct", "Direct (MUMPS)", ""), ("iterative", "Iterative (CG+GAMG)", "")])

    bcs: CollectionProperty(type=BlendFEABC)
    bcs_index: IntProperty(default=0)
    groups: CollectionProperty(type=BlendFEAMshGroup)

    # job state (mirrored from the background thread by a timer)
    job_id: StringProperty(default="")
    job_state: StringProperty(default="")
    job_stage: StringProperty(default="")
    job_error: StringProperty(default="")
    job_summary: StringProperty(default="")   # JSON
    job_keep: BoolProperty(default=False)
    transfer: StringProperty(default="")      # "Uploading 3.1 / 12.0 MB"
    results_path: StringProperty(default="", subtype="DIR_PATH")
    show_advanced: BoolProperty(default=False)
    color_field: EnumProperty(name="Show", default="sf", items=[
        ("sf", "Safety factor", ""), ("von_mises", "von Mises", ""),
        ("disp_magnitude", "Displacement", ""), ("strain_max", "Strain", ""),
        ("bc", "BCs", "")])
    deform_scale: FloatProperty(
        name="Deformation ×", default=1.0, min=0.0, soft_max=10000.0, precision=1, step=100,
        update=_deform_changed,
        description="How much the displacement is exaggerated on the result: "
                    "0 = undeformed, 1 = true scale, 50 = fifty times")
    animate: BoolProperty(
        name="Animate stroke", default=False, update=_animate_changed,
        description="Play the load steps on the timeline (Space): the part moves through the "
                    "whole stroke. Off: the result step the colours belong to")
    curve_y: EnumProperty(
        name="Y axis", items=lambda self, ctx: __import__(
            __package__ + ".anim", fromlist=["anim"]).curve_y_items(self, ctx),
        update=_redraw,
        description="What the viewport graph plots against the stroke: the drive curve, or "
                    "a component of a support reaction")
    curve_x: EnumProperty(
        name="X axis", items=lambda self, ctx: __import__(
            __package__ + ".anim", fromlist=["anim"]).curve_x_items(self, ctx),
        update=_redraw,
        description="What the viewport graph plots along x: the drive stroke (or load), or "
                    "the amplitude of a BC with its own load schedule")
    show_curve: BoolProperty(
        name="Graph in viewport", default=True, update=_redraw,
        description="Force-stroke curve (or load curve) of the newest result in the 3D view, "
                    "with a marker at the step shown")


classes = (BlendFEAPreferences, BlendFEAMshGroup, BlendFEABC, BlendFEAJobProps)


def register_scene_props():
    """(Re)attach the scene data. Also used after disabling the old FEniCSx CAE add-on,
    whose unregister deletes this same attribute."""
    bpy.types.Scene.fx_cae = PointerProperty(type=BlendFEAJobProps)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    register_scene_props()


def unregister():
    if hasattr(bpy.types.Scene, "fx_cae"):
        del bpy.types.Scene.fx_cae
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
