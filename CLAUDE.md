# Notes for AI coding assistants (Claude Code etc.)

- Read ARCHITECTURE.md first. The scene is the source of truth; never keep state only in Python.
- Target Blender 5.2, Grease Pencil v3 API (`GreasePencil`, `drawing.strokes`, attributes) — not the legacy GP API.
- Test in **background Blender** with the files in `tests/` (`./tests/run_tests.sh`). Set `TMPDIR` to a scratch
  folder when launching test Blenders, so Blender's autosave in the real temp folder is never touched.
- In GUI test scripts set `bpy.context.preferences.use_preferences_save = False`.
- Never modify a user's .blend in place: copy it first.
- Handlers/timers must not raise. Wrap and print `Blender Harmony: ...`.
- User-facing text: short, plain, says what happens. Comments may carry a date tag like `(12-12)` for history.
- Add a test for each fix. Keep `blender_manifest.toml` `[build]` excludes up to date.
