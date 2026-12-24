---
name: calibrate
description: Puts a connected camera in the right place for a chart test (distance, position, angle, roll, light) with `realdetail calibrate`, an Android phone through adb or a Sony through cdb, or checks calibration photos that exist, alone or against an earlier session. Use when the user wants to calibrate or check a camera's setup before shooting.
---

# calibrate

The script does everything. It uses the same loop and limits as `realdetail shoot`, which also
calibrates by itself: before a test plan, this is not needed.

1. `uv run realdetail profiles` says whether the connected camera has a profile. If not, make one first
   with the `camera-profile` skill.
2. Run it:

   ```sh
   uv run realdetail calibrate                              # the connected camera
   uv run realdetail calibrate --ref SESSION                # distance and light of an earlier session
   uv run realdetail calibrate --voice fr                   # says aloud what to move
   uv run realdetail calibrate --once                       # one check, without waiting
   uv run realdetail calibrate --path PHOTO_OR_FOLDER       # photos that exist; changes nothing
   ```

   A phone with `screen` in its profile is guided without the keyboard. Otherwise the script waits for
   Enter after each correction, so the person has to run it in their own terminal. If you run it, use
   `--once`, tell them what to move, and run it again.
3. Show the table and what is to do. Only PASS (exit code 0) is right. ADJUST names a correction, UNSURE
   means that angle or place are not known, and LOST that the middle sheet was not found.

Its photos are removed from the camera and from here. If one stays, the script says why: do not delete
it yourself.
