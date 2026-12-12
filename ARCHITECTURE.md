# Architecture

Blender Harmony is a Blender 5.2 extension (`blender_manifest.toml`) written in plain Python on top of Grease Pencil v3.
There is no hidden database: **the .blend scene is always the source of truth.** Every view (nodes, timeline rows,
panels) is rebuilt from the scene; custom properties (`bh_*`) on objects, layers, materials and the scene hold the
add-on's extra data, so files open without the add-on and survive Undo.

## Concepts → Blender data
| Concept | Stored as |
|---|---|
| Character | one Grease Pencil object |
| Part (drawing) | a GP layer; folders = layer groups |
| Peg | an Empty the parts are parented to (rest pose in a custom property `REST_KEY`) |
| Deformer | a hidden GP layer (the mesh per key) + a cache curve + a Geometry Nodes modifier |
| Material | a GP material with `bh_lib`; folders/order in `bh_folder` / `bh_order` |
| Switch Peg | a peg with `bh_switch`; slot keyed on `bh_slot` (stepped) |
| Smart Action | actions on their own frames driven by controller custom properties |

## Modules
| Module | What it does |
|---|---|
| `__init__.py` | registration, keymaps |
| `core.py` | pegs, layer matrices, rest pose, picking — no UI |
| `ops.py` | rigging operators and the Animate drag |
| `tool.py` | Animate tool overlay: pivots, selection box, handles |
| `tools2d.py` | Draw room toolbar: Pencil / Brush / Pen / Eraser / Cutter; brush strokes → shapes |
| `harmony_tools.py` | Bucket, Eyedropper, Sculpt/Liquify, Smart Transform |
| `shape_watch.py` | light timer after each Pen/move: Auto Fill, Auto Weld, peg autokey |
| `point_edit.py`, `shapes_extra.py`, `curvedata.py` | shape editing; numpy read/write of whole drawings |
| `materials.py`, `localcol.py` | file-wide materials, folders, brush tips, the per-shape "None" material, default materials for new files |
| `masks.py` | masks, cutters, Line/Colour split |
| `envelope.py`, `envelope_ui.py`, `geodesic.py` | Envelope / Puppet deformers, shape-aware weights |
| `nodes.py`, `framebox.py` | the Rig Node view (scene ↔ tree), collapsible frames |
| `htimeline.py` | the 2D timeline drawn over Blender's dope sheet |
| `tween.py`, `poseonion.py`, `canvas_extra.py` | Tween slider, pose onion, Light Table, Keyframe All, pivot gizmo |
| `switch.py`, `switch_ui.py`, `repl_window.py`, `xwin.py` | Switch Pegs, replacement library, pop-up windows |
| `smart.py`, `pointkeys.py` | Smart Actions (Experimental) |
| `depth.py`, `room3d.py`, `view2d.py` | 3D order, the 3D room, the flat 2D canvas |
| `reference.py` | image / video / sound reference layers |
| `rig_doctor.py` | checks and repairs rig links after every change |
| `shell.py`, `ui.py`, `theme.py`, `splash.py` | top bar & rooms, sidebar panel, theme, start screen, tutorial |

## Patterns
- **Handlers:** `load_post`, `depsgraph_update_post`, `frame_change_post` are `@persistent` and guarded with
  re-entry flags; heavy work is skipped unless something actually changed (dirty flags).
- **Modal tools** run as `bpy.types.Operator` modals with their own draw handlers (`gpu` + `blf`).
- **Templates** live in `resources/templates/*.blend`; the start screen opens them as untitled files.
- **Tests** (`tests/`) build their own scenes in background Blender and assert with `check(name, cond)`.

## Docs
`docs/` is the GitHub Pages site and also ships in the ZIP: `docs/tutorial/` (opened from ☰ → Tutorial) and
`docs/reference/`.
