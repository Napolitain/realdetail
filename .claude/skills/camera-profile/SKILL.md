---
name: camera-profile
description: Explores a camera once, an Android phone through adb or a Sony through cdb, and writes or extends its profile in `profiles/`, so that `realdetail shoot` and `realdetail calibrate` run from a script. Use when a connected camera has no profile, when `realdetail` says so, when a camera app was updated or taps miss, or to add zoom steps, modes, file formats or another camera app to a profile.
---

# camera-profile

You explore, and the script repeats. Afterwards nobody should need you to use this camera.
`profiles/README.md` explains every field.

1. Run `uv run realdetail profiles`. If a profile fits, extend it: read its `[notes]`, keep what still
   holds, and replace only what you found to be different. Otherwise make `profiles/<maker-model>.toml`.
2. Explore as below. Ask the person only for what you cannot see or do.
3. Put the chart in view, and run `uv run realdetail profiles --try NAME`. It takes one photo for each step,
   says which zoom the chart shows, and removes the photos again. Write that zoom into the profile, and
   repeat until it ends without a complaint. With an `ask` in the profile, the person has to run it in
   their own terminal. If the distance was measured with a tape, also write `lenses` from what it says.
4. Write into `[notes]` the date, the version of the camera app or firmware, what you could not find out,
   and where the camera changes its processing. Show the person the profile, and commit it.

## Android phones

Only operate the camera app. Do not change system settings, open other apps, or delete anything.
Screenshots can show private things: keep them in the scratchpad, never in the repository.

- The model: `adb shell getprop ro.product.model`, and `ro.product.manufacturer`. Never write down the
  number that `adb devices` shows.
- The app: ask the person to open the camera, then `adb shell dumpsys window | grep mCurrentFocus`
  gives `package/activity` for `app` and `start`. Try `start` with `adb shell am start -n`; some
  activities cannot be opened from outside. Then leave `start` out, and use `ask`.
- Places to tap: `adb exec-out uiautomator dump /dev/tty` often names buttons and their bounds.
  Otherwise look at `adb exec-out screencap -p > FILE`. Take a screenshot before and after each tap.
- Touches use the upright screen, and `screen` the one held sideways. Compare with `adb shell wm size`.
- `setup` runs each time. A tap that chooses a mode is harmless to repeat. One that switches something on
  and off is not: use `ask` for that.
- Each step must work from any other step, and if the first tap only wakes the app. See the taps of
  `vivo-x200-ultra.toml`.
- Best quality: look for RAW, HEIF and 10 bits, and turn off HDR, flash, timer, filters and watermarks.
  Tell the person what you change. Write what each photo gives into `files` and `bits`.
- Photos have to be in a folder of `/sdcard/DCIM/`. Write it into `saves` if it is not `Camera`.

## Sony cameras

The `cdb` skill and its safety rules apply. In particular, never touch firmware or service functions.

- `cdb devices` gives the model. `cdb info`, `cdb get` and `cdb explain NAME` say what it can do, and
  `cdb set NAME=VALUE --dry-run` tries a value without setting it.
- Put all that matters for a photo into `settings`: mode, shutter, aperture, ISO, and file formats.
  cdb uses them for the photo, and puts the old ones back.
- Dials, switches and the zoom ring need a hand: use `ask` for the camera, or for each step.
- Never copy a `cdb config export` into the profile. It can hold serial numbers and names.

## Other cameras

`how = "hand"`: the person takes the photos. Only name, files, bits and steps are needed.
