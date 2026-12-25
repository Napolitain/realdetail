---
name: update-site
description: Updates a test and its websites from start to end - adds new photos if there are any, recomputes all values, says what is the same, new and changed, and rebuilds the private and public site. Use when the user wants to add photos to the websites, or to recompute, refresh or republish them.
---

# update-site

Only the order of the steps. How photos are chosen, read and published is in the `realdetail` skill.
FOLDER is the test, and BEFORE a new folder outside the repository.

1. **Keep the old values:** copy `all-values.csv`, `report.md`, `setup.md`, `setup.json`, `names.json`
   and `notes.md` from FOLDER to BEFORE.
2. **Add new photos, if any.** Look at all of them, and at their exposure. Try them in a scratch folder with
   `realdetail setup SCRATCH --light-from FOLDER` first: chart in view, straight, right distance, same light.
   Copy the good ones to `FOLDER/camera/series/`, never move them. A later session of a camera is a
   series of its own. Of a burst, take one photo: the longest shutter time, or the middle one if equal.
   Then add the camera to `names.json`, and what is unusual to `notes.md`, which is public.
3. **Recompute:** `uv run realdetail measure FOLDER`, in the background. It measures again only
   what a change of photos, measuring code or libraries can have changed, so "recompute all" needs nothing
   more. If it stops because remembered values are wrong, do not publish: find out why first.
4. **Compare:** `uv run realdetail compare BEFORE FOLDER --only changes`. Explain every change of
   a photo that was there before. If there is no reason for it, stop and find out.
5. **Build:** `uv run realdetail site FOLDER site --address https://realdetail.mxboucher.me`. Open the page and look at the pictures of new cameras:
   only the chart, nobody and nothing of the home.
6. **Private site:** run the person's own script for it, if they have one.
7. **Public site:** show what is new, and ask. Only after a yes: `wrangler deploy`, then load the public page
   and check that the new cameras are there.
8. **Report** three lists: the same (only how many), new, and changed with before and after. Add photos
   that were left out, and why.
