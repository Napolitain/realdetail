---
name: camera-check
description: Measures how sharp a lens and camera are together (MTF50 from slanted edges), and tests a connected Sony camera and lens for faults and dirt - soft or misaligned lenses, soft photos, missed focus, sensor dust, stuck or dead pixels, light leaks, banding, dark corners, shutter, dials, memory cards and visible damage. Use when the user wants to assess, measure or compare sharpness, asks why photos are soft or blurry or which aperture is sharpest, bought a new or used lens, asks whether to clean the sensor, or wants to test, check, inspect or diagnose their camera, lens or sensor. Also measures the sharpness of an Android phone's lenses over adb, with the same chart, and compares cameras side by side.
---

# Camera check

A guided check. The script changes the mode and settings, takes photos, measures them,
and says what to do about what it finds. The person only does what needs hands.

Built for the Sony A7R V. The camera must be on USB in Remote Shooting mode. Needs `uv`.

| Kind | For | Photos | Time |
|---|---|---|---|
| `dust` | Does the sensor need cleaning? | about 3 | 3 minutes |
| `sharpness` | How sharp lens and camera are together; soft photos; the best aperture | about 12 for each zoom | 5 minutes for each zoom |
| `lens` | A new lens, or one in doubt | about 55 | 35 minutes |
| `phone` | How sharp the lenses of an Android phone are; see "Phones" | about 4 for each lens | 5 minutes for each lens |
| `quick` | A regular check | about 25 | 15 minutes |
| `full` | Everything, with more photos and every zoom | about 75 | 45 minutes |

Choose the kind from what the person says, or ask. `--zoom 50` or `--zoom 24 70` after the
kind limits it to those focal lengths, which suits a quick sharpness question.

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
  whole check on a made-up camera and phone. It has three parts that can run side by side:
  `selftest measurements`, `selftest camera` and `selftest phone`.

## Steps

Run from the repository root. `CHECK` stands for
`uv run -q .claude/skills/camera-check/scripts/check.py`.

First, without the person: `cargo build --release` and `CHECK selftest`. Stop if the
self-test fails. Say how many photos it takes and that they stay on the cards. Then
`CHECK start KIND` lists the steps of that kind. Do them in order:

| Step | Ask the person to | Then run |
|---|---|---|
| `dark` | Put the lens cap on, in a bright room. | `CHECK dark` |
| `flat` | Take the cap off. Zoom to about 50 mm. Set the camera close to a plain white wall in daylight, lamps off. Turn the focus ring so the wall is blurred. | `CHECK flat` |
| `flat-moved` | Point it at another part of the wall, a little to the side. | `CHECK flat-moved` |
| `lens-MM` | See "The chart" below. | `CHECK zoom MM`, then `CHECK lens MM` |
| `front-dial`, `rear-dial` | When told, turn that dial a few clicks. | `CHECK front-dial` or `rear-dial` in the background: it watches for 60 seconds, so say "now" once it runs |
| `seen` | Answer the questions below. | `CHECK note ok\|look\|problem "TITLE" "WHAT THEY SAW"` for each |
| end | Nothing. | `CHECK finish` |

If a command prints `stopped:`, it says why. Explain it simply, have it fixed, and run
the same step again. Steps can be skipped; the report lists what was not done.
If `start` says a check is already running, use `CHECK status` and offer to continue with
the steps that are missing.

**When a step finds something, run it again once** after checking the setup. Only what
appears twice is marked as sure, and only then does the script give the final advice.

### The chart

`CHECK chart FILE.pdf` writes the chart: a page of instructions and five A4 sheets. Have
it printed and hung before starting a check with `lens` steps. It can stay up.

For each zoom:

1. Run `CHECK zoom MM` in the background and ask the person to turn the zoom ring slowly.
   It stops by itself at the right place. Tell them.
2. Ask them to put the tripod straight in front of the middle sheet, lens as high as its
   disc, at this distance: 24 mm: 1.1 m. 35 mm: 1.6 m. 50 mm: 2.2 m. 70 mm: 3.1 m. For
   others: 4.4 cm for each mm.
3. Run `CHECK lens MM`. It takes one photo and either measures, or says how far to move
   the tripod and which way. Pass that on, wait, and run it again.
4. Nobody touches the camera or walks by while it takes photos.

### Phones

An Android phone uses the same chart and the same calculation. It is reached through
`adb`, which only lists and copies photos and presses the volume-down key as shutter.
Never use `adb` for anything else on the phone. The Sony camera is not needed.

`CHECK start phone --zoom 14 35 85` starts it; the numbers are the 35 mm equivalents of
the lenses (these are for the vivo X200 Ultra). The phone's settings cannot be changed
from the computer, so ask the person, one step at a time:

1. Turn on USB debugging in Developer options, connect USB, and accept the question on
   the phone. Then run `start`.
2. Open the camera app in Pro mode and turn on RAW, not Super RAW. Lowest ISO, no zoom
   beyond the lens being tested.
3. Put the phone sideways on a tripod in front of the middle sheet: 14 mm: 0.65 m.
   35 mm: 1.6 m. 85 mm: 3.9 m. Choose that lens and focus on the middle sheet.
4. Run `CHECK phone MM`. It takes one photo and either measures with two more, or says
   what to move. If the volume key takes no photo, it asks to tap the shutter.

`CHECK phone MM --files A.dng B.dng` measures RAW photos already on this computer.

