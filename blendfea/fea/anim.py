"""Motion of a nonlinear result (frames.npz from the server): one shape key per stored
load step, keyframed so the timeline plays the stroke, and a force-stroke graph drawn in
the 3D viewport with a marker that follows the current frame.

Shape keys on a result object:
  Undeformed   basis
  Deformed     the result step (the fields' state), x the Deformation factor
  Step 000...  every stored step, x the Deformation factor, keyframed 0-1-0 around its
               frame. "Animate stroke" unmutes them and mutes Deformed.
"""

import json
import os

import bpy
import numpy as np

from . import core

PREFIX = "Step "
_draw_handle = None
_curve_cache = {}
_field_cache = {}       # (object name, frames.npz path, mtime) -> per-frame colour fields


def _blocks(obj):
    sk = obj.data.shape_keys
    return sk.key_blocks if sk else None


def step_keys(obj):
    return [kb for kb in (_blocks(obj) or []) if kb.name.startswith(PREFIX)]


def has_motion(obj) -> bool:
    return obj is not None and "fea_anim_frames" in obj


def import_frames(obj, folder, factor, scene, animate) -> bool:
    """Add the step shape keys from folder/frames.npz (no-op without it). The object
    needs its Undeformed key already."""
    path = os.path.join(folder, "frames.npz")
    kb = _blocks(obj)
    if not os.path.isfile(path) or kb is None or "Undeformed" not in kb:
        return False
    fr = np.load(path)
    U = fr["displacement"].astype(np.float32) / np.float32(fr["unit_factor"])
    n = len(obj.data.vertices)
    if "fea_planar_frame" in obj and U.ndim == 3 and 2 * U.shape[1] == n:
        frame = json.loads(obj["fea_planar_frame"]) or {"e1": [1, 0, 0], "e2": [0, 1, 0]}
        U = core.planar_frames_to_3d(U, frame)
    if U.ndim != 3 or U.shape[1] != n:
        print(f"[BlendFEA] frames.npz has {U.shape[1:2]} points, the result {n}: no animation")
        return False
    base = np.empty(n * 3, np.float32)
    kb["Undeformed"].data.foreach_get("co", base)
    scale = float(factor) if factor > 0 else 1.0
    start, spacing = int(scene.frame_start), core.anim_spacing(len(U))
    made = []
    for i, Ui in enumerate(U):
        if not Ui.any():          # at rest: the basis already shows it
            continue
        k = obj.shape_key_add(name=f"{PREFIX}{i:03d}", from_mix=False)
        k.data.foreach_set("co", base + Ui.ravel() * np.float32(scale))
        made.append((i, k))
    for i, k in made:
        for j, v in ((i - 1, 0.0), (i, 1.0), (i + 1, 0.0)):
            if 0 <= j < len(U):
                k.value = v
                k.keyframe_insert("value", frame=start + j * spacing)
    _make_linear(obj.data.shape_keys)
    obj["fea_anim_start"], obj["fea_anim_spacing"] = start, spacing
    obj["fea_anim_frames"] = len(U)
    obj["fea_frames_scale"] = scale
    pf = json.loads(obj["fea_planar_frame"]) if "fea_planar_frame" in obj else None
    obj["fea_curve"] = json.dumps(core.curve_from_frames(fr, pf or None))
    if "frame_von_mises" in fr:
        obj["fea_frames_path"] = os.path.abspath(path)
    scene.frame_end = start + (len(U) - 1) * spacing
    set_animate(obj, animate, factor)
    obj.data.update()
    return True


def _fcurves(idblock):
    ad = idblock.animation_data
    if not ad or not ad.action:
        return []
    act = ad.action
    try:                                   # Blender 4.4+: layered actions with slots
        from bpy_extras import anim_utils
        cb = anim_utils.action_get_channelbag_for_slot(act, ad.action_slot)
        if cb is not None:
            return list(cb.fcurves)
    except (ImportError, AttributeError):
        pass
    return list(getattr(act, "fcurves", []))


def _make_linear(idblock):
    for fc in _fcurves(idblock):
        for kp in fc.keyframe_points:
            kp.interpolation = "LINEAR"


def set_animate(obj, on, factor):
    """Animate: step keys live, Deformed muted. Off: the static result step."""
    kb = _blocks(obj)
    if kb is None:
        return
    live = bool(on) and factor > 0
    for k in step_keys(obj):
        k.mute = not live
    if "Deformed" in kb:
        kb["Deformed"].mute = live


