# Camera profiles

What is known about each camera, found out once. `realdetail shoot` and `realdetail calibrate` read it.
The `camera-profile` skill makes new ones, and adds to them.

This folder is public. Never write serial numbers, names, places, private paths or screenshots here.

```toml
# profiles/my-phone.toml
name = "My phone"
series = "photo-mode"                # folder for its photos, such as the mode
how = "phone"                        # phone (adb), sony (cdb) or hand
match_model = "SM-S948"              # part of the model: no other camera is ever used
match_manufacturer = "samsung"
files = ["raw", "heif"]              # what each photo must give, or everything stops
bits = 10                            # least bits for each colour of a HEIF

# Only phones
app = "com.sec.android.app.camera/"  # nothing is tapped unless this app is in front
start = "com.sec.android.app.camera/.Camera"  # opens it
setup = [[1200, 2900]]               # taps for the right mode, once. Repeating them must be harmless
shutter = [720, 2594]                # leave out to use the volume key
screen = [832, 0, 2752, 1440]        # live picture in a screenshot held sideways: left, top, right, bottom
turns = true                         # the screen turns with the phone: all touches use places as in `screen`
saves = "/sdcard/DCIM/Camera"        # where the phone puts its photos

# Only Sony
settings = ["mode=manual", "iso=640"]  # for the photos only; cdb puts the old ones back

# What needs a hand: the program says it, and waits for Enter
ask = ["Turn on RAW in the settings of the camera app."]

# Each real lens, measured once with the chart at a taped distance. Leave out what was not measured
lenses = [{ glass = 6.5, shows = 23.8, digital = 1.0 }]

steps = [
    { zoom = 23, taps = [[2300, 899]] },
    { zoom = 46, taps = [[2300, 700, 2300, 500, 300]] },  # a swipe: from x, y to x, y in milliseconds
    { zoom = 70, ask = "Turn the zoom ring to 70 mm." },
]

[notes]  # anything else worth knowing. The programs do not read it
explored = "2026-12-24, camera app 16.1"
```

- `folder` is the name of the file, unless the profile says another one.
- `zoom` is the 35 mm equivalent that the chart shows, not the number on the button.
- `lenses` makes the distance exact, because files only name rounded 35 mm equivalents, up to 7% off. For each
  real lens, give what one photo at a taped distance showed: `glass` is its true focal length (EXIF FocalLength),
  `shows` the 35 mm equivalent on the chart, and `digital` its EXIF DigitalZoomRatio (0 there means 1).
  `realdetail profiles --try NAME` says all three. One photo for each lens is enough, best at the longest zoom:
  at others only the change of the digital zoom counts, from whichever lens the phone counts it. What phones
  write there can be 4% off, so more photos of one lens at other digital zooms make it more exact.
- The taps of a step must work from any other step.
- `screen` turns on the guided calibration and the fast capture.
- A plan can replace any value, and `zooms = [225, 35]` in a plan takes only some steps.
- Several profiles can fit one phone, such as one for each camera app. Then choose with `--profile`.
- Distance, paper and light belong to a session, not to a camera.