- Compare cameras by **LW/PH**, line widths per picture height, the usual unit in
  reviews; it is MTF50 in lp/mm x picture height in mm x 2. Line pairs per mm favour the
  phone, because its sensor is tiny.
- The result includes what the phone does to its RAW files. `Sharpened RAW` reports
  strong sharpening; mild sharpening and noise reduction cannot be told apart from the lens.
- The sensor size comes from the focal lengths in the file, which are rounded, so line
  pairs per mm can be a few percent off. LW/PH is not affected.

If the person agrees, set up the phone's camera app for them: take a screenshot with
`adb exec-out screencap -p`, then `adb shell input tap` or `swipe` on what it shows. Look
again after every tap. Touch only the camera app, and take a screenshot right before the
photos: the app falls asleep, and people walk into the picture.

### When the tripod cannot move

For the phone and the Sony camera, after `phone MM` or `lens MM`:

- `--far` accepts a chart that fills only half of the width. The corner results are then
  not from the far corners.
- `--centre` measures only the middle sheet, when the camera is too close for the others.

Unplug the phone before using the Sony camera.

### Two cameras side by side

`CHECK compare 35` puts the latest finished Sony and phone checks side by side at about
35 mm, and says which is better at what. `--checks FOLDER FOLDER` compares any two, such
as two lenses. Both must be finished first. For a fair result, photograph the same wall
in the same light, one right after the other, at the same equivalent focal length.

For more than two cameras, or phones whose app crops or processes, put all photos in one
folder for each camera, with a folder inside for each series, such as `raw` and `heif`,
and run `CHECK photos FOLDER`. It measures every photo in the same way, whatever took it,
and writes `report.html`, a page with charts and close-ups, `report.md` and
`all-values.csv`. Photos it has measured are remembered in `.measured` folders, so adding
a camera is quick. `names.json` in FOLDER gives cameras their names, real lenses and order,
and lists those still to come; `notes.md` holds remarks for the page. The start of
`scripts/cameras.py` describes both. Set `"changes lenses": true` for a camera with
interchangeable lenses: each lens that its files name then gets its own line.

The page has a zoom slider. Every camera is always shown: a phone without a photo at that
zoom has its closest wider photo cropped, and a real zoom lens is estimated from the photos
on both sides, and cropped only beyond its longest zoom. Say which values are estimated or
cropped when you give them. Of several finished photos near a zoom, the one with the most real
detail is used. In ultra-wide finished photos only real detail can be measured. It can lay two cameras over each other with a line to drag, shows
close-ups of the four outer sheets from the closest photo that has all five, and tells how
much of the detail that good eyes can see reaches a phone, a 4K screen and prints. It also
explains real detail with its formula, and sets it against edge sharpness for every photo.

The report has: MTF50, MTF50P, MTF10, texture, overshoot,
grain, fringes, distortion and dark corners, and also whole contrast curves, how fine the
detail is that was really printed, how much texture the software keeps, halos, false
colours, blotches, differences between directions and sides, and RAW against finished.
"Real detail up to" is the most honest number: noise, sharpening and invented detail do
not raise it. Always take two series at each focal length:
RAW, which shows lens and sensor, and HEIF, or JPEG without HEIF, which shows everything
the camera does. Give all the numbers, also those that do not fit a simple story.

Besides MTF50 it compares the finest visible detail (MTF10), distortion, dark corners,
colour fringes, grain, and light collected per second. These are also in each report.
They describe RAW files, not the finished JPEG photos. Pass on its warnings about
sharpened or smoothed RAW files: they flatter that camera. The chart cannot test colours.

### What sharpness tells

`lens` steps measure MTF50 on slanted edges, as in ISO 12233: the finest lines, in line
pairs per mm on the sensor, that keep half their contrast. It is always the lens and the
sensor together. The report compares it with a perfect lens on the same sensor, which is
limited by diffraction and the size of a pixel. For a 61 MP sensor that is about 127 at
f/2.8, 97 at f/5.6 and 77 at f/8.

| What the measurements show | Likely cause |
|---|---|
| One corner softer than the others | Misaligned lens, once a curled sheet is ruled out |
| Soft everywhere, at every aperture | Dirty glass, a filter, blurry prints, or a poor lens |
| Soft at the widest aperture only | Normal to a degree, otherwise focus or the lens |
| Repeated autofocus photos differ | Autofocus, dim light or dirty lens contacts |
| Blurred in one direction | Movement: the script says `unknown` and asks for a steadier setup |
| Lower than last time in the same setup | Dirt, a knock, or wear |

It cannot judge moving subjects, stabilization or far distances. Numbers from reviews use
other setups and often sharpened files, so compare only with this script's own results.
Print quality matters: use a laser printer or the best quality setting.

### Questions for `seen`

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

- `ok`: nothing found. `look`: small or uncertain. `problem`: clear. `unknown`: the setup
  was not good enough, so it says nothing about the camera.
- "Sure" means far from the limit, or seen twice. "Probably" means close to it.
- The limits are practical starting points, not Sony's service limits. Say so.
- The camera may correct some bad pixels even in RAW files.
- Lamps cause fake shutter faults, and a curled sheet causes a fake soft corner.
- Dust is on the sensor only if it stays in place when the camera points elsewhere.
- Autofocus is only checked for repeating itself on a still chart. Not tested: tracking, stabilization, burst and video.
- `dust.png` circles the spots, and `light-leak.png` is boosted so much that a healthy
  camera also shows a pattern.

`finish` compares with the last check of the same lens. End with a short summary: what to
do now, what to watch, and what is fine.
