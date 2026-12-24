"""Other programs, such as adb and cdb, and the person at the keyboard."""

import subprocess
import sys


class Problem(Exception):
    """Something the person has to solve."""


def run(*words: str, seconds: float = 120) -> str:
    """The answer of another program."""
    try:
        done = subprocess.run(words, capture_output=True, text=True, timeout=seconds, check=False)
    except FileNotFoundError:
        raise Problem(f"{words[0]} is not installed") from None
    except subprocess.TimeoutExpired:
        raise Problem(f"{words[0]} does not answer: check the cable, and unlock the device") from None
    if done.returncode:
        raise Problem(f"{words[0]}: {(done.stderr or done.stdout).strip()}")
    return done.stdout


def confirm(text: str) -> bool:
    """Asks the person to do something, and waits for Enter. False if nobody can answer."""
    print(f"{text} Press Enter when ready.", file=sys.stderr, flush=True)
    try:
        input()
    except EOFError, OSError:
        return False
    return True


class Person:
    """Does by hand what a camera cannot do by itself, such as turning a zoom ring."""

    def __init__(self) -> None:
        self.at: object = None  # the step that the camera is at, so that nothing is asked twice

    def get_ready(self, step: object, text: str) -> None:
        """Asks for what a step needs, unless the camera is still at this step."""
        if text and step is not self.at:
            self.must(text)
        self.at = step

    def must(self, text: str) -> None:
        if not confirm(text):
            raise Problem(f"this needs a person at the keyboard: {text} Run the command in a terminal")
