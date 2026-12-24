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
uv run realdetail measure FOLDER         # measure photos, write FOLDER/report.html
uv run realdetail site FOLDER site       # the public website, without private data
```

1. Print one of the sharpness charts and hang the five sheets as its first page shows.
2. Put every camera on a tripod straight in front of the middle sheet, all at one distance
   and in the same light. Take two or three photos of each lens or zoom step.
3. Sort them into `FOLDER/camera/series/`, such as `my-phone/heif` and `my-phone/raw`.
4. Run `measure`, with `--distance` in mm if it is not 2210, and `--paper letter` or
   `--paper a3` if you did not print on A4.

`names.json`, `light.json` and `notes.md` in FOLDER are optional; the start of
[cameras.py](src/realdetail/cameras.py) describes them.

**Ready to print: [charts/](charts/).** After changing `chart.py`, write them again with
`uv run realdetail charts charts`.

| Chart | For |
|---|---|
| [sharpness-a4.pdf](charts/sharpness-a4.pdf), [sharpness-letter.pdf](charts/sharpness-letter.pdf) | Most lenses |
| [sharpness-a3.pdf](charts/sharpness-a3.pdf) | Ultra-wide lenses: squares are 41% larger. Needs a wall 2.2 m wide |
| [outdoor-board-a4.pdf](charts/outdoor-board-a4.pdf) | Outdoors, on a board of 148 x 85 cm. The same five A4 sheets, closer together, with the grey steps and three blank sheets |
| [grey-steps-a4.pdf](charts/grey-steps-a4.pdf) | Looking at tones and exposure. The program does not measure it yet |

### Outdoors

The first page of [outdoor-board-a4.pdf](charts/outdoor-board-a4.pdf) gives the place of every sheet. `measure` recognizes
the board from the shape of the chart. For results that compare with those of the wall chart:

- Use the same distance as for the wall chart, and fill `light.json` for the folder.
- Put the whole board in sun or in shade, without a shadow edge or shine on the black.
- Hold it still and flat: wind blurs photos, and a bent board looks like lens distortion.
- Lower the exposure until white paper is not clipped. Start at -1 EV.
- Compare centre values with the wall chart. Its corners are further from the middle.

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
src/realdetail/raw.py        reading RAW files
src/realdetail/sharpness.py  slanted edges
src/realdetail/quality.py    texture, real detail and noise
src/realdetail/faults.py     bending, dark corners, colour fringes
src/realdetail/photos.py     all values of one photo
src/realdetail/cameras.py    groups photos and writes the report
src/realdetail/page.html     the page, one file without other libraries
src/realdetail/site.py       the public website
```
