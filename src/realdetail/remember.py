"""Remembers what was measured, and measures again as soon as anything that decides the result changed.

Old values that look new are worse than slow ones. So nobody keeps a list of the code that matters: it is
read from the imports of the function itself. A result is only used again if all of this is the same: that
code, the versions of Python and of the libraries it uses, and every byte of the photos. Now and then a
remembered result is measured again anyway, and everything stops if it differs.
"""

import ast
import functools
import hashlib
import pickle
import random
import sys
from collections.abc import Callable
from importlib import metadata
from pathlib import Path
from typing import cast

HERE = Path(__file__).parent
AGAIN = 0.01  # part of the remembered results that is measured again, to notice old ones


class Outdated(Exception):
    """A remembered result differs from a new one, although nothing seems to have changed."""


def imports(file: Path) -> tuple[set[Path], set[str]]:
    """The files of this package and the names of the libraries that a file imports, also inside functions."""
    own, others = set[Path](), set[str]()
    for node in ast.walk(ast.parse(file.read_bytes())):
        if isinstance(node, ast.Import):
            names = [name.name for name in node.names]
        elif isinstance(node, ast.ImportFrom):
            start = "realdetail." * bool(node.level) + (node.module or "")
            names = [start, *(f"{start}.{name.name}".replace("..", ".") for name in node.names)]
        else:
            continue
        for name in names:
            top, *rest = name.split(".")
            if top != "realdetail":
                others.add(top)
            elif rest and (HERE / f"{rest[0]}.py").exists():
                own.add(HERE / f"{rest[0]}.py")
            else:
                own.add(HERE / "__init__.py")
    return own, others


def used(file: Path) -> tuple[list[Path], list[str]]:
    """All files that a file needs, itself included, and all libraries of these."""
    files, libraries, todo = {file}, set[str](), [file]
    while todo:
        own, others = imports(todo.pop())
        todo += own - files
        files |= own
        libraries |= others
    return sorted(files), sorted(libraries - sys.stdlib_module_names)


@functools.cache
def program(module: str) -> str:
    """Stands for all that decides what the functions of a module return, apart from the photos.

    Worked out once in each process, so that code edited during a run is not taken for the code that runs.
    """
    file = sys.modules[module].__file__
    if file is None:
        raise ValueError(f"{module} has no file")
    files, libraries = used(Path(file))
    found = hashlib.sha256(sys.version.encode())
    for path in files:
        found.update(f"{path.name} {hashlib.sha256(path.read_bytes()).hexdigest()} ".encode())
    packages = metadata.packages_distributions()
    for package in sorted({package for library in libraries for package in packages.get(library, [library])}):
        found.update(f"{package} {metadata.version(package)} ".encode())
    return found.hexdigest()


def same(one: object, other: object) -> bool:
    """Whether two results hold the same. Both are saved and read once, as that can change their bytes."""
    return len({pickle.dumps(pickle.loads(pickle.dumps(value))) for value in (one, other)}) == 1


def known[T](name: str, job: Callable[..., T], *paths: Path) -> T:
    """The result of `job` on these photos, kept beside them until something that decides it changes."""
    about = hashlib.sha256(program(job.__module__).encode())
    for path in paths:
        with path.open("rb") as photo:
            about.update(f"{path} {hashlib.file_digest(photo, 'sha256').hexdigest()} ".encode())
    kept = paths[0].parent / ".measured" / f"{name}-{about.hexdigest()[:24]}"
    if kept.exists():
        result = cast("T", pickle.loads(kept.read_bytes()))
        if random.random() < AGAIN and not same(result, job(*paths)):
            raise Outdated(
                f"{paths[0]}: the remembered values ({name}) are not those measured now. Do not trust this report: "
                "find out why, and delete the .measured folders, which only hold remembered values"
            )
        return result
    result = job(*paths)
    kept.parent.mkdir(exist_ok=True)
    part = kept.with_suffix(".part")
    part.write_bytes(pickle.dumps(result))
    part.replace(kept)
    return result
