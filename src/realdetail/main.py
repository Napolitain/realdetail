"""The command line of realdetail."""

import argparse
from dataclasses import replace
from pathlib import Path

from realdetail import calibrate, cameras, chart, compare, conditions, session, site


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
    web.add_argument("folder", type=Path)
    web.add_argument("out", type=Path)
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
    cmp.add_argument("--only", choices=("all", "setup", "quality"), default="all", help="sections to include")
    cmp.add_argument("--format", dest="output_format", choices=("markdown", "json", "csv"), default="markdown")
    _add_calibrate_parser(commands)
    options = parser.parse_args(arguments)
    earlier = getattr(options, "light_from", None)
    if earlier is not None and not (earlier.expanduser() / "setup.json").exists():
        parser.error(f"run `realdetail setup {earlier}` first")
    if options.command == "charts":
        chart.write_all(options.folder.expanduser())
        print(f"Wrote the charts to {options.folder}")
    elif options.command == "site":
        sizes = site.build(options.folder.expanduser(), options.out.expanduser())
        print(f"Wrote {len(sizes)} files, {sum(sizes.values()) / 1e6:.1f} MB, to {options.out}")
    elif options.command == "shoot":
        try:
            session.go(session.read(options.plan), options.camera, anyway=options.anyway)
        except session.Problem as problem:
            print(f"stopped: {problem}")
            return 1
    elif options.command == "setup":
        return setup(options.folder.expanduser(), options.distance, options.paper, options.light_from)[0]
    elif options.command == "compare":
        _run_compare(options, parser)
    elif options.command == "calibrate":
        return _run_calibrate(options, parser)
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
    cal = commands.add_parser("calibrate", help="live or replay single-photo calibration using camera profiles")
    cal.add_argument("--profile", type=Path, help="TOML profile file in profiles/")
    cal.add_argument("--profiles-dir", type=Path, default=calibrate.DEFAULT_PROFILES_DIR)
    cal.add_argument("--path", type=Path, help="evaluate an existing photo or folder instead of shooting live")
    cal.add_argument("--ref", type=Path, help="reference session folder to calibrate toward")
    cal.add_argument("--camera", default="", help="camera filter when reading --ref")
    cal.add_argument("--distance", type=float, help="override target distance in mm")
    cal.add_argument("--zoom", type=float, help="override calibration zoom in mm (35mm eq)")
    cal.add_argument("--paper", choices=chart.PAPERS, help="override chart paper size")
    cal.add_argument("--tol-distance", type=float, help="override relative distance tolerance (e.g. 0.04)")
    cal.add_argument("--tol-angle", type=float, help="override sideways/upright tolerance in degrees")
    cal.add_argument("--tol-roll", type=float, help="override roll tolerance in degrees")
    cal.add_argument("--tol-lux-ratio", type=float, help="override max lux ratio tolerance")
    cal.add_argument("--max-tries", type=int, default=20, help="max live calibration shots")
    cal.add_argument("--once", action="store_true", help="take one calibration photo and exit")
    cal.add_argument("--detect", action="store_true", help="detect connected cameras and matching profiles")
    cal.add_argument("--list-profiles", action="store_true", help="list available profiles")
    cal.add_argument("--format", dest="output_format", choices=("markdown", "json"), default="markdown")


def _run_calibrate(options: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    profiles = calibrate.load_profiles(options.profiles_dir.expanduser())
    if options.list_profiles:
        for prof in profiles:
            print(f"{prof.path.name}: {prof.name} ({prof.how}, zoom={prof.calibration_zoom:g} mm)")
        return 0
    if options.detect:
        devices = calibrate.detect_connected()
        if not devices:
            print("No adb or cdb cameras detected.")
            return 1
        for dev in devices:
            matched = calibrate.match_profile(dev, profiles)
            label = matched.path.as_posix() if matched is not None else "NO MATCH (create profiles/<camera-id>.toml)"
            print(f"{dev.transport}: {dev.manufacturer} {dev.model} -> {label}")
        return 0
    prof = _pick_profile(options, profiles, parser)
    tols = _override_tolerances(prof.tolerances, options)
    paper = options.paper or prof.paper
    target = calibrate.Target(
        distance=options.distance if options.distance is not None else prof.distance,
        zoom=options.zoom if options.zoom is not None else prof.calibration_zoom,
        lux=prof.lux,
    )
    if options.ref is not None:
        target = calibrate.target_from_reference(options.ref.expanduser(), options.camera, target, paper)
    if options.path is not None:
        return calibrate.replay_path(options.path.expanduser(), target, paper, tols, options.output_format)
    try:
        return calibrate.run_live(
            replace(prof, paper=paper, tolerances=tols),
            target,
            max_tries=options.max_tries,
            once=options.once,
            output_format=options.output_format,
        )
    except session.Problem as problem:
        print(f"stopped: {problem}")
        return 1


def _pick_profile(
    options: argparse.Namespace,
    profiles: list[calibrate.Profile],
    parser: argparse.ArgumentParser,
) -> calibrate.Profile:
    if options.profile is not None:
        return calibrate.load_profile(options.profile.expanduser())
    if options.path is not None:
        return calibrate.Profile(
            path=options.path,
            name=options.path.stem,
            folder=options.path.stem,
            how="hand",
            distance=options.distance or 2210.0,
            paper=options.paper or "a4",
            steps=[session.Step(zoom=options.zoom or 50.0)],
        )
    devices = calibrate.detect_connected()
    if not devices:
        parser.error("no camera detected; connect via adb/cdb or pass --profile or --path")
    matched = calibrate.match_profile(devices[0], profiles)
    if matched is None:
        parser.error(
            f"no profile matched {devices[0].transport} device '{devices[0].manufacturer} {devices[0].model}'; "
            "create profiles/<camera-id>.toml or pass --profile"
        )
    return matched


def _override_tolerances(base: calibrate.Tolerances, options: argparse.Namespace) -> calibrate.Tolerances:
    return calibrate.Tolerances(
        distance=options.tol_distance if options.tol_distance is not None else base.distance,
        sideways=options.tol_angle if options.tol_angle is not None else base.sideways,
        upright=options.tol_angle if options.tol_angle is not None else base.upright,
        roll=options.tol_roll if options.tol_roll is not None else base.roll,
        lux_ratio=options.tol_lux_ratio if options.tol_lux_ratio is not None else base.lux_ratio,
        position_mm=base.position_mm,
    )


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
