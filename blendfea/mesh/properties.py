"""
BlendFEA steps 1-3 properties (formerly BlendGmsh).

Stores import state that the panel reads for status display.
Attached to bpy.types.Scene as scene.fembc_main by the register() call in __init__.py.

BlendFEAGroupItem is the data model for named face groups with a color property.
"""
import bpy  # type: ignore  # available inside Blender runtime


def _planar_changed(self, context):
    """Re-check the part as soon as 2D or its axis changes, so the panel shows the
    extrusion axis, the thickness and misplaced groups before meshing."""
    self.planar_check = ""
    if self.planar:
        from . import operators
        operators.planar_preview(context)


class BlendFEAMeshProps(bpy.types.PropertyGroup):
    last_error: bpy.props.StringProperty(
        name="Last Error",
        description="Most recent error/warning message",
        default="",
    )
    face_count: bpy.props.IntProperty(
        name="Face Count",
        description="Number of faces detected after conversion",
        default=-1,
    )
    step_filepath: bpy.props.StringProperty(
        name="STEP File",
        description="Path of most recently imported geometry file",
        subtype='FILE_PATH',
        default="",
    )
    bc_mode: bpy.props.StringProperty(
        name="BC Mode",
        description="brep = STEP import (tags whole CAD surfaces), mesh = STL/OBJ (tags individual triangles)",
        default="",
    )
    planar: bpy.props.BoolProperty(
        name="2D (flat part)", default=False, update=_planar_changed,
        description="Mesh the cross-section in 2D (about 10x faster). The part must be a "
                    "straight extrusion (a plate you could laser-cut); supports and loads go "
                    "on its side faces")
    planar_axis: bpy.props.EnumProperty(
        name="Extrusion", default="AUTO", update=_planar_changed,
        items=[("AUTO", "Auto", "The direction of the largest flat faces"),
               ("X", "X", ""), ("Y", "Y", ""), ("Z", "Z", ""),
               ("LOCAL_Z", "Object Z", "The object's local Z axis")],
        description="Direction the part is extruded along (its thickness direction)")
    planar_mesh_size: bpy.props.FloatProperty(
        name="Element size", default=0.0, min=0.0, precision=4,
        description="2D element size in scene units (0 = auto: a quarter of the thinnest wall)")
    planar_check: bpy.props.StringProperty(
        default="",
        description="JSON result of the last 2D check of the part (axis, thickness, groups)")
    msh_output_path: bpy.props.StringProperty(
        name="MSH Output Path",
        description="Path of the most recently generated .msh file",
        subtype='FILE_PATH',
        default="",
    )
    mesh_status: bpy.props.StringProperty(
        name="Mesh Status",
        description="Status of the last mesh generation attempt",
        default="",
    )
    mesh_warning: bpy.props.StringProperty(
        name="Mesh Warning",
        description="Problems found when checking the generated .msh (e.g. groups that did not match)",
        default="",
    )
    mesh_log_path: bpy.props.StringProperty(
        name="Mesh Log",
        description="Log file of the last mesh generation run",
        subtype='FILE_PATH',
        default="",
    )
    groups_object: bpy.props.StringProperty(
        name="Tagged Object",
        description="Object the face groups were last assigned on",
        default="",
    )
    show_more: bpy.props.BoolProperty(name="More", default=False)


def _color_changed(self, context):
    mat = bpy.data.materials.get(f"FEMBC_{self.name}")
    if mat is not None:
        mat.diffuse_color = (*self.color, 1.0)


class BlendFEAGroupItem(bpy.types.PropertyGroup):
    # name is inherited from PropertyGroup -- used by UIList for display and double-click rename.
    # Renames are propagated to the vertex group / material by operators._sync_group_names().
    color: bpy.props.FloatVectorProperty(
        name="Color",
        subtype='COLOR',
        size=3,
        min=0.0, max=1.0,
        default=(1.0, 1.0, 1.0),
        update=_color_changed,
    )
    surface_tags: bpy.props.StringProperty(
        name="Surface Tags",
        description="Cached JSON list of BREP surface tags assigned to this group",
        default="",
    )
    assigned: bpy.props.IntProperty(
        name="Assigned",
        description="CAD surfaces (BREP) or faces (mesh) in this group; -1 = not counted yet",
        default=-1,
    )
    prev_name: bpy.props.StringProperty(
        description="Name the vertex group / material currently use (rename tracking)",
        default="",
    )


# Registered on Scene in __init__.py:
# bpy.types.Scene.fembc_groups = bpy.props.CollectionProperty(type=BlendFEAGroupItem)
# bpy.types.Scene.fembc_groups_active_index = bpy.props.IntProperty(default=0)
