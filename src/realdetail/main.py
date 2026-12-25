"""The command line of realdetail."""

import argparse
import json
import sys
from pathlib import Path

from realdetail import calibrate, cameras, chart, compare, conditions, detail, merge, profiles, session, site


def main(arguments: list[str] | None = None) -> int:
    """Runs one command."""
    parser = argparse.ArgumentParser(prog="realdetail", description="Lab-style camera tests from a printed chart.")
    commands = parser.add_subparsers(dest="command", required=True)
    printed = commands.add_parser("charts", help="write all charts to print, as PDF files")
    printed.add_argument("folder", type=Path)
    folder = commands.add_parser("measure", help="measure chart photos, one folder for each camera")
    folder.add_argument("folder", type=Path)
    folder.add_argument("--distance", type=float, default=2210, help="mm from the lens to the wall")
    folder.add_argument("--paper", choices=chart.PAPERS, default="a4", help="size of the printed sheets")
    past = commands.add_parser("setup", help="work out light, distance and angles of a test from its photos")
    past.add_argument("folder", type=Path)
    past.add_argument("--distance", type=float, default=2210, help="mm from the lens to the wall")
    past.add_argument("--paper", choices=chart.PAPERS, default="a4", help="size of the printed sheets")
    for command in (folder, past):
        command.add_argument("--light-from", type=Path, help="earlier test of several cameras, to correct the lux")
    web = commands.add_parser("site", help="build the public website of a measured folder, without private data")
    web.add_argument("--address", help="the main address if there are several, such as https://example.org")
    web.add_argument("folder", type=Path)
    web.add_argument("out", type=Path)
    shifted = commands.add_parser("merge", help="merge a Pixel Shift burst of 16 RAW photos into one photo")
    shifted.add_argument("folder", type=Path, help="holds the 16 ARW files of one burst, and no others")
    shifted.add_argument("name", type=Path, help="of the new photo, without an ending: writes NAME.dng and NAME.jpg")
    test = commands.add_parser("shoot", help="take the photos of a test plan, and check each one at once")
    test.add_argument("plan", type=Path)
    test.add_argument("--camera", default="", help="folder of the only camera to use now")
    test.add_argument("--anyway", action="store_true", help="go on if the check of the setup finds something wrong")
    cmp = commands.add_parser("compare", help="check or compare setup and quality metrics across sessions or cameras")
    cmp.add_argument("paths", type=Path, nargs="+", help="one path to check, or two paths to compare")
    cmp.add_argument(
        "--camera",
        action="append",
        default=[],
        help="camera filter (repeat twice for A vs B in one path)",
    )
    cmp.add_argument("--series", default="", help="series filter (substring match)")
    cmp.add_argument("--zoom", default="", help="focal length range in mm, e.g. 14:85 or 35")
    cmp.add_argument("--distance", type=float, default=2210, help="mm from the lens to the wall when not in setup.json")
    cmp.add_argument("--paper", choices=chart.PAPERS, default="a4", help="size of the printed sheets")
    cmp.add_argument("--tolerance", type=float, default=0.08, help="relative zoom tolerance when pairing steps")
    cmp.add_argument(
        "--only", choices=("all", "setup", "quality", "changes"), default="all", help="sections to include"
    )
    cmp.add_argument("--format", dest="output_format", choices=("markdown", "json", "csv"), default="markdown")
    _add_calibrate_parser(commands)
    _add_profiles_parser(commands)
    options = parser.parse_args(arguments)
    earlier = getattr(options, "light_from", None)
    if earlier is not None and not (earlier.expanduser() / "setup.json").exists():
        parser.error(f"run `realdetail setup {earlier}` first")
    if options.command == "charts":
        detail.write_all(options.folder.expanduser())
        print(f"Wrote the charts to {options.folder}")
    elif options.command == "site":
        sizes = site.build(options.folder.expanduser(), options.out.expanduser(), options.address)
        print(f"Wrote {len(sizes)} files, {sum(sizes.values()) / 1e6:.1f} MB, to {options.out}")
    elif options.command in ("shoot", "merge"):
        return _run_shoot(options) if options.command == "shoot" else _run_merge(options)
    elif options.command == "setup":
        return setup(options.folder.expanduser(), options.distance, options.paper, options.light_from)[0]
    elif options.command == "compare":
        _run_compare(options, parser)
    elif options.command in ("calibrate", "profiles"):
        return _run_calibrate(options) if options.command == "calibrate" else _run_profiles(options)
    else:
        path = options.folder.expanduser()
        # The setup comes first: it tells the light, and which photos were taken from the right place.
        code, found = setup(path, options.distance, options.paper, options.light_from)
        # The program counts in mm of the A4 chart.
        print(
            cameras.report(path, options.distance / chart.PAPERS[options.paper].size, found.photos if found else None)
        )
        return code
    return 0


