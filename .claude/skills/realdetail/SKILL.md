---
name: camera-check
description: Tests a connected Sony camera and lens for faults and dirt - stuck or dead pixels, light leaks, banding, sensor dust, uneven corners, soft lens corners, autofocus, shutter, dials, memory cards and visible damage. Use when the user asks to test, check, inspect or diagnose their camera, lens or sensor, or asks whether it is faulty or dirty.
---

# Camera check

A guided check. The script changes the mode and settings, takes photos, measures them,
and writes a report. The person only does what needs hands.

Built for the Sony A7R V with an f/2.8 lens. The camera must be on USB in Remote Shooting
mode. Needs `uv`.

## How to guide the person

- One step per message. Say exactly what to do with their hands, in short plain words,
  and where the button or ring is. Then stop and wait until they say it is done.
- Never ask them to change the mode or any setting: the script does it from the computer.
- After each step, give the result in one or two sentences, then the next step.
- Look at the pictures the script saves before you describe what they show.

## Safety

- Reach the camera only through the script and `cdb`. `AGENTS.md` applies in full: no
  firmware, service modes, unknown operations or deleting files from the cards.
- Never suggest touching the sensor. For dust, suggest the camera's own Cleaning Mode and
  a hand blower, then a professional cleaning.
- Each series of photos uses temporary settings that `cdb` puts back by itself, so the
  person may pause between steps. If `cdb` says some settings may not be back, tell the
  person which ones and fix that before anything else.
- Always run `finish`, even if the person stops early. It writes the report.
- Reports and photos stay in `~/.cdb/checks`. Do not commit or upload them.

- Never use the real camera to try out changes to the scripts. `CHECK selftest` runs the
  whole check on a made-up camera.

## Steps

Run from the repository root. `CHECK` stands for
`uv run -q .claude/skills/camera-check/scripts/check.py`.

First, without the person: `cargo build --release` and `CHECK selftest`. Stop if the
self-test fails. Tell the person it takes about 25 photos and around 15 minutes, and that
the photos stay on their cards.

| | Ask the person to | Then run |
|---|---|---|
| 1 | Put the lens cap on, in a bright room. If `start` says so: turn the lens ring marked with f-numbers to A. | `CHECK start`, then `CHECK dark` (about 2 minutes) |
| 2 | Take the cap off. Zoom to 50 mm. Set the camera on a table, close to a plain white wall lit evenly by daylight, lamps off. Turn the focus ring so the wall is blurred. | `CHECK flat` |
| 3 | Point it at another part of the wall, a little to the side. | `CHECK flat-moved` |
| 4 | Put it on a table or tripod, square to a flat wall full of detail, such as bricks or a full bookshelf, 2 to 3 m away. Do not touch it during the photos. | `CHECK sharp` |
| 5 | When told, turn the front dial a few clicks. Then the same for the rear dial. | `CHECK front-dial`, then `CHECK rear-dial`, each in the background: it watches for 60 seconds, so say "now" once it runs |
| 6 | Answer the questions below. | `CHECK note ok\|look\|problem "TITLE" "WHAT THEY SAW"` for each |
| 7 | Nothing. | `CHECK finish` |

If a command prints `stopped:`, it says why. Explain it simply, have it fixed, and run
the same step again. Steps can be skipped; the report lists what was not done.
If `start` says a check is already running, use `CHECK status` and offer to continue with
the steps that are missing.

### Questions for step 6

Ask one at a time:

1. Shine a phone light through the front of the lens, then look from the side: scratches,
   haze, or thin threads like a spider web (fungus)? A few dust grains are normal.
2. Hold the camera and gently turn the lens: does it wobble? A tiny movement is normal.
3. Turn the zoom and focus rings: smooth, without grinding?
4. Look at the screen and in the viewfinder: spots or lines that never change?
5. Press each button and the joystick: does any stick or not respond?
6. Look at the USB port, the card door, the battery door and the rubber: anything loose,
   bent or peeling?

Do not ask them to remove the lens unless they want to. If they do: camera off, mount
facing down, in a clean room; look at the gold contacts for dirt.

## Reading the results

- `ok`: nothing found. `look`: repeat or watch it. `problem`: repeat the step once; only
  if it comes back, suggest service.
- The limits are practical starting points, not Sony's service limits. Say so, and never
  call a part broken from one measurement.
- The camera may correct some bad pixels even in RAW files.
- Lamps cause fake shutter faults. A tilted camera causes fake soft corners.
- The autofocus check compares repeated photos of a still subject only. It says nothing
  about tracking, and image stabilization is not tested.
- `dust.png` circles the spots, and `light-leak.png` is boosted so much that a healthy
  camera also shows a pattern.

Finish with a short summary: what is fine, what to watch, what to do about it.
