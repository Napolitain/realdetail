---
name: calibrate
description: Run the live single-photo calibration loop (via adb for Android phones or cdb for Sony cameras) or evaluate calibration photos against targets or a reference session using reusable TOML profiles in `profiles/`. Use when calibrating a camera setup (distance, yaw, pitch, roll, left/right and up/bottom position, light balance, lux) or discovering and saving a new camera profile.
---

# calibrate

Uses `uv run realdetail calibrate` with reusable `plan.toml`-style camera profiles in `profiles/`.

## Workflow

1. **Detect the connected camera and match a profile:**

   ```sh
   uv run realdetail calibrate --detect
   uv run realdetail calibrate --list-profiles
   ```

2. **If no profile matches:** discover the camera and create `profiles/<camera-id>.toml` (see `profiles/README.md`).
   - Keep **device serial numbers and private paths out of git**; match by `match_model` / `match_manufacturer` (Android) or `how = "sony"` (Sony).
   - For Android phones via `adb`, inspect only the camera app (`adb shell getprop ro.product.model`, `ro.product.manufacturer`, foreground package, zoom step / shutter coordinates if needed) and follow the repo's phone safety rules.
   - For Sony cameras via `cdb`, use `/cdb` safety rules.
   - Set `steps = [{ zoom = <longest_zoom_mm> }]` and default `[tolerances]`.

3. **Run the calibration loop:**

   ```sh
   # Live loop using auto-detected profile (always deletes calibration shots via teardown/erase)
   uv run realdetail calibrate [--ref <REFERENCE_SESSION> --camera <NAME>] [--once]

   # Live loop with an explicit profile
   uv run realdetail calibrate --profile profiles/<camera-id>.toml [--ref <SESSION>]

   # Dry-run on an existing photo or folder of shots
   uv run realdetail calibrate --path <PHOTO_OR_DIR> [--ref <SESSION> --camera <NAME>]
   ```

4. **Report the table, exact `Next move`, and `PASS`/`ADJUST`/`LOST` status.** Repeat until `PASS` (exit code `0`).

## Safety & privacy

- Calibration photos on a phone are **always deleted** after evaluation using the repository's existing `session.erase` / `teardown.py` safety checks. With any doubt, the photo stays.
- Never commit device serials, photos, or reports.
