# TODO: compliant-mechanism workflow

Goal: design compliant mechanisms quickly: make a shape, test it under load, see whether
it snaps and moves correctly.

## Done (2026-12-04/05, not committed yet in either repo)

Server changes are in `../FeniCSx-server`; the BlendFEA changes are in this repo.

1. **Large deflection for stiff materials.** New analysis `large_deflection`: a compressible
   neo-Hookean model built from E and nu, plus the material's own stress check
   (`materials.large_deflection_constants`). Contact works with it.
2. **Load path and force-stroke curve.**
   - `hyperelastic.load_path`: `[1, 0]` means out and back.
   - `hyperelastic.drive`: the group whose force and stroke are recorded.
   - `solver/stroke.py` reads the curve: snap point, tipping point and stable positions,
     force still negative at the end, return path differing from the way out, jumps.
   - Fields are computed at the most strained step.
3. **Peak strain over the stroke.** Elements at supports are left out.
   `hyperelastic.duty`: `"cyclic"` also checks the peak strain against the material's
   `fatigue_strain` (`FATIGUE_STRAIN` in `materials.py`, e.g. PLA 0.5 %, PETG 0.8 %).
4. **Animation in Blender.**
   - The server writes `results/frames.npz` (surface displacement per step, plus the load curve).
   - `blendfea/fea/anim.py`: one shape key per step, keyframed on the timeline
     ("Animate stroke"), and a force-stroke graph in the viewport with a frame marker.
   - Client options: Large deflection, Load path, Duty, Allowed strain %.

Tests:
- `../FeniCSx-server/tests/test_large_deflection.py`: PLA chevron (bistable),
  cantilevers, duty, frames.
- `tests/core/`: client tests.

## Next steps

- [ ] **Commit** both repos, then rebuild and redeploy the server image
      (`docker compose build`). The add-on needs that before Large deflection works
      against fea.roboticos.co.
- [ ] Try it in the Blender UI on a real part: the panel layout, Space playback, and the
      viewport graph on a normal display.

## 5. 2D mode + torque BC: done (2026-12-05, not committed yet)

**2D (plane stress / plane strain)** works for every analysis.
- Server: `"planar": {"mode", "thickness"}` with a 2D gmsh mesh (triangles in xy,
  physical curves as groups).
  - Plane stress in the nonlinear solver: the extra lambda3 = 1 + e3 DG field (no locking).
  - All integrals carry the thickness, so forces, reactions and mass are for the full part.
  - `surface_results.npz` gains `dim`, `thickness`, `edges`, `edge_entity`.
  - Tests: `tests/test_planar.py` (11). The chevron in 2D matches 3D within 1 % in 7 s
    instead of 67 s.
- BlendFEA:
  - Mesh panel: "2D (flat part)", the extrusion axis (Auto / X / Y / Z / Object Z) and an
    element size (0 = a quarter of the thinnest wall).
  - Mesher: `matching_library/planar.py` (CLI `planar`). It finds the axis and thickness
    from the tagged Blender mesh, takes the bottom cap as the cross-section, and gives each
    edge the groups of its side faces. Writes `<stem>.planar.json` with the frame.
  - Submit: `core.planar_spec` maps every vector into the frame and checks it (loads in
    the plane, torque about the axis, free directions only on axis-aligned parts).
  - Results: `core.planar_to_3d` extrudes the 2D result back into a world-space prism.
    The animation frames follow it.
  - Tests: `tests/lib/test_planar.py`, `tests/core/test_planar_core.py`. Checked end to end
    against the server and in headless Blender.

**Torque BC** (`"type": "torque", "value": [Mx, My, Mz]` N mm).
- A traction w x (x - c) about the group centroid (no net force); a dead load.
- As a large-deflection drive it gives a moment-rotation curve (deg / N mm, `stroke.units`).
- UI: a Torque BC with axis +-X/Y/Z or a custom vector; the viewport graph is labelled
  "moment vs rotation".
- Tests: `tests/test_torque.py` (6): bending 3D/2D, torsion, rotation reading.

Open points:
- [ ] Try 2D on a real part in the UI (STEP or STL import, curved outlines). Curved edges
      are as fine as the Blender tessellation of the part; a STEP-native (OCC face) path
      would give exact arcs.
- [ ] A lone thin strip is ambiguous for "Auto" axis (its largest faces are the sides):
      pick the axis.
- [ ] Plane stress display ignores the thickness change (lambda3); it could be shown.
- [ ] Torque as a follower load (turns with the face) for large rotations; today: dead load
      plus a warning beyond 10 deg.

