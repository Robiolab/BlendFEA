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
- Done and pushed to main:
  - step 1, reactions: server 1ecfa58, BlendFEA f7ed11d;
  - step 2, rigid motion + API v2 with `capabilities`: server bce9118, BlendFEA fa90dc5;
  - step 3, elastic support: server b83928f, BlendFEA c295df0.

### Step 4: schedules (next)
- Design (agreed with the crab-claw session):
  - An optional `"schedule": [[s, a], ...]` per BC. `s` is the normalised path parameter
    along `load_path`, in [0, 1]; `a` is the amplitude.
  - The schedule breakpoints become step corners, like path corners.
  - Linear static uses a(1).
  - BCs without a schedule follow the global load path, as today.
  - Server: replace the single `lam` with a per-BC amplitude Constant. Affects ext terms,
    disp_consts, obstacles, rigid groups, `forces()` F_ext, and the drive's stroke.
- Required tests:
  - preload, then hold, then stroke, in one run (e.g. a rigid rotation 0 -> 20 deg over
    s in [0, 0.3], held, then a second BC strokes);
  - out-and-back with `load_path` [1, 0]: a "preload then hold" BC keeps holding on the
    return. Its amplitude depends on s, not on the global load factor;
  - the history follows the amplitudes at the breakpoints.
- Client: a simple schedule editor with the presets ramp, hold after ramp, out and back,
  and a custom list.
- Coordination: session "crab-claw-26" (cross-session bridge "BlendFEA session
  orchestration") reviews each step. A new session should send it a short status when it
  starts. My user's rule: commit and push straight to main, no branch, and no redeploy
  of fea.roboticos.co.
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

## 6. Arc-length solver (snap-back)
- [ ] When the stroke itself reverses, stepping the displacement cannot follow the curve.
      `stroke.py` flags it in `jumps_at_mm`.
- [ ] Add a Riks/Crisfield arc-length option in `hyperelastic.py`: arc length on (u, lambda)
      with a cylindrical constraint. The load stepping is already parameterised by path
      length `s`.

## Known limitations / ideas
- Colours don't change during the animation: they stay those of the result step. Per-frame
  stress would need more data in `frames.npz`.
- The fatigue strains are rough design values. Only the peak tensile strain is checked, not
  the strain range; that matters for parts flipping between two bent states.
- Sharp inside corners dominate the safety factor (e.g. the chevron beam-to-anchor joint):
  add fillets, or a "fillet hint" warning.
- A drive force can't follow a force peak; the message already says to prescribe a
  displacement instead.
- The panel readout only refreshes when the panel redraws; the viewport graph is live.