def rescale(obj, factor, animate):
    """Follow a new Deformation factor (0 keeps the keys and just mutes them)."""
    keys = step_keys(obj)
    if not keys:
        return
    old = float(obj.get("fea_frames_scale", 1.0)) or 1.0
    if factor > 0 and abs(factor - old) > 1e-12:
        kb = _blocks(obj)
        n = len(obj.data.vertices)
        base = np.empty(n * 3, np.float32)
        co = np.empty(n * 3, np.float32)
        kb["Undeformed"].data.foreach_get("co", base)
        r = np.float32(factor / old)
        for k in keys:
            k.data.foreach_get("co", co)
            k.data.foreach_set("co", base + (co - base) * r)
        obj["fea_frames_scale"] = float(factor)
    set_animate(obj, animate, factor)
    obj.data.update()


def motion_target(context):
    """Newest visible result with motion data, or None."""
    res = [o for o in bpy.data.objects if has_motion(o) and o.name in context.view_layer.objects
           and o.visible_get()]
    return max(res, key=lambda o: o.get("fea_job", "")) if res else None


def current_step(obj, scene, animate) -> float:
    """Fractional curve step shown now: the timeline frame when animating, else the
    result step (what the Deformed key shows)."""
    c = curve_of(obj)
    if animate:
        return core.frame_to_step(scene.frame_current + scene.frame_subframe,
                                  int(obj["fea_anim_start"]), int(obj["fea_anim_spacing"]),
                                  c["frame_step"])
    return float(c["results_step"])


def curve_of(obj):
    key = (obj.name, obj.get("fea_job"), len(obj["fea_curve"]))
    c = _curve_cache.get(key)
    if c is None:
        c = _curve_cache[key] = json.loads(obj["fea_curve"])
    return c


def x_choice(p):
    """The chosen x-axis of the graph (an amplitude series label) or None = default."""
    v = getattr(p, "curve_x", "") or ""
    return None if v in ("", "DEFAULT") else v


_x_items_cache = []


def curve_x_items(self, context):
    """EnumProperty items: the default x (drive stroke or load), then the amplitude of
    every scheduled BC of the newest result."""
    items = [("DEFAULT", "Drive stroke / load", "The drive's stroke (or the load)")]
    try:
        obj = motion_target(context)
        if obj is not None:
            for k in curve_of(obj).get("xseries", {}):
                items.append((k, k, f"Load schedule: {k}"))
    except (AttributeError, ReferenceError, KeyError, ValueError):
        pass
    _x_items_cache[:] = items
    return _x_items_cache


def y_choice(p):
    """The chosen y-axis of the graph (a reaction series label) or None = default."""
    v = getattr(p, "curve_y", "") or ""
    return None if v in ("", "DEFAULT") else v


_y_items_cache = []


def curve_y_items(self, context):
    """EnumProperty items: the default curve, then every reaction series of the newest
    result (kept referenced: Blender needs the strings alive)."""
    items = [("DEFAULT", "Drive / load curve", "The force-stroke (or load) curve")]
    try:
        obj = motion_target(context)
        if obj is not None:
            for k in curve_of(obj).get("series", {}):
                items.append((k, k, f"Support reaction: {k}"))
    except (AttributeError, ReferenceError, KeyError, ValueError):
        pass
    _y_items_cache[:] = items
    return _y_items_cache


# ------------------------------------------------------------------ viewport graph
def _shader():
    import gpu
    try:
        return gpu.shader.from_builtin("POLYLINE_UNIFORM_COLOR"), True
    except (ValueError, KeyError):
        return gpu.shader.from_builtin("UNIFORM_COLOR"), False


def _draw(shader, poly, mode, coords, color, width=1.0, viewport=(1, 1)):
    from gpu_extras.batch import batch_for_shader
    if len(coords) < 2:
        return
    pts = [(x, y, 0.0) for x, y in coords]
    if mode == "TRIS" or not poly:
        import gpu
        sh = gpu.shader.from_builtin("UNIFORM_COLOR")
        b = batch_for_shader(sh, mode, {"pos": pts})
        sh.uniform_float("color", color)
        b.draw(sh)
        return
    b = batch_for_shader(shader, mode, {"pos": pts})
    shader.uniform_float("color", color)
    shader.uniform_float("lineWidth", width)
    shader.uniform_float("viewportSize", viewport)
    b.draw(shader)


def _rect(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y0), (x1, y1), (x0, y1)]


