# Contributing to Blender Harmony

Thanks for helping! Bug reports, ideas and pull requests are all welcome.

## Reporting a bug
Open an [Issue](https://github.com/Kupeart/BlenderHarmony/issues) with: what you did, what you expected, what happened,
your Blender version and OS, and if possible a small .blend or a screen recording.

## Ideas and wishes
Post them in [Discussions → Ideas](https://github.com/Kupeart/BlenderHarmony/discussions/categories/ideas).

## Working on the code
1. Clone the repository and link it into Blender's extension folder, so Blender loads your working copy:
   ```
   ln -s "$PWD" ~/.config/blender/5.2/extensions/user_default/blender_harmony
   ```
   (Flatpak Blender: `~/.var/app/org.blender.Blender/config/blender/5.2/extensions/user_default/`.)
   Then enable *Blender Harmony* in Preferences → Add-ons.
2. Read [ARCHITECTURE.md](ARCHITECTURE.md) — one module per feature, the scene is always the source of truth.
3. Run the tests before and after your change:
   ```
   BLENDER=/path/to/blender ./tests/run_tests.sh
   ```
   Each `tests/test_*.py` runs in background Blender and prints `PASS` / `FAIL` lines. A handful of tests need a
   prepared fixture file with a `Drawing` object and fail with `KeyError: 'Drawing'` on a clean setup — that's expected.
4. Add a test for every bug you fix (`tests/test_<name>.py`, same `check(name, condition)` style).
5. Keep the user-facing wording plain: say what the button does, not how it works.

## Style
- Python 3.13 (Blender 5.2), 120 columns, no external dependencies (numpy comes with Blender).
- Handlers and timers must never raise: wrap them and print `Blender Harmony: <what>: <error>`.
- Never delete or overwrite a user's data silently; anything destructive asks first and supports Undo.

## Building the ZIP
```
blender --command extension build --source-dir . --output-dir dist
```

By contributing you agree your code is released under GPL-3.0-or-later.