## 7. Boundary conditions for springs and mechanisms (2026-12-05, with the crab-claw session)

- [x] **Reactions** on every support: force and moment per group, at every step;
  Results panel, and a "Y axis" choice for the viewport graph.
- [x] **Rigid motion BC**: turn or shift a group as one body; the moment-angle drive.
  Spiral spring (PETG, OD 24): k = 93.7 N mm/rad from FEA (mesh converged) vs a 52.7
  estimate. The curve is asymmetric: it stiffens when wound one way and softens the other.
  Peak strain at the slot ends: 7.1 % at +65 deg. The slots nearly close (0.06 mm).
- [x] **Elastic support** `"spring"` (k_normal, k_tangential per area), all analyses.
- [x] **Load schedules** per BC (`"schedule": [[s, a], ...]`, API v3): preload, hold, then
  stroke in one run. Presets in the BC box: Follow load path, Ramp, Ramp then hold, Start
  after, Out and back, Custom points.
- Done and pushed to main:
  - step 1, reactions: server 1ecfa58, BlendFEA f7ed11d;
  - step 2, rigid motion + API v2 with `capabilities`: server bce9118, BlendFEA fa90dc5;
  - step 3, elastic support: server b83928f, BlendFEA c295df0;
  - step 4, schedules: server 674ed06, BlendFEA (this commit).
- Step 4 notes:
  - `s` = share of the load path travelled; breakpoints are step corners; each step has
    `amplitudes` (load_curve) and `curve_amplitude` (frames.npz). Linear static uses a(1)
    with a warning.
  - Tests: server `tests/test_schedule.py` (5: preload-hold-stroke, out-and-back keeps the
    preload, history at the breakpoints, linear end value, spec checks); client
    `tests/core/test_schedule_core.py`.
  - The viewport graph can plot against a scheduled BC's amplitude ("X axis").
  - Coordination: the crab-claw-26 session was no longer reachable when step 4 started
    (not listed, bridge 404); it has not reviewed step 4.
- Later (design only):
  - rigid groups with free or loaded DOFs (hinge, remote force, follower moment) via
    dolfinx_mpc or Lagrange multipliers;
  - self-contact (first a gap warning per step: the spiral slots close at 65 deg);
  - cylindrical displacement components;
  - a check for rigid-body modes the supports leave free.

### Scripted geometry (goes with 2D)
- [ ] Parametric shapes (flexure length, thickness, angle) from a Python script or Geometry
      Nodes. Faces are named automatically, and jobs are submitted in batch with
      `fxclient.py submit spec.json part.msh --wait`, to sweep dimensions and compare curves.
      2D makes such sweeps cheap.

## 6. Arc-length solver (snap-back): done (2026-12-06)
- [x] `hyperelastic.control: "arc_length"` (API v4; "Stepping: Arc length" in the add-on):
      Riks on (u, s), normal-plane corrector, lands on path corners, schedule breakpoints
      and the end under load control. A force or torque drive now traces the whole snap
      (peak, negative valley, far branch). `stroke.snap_back_at_mm` when the stroke
      itself turns back. Server `tests/test_arc_length.py` (7).
- [ ] Not tried yet on a real snap-back part (only the stroke reading is unit-tested
      for it).

## 8. Review follow-ups (2026-12-06)
- [x] Scheduled BCs sharing a group get distinct history keys; overlapping scheduled
      kinematic BCs are rejected (server and checklist).
- [x] Loads, rigid motions and the drive kept per BC (a force and a torque on one
      face); supports on one group give one reaction; an ambiguous named drive is
      rejected.
- [x] Self-contact warning from the surface motion (`solver/gaps.py`).
- [x] Per-frame von Mises stress and strain in `frames.npz`; the add-on recolours the
      result while the stroke plays (safety factor stays at the result step).

## Known limitations / ideas
- Animated colours cover von Mises, strain and displacement; the safety factor (which
  needs the full stress tensor and the material criterion) stays at the result step.
- The fatigue strains are rough design values. Only the peak tensile strain is checked, not
  the strain range; that matters for parts flipping between two bent states.
- Sharp inside corners dominate the safety factor (e.g. the chevron beam-to-anchor joint):
  add fillets, or a "fillet hint" warning.
- A drive force can't follow a force peak; the message already says to prescribe a
  displacement instead.
- The panel readout only refreshes when the panel redraws; the viewport graph is live.
