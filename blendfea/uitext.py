"""Text helpers shared by the BlendFEA panels.

Blender has no word wrap for labels: a label wider than the panel is cut in the middle
("Nonlinear solve for fle...ap-through"). ``wrap`` splits text into lines that fit the
region the panel is drawn in, at the current UI scale.
"""
import textwrap

import bpy  # type: ignore

PX_PER_CHAR = 6.4      # average width of one character at UI scale 1 (default font)
MARGIN_PX = 52         # panel and box padding plus the icon column, at UI scale 1
BOX_PX = 14            # extra padding of each box nested inside a panel's box


def chars_per_line(fallback=44, indent=0) -> int:
    """How many characters fit on one label line in the region being drawn; *indent*
    counts boxes nested deeper than the usual one."""
    region = getattr(bpy.context, "region", None)
    width = getattr(region, "width", 0) or 0
    if width <= 0:
        return fallback
    scale = bpy.context.preferences.system.ui_scale or 1.0
    return max(16, int((width - (MARGIN_PX + BOX_PX * indent) * scale) / (PX_PER_CHAR * scale)))


def wrap(layout, text, width=None, icon="NONE", alert=False, active=True, indent=0):
    """Draw *text* as as many labels as it needs. *width* is ignored when the region is
    known (kept for old call sites); the first line carries the icon."""
    n = chars_per_line(width or 44, indent)
    col = layout.column(align=True)
    col.alert = alert
    col.active = active
    for i, line in enumerate(textwrap.wrap(text, n) or [""]):
        col.label(text=line, icon=icon if i == 0 else ("BLANK1" if icon != "NONE" else "NONE"))
    return col