def _run_shoot(options: argparse.Namespace) -> int:
    try:
        session.go(session.read(options.plan), options.camera, anyway=options.anyway)
    except session.Problem as problem:
        print(f"stopped: {problem}")
        return 1
    return 0


def _run_merge(options: argparse.Namespace) -> int:
    try:
        print(merge.run(options.folder.expanduser(), options.name.expanduser()))
    except session.Problem as problem:
        print(f"stopped: {problem}")
        return 1
    return 0


def _run_compare(options: argparse.Namespace, parser: argparse.ArgumentParser) -> None:
    try:
        print(
            compare.run(
                paths=options.paths,
                cameras=options.camera,
                series=options.series,
                zoom=options.zoom,
                distance=options.distance,
                paper=options.paper,
                tolerance=options.tolerance,
                only=options.only,
                output_format=options.output_format,
            )
        )
    except ValueError as wrong:
        parser.error(str(wrong))


def _add_calibrate_parser(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    cal = commands.add_parser("calibrate", help="put a camera in the right place, or check photos that exist")
    cal.add_argument("--profile", default="", help="name in profiles/, or a file; otherwise the connected camera's")
    cal.add_argument("--path", type=Path, help="check a photo or a folder instead of taking photos")
    cal.add_argument("--ref", type=Path, help="earlier session, whose distance and light are the target")
    cal.add_argument("--camera", default="", help="camera folder in --ref, if not that of the profile")
    cal.add_argument("--distance", type=float, help="mm from the lens to the wall (2210, or as in --ref)")
    cal.add_argument("--lux", type=float, help="light to expect, roughly")
    cal.add_argument("--zoom", type=float, help="35 mm equivalent of the photos in --path, if they do not say it")
    cal.add_argument("--paper", choices=chart.PAPERS, default="a4", help="size of the printed sheets")
    cal.add_argument("--voice", choices=("en", "fr"), help="say aloud what to move, on a Mac")
    cal.add_argument("--once", action="store_true", help="only check once, without waiting for corrections")
    cal.add_argument("--format", dest="output_format", choices=("markdown", "json"), default="markdown")


def _run_calibrate(options: argparse.Namespace) -> int:
    as_json = options.output_format == "json"

    def show(found: calibrate.Evaluation) -> None:
        if not as_json:
            print(calibrate.render(found) + "\n", flush=True)

    def say(text: str) -> None:
        print(text, file=sys.stderr if as_json else sys.stdout, flush=True)

    try:
        wish = calibrate.Wish(
            options.distance, options.lux, options.paper, options.ref, options.camera, options.zoom, options.voice
        )
        if options.path is not None:
            found = calibrate.replay(options.path.expanduser(), wish, options.profile, show)
        else:
            found = calibrate.live(options.profile, wish, options.once, say, show)
    except session.Problem as problem:
        say(f"stopped: {problem}")
        return 1
    if as_json:
        print(json.dumps([one.as_json() for one in found], indent=4))
    return 0 if found and all(one.passed for one in found) else 1


def _add_profiles_parser(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    known = commands.add_parser("profiles", help="list camera profiles and connected cameras, or try a profile out")
    known.add_argument("--try", dest="attempt", metavar="PROFILE", help="take one photo of the chart at each step")
    known.add_argument("--distance", type=float, default=2210, help="mm from the lens to the wall")
    known.add_argument("--paper", choices=chart.PAPERS, default="a4", help="size of the printed sheets")


def _run_profiles(options: argparse.Namespace) -> int:
    try:
        if options.attempt:
            return 0 if calibrate.attempt(options.attempt, options.distance, options.paper, print) else 1
        for name in profiles.names():
            one = session.device({"profile": name})
            print(f"{name}: {one.name}, {len(one.steps)} steps, {one.steps[-1].zoom:g} to {one.steps[0].zoom:g} mm")
        found, why = profiles.connected()
        for camera in found:
            fitting = ", ".join(profiles.matching(camera)) or "no profile yet: let the camera-profile skill make one"
            print(f"connected: {camera.maker} {camera.model}: {fitting}")
        for reason in why:
            print(f"not looked for: {reason}")
        if not found:
            print("no camera is connected")
    except session.Problem as problem:
        print(f"stopped: {problem}")
        return 1
    return 0


def setup(folder: Path, distance: float, paper: str, earlier: Path | None) -> tuple[int, conditions.Setup | None]:
    """Writes how a test was set up, and prints what may have been wrong."""
    try:
        found = conditions.write(folder, distance, paper, earlier.expanduser() if earlier is not None else None)
    except ValueError as wrong:
        print(wrong)
        return 1, None
    if found is None:
        print("no photo shows the chart, so nothing is known about the setup")
        return 1, None
    print(f"Wrote {folder / 'setup.md'}. What may have been wrong:")
    print("\n".join(f"- {why}" for why in found.doubts) or "- nothing was noticed")
    return 0, found
