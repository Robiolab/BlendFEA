# BlendFEA

A Blender extension that takes a part from CAD to FEA results in one sidebar tab
(**View3D > Sidebar > FEA**):

1. **Part**: import a STEP (whole CAD faces) or STL/OBJ, or use any mesh object
2. **Face groups**: click faces, assign them to named groups (`support`, `load`, ...)
3. **Volume mesh**: Gmsh tetrahedral mesh with one physical group per face group, or a
   2D cross-section mesh for flat parts (see *2D: flat parts*)
4. **Material**: PLA and other FDM plastics, resin, metals, or silicones such as Ecoflex
5. **Analysis**: linear, large deflection (flexures, snap-fits, springs) or hyperelastic,
   load steps and path, single or repeated flexing
6. **Supports & loads**: fixed, displacement/roller, force, pressure, torque, rigid motion
   (turn or shift faces as one body), elastic support, rigid-obstacle contact; each can
   follow its own load schedule
7. **Run** on a [FeniCSx-server](https://fea.roboticos.co)
8. **Results**: coloured safety factor / stress / strain / displacement, deformation ×,
   support reactions, force-stroke or moment-angle curve, report, ParaView

The panels are numbered in that order and tick themselves off as you go.

It merges two earlier add-ons, BlendGmsh (steps 1-3) and FEniCSx CAE (steps 4-8).
The mesher also works on its own, without Blender or a server (see *Mesher without Blender*).

## Install

Requires **Blender 5.0 or newer**. Download the package for your platform and use
*Edit > Preferences > Get Extensions > ⌄ > Install from Disk*:

| Platform | Package |
|---|---|
| Windows x64 | `blendfea-<ver>-windows_x64.zip` |
| Linux x64 | `blendfea-<ver>-linux_x64.zip` |
| macOS Apple Silicon | `blendfea-<ver>-macos_arm64.zip` |
| macOS Intel | `blendfea-<ver>-macos_x64.zip` |

Gmsh comes inside the package; nothing is pip-installed. Then, in the add-on's preferences,
enter the **API token** of your server. The server URL defaults to `https://fea.roboticos.co`
and ParaView is found automatically. Turn on *Preferences > System > Network > Allow Online Access*.

**Linux:** gmsh needs a few desktop libraries that minimal installs may lack:

    sudo apt install libglu1-mesa libxcursor1 libxft2 libxinerama1 libgomp1     # Debian/Ubuntu
    sudo dnf install mesa-libGLU libXcursor libXft libXinerama libgomp           # Fedora

**Windows on ARM:** gmsh publishes no ARM64 build, so use the x64 Blender (it runs under
emulation) with the Windows x64 package.

### Upgrading from BlendGmsh / FEniCSx CAE

Install BlendFEA, then click **Disable old add-ons** in the warning the FEA panels show.
That disables the old ones (they stay installed; remove them whenever you like) and copies
your server URL and API token over. Existing .blend files keep their face groups,
supports, loads, material and job state: BlendFEA reads the same scene data.

Meshes are now saved in a `fea/` folder next to the .blend (unsaved files: the temp folder)
instead of always in the temp folder.

## 2D: flat parts

Many compliant parts are plates: laser-cut or printed flat, with the same outline through
their whole thickness (flexures, spiral springs, snap hooks, bistable beams). For those,
tick **2D (flat part)** in step 3. BlendFEA meshes only the outline, which solves about
10x faster and handles fine features (thin arms, narrow slots) easily.

**What counts as a flat part.** You still model and tag a normal 3D part; BlendFEA checks it
is a single straight extrusion:

| Works | Use a 3D mesh instead |
|---|---|
| Any outline: curves, spirals, slots, notches | Steps, pockets, bosses, counterbores |
| Through-holes square to the plate | Holes or walls at an angle, tapers |
| Rounded corners seen from above | Fillets or chamfers on the top/bottom edges |

Rule of thumb: if you could laser-cut it from a plate, 2D works.

**Tag the side faces.** In 2D, supports and loads go on the faces around the outline: a
bore wall, the rim, the end of an arm. The flat top and bottom faces are ignored. The 2D
box in step 3 shows the extrusion axis and thickness it found, and flags any group that is
only on the top or bottom faces before you mesh (click the refresh icon after changing
groups).

**Settings** (step 3, under the checkbox):
- *Extrusion*: Auto takes the direction of the largest flat faces. Pick X, Y, Z or Object Z
  for a thin strip, whose largest faces are its sides.
- *Element size*: 0 = a quarter of the thinnest wall.
- *Plane stress* (thin plates, nearly every printed or laser-cut part) or *plane strain*
  (a long prismatic part held at both ends along its length).

**Loads in 2D** must lie in the cross-section; torques and rigid rotations turn about the
extrusion axis. Each support/load box says so if one doesn't, and Run lists it.

**Limits.** The load acts the same through the whole thickness, and 2D cannot show a plate
buckling or twisting out of its plane. For a thin plate under compression, check once in
3D. Results come back extruded into a 3D object, so they look and animate like a 3D run.

**Example: a spiral torsion spring.** Outer ring tagged `clamp` (Fixed), the bore wall
tagged `bore` (Rigid motion, angle about the extrusion axis), Large deflection on. The
Results graph is the moment-angle curve; the reactions list the moment it takes.

## Mesher without Blender

    pip install .                 # package "blendfea-mesher": gmsh + numpy
    blendfea-mesh run groups.json part.step part.msh
    blendfea-mesh inspect part.msh

`groups.json` follows `blendfea/lib/matching_library/schema/bc_groups_v1.json` (the add-on's
*More > Export Groups to JSON* writes one). `pip install .[validate]` adds schema validation.

## Development

    python scripts/dev_link.py            # link blendfea/ into Blender's user extensions
    python scripts/dev_link.py --remove

Then enable *BlendFEA* in Preferences > Add-ons and reload it after edits. A dev link uses
the gmsh in Blender's own Python (packages bundle their own), so install it once:
`<Blender>/<ver>/python/bin/python -m pip install gmsh==4.15.2`.
The VS Code *Blender Development* extension works as well.

### Layout

```
blendfea/                 the extension (exactly what ships, plus gmsh wheels when built)
  __init__.py             registers compat, mesh, fea; SUPPORTED_SERVER_API
  compat.py               clash check and one-click switch from the old add-ons
  mesh/                   steps 1-3  (scene data: scene.fembc_main, fembc_groups)
  fea/                    steps 4-7  (scene data: scene.fx_cae); core.py is bpy-free
  fea/fxclient.py         server client, synced from FeniCSx-server (see below)
  fea/materials.py        material list from the server; materials.json is the offline copy
  lib/matching_library/   the mesher, run as `python -m matching_library` in a subprocess
  lib/step_converter/     STEP tessellation for the face picker
tests/lib, tests/core     pytest (needs gmsh + numpy; no Blender)
tests/blender/            end-to-end tests run inside Blender
scripts/                  build.py, dev_link.py
examples/                 box.step, cylinder.step, make_cantilever.py
```

### Tests

    pip install gmsh==4.15.2 numpy pytest jsonschema
    pytest                                              # tests/lib + tests/core

    # end to end, in a background Blender with an empty profile:
    BLENDER_USER_RESOURCES=/tmp/empty blender -b --factory-startup --python-exit-code 1 \
        --python tests/blender/run_workflow.py -- dist/blendfea-0.4.0-windows_x64.zip
    # (or `-- linked` after scripts/dev_link.py)

    # upgrade path: old add-on packages installed first
    BLENDER_USER_RESOURCES=/tmp/empty2 blender -b --factory-startup --python-exit-code 1 \
        --python tests/blender/run_clash.py -- dist/blendfea-...zip blendgmsh.zip fenicsx_cae-0.1.0.zip

`--python-exit-code 1` matters: without it Blender exits 0 even when the script crashes.

### Build

    python scripts/build.py [--blender PATH] [--fxclient ../FeniCSx-server]

Downloads the gmsh wheels (cached in `build/`), repacks them for Blender, stages
`blendfea/` and runs `blender --command extension build --split-platforms`, giving one
package per platform in `dist/`.

The repack is needed because Blender's wheel installer only unpacks a wheel's
`purelib`/`platlib` folders. Stock gmsh wheels keep their native library under
`gmsh-X.data/data/lib/`, where `gmsh.py` would never find it. The repacked wheel
(`gmsh-4.15.2+blendfea1`) has the library next to `gmsh.py` and leaves out what Blender
doesn't need.

### Server contract

`FeniCSx-server/client/fxclient.py` is the source of truth for the client. `--fxclient`
copies it in before building. The build stops if its `API_VERSION` isn't in
`SUPPORTED_SERVER_API` (`blendfea/__init__.py`). Test against that server, then add
the version. At runtime, *Test connection* warns about a mismatch.

Materials are defined only on the server (`server/fxserver/materials.py`). The Material
dropdown is filled from its `GET /api/materials`. Each preset there says which analysis
it needs (`analysis`: static or hyperelastic) and its failure criterion (FDM presets show
the build direction). Offline, the add-on uses the last list it fetched (kept in its user
folder), else `blendfea/fea/materials.json`, which `--fxclient` refreshes from the server
repo. A test fails when that snapshot is out of date with a server checkout next to this
repo. Dropdown values are stored per name (`blendfea/fea/materials.py`), so a changed
list never switches the material of a saved .blend. A preset the server doesn't have is
marked and blocks Solve.

## Status

Tested on Windows x64 (Blender 5.1): unit tests; install into an empty profile in a
Blender whose Python has no gmsh/scipy; STEP → groups → mesh → job panel → results;
upgrade from the old add-ons; old .blend files; dev link. **Linux and macOS packages are
built but not yet tested on those systems.**

## License

MIT
