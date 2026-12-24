"""Says what is the same, new, gone and changed between two measurements of one test."""

import csv
from pathlib import Path

ROW = ("camera", "lens", "series", "light", "kind", "megapixels", "focal")  # what makes it the same row
SCORE = "Real detail up to"

type Rows = dict[str, dict[str, str]]


def rows(folder: Path) -> Rows:
    """The rows of all-values.csv by name. Rows that look alike are told apart by their order."""
    file = folder / "all-values.csv"
    if not file.is_file():
        raise ValueError(f"no all-values.csv in {folder}: run `realdetail measure` first")
    found: Rows = {}
    with file.open(encoding="utf-8", newline="") as lines:
        for row in csv.DictReader(lines):
            name = " ".join(filter(None, (row.get(part, "") for part in ROW))) + " mm"
            number = 1 + sum(other == name or other.startswith(f"{name} #") for other in found)
            found[name if number == 1 else f"{name} #{number}"] = row
    return found


def differences(before: dict[str, str], after: dict[str, str]) -> list[str]:
    """Each value that is not the same any more, of those that both have."""
    return [
        f"{name}: {old or '-'} → {after[name] or '-'}" for name, old in before.items() if after.get(name, old) != old
    ]


def document(before: Path, after: Path) -> str:
    """Only what differs, and how much is the same."""
    old, new = rows(before), rows(after)
    changed = {name: found for name in old if name in new and (found := differences(old[name], new[name]))}
    lines = [
        f"## Changes: {before.name} → {after.name}",
        "",
        f"- Same: {sum(name in new for name in old) - len(changed)} of {len(old)} rows",
    ]
    for title, here, there in (("New", new, old), ("Gone", old, new)):
        names = [name for name in here if name not in there]
        lines += [f"- {title}: {len(names)}"]
        lines += [f"  - {name}: real detail {here[name].get(SCORE) or '-'}" for name in names]
    columns = [list(next(iter(side.values()), {})) for side in (old, new)]
    for title, here, there in (("New", columns[1], columns[0]), ("Gone", columns[0], columns[1])):
        if there and (names := [name for name in here if name not in there]):
            lines.append(f"- {title} values in each row: {', '.join(names)}")
    lines.append(f"- Changed: {len(changed)}")
    return "\n".join([*lines, *(f"  - {name}: {'; '.join(found)}" for name, found in changed.items())])
