"""Turns measurements into things to do, and compares them with earlier checks."""

import chart
import extras

REPEAT = "Repeat this step. One bad result is not proof."
SERVICE = "Keep the photos and this report, and contact the shop or Sony service."


def dust(item):
    count, darkest = item["numbers"]["value"], item["numbers"].get("darkest", 0)
    if count == 0:
        return "No cleaning needed."
    if count <= 5 and darkest < 4:
        return "No need to clean yet. The spots may show in plain skies at f/11 to f/22."
    return (
        "Clean the sensor: 1) use Cleaning Mode in the camera's menu, 2) use a hand blower with the "
        "mount facing down, never touching the sensor, 3) run the dust check again. "
        "Spots that stay need a wet cleaning, best done by a professional."
    )


def corners(item):
    return (
        "Within the return period: exchange the lens. Otherwise ask Sony service to check its alignment, "
        "and show them these photos. Until then, f/5.6 to f/8 hides most of it."
    )


ADVICE = {
    "Dust on the sensor": dust,
    "Corners at": corners,
    "Sharpness at": "Wipe the front glass, remove any filter, check that the prints are crisp, then repeat. If it "
    "stays, try another lens: if that one is sharp, have this lens checked.",
    "Wide open at": "Many lenses are softer wide open. If it is a new lens and photos disappoint you, compare with "
    "another copy. Otherwise use a slightly smaller aperture for fine detail.",
    "All corners at": "Common at wide zooms and close distances. Use f/8 when corners matter. If it is much worse "
    "than at your other zooms, have the lens checked.",
    "Autofocus at": "Repeat in brighter light. If it stays, clean the lens contacts with a dry cloth, and check for "
    "a lens or camera update from Sony. Then ask Sony service.",
    "Colour fringes at": "Turn on Chromatic Aberration Compensation (Auto) or correct it when editing. If only "
    "one corner is bad, treat it like a soft corner.",
    "Stuck bright pixels": "Run Pixel Mapping in the camera's menu with the lens cap on, then repeat. "
    "If many stay, contact Sony service.",
    "Dead dark pixels": "Run Pixel Mapping in the camera's menu, then repeat. If many stay, contact Sony service.",
    "Light leaks and glow": "Repeat in a dark room. If it goes away, light is getting in: check the lens mount and "
    f"the cap. If it stays, it is the sensor. {SERVICE}",
    "Lines and bands": SERVICE,
    "Even corners": "Remove any filter or lens hood and check that the hood is not twisted, then repeat.",
    "Aperture and shutter agree": f"Repeat in steady daylight. If it stays: {SERVICE}",
    "Fast shutter speed": f"Repeat in daylight with all lamps off. If it stays: {SERVICE}",
    "Both cards are written": "Check that both cards are in and unlocked, and that recording is set to both.",
    "Front dial": "Turn it again. If nothing changes, check that it is not reassigned or locked in the menu.",
    "Rear dial": "Turn it again. If nothing changes, check that it is not reassigned or locked in the menu.",
}


PHONE = {
    "Sharpness at": "Wipe the lens, take the phone out of its case, check that the prints are crisp, then repeat. "
    "If it stays, the lens or the phone's software is the limit.",
    "Corners at": "Wipe the lens and check that the sheet in that corner is flat and evenly lit. If it stays within "
    "the return period, exchange the phone.",
    "All corners at": "Common on phones, above all on the widest lens. Keep what matters away from the corners.",
    "Autofocus at": "Repeat in brighter light, and lock the focus on the middle sheet.",
    "Colour fringes at": "The phone corrects this in its JPEG photos. Correct it when editing RAW files.",
    "Sharpened RAW at": "The sharpness above is flattered. Turn off Super RAW and use plain RAW in Pro mode. "
    "If it stays, compare only with this phone.",
}


def action(item):
    """What to do about a result; empty if nothing."""
    advice = PHONE if item.get("phone") else ADVICE
    found = next((text for start, text in advice.items() if item["title"].startswith(start)), None)
    if item["status"] == "unknown":
        return f"Fix the setup and repeat: {item['text']}."
    if item["title"] == "Dust on the sensor":
        return dust(item) if item["status"] != "ok" else ""
    if item["status"] == "ok":
        return ""
    if not item.get("confirmed") and item["sure"] != "seen by you":
        return REPEAT
    return found(item) if callable(found) else found or SERVICE


