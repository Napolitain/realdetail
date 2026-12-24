# Camera Profiles

Reusable, `plan.toml`-compatible camera profiles for `realdetail calibrate`.

- Keep **device serial numbers, personal paths, and private notes out of git**. Match connected cameras by `match_model` / `match_manufacturer` (for Android `adb`) or `how = "sony"` (for `cdb`).
- When a connected camera has no profile here yet, the `calibrate` skill discovers its camera app / zoom step / capabilities and creates `profiles/<camera-id>.toml`.

## Fields

```toml
name = "My Phone"
folder = "my-phone"
series = "photo-mode"
how = "phone"                 # "phone" (adb), "sony" (cdb), or "hand"
match_model = "MyPhone"       # optional substring match on `ro.product.model`
match_manufacturer = "Brand"  # optional substring match on `ro.product.manufacturer`
app = "com.example.camera"    # required for phone: nothing is tapped unless in front
distance = 2210               # mm from lens to chart
paper = "a4"                  # a4, letter, or a3
lux = 80                      # optional target lux
voice = ""                    # optional: "en" or "fr"
files = ["raw", "heif"]       # optional expected formats
bits = 0                      # optional minimum HEIF bit depth
# shutter = [2594, 720]       # optional shutter tap coordinates
# screen = [832, 0, 2752, 1440] # optional live preview rect for guided calibration
# settings = []               # optional cdb settings for Sony cameras
steps = [{ zoom = 85 }]       # calibration runs at the longest zoom

[tolerances]
distance = 0.04               # relative (4%)
sideways = 1.0                # degrees
upright = 1.0                 # degrees
roll = 2.0                    # degrees
lux_ratio = 4.0               # max ratio vs target lux
position_mm = 50.0            # mm beside/above/below disc
```