def draw_graph():
    """SpaceView3D POST_PIXEL handler: the newest result's force-stroke (or load) curve."""
    ctx = bpy.context
    scene = ctx.scene
    p = getattr(scene, "fx_cae", None)
    if p is None or not p.show_curve or ctx.region is None:
        return
    try:
        obj = motion_target(ctx)
    except (AttributeError, ReferenceError):
        return
    if obj is None:
        return
    ui = ctx.preferences.system.ui_scale
    left = 0
    if ctx.preferences.system.use_region_overlap and ctx.area:
        left = sum(r.width for r in ctx.area.regions if r.type == "TOOLS")
    paint(curve_of(obj), current_step(obj, scene, p.animate and p.deform_scale > 0),
          (ctx.region.width, ctx.region.height), left, ui, y_choice(p), x_choice(p))


def paint(c, s, vp, left=0, ui=1.0, y_choice=None, x_choice=None):
    """Draw the graph of curve c with the marker at fractional step s, in pixel space of
    a region of size vp (bottom-left corner, right of a `left` px wide toolbar).
    y_choice: a key of c['series'] to plot instead of the default y; x_choice: a key of
    c['xseries'] (a schedule amplitude) instead of the drive stroke."""
    import blf
    import gpu
    x, xlabel, t = core.curve_x(c, x_choice)
    y, ylabel = core.curve_y(c, y_choice)
    if len(x) < 2:
        return
    W, H = 300 * ui, 192 * ui
    X0, Y0 = left + 16 * ui, 16 * ui
    pl, pb, pr, pt = 46 * ui, 30 * ui, 12 * ui, 46 * ui           # plot padding
    ax0, ay0, ax1, ay1 = X0 + pl, Y0 + pb, X0 + W - pr, Y0 + H - pt
    xlo, xhi = core.axis_range(x)
    ylo, yhi = core.axis_range(y)

    def px(xv, yv):
        return (ax0 + (xv - xlo) / ((xhi - xlo) or 1) * (ax1 - ax0),
                ay0 + (yv - ylo) / ((yhi - ylo) or 1) * (ay1 - ay0))

    shader, poly = _shader()
    gpu.state.blend_set("ALPHA")
    _draw(shader, poly, "TRIS", _rect(X0, Y0, X0 + W, Y0 + H), (0.05, 0.05, 0.05, 0.6))
    grey = (0.6, 0.6, 0.6, 0.9)
    _draw(shader, poly, "LINE_STRIP", [(ax0, ay1), (ax0, ay0), (ax1, ay0)], grey, 1.0 * ui, vp)
    if ylo < 0 < yhi:
        _draw(shader, poly, "LINES", [px(xlo, 0), px(xhi, 0)], (0.6, 0.6, 0.6, 0.5), 1.0 * ui, vp)
    if t < len(x) - 1:          # the way back first: the way out stays visible on top
        _draw(shader, poly, "LINE_STRIP", [px(a, b) for a, b in zip(x[t:], y[t:])],
              (1.0, 0.55, 0.2, 0.9), 3.0 * ui, vp)
    _draw(shader, poly, "LINE_STRIP", [px(a, b) for a, b in zip(x[: t + 1], y[: t + 1])],
          (0.25, 0.6, 1.0, 1.0), 1.5 * ui, vp)
    rs = c["results_step"]
    if 0 <= rs < len(x):                       # result step (the fields shown): green tick
        cx, cy = px(x[rs], y[rs])
        _draw(shader, poly, "LINES", [(cx, cy - 6 * ui), (cx, cy + 6 * ui)],
              (0.3, 0.9, 0.3, 1.0), 2.0 * ui, vp)
    cxv, cyv = core.value_at(x, s), core.value_at(y, s)
    cx, cy = px(cxv, cyv)
    m = 4 * ui
    _draw(shader, poly, "TRIS", _rect(cx - m, cy - m, cx + m, cy + m), (1, 1, 1, 1))
    gpu.state.blend_set("NONE")

    fs = 11 * ui
    blf.size(0, fs)

    def text(tx, ty, s_, col=(0.9, 0.9, 0.9, 1.0)):
        blf.color(0, *col)
        blf.position(0, tx, ty, 0)
        blf.draw(0, s_)

    def w(s_):
        return blf.dimensions(0, s_)[0]

    g = lambda v: f"{v:.3g}"  # noqa: E731
    text(X0 + 8 * ui, Y0 + H - 16 * ui, f"{ylabel} vs {xlabel}")
    lf = core.value_at(c["load"], s) * 100
    unit = lambda lab: lab.split("[")[-1].rstrip("]") if "[" in lab else ""  # noqa: E731
    now = f"{g(cxv)} {unit(xlabel)}, {g(cyv)} {unit(ylabel)}   load {lf:.0f}%"
    text(X0 + 8 * ui, Y0 + H - 32 * ui, now, (1, 1, 1, 1))
    text(ax0 - w(g(yhi)) - 4 * ui, ay1 - fs * 0.5, g(yhi), grey)
    text(ax0 - w(g(ylo)) - 4 * ui, ay0 - fs * 0.3, g(ylo), grey)
    text(ax0, Y0 + 10 * ui, g(xlo), grey)
    text(ax1 - w(g(xhi)), Y0 + 10 * ui, g(xhi), grey)