def confirm(results, earlier):
    """Marks findings that also appeared when the same step ran before."""
    before = {item["title"] for item in earlier if item["status"] in ("look", "problem")}
    for item in results:
        if item["status"] in ("look", "problem") and item["title"] in before:
            item["confirmed"] = True
            item["sure"] = "sure, seen twice"
    return results


def changed(item, old):
    """Describes a clear change since an earlier check, or returns nothing."""
    now, then = item["numbers"].get("value"), (old or {}).get("numbers", {}).get("value")
    if now is None or then is None:
        return ""
    if item["title"].startswith("Dynamic range"):
        return f"{now - then:+.1f} stops since last time" if abs(now - then) > 0.5 else ""
    if now - then > 0.25 * item["numbers"].get("look", float("inf")):
        return "worse than last time"
    return ""


def tables(data, previous):
    """Sharpness at every place and aperture, with the change since last time."""
    lines, places = [], ["centre", "top left", "top right", "bottom left", "bottom right"]
    for zoom, entry in data.get("sharpness", {}).items():
        old = (previous or {}).get("sharpness", {}).get(zoom, {}).get("measured", {})
        lines += ["", f"### Sharpness of lens and sensor at {zoom} mm", ""]
        lines += ["MTF50 in line pairs per mm; higher is sharper.", ""]
        lines += [f"| | {' | '.join(places)} | perfect lens | centre last time |", "|---" * 8 + "|"]
        for aperture, values in entry["measured"].items():
            cells = [f"{values[place]:.0f}" if place in values else "-" for place in places]
            before = old.get(aperture, {}).get("centre")
            cells += [f"{entry['limits'][aperture]:.0f}", f"{before:.0f}" if before else ""]
            lines.append(f"| f/{aperture} | {' | '.join(cells)} |")
        centres = [values["centre"] for values in entry["measured"].values()]
        if centres and entry.get("height"):
            whole = max(centres) * entry["height"] * 2
            lines += ["", f"MTF50 at best {whole:.0f} line widths per picture height (LW/PH): compare this between cameras."]
        if "share" in entry and entry["share"] is None:
            lines += ["", "Only the middle sheet was in the photo, so nothing is known about the corners."]
        elif entry.get("share", 1) < chart.NEAR:
            part = f"{entry['share'] * 100:.0f}%"
            lines += ["", f"The chart filled only {part} of the width: 'corners' are not the far corners."]
        if entry.get("extra"):
            lines += ["", *extras.lines(entry["extra"])]
    return lines


def report(name, data, previous, done, missing):
    """The whole report as Markdown, most useful part first."""
    items = [item for step in done for item in data["steps"][step]]
    todo = [(item, action(item)) for item in items]
    order = {"problem": 0, "look": 1, "unknown": 2, "ok": 3}
    todo = sorted((pair for pair in todo if pair[1]), key=lambda pair: order[pair[0]["status"]])
    old = {item["title"]: item for step in (previous or {}).get("steps", {}).values() for item in step}
    lines = [f"# Camera check, {name[:10]}", "", f"Lens: {data.get('lens')}. Kind: {data.get('kind', 'quick')}.", ""]
    lines += ["## What to do", ""]
    lines += [f"{n}. **{item['title']}** ({item['sure']}): {text}" for n, (item, text) in enumerate(todo, 1)]
    if not todo:
        lines.append("Nothing. No faults were found in what was tested.")
    lines += ["", "## Results", "", "| | Test | Result | Sure? | Change |", "|---|---|---|---|---|"]
    for item in items:
        change = changed(item, old.get(item["title"]))
        lines.append(f"| {item['status']} | {item['title']} | {item['text']} | {item['sure']} | {change} |")
    lines += tables(data, previous)
    if missing:
        lines += ["", f"Not done: {', '.join(missing)}."]
    if data.get("kind") == "phone":
        lines += ["", "This is the lens, the sensor and any processing the phone does to its RAW files.", ""]
        lines += [f"{data.get('photos', 0)} test photos are on the phone; delete them there."]
        return "\n".join(lines) + "\n"
    lines += [
        "",
        "Next: a dust check before a trip or after changing lenses often, and a full check about once a year.",
        "",
        f"{data.get('photos', 0)} test photos are on the cards; delete them on the camera.",
        "The limits are practical starting points, not Sony's service limits.",
    ]
    return "\n".join(lines) + "\n"
