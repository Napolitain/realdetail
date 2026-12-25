---
name: realdetail
description: Runs lab-style camera tests from photos of a printed chart and builds the comparison page - real detail, edge sharpness, texture, noise, halos and lens faults of any number of cameras and phones, from RAW, HEIF and JPEG, at any zoom. Use when the user wants to test, compare or rank cameras, phones, lenses or zoom steps, add photos to a test, print a chart, or build or publish the test website.
---

# realdetail

`uv run realdetail charts|shoot|measure|setup|site`; the README describes the steps and the folders.

## Taking photos

- Take several photos of each step, so that the median means something: test plans take 5 in
  1 round. For more, use 5 in 2 rounds, or 3 in 2 rounds. This is a guideline. One photo is still measured and shown, marked (?).
- Do not keep only the sharpest photo. Set aside only faulty ones: blurred, wrong zoom, or
  something in the way.
- Prefer a test plan: copy `examples/plan.toml`, and run `shoot` with `--camera` for one
  camera at a time. Each camera of the plan names its profile. Run `realdetail profiles` first: if a
  camera has none, make it with the `camera-profile` skill, and do not write taps into the plan.
- If a profile has an `ask`, or the setup has to be corrected, `shoot` waits for Enter. Then the person
  has to run it in their own terminal: give them the command.
- Start and end every session with the reference camera. If it reports a difference, fix the
  setup. Never delete `reference.json` to get past it; ask the person.
- One step per message, in short plain words. Do not make people wait: take the photos
  first, and process them later.
- Before each camera, take one photo and check it: chart found, sharp, straight, nobody in
  view. Without a test plan, then take five photos for each zoom step if there is time.
- Before the first photo, set the best that the camera has: RAW and HEIF, 10 bits, HDR and
  flash off, no filters. Write it in the plan as `files` and `bits`, so that it is checked.
- `shoot` first takes one photo at the longest zoom and says distance, angle and light. Tell the
  person what to move if it stops. Use `--anyway` only if they agree. Without a test plan, do the
  same by hand: longest zoom first, one photo, `realdetail setup`, and then go wider.
- `shoot` removes its own photos from a phone at the end, after checking the copies. Never
  delete photos in another way, and do not edit `copied-from-phone.jsonl`.
- On a phone with `screen` in the plan, `shoot` guides the person itself, by voice. Do not add your
  own instructions or scripts beside it. Afterwards, look at all photos: the quick check sees only
  the middle sheet.
- After a test, read `setup.md` (`measure` writes it, `setup` alone is quicker), tell the person
  what may have been wrong, and use its table to repeat a test.
- Take RAW, which shows lens and sensor, and HEIF or JPEG, which shows everything the
  camera does. Say so if one is left out.
- Keep distance and light equal. Repeat some steps of an earlier session: if they differ by
  more than a few percent, find out whether setup or processing changed.
- Outdoors, use the board of `outdoor-board-a4.pdf`: all in sun or all in shade, at the same
  distance as indoors, and check that white paper is not clipped. Do not compare its corners
  with those of the wall chart, which are further from the middle.
- Between two real lenses a phone crops or combines photos. Take several zoom steps there,
  as processing can jump from one step to the next.
- A Sony camera is used through `/cdb`, and its safety rules apply.
- A Pixel Shift burst (`cdb shoot --pixel-shift DIR`) becomes one photo with `realdetail merge BURST NAME`. It is
  special: give it a camera folder of its own, with `"merged": 16` in `names.json`, and never mix it with
  ordinary photos. If the command says that the camera moved, tell the person that this costs detail.
- On an Android phone, use `adb` only to operate the camera app, and to list and copy
  photos. Take a screenshot before tapping. Delete nothing else unless the person asks for it.

## Reading results

- Real detail is the most honest number: noise, sharpening and invented detail do not raise
  it. Edge sharpness shows how crisp a photo looks. Give both when they disagree.
- `+` is the most that the pixels can hold. `(?)` is uncertain.
- Say which values are estimated or cropped. Differences of a few percent can be chance.
- Ultra-wide photos on the A4 chart give only real detail, because the squares are small.
- Lux is worked out from the exposure, as the median of the cameras. One camera alone can be wrong by a
  factor of 3: use `--light-from` with an earlier test of several cameras. If `setup` says that a light
  is in no group, ask the person, and write the answer into `light.json`.
- Never compare photos from different light groups. The page has a menu for them. If the person wants
  another group, write its name into `light.json`, such as `"50-150 lux"`.
- Never choose a photo because it is sharper. Angle and distance decide, as in `fair.py`.

## Publishing

- The local report shows whole photos of a home. It is private. Only the output of
  `realdetail site` may be public.
- Look at the site's pictures before publishing, and ask the person each time.
- Never commit photos, reports or sites to this repository.