# ------------------------------------------------------------------ colours per frame
def _fields(obj):
    """Per-frame colour fields of a result (cached), or None (older server, file gone)."""
    path = obj.get("fea_frames_path")
    if not path or not os.path.isfile(path):
        return None
    key = (obj.name, path, os.path.getmtime(path))
    f = _field_cache.get(key)
    if f is None:
        for k in [k for k in _field_cache if k[0] == obj.name]:
            del _field_cache[k]
        fr = np.load(path)
        pf = json.loads(obj["fea_planar_frame"]) if "fea_planar_frame" in obj else None
        f = core.frame_fields(fr, pf or None)
        if f and f["von_mises"].shape[1] != len(obj.data.vertices):
            f = {}
        if f:
            f["_vmax_disp"] = float(f["disp_magnitude"].max()) or 1.0
        _field_cache[key] = f
    return f or None


def _write_colors(obj, name, rgb):
    from .ops import _set_colors
    _set_colors(obj.data, name, rgb)
    obj.data.update()


def color_frame(obj, scene, field):
    """Colour `field` of obj for the timeline's current frame; True if it did."""
    f = _fields(obj)
    if f is None or field not in f:
        return False
    t = core.frame_index(scene.frame_current + scene.frame_subframe,
                         int(obj["fea_anim_start"]), int(obj["fea_anim_spacing"]),
                         int(obj["fea_anim_frames"]))
    summ = json.loads(obj.get("fea_summary", "{}") or "{}")
    vmax = f["_vmax_disp"] if field == "disp_magnitude" else None
    _write_colors(obj, field, core.field_rgb(field, core.field_at(f[field], t), summ, vmax))
    obj["fea_colors_live"] = field
    return True


def restore_colors(obj):
    """Back to the result step's colours after animated ones."""
    field = obj.get("fea_colors_live")
    if not field:
        return
    a = obj.data.attributes.get(f"fea_{field}")
    if a is not None:
        v = np.empty(len(obj.data.vertices), np.float32)
        a.data.foreach_get("value", v)
        summ = json.loads(obj.get("fea_summary", "{}") or "{}")
        rgb = core.field_rgb(field, v, summ)
        if rgb is not None:
            _write_colors(obj, field, rgb)
    del obj["fea_colors_live"]


@bpy.app.handlers.persistent
def on_frame_change(scene, depsgraph=None):
    """Recolour the newest animated result for the frame (von Mises, strain or
    displacement; the safety factor keeps the result step's colours)."""
    p = getattr(scene, "fx_cae", None)
    if p is None:
        return
    for obj in [o for o in bpy.data.objects if has_motion(o) and "fea_frames_path" in o]:
        try:
            live = p.animate and p.deform_scale > 0
            cur = obj.get("fea_colors_live")
            if cur and (not live or cur != p.color_field):
                restore_colors(obj)
            if live:
                color_frame(obj, scene, p.color_field)
        except (ReferenceError, KeyError, ValueError, OSError, RuntimeError) as e:
            print("[BlendFEA] frame colours:", e)


def tag_redraw(context=None):
    wm = bpy.context.window_manager
    for win in wm.windows:
        for area in win.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()


def register():
    global _draw_handle
    if on_frame_change not in bpy.app.handlers.frame_change_post:
        bpy.app.handlers.frame_change_post.append(on_frame_change)
    if not bpy.app.background:
        _draw_handle = bpy.types.SpaceView3D.draw_handler_add(draw_graph, (), "WINDOW",
                                                              "POST_PIXEL")


def unregister():
    global _draw_handle
    if on_frame_change in bpy.app.handlers.frame_change_post:
        bpy.app.handlers.frame_change_post.remove(on_frame_change)
    _field_cache.clear()
    if _draw_handle is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_draw_handle, "WINDOW")
        _draw_handle = None
    _curve_cache.clear()
