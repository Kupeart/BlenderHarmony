# Blender Harmony

**Cut-out peg and deformer animation for Blender's Grease Pencil.**

Blender Harmony turns Blender 5.2 into a 2D cut-out animation studio: draw parts, connect them with pegs in a node view,
bend them with deformers, and animate on a timeline built for 2D — inspired by the way dedicated 2D studio tools work.

🌐 **Website, tutorial and full reference:** https://kupeart.github.io/BlenderHarmony/ ·
⬇ **[Download the latest release](https://github.com/Kupeart/BlenderHarmony/releases/latest)**

![Animating a rigged character with pegs and deformers](docs/media/animate.gif)

## Features

- **Draw room** — Pencil, Brush and Bezier Pen tools; every stroke becomes an editable shape. File-wide materials
  in folders (line, fill, size, strength, brush tip), a Harmony-style paint bucket with *Lines Above* and *Close gaps*,
  Behind Lines painting, shape tools (Symmetrize, Hide Line, ready shapes).
- **Rig room** — a node view of parts and pegs (like a compositing network), folders, masks and cutters,
  Line / Colour split, Rig Doctor that checks the rig after every change.
- **Deformers** — Envelope (mesh) deformers and Puppet curves with shape-aware weights.
- **Animate** — pegs with pivots, a 2D timeline with peg rows and exposures, Tween slider, pose onion skin,
  Light Table, Keyframe All.
- **Switch Pegs** — swap whole sub-rigs (front / ¾ / back) with a replacement library.
- **Smart Actions** *(Experimental)* — controllers (slider, 2D pad, dial) that play short actions.
- **Reference layers** — images, video and sound on their own timeline rows.
- **3D room** — place 2D characters and planes in depth in front of the camera (multiplane).

## See it in action

| Draw | Rig nodes |
|---|---|
| ![Drawing parts with the Pencil and materials](docs/media/drawing.gif) | ![Connecting parts and pegs in the node view](docs/media/rig_nodes.gif) |
| **Deformers** | **Puppet curves** |
| ![An Envelope deformer bending the mouth](docs/media/deformer.gif) | ![Puppet curves bending hair](docs/media/puppet.gif) |
| **Masks** | **Playback** |
| ![A mask keeps the eye inside its shape](docs/media/mask.gif) | ![Playing the animation](docs/media/playback.gif) |

<p>
<img src="docs/media/character.jpg" width="49%" alt="The Rig room: a character with its pegs, hierarchy and timeline">
<img src="docs/media/nodes.jpg" width="49%" alt="A Sub-Composite group in the node view">
</p>

More short videos in the [tutorial](https://kupeart.github.io/BlenderHarmony/tutorial/).

## Install

1. Download the latest `blender_harmony-x.y.z.zip` from the [Releases page](https://github.com/Kupeart/BlenderHarmony/releases).
   Don't unzip it.
2. In Blender 5.2: **Edit → Preferences → Get Extensions → ⌄ (top right) → Install from Disk…** and pick the ZIP.
3. Open the tutorial from the add-on's ☰ menu → **Tutorial**, or [read it online](https://kupeart.github.io/BlenderHarmony/tutorial/).

Requires **Blender 5.2 or newer**.

## Status

Version 0.1 — an alpha. It is used for real work but expect rough edges.
See [known issues](https://kupeart.github.io/BlenderHarmony/#issues) and report new ones in
[Issues](https://github.com/Kupeart/BlenderHarmony/issues). Ideas and wishes go to
[Discussions → Ideas](https://github.com/Kupeart/BlenderHarmony/discussions/categories/ideas).

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) and [ARCHITECTURE.md](ARCHITECTURE.md).

## License

GPL-3.0-or-later (see [LICENSE](LICENSE)), as required for Blender add-ons.
Bundled brushes come from Blender's Essentials asset library (CC0) — see [CREDITS.md](CREDITS.md).

"Blender" is a trademark of the Blender Foundation. This project is not affiliated with Toon Boom or the Blender Foundation.
