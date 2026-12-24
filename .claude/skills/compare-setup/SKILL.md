---
name: compare-setup
description: Check or compare camera test setup metrics (distance, yaw, pitch, roll, left/right and up/bottom position, left/right and top/bottom light balance, lux, paper brightness) and quality metrics (real detail, MTF50, noise, distortion, etc.) across any sessions, cameras, series, or photos using `realdetail compare`. Use when the user asks to check or compare a camera's setup or results against another session, camera, or photo.
---

# compare-setup

Uses `uv run realdetail compare` to inspect one session/photo or compare two sessions, cameras, or series.

## Workflow

1. **Clarify only what is missing:** if the user has not specified what to check/compare, briefly ask:
   - Single session/photo (check) or two sessions/cameras (A → B compare)?
   - Optional camera name, series, or focal-length range filter?
   - All metrics (setup + quality, default) or only `setup` / `quality`?
2. **Run `realdetail compare`:**

   ```sh
   # Compare two sessions for one camera
   uv run realdetail compare <SESSION_A> <SESSION_B> --camera <CAMERA> [--series <SERIES>]

   # Compare two cameras inside the same session
   uv run realdetail compare <SESSION> --camera <CAM_A> --camera <CAM_B>

   # Check a single session or photo
   uv run realdetail compare <PATH> [--camera <CAMERA>] [--zoom 14:85]

   # What is the same, new, gone and changed between two measurements of one whole test
   uv run realdetail compare <BEFORE> <AFTER> --only changes

   # Narrow output or switch format
   uv run realdetail compare ... --only setup|quality --format markdown|json|csv
   ```

3. **Present the tables and takeaways clearly:** keep the output concise, call out key setup differences (distance, pitch/yaw/roll, light balance, lux) and quality differences (when `all-values.csv` is present). If a folder has no `all-values.csv` yet, mention that running `realdetail measure` adds quality metrics.

## Safety & privacy

- `realdetail compare` is read-only: it never modifies, copies, or deletes photos or reports.
- Never commit photos, reports, or output containing private paths/images.
