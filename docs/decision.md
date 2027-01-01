# Decisions

What was decided for this project, why, and how sure it is. Newest first in each table. When a
decision changes, move the old one to [Replaced](#replaced) instead of deleting it.

Confidence tells how likely a decision is to stay:

- **High**: a firm rule, or chosen clearly. Ask before changing it.
- **Medium**: chosen, with no strong reason against changing it later.
- **Low**: good for now, and expected to be looked at again.

Words in quotes are the owner's. Other confidence levels are read from how the decision was made,
and are the owner's to correct.

## Tests

| Date | What | Why | Confidence |
|---|---|---|---|
| 2027-01-01 | Count every photo as 3:2, a taller one without its top and bottom, and let a zoom mean the 35 mm equivalent of a phone, by the diagonal of its 4:3 photo. All are still counted over the same mm of wall. | At 35 and 85 mm, the vivo did not show its most detail, although these are its real lenses: "that makes no sense". The height of a full-frame photo was used, so phone lenses stood 8 to 10% too low and were cropped at their own zoom. "If we crop format centered on vivo, to 3:2, then 35mm would not be zoomed on vivo since middle is same to sony." | "I think my fix is good and that is good settlement" |
| 2026-12-30 | Keep using the median of the camera estimates to group tests by light. Each camera counts once. | In one lab test, the photos gave about 99 lux and a €20 light meter read 90 lux. Both fall in the 50 to 150 lux indoor group. The 80 lux in `light.json` was an earlier estimate entered by hand. | "i think our method to estimate lux from median of photos is fine." |
| 2026-12-25 | The number of pixels in a photo is called "Pixels in the file", not the limit of the sensor. A limit of its own counts the sensor pixels that were really used, which shrinks with digital zoom. | "Is real pixel max correct?" Bayer, and 4 or 16 pixels of one colour, hold less than their number says, and digital zoom only enlarges the file. | "yes i think so" |
| 2026-12-25 | Chart 2 adds a sixth sheet with fine letters and dots of low contrast, on A4 and for the board. The five sheets of chart 1 stay as they are, and the new sheet is measured only if it is found. | Letters show invented detail to anyone, and phones smooth low contrast most. "Algorithm should work same with previous and integrate new if detected." | Medium |
| 2026-12-25 | Scores are always counted over exactly the same mm of wall, measured on the chart, never at the same zoom number. The scale of every photo is measured in two ways, by the squares and by the dots, and a photo where they differ by over 1% has no score. | "Scores must always be at exact same mm, with verification it is really same." The names were up to 9% off, which put a compact camera ahead at 300 mm. | High: "must ensure this is always true" |
| 2026-12-25 | Compare photos with the drawing as it looks on paper: with ink that spreads 0.03 mm. It was measured on close-ups from a real camera, never on phone photos. | Without the ink, long zooms seemed to show less than they do. Phones "invent stuff", so they cannot be the reference. | "Yes i think its good idea" |
| 2026-12-25 | Show the original drawing beside the photos wherever photos are compared, also with two cameras. | To judge by eye which camera is closest to the print, to spot invented detail, and to show what the score is measured against. | High |
| 2026-12-25 | The corners show only photos close to the chosen zoom, and say so if there are none. | A 35 mm photo at every zoom "seems broken". | High |
| 2026-12-25 | Compare photos with the exact drawing that was printed, never with a smaller copy. | "The absolute most accurate drawing data": comparing with a downsampled one "is not a good idea". | High |
| 2026-12-24 | Of a burst on the Panasonic TZ7, use one photo: the one with the longest shutter time. | In a burst, the camera may have "cheated". Its photos are nearly duplicates. | Not stated |
| 2026-12-24 | A menu on the page changes which of several photos is shown: the fairest (as below, the default), the sharpest or the softest. | "It is still good we can change policy." | Not stated |
| 2026-12-24 | If a camera has several photos of one zoom, the page shows the one with the better setup: angle, tilt and distance first, then a shutter time that is not too slow, then the median in real detail. | "More neutral config". It does not have to be the sharpest, and does not have to avoid it either. | "Usually good" |
| 2026-12-24 | On a phone: calibrate at the longest zoom with real photos, then check, then take all photos in one go. | The live picture gave wrong distances, and copying after each photo took far too long. | High |
| 2026-12-24 | Always focus on the disc in the middle. | It helps the focus. | High |
| 2026-12-24 | 5 photos in 1 round by default. 5 in 2 rounds, or 3 in 2, are the alternatives. | Reason not given; speed matters. | High |
| 2026-12-24 | 1.5 s between photos, and if the phone skips its processing, wait until each is saved. Only the file size tells that it did. At most 3 minutes for 50 photos. | Photos taken as a burst are worse, but it must not be too slow either. | Not stated |
| 2026-12-24 | Remove the photos of a test from the phone after comparing the copies. | They are only needed on the computer. | High |
| 2026-12-24 | Show the median of the photos with the best angle, distance and setup. Use a bad one only if there is no other. | It is more fair and neutral: a sharper photo from a high angle, or from nearer, "can be big cheating". | Not stated |
| 2026-12-24 | The group of light can be chosen on the page, and set by hand. | Each group shows different results. | "I think" |
| 2026-12-24 | Never compare tests in different light: 5 to 10, 50 to 150, and 1,000 to 100,000 lux are groups of their own. | "Those are different scenarios." | Not stated |
| 2026-12-24 | The median lux of a session decides its group, not a typed value. | There was no light meter at the time. | Not stated |
| 2026-12-24 | Identify sessions: from when a device is put in place. | Within one, angle and distance should hardly change, except a little on a Sony, whose zoom is turned by hand. | Not stated |
| 2026-12-24 | The check stops if the camera stands beside, above or below the disc, even if it is parallel to the wall. | It should be parallel to the chart and right in front of its disc. | Not stated |
| 2026-12-24 | Before each series, take one temporary photo for calibration, announce distance, angle, tilt, and light, and delete it. | To know whether they are right before shooting. | High |
| 2026-12-24 | Always go from the longest zoom to the widest, on all devices, and check the setup at the longest. | It is easiest there to estimate angle, distance and the rest. | Medium to high: "i think always" |
| 2026-12-24 | Use the best settings each camera has: HEIF if possible, 10 bits, and RAW. The plan checks it. | Reason not given. | High: "must ensure" |
| 2026-12-24 | After a test, remove its photos from the phone, but only those known to be on the computer: same hash, fitting time and time zone, and shot number. | Reason not given. | High: "must remove" |
| 2026-12-24 | Test photos from a Sony are saved only on the computer. cdb still saves on both by default. | Shooting is usually critical, but lab tests can be repeated. | High |
| 2026-12-24 | Work out light, distance, angle and more from the photos after each test. | To know how to repeat an earlier test, and what may have been wrong with it. | High: "ensure" |
| 2026-12-24 | Guideline: take several photos of each step, and use the median. One photo is fine if there are no more. | Reason not given. Keeping only the better photo would favour lucky ones. | Medium: "ideally" |
| 2026-12-24 | Keep the shutter time and let ISO rise at smaller apertures. No test with a fixed ISO. | The lab controls light, distance and scene, but results must not hold only in the lab: outside and without a tripod, a camera should perform reasonably similarly. An f/2.8 lens captures more light, which allows a shorter shutter time or a lower ISO, so it is not necessarily worse than f/5.6. | Medium to high |
| 2026-12-24 | A rough estimate of the light is enough, such as 80 lux for anything from 50 to 125. | 5, 100 and 1,000 lux are different tests. 50 and 125 are nearly the same one. | High |
| 2026-12-24 | Take photos from a test plan file: checked at once, repeated if bad, and resumable. | Results have to be reproducible. The same phone gave different values in two sessions. | Medium: not used with a real camera yet |
| 2026-12-24 | Prefer the A4 chart. US Letter, A3 and grey steps are alternatives. | A4 is the easiest to reproduce. | Medium |
| 2026-12-24 | We must focus before each photo. This step should be fast. | If focusing has a mistake, multiple shots with focus each time will help find the median best. | High |
| 2026-12-24 | Calibration must always be done, and done again, until it fits the requirement. The loop is, calibration -> control (loop until OK), then shoot | Starting calibration must always finish, fairly fast to a good point. | Medium |
| 2026-12-24 | Whenever we see a new phone, new camera, requiring new automation in harness, we may save the complete automated script then. Ideally, AI agent should discover the automation and then write a script fully aligned with the phone controls and allow hyper accurate reproduction | User must be able eventually to just run a script to capture | High |
| 2026-12-24 | Camera profiles are in `profiles/`, in git, and both `calibrate` and `shoot` use them. They hold no serial numbers. | A camera should be explored once, and then everything runs from a script. | Not stated |
| 2026-12-24 | If a camera has no profile, an AI agent explores it, a phone through adb and a Sony through cdb, and writes one. More can be added later, or explored again. | Camera apps differ from phone to phone, and Sony cameras are quite custom. | Not stated |
| 2026-12-24 | A step that needs a hand is part of the script, which waits for Enter. | Everything else should be automatic. | Not stated |
| 2026-12-24 | `calibrate` uses the loop of `shoot`, and always deletes its photos. | It had a loop of its own, which left photos on the phone and let wrong ones pass. | Not stated |

## Website

| Date | What | Why | Confidence |
|---|---|---|---|
| 2026-12-25 | A merged Pixel Shift photo is a camera of its own, marked as special. It never counts in a median, and can be compared side by side with the ordinary photos of the same camera and with all others. | It is made of 16 photos: "it doesnt count in median because its special". | High: "make sure" |
| 2026-12-25 | The bar at the top has a button for each camera, which shows or hides it on the whole page. | "So that we can compare just the one we want if needed, or keep all." | High: asked for |
| 2026-12-25 | The bar at the top has a button for each scenario of light (dim, indoors, daylight) beside the zoom slider. | "So we compare per scenario." There will be 2 to 3 of them. | High: "must allow" |
| 2026-12-24 | Show the most real detail that the pixels and a perfect lens would allow, only for the camera under the pointer in the zoom chart, and in the table. | Reason not given. | "Sounds good" |
| 2026-12-24 | The public site holds no people, places (GPS) or other personal data. Its pictures show only the chart. | Privacy. | High: "absolutely" |
| 2026-12-24 | A private version, on our own network, keeps everything, with people and places. | It is only for us, and more data is useful. | High |
| 2026-12-24 | One line for each camera, with menus for its lens and its aperture. | More lenses will come, and f/2.8 and f/5.6 should be easy to compare. | High |
| 2026-12-25 | The main public address is `realdetail.mxboucher.me`. `realdetail.triomphant.dev` keeps working and shows the same, with the new one named as the main one. This replaces the decision below. | To show off projects: `mxboucher.me` should become the main portfolio page, with links. | "Yes I think" |
| 2026-12-25 | The public address is `realdetail.triomphant.dev`. The `workers.dev` address keeps working. | Suggested as a neutral address for a project, and accepted. | Medium |
| 2026-12-24 | Host it as a Cloudflare Worker that only serves files. | It works the same way as another site of ours, and Cloudflare recommends it for new sites. | High |
| 2026-12-24 | Made mainly for ourselves: public to read, with short notes and no promises. | Reason not given. | Medium |
| 2026-12-23 | Show many charts, and add data and metrics over time. | "Charts and graphs are great." | High |

## Project

| Date | What | Why | Confidence |
|---|---|---|---|
| 2026-12-24 | Work on the main branch, and push often. | Finished work was missing on GitHub. | High |
| 2026-12-24 | Keep the printable PDF charts in the repository. | They were missing on GitHub, where they are looked for. | High |
| 2026-12-24 | Keep analysis here and camera control in [cdb](https://github.com/Napolitain/cdb), used as a submodule. | The analysis is a project of its own. | High |
| 2026-12-24 | realdetail depends on cdb, never the other way round. | Two repositories that need each other are confusing. | High |
| 2026-12-24 | cdb keeps its own health and sharpness checks, even if some code is there twice. A test here compares both copies. | A bug fixed in one copy would stay in the other. Why cdb keeps them: not given. | Medium |
| 2026-12-23 | Never change camera firmware, or do anything that could break a camera. | It may break the camera for good. | High: "strictly forbidden" |
| 2026-12-24 | Measure again only if the algorithm or the photo changed. The code that counts is found from the imports, and some remembered values are checked in each run. | "Caching is always good and extremely risky!" | Not stated |
| 2026-12-24 | Updating the websites is a thin skill, `update-site`. Its code is in the repository. | Reason not given. | Medium: "i kind of agree" |

## Replaced

| Date | What | Replaced by | Why |
|---|---|---|---|
| 2026-12-24 | 0.7 s between photos, then 1.5 s and 3 s if the phone skips its processing. | 1.5 s, then waiting until each is saved, the same day | To avoid burst mode without being too slow. |
| 2026-12-24 | Host the site on Cloudflare Pages. | A Cloudflare Worker, the same day | Workers get the new features, and one was already in use. |
| 2026-12-23 | Replace a photo only if the new one is better, and take few photos. | Several photos and their median, on 2026-12-24 | See the new decision. |
