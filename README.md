# realdetail

Lab-style camera tests at home. Print a chart, photograph it with any camera or phone, and
see how much of the detail in the photos was really there.

Sharpening, noise reduction and invented detail make a photo look sharper than it is.
Because the chart is known down to every dot, realdetail can tell true detail from the rest.
This is a personal project: it is public to read and use, without promises.

## What it measures

- **Real detail**: the finest detail where at least half of what the photo shows was
  printed (coherence with a known target). Sharpening does not raise it, noise lowers it.
- **Edge sharpness**: MTF50, MTF50P and MTF10 of slanted edges, as in ISO 12233.
- Texture, halos, false colours, grain, blotches, distortion, dark corners, colour fringes,
  and differences between corners, sides and directions.

Sharpness is in LW/PH, line widths per picture height, so cameras of any size compare.

## Use

Needs [uv](https://docs.astral.sh/uv/).

```sh
uv sync
uv run realdetail charts charts          # PDF files to print
uv run realdetail profiles               # known cameras, and which one is connected
uv run realdetail calibrate              # put the connected camera in the right place
uv run realdetail shoot plan.toml        # take and check the photos of a test plan
uv run realdetail measure FOLDER         # measure photos, write FOLDER/report.html and setup.md
uv run realdetail merge BURST NAME       # one photo from a Pixel Shift burst: NAME.dng and NAME.jpg
uv run realdetail setup FOLDER           # only setup.md: light, distance, angles and doubts
uv run realdetail site FOLDER site       # the public website, without private data
uv run realdetail compare OLD NEW --only changes   # what is new or different since an earlier copy
```

1. Print one of the sharpness charts and hang the five sheets as its first page shows.
2. Put every camera on a tripod straight in front of the middle sheet, all at one distance
   and in the same light. Take two or three photos of each lens or zoom step.
3. Sort them into `FOLDER/camera/series/`, such as `my-phone/heif` and `my-phone/raw`.
4. Run `measure`, with `--distance` in mm if it is not 2210, and `--paper letter` or
   `--paper a3` if you did not print on A4.

`names.json`, `light.json` and `notes.md` in FOLDER are optional; the start of
[cameras.py](src/realdetail/cameras.py) describes them.

**Ready to print: [charts/](charts/).** Prefer A4, which is the easiest to reproduce; the
others are alternatives. After changing `chart.py`, write them again with
`uv run realdetail charts charts`.

| Chart | For |
|---|---|
| [sharpness-a4.pdf](charts/sharpness-a4.pdf), [sharpness-letter.pdf](charts/sharpness-letter.pdf) | Most lenses |
| [sharpness-a3.pdf](charts/sharpness-a3.pdf) | Ultra-wide lenses: squares are 41% larger. Needs a wall 2.2 m wide |
| [outdoor-board-a4.pdf](charts/outdoor-board-a4.pdf) | Outdoors, on a board of 148 x 85 cm. The same five A4 sheets, closer together, with the grey steps and three blank sheets |
| [sharpness-a4-v2.pdf](charts/sharpness-a4-v2.pdf), [outdoor-board-a4-v2.pdf](charts/outdoor-board-a4-v2.pdf) | Chart 2: the same, with a sixth sheet for [fine letters and soft dots](#chart-2) |
| [grey-steps-a4.pdf](charts/grey-steps-a4.pdf) | Looking at tones and exposure. The program does not measure it yet |

### Chart 2

Chart 2 is chart 1 with a sixth sheet, FINE DETAIL, right below the middle one. If chart 1 hangs already, print
and add only page 7. On the outdoor board it takes the place of the lowest blank sheet. The five other sheets are
the same, so photos of both charts can be compared, and one folder may hold both. `measure` finds the sixth
sheet by itself; without it, these values are left out:

| Value | What it says |
|---|---|
| Letters readable up to | Strokes of the smallest letters that can be told apart, in LW/PH. The letters are in random order, so they cannot be guessed as words can |
| Real detail at 30% and at 10% contrast | As real detail, but for grey dots on grey |
| Kept at 30% and at 10% contrast | Contrast of these dots in % of that of the black dots beside them. In made-up photos, a plain lens and sensor kept 91 to 103%, and software that smooths faint detail about 30% at 10% contrast |

The photo has to show the sheet: at 2210 mm, zooms up to about 80 mm show all of it, and longer ones do not.
Print page 7 at the best quality. Printers make greys from tiny dots, which a very sharp photo can show and which
then count as detail that is not real. No printed sheet has been photographed yet, so treat these values as a trial.

### Outdoors

The first page of [outdoor-board-a4.pdf](charts/outdoor-board-a4.pdf) gives the place of every sheet,
measured to its edge and to its middle. `measure` recognizes the board from the shape of the
chart. For results that compare with those of the wall chart:

- Use the same distance as for the wall chart, and fill `light.json` for the folder.
- Put the whole board in sun or in shade, without a shadow edge or shine on the black.
- Hold it still and flat: wind blurs photos, and a bent board looks like lens distortion.
- Lower the exposure until white paper is not clipped. Start at -1 EV.
- Compare centre values with the wall chart. Its corners are further from the middle.

## Reproducible results

Phones choose their own processing, so one photo proves little. A test plan, described in
[examples/plan.toml](examples/plan.toml), makes sessions comparable:

- A reference camera with fixed settings is checked first: light within 5%, distance within
  1%, tilt within 1 degree and real detail within 3% of the first session. Otherwise nothing
  starts. Run it again at the end to notice light that drifted.
- Each photo is checked at once: chart found, right zoom, not blurred, nothing new in the
  view. A bad one is set aside and taken again.
- All steps are photographed, and then all of them again. The report shows the lowest and
  highest real detail, and calls a step unstable if the rounds differ by over 5%.
- A plan can be stopped at any time. Starting it again takes only what is missing.

**Before: the best settings.** `files` and `bits` in the plan say what each photo must give. If a
camera saves something else, uses its flash, or saves HDR photos, the plan stops at the first one.
Use RAW and HEIF together if the camera can, with 10 bits if it has them, and:

- Highest quality and lossless RAW. HLG and other HDR photos off: their contrast is not comparable.
- Flash, timer, filters, beauty and watermarks off. Keep other processing as it comes, since the
  finished photo is there to show it.

**Profiles: each camera is explored once.** [profiles/](profiles/) holds what is known about a camera:
its app, where to tap for each zoom, its settings and file formats. `shoot` and `calibrate` both read
it, so a plan only names it: `profile = "vivo-x200-ultra"`. If a camera has none, the `camera-profile`
skill lets an AI agent explore it through adb or cdb, write the profile, and try it out with
`realdetail profiles --try NAME`. What the camera cannot do by itself, such as turning a zoom ring, is
an `ask` in the profile: the program says it and waits for Enter. A profile that names a model is
only ever used with that model.

**`realdetail calibrate`** is the first part of `shoot` alone, with the same loop and limits: it guides
until the camera stands right, shows a table, and removes its photos. `--ref SESSION` takes distance
and light from an earlier session. `--path PHOTO` checks photos that exist. It ends with 0 only if
the camera stands right, and an unknown angle or place does not pass.

**How the distance is known.** It follows from the size of the chart in the photo and the focal length.
The 35 mm equivalent in a file is rounded and nominal: 34 mm for 35.7 made 221 cm look like 210. So a
profile can hold `lenses`, measured once at a taped distance, and the digital zoom in the file gives the
rest. This is right within about 1% at a digital zoom that was measured and 4% at others, as long as the
printed chart has the same size. With `--path`, name the `--profile` to use them, and the `--zoom` of the
photos if it is not the longest.

Without measured lenses, the distance is only known within 5% and half a mm of the focal length. The
program does not ask to move the tripod for a difference that this can explain, and says that the distance
is not certain. If the chart shows another zoom than the plan, and the file does not explain it, the
distance is unknown.

**First: one photo to check the setup.** At the longest zoom, the harness takes one photo, says
the distance, angle and light, and deletes it again on the camera and here. It stops if the camera
is over 5 cm beside, above or below the disc, even if it is parallel to the wall (and says how
many cm to move), points over 1 degree beside the disc (and says how to turn it), is rolled by
over 2 degrees, over 8% too near or far (a little more for a rough focal length under 17 mm), at the
wrong zoom, or if the light is 4 times more or less than `lux` in the plan. In a terminal it waits for Enter and checks again, until all is right.
`--anyway` goes on. Later sessions are also compared with the first
check, which is far more exact: 1% in distance, 1 degree, and 15% in light. At a long zoom only
the middle sheet is in view, so the angle is usually right within 1 degree, but one phone lens was
2 off. With all five sheets it is steadier. For cameras used by hand it takes the first photo that
you copied, and deletes nothing.

Every round then goes from the longest zoom to the widest, whatever the order in the plan.

**On a phone, with `screen` in the plan,** it goes further, in three parts:

1. *Calibration.* At the longest zoom it takes real photos, and says (aloud on a Mac, with `voice`)
   the angle, distance and light, and what to move. It zooms out if the disc is not in view, and in
   again once it is. These photos are deleted again.
2. *Check.* The one photo described above.
3. *Capture.* All photos in one go: it focuses on the disc once for each zoom, and copies and checks
   only afterwards. Bad photos are taken again. There are 1.5 seconds between two photos. If the
   phone skipped its processing even so (a file under half the usual size), those are taken again, each
   once the one before is saved. 50 photos at 10 zooms take about 3 minutes at most, without copying.

The quick check looks only around the middle sheet, so that moving shadows do not spoil a photo. It
does not notice a person in front of a corner sheet: look at the photos before you use the corners.

**After: nothing left on the camera.** A Sony saves these photos only on the computer. From a
phone, the photos of the test are removed once the whole plan is done. A photo goes only if all of
this holds, and otherwise stays, with the reason:

- It appeared after this program pressed the shutter, on the phone with this serial number, and
  was written down at once with a shot number. The numbers have no gaps, and each shot has one
  file of each kind.
- Its time on the phone, and the time written in the photo with its time zone, are within that shot.
- Its size and time have not changed since, and SHA-256 is the same on the phone and here, both
  read again just before.
- After each one, all other photos are still there. If not, everything stops.

`keep = true` in the plan leaves the photos where they are.

**Later: what was the setup?** `setup.md` works it out from the photos alone, also for old tests:
lux, distance, where each camera stood and how it was turned, its exposure and file formats, a
table to repeat it, and what may have been wrong. It also says how far to trust each value.

**Sessions.** `setup.md` also lists the sessions: what a camera took from being put in place until it
was moved, or until the light changed. A move shows as a roll of over 0.25 degrees, a turn of over
0.7 degrees, or another distance by over 1% (3% with a zoom ring). Each lens is only compared with
itself.

**Light groups.** Photos taken at 5 to 10, 50 to 150, and 1,000 to 100,000 lux are different tests,
and are never compared. The page shows one group at a time, chosen with the buttons beside the zoom slider:
Dim, Indoors or Daylight. The buttons below them show or hide single cameras on the whole page. No light
meter is needed: the group comes from the median of the cameras in the same light, each counting once. For a
light between groups, a lux in `light.json` decides, and without one it stays a group of its own. To
choose the group yourself, write its name there: `{"": "50-150 lux", "my-phone/heif-night": "5-10 lux"}`.

**Fair photos.** Which photos count depends on where the camera stood, never on how sharp they are. Of
each series and zoom, only those with the best angle and distance count (within about 1 degree, or 3%
of the distance, of the best), and their median is shown. If another series shows the same lens and
zoom from a better place, the worse one is only in the table of all values. A badly placed photo is
used if a camera has no other, and the page says so when it is over 3 degrees or 8% off.

Where a camera has several such photos of one zoom, the page shows one with a shutter time of 1/20 s or
shorter if there is one, and of those the middle one in real detail. A menu shows the sharpest or the softest one instead, to see how
much that matters.

One camera alone can be wrong by a factor of 3, but always in the same way. For a test with only one
or two cameras, give an earlier test with at least three, taken in one light:
`--light-from EARLIER_FOLDER`. It needs a `setup.json`, which `realdetail setup` writes.

Keep the printed sheets, mark the place of the tripod, use the same lamps, and block
daylight. Do not put a step right where a phone changes its processing, such as 1.5x on the
Samsung S26 Ultra: test on both sides of it.

## The same wall, not the same zoom number

What a camera calls 300 mm can show 12% more wall than 300 mm on another one. So the number is only a name.
How much wall a photo shows is measured on the chart, and every comparison counts lines over exactly the
same mm of wall: on the page, in `realdetail compare`, and between the photos of one row. All pictures of
the page are cut to the same piece. A photo that shows over 2% less wall than chosen gets no score there.

The scale is measured twice: from the two squares of the middle sheet, and from its dots, at about 35
places. A photo where the two differ by over 1% has no score. `all-values.csv` and `report.md` give the
values of each photo over its own height, with that height in mm.

LW/PH counts lines from top to bottom, so a 4:3 photo has 12.5% more of them than a 3:2 one with the same lens
and the same width. So every photo counts as 3:2: a taller one without its top and bottom, which changes no
line on any mm of wall. A zoom means what it means on a phone, whose 35 mm equivalent goes by the diagonal of
its 4:3 photo: 35 mm is the height of such a photo after that cut, 1457 mm from 2210 mm away. So most
real lenses of phones stand within 3% of their names, and all within about 6%. Until 2027-01-01, the height of a
full-frame photo was used, which is 4% more at the same number, and most phone lenses stood 8 to 12% too low.

## Pixel Shift

A Sony with Pixel Shift Multi Shoot takes 16 photos and moves its sensor by half a pixel or a whole one between
them. `realdetail merge` puts them together into one photo with four times the pixels, where every value is light
that was measured. It works out how far the camera itself moved, and corrects that, or refuses if the photos do not
fit together. BURST holds the 16 ARW files. NAME.dng is the light itself, and NAME.jpg the same with the usual
contrast, without sharpening. So far it was used with the Sony A7R V only.

Such a photo is special: it needs a tripod and a scene that stands still. Put it into a folder of its own, such as
`my-camera-pixel-shift/raw`, with `"merged": 16` in `names.json`. It then is a camera of its own on the page, with
striped bars and the number of photos behind it. It counts in no median of the ordinary photos, nor for the
headline, the light or the distance. The page can put it beside the ordinary photos of the same camera.

## Ink

Ink spreads, so everything black is a little larger on paper than in the drawing. At long zooms cameras see
that. Photos are therefore compared with the drawing plus 0.03 mm of ink with slightly rounded corners
(`ink.py`), as measured on close-ups of two sheets from one printer. Another printer can differ, which
changes scores above about 4 lines per mm of paper, but it does so for every camera alike.

## Limits of pixels and lens

Next to real detail, the page and `all-values.csv` give three limits. *Pixels in the file*: a photo cannot hold
more lines than it has rows of pixels. *Sensor pixels used*: with digital zoom, a phone uses a part of its sensor
and enlarges it, so fewer rows count than the file has. They are worked out for the `lenses` in `names.json`, from
the largest photo at the zoom of the lens itself; `megapixels` there gives the sensor if no photo has them all.
A phone that combines several photos can pass this limit. No sensor of colour pixels reaches its rows fully: each
pixel sees one colour, and in many phones 4 or 16 neighbours share it. *Perfect lens*: even one without faults blurs, because light bends at its
aperture. That limit is where 10% of the contrast is left in green light, from the focal length, the
aperture and what the photo shows. Contrast fades slowly, so it is no sharp border. In the zoom chart,
point at the line of a camera to see them.

## Remembered values

Measuring a large test takes many minutes, so `measure` keeps the values of each photo in `.measured`
beside it. They are used again only if the photo is the same in every byte, and so are the measuring code
and the versions of Python and the libraries. Which code counts is read from the imports, not from a list
that somebody has to keep. About 1 in 100 remembered values is measured again in each run, and if one
differs, everything stops. Deleting `.measured` is safe: it holds nothing else.

## Limits

- Print quality counts: use a laser printer or the best setting.
- Finished photos (JPEG, HEIF) have unknown contrast curves, so their edge sharpness is less
  exact than that of RAW files.
- The chart is black and white, flat and still. It does not test colours, moving subjects,
  or how software treats faces and text.

## Privacy

`measure` writes everything next to the photos and sends nothing anywhere. `site` copies
only named values, cuts pictures to the chart, saves them again without any information about
place, date or device, and stops if it finds a file name, a folder or an address.

What was decided and why is in [docs/decision.md](docs/decision.md).

## Website

The public site, <https://realdetail.mxboucher.me>, is a Cloudflare Worker that only serves files. The earlier
address, <https://realdetail.triomphant.dev>, shows the same. It is published by hand, so that its
pictures are looked at first and never pass through this repository:

```sh
uv run realdetail site FOLDER site --address https://realdetail.mxboucher.me   # build and check it
wrangler deploy                          # publish it, only after looking at it
```

## With cdb

[cdb](https://github.com/Napolitain/cdb), a submodule in `cdb/`, controls Sony cameras over
USB. Only taking photos with such a camera needs it: `git submodule update --init`. Its
Claude Code skill is linked here as `/cdb`, next to this project's own `/realdetail`.

## Development

Made from `template-python`. See [AGENTS.md](AGENTS.md) for the working, safety,
verification and commit policies.

```sh
prek install                         # install pre-commit + pre-push hooks
uv run pytest                        # tests on made-up photos, no camera needed
prek run -a                          # pre-commit hooks
prek run -a --hook-stage pre-push    # pre-push hooks
```

```
src/realdetail/chart.py      the chart: drawing it, and finding it in a photo
src/realdetail/shapes.py     types of the data that modules share
src/realdetail/raw.py        reading RAW files
src/realdetail/sharpness.py  slanted edges
src/realdetail/quality.py    texture, real detail and noise
src/realdetail/faults.py     bending, dark corners, colour fringes
src/realdetail/photos.py     all values of one photo
src/realdetail/merge.py      one photo from a Pixel Shift burst
src/realdetail/session.py    test plans: taking and checking photos
src/realdetail/settings.py   whether a camera saves what the plan asks for
src/realdetail/teardown.py   removing safely copied photos from a phone
src/realdetail/check.py      the check of the setup before a series
src/realdetail/sheet.py      where a camera stood, from the chart
src/realdetail/stance.py     how one photo was taken: position, angle, light
src/realdetail/light.py      lux from exposure, and groups of similar light
src/realdetail/limits.py     the most detail that pixels and a perfect lens would allow
src/realdetail/drawing.py    the original drawing for the page
src/realdetail/fair.py       which photos count, by angle and distance
src/realdetail/sessions.py   when a camera was moved
src/realdetail/conditions.py the setup of a whole test, and what may have been wrong
src/realdetail/remember.py   keeps measured values, until anything that decides them changes
src/realdetail/changes.py    what differs between two measurements of one test
src/realdetail/cameras.py    groups photos and writes the report
src/realdetail/page.html     the page, one file without other libraries
src/realdetail/site.py       the public website
```
