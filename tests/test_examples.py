"""The examples run as they are, and the README shows code that works."""

from __future__ import annotations

import doctest
import re
import subprocess
import sys
from pathlib import Path

import microrti

ROOT = Path(__file__).parent.parent
EXAMPLES = ROOT / "examples"


def run_example(name: str) -> list[str]:
    finished = subprocess.run(
        [sys.executable, str(EXAMPLES / name)], capture_output=True, text=True, timeout=120, encoding="utf-8"
    )
    assert finished.returncode == 0, finished.stderr
    assert finished.stderr == ""
    return finished.stdout.splitlines()


def test_two_federates_example() -> None:
    lines = run_example("two_federates.py")
    assert lines[0].startswith("listener: discovered the object instance ")
    assert lines[1:] == ["listener: its name is Alice", "done"]


def test_time_management_example() -> None:
    lines = run_example("time_management.py")
    assert lines[-1] == "done"
    # Each federate sees its own events in logical time order, whatever the interleaving of the threads.
    assert [line for line in lines if line.startswith("clock:")] == [
        f"clock: granted {step}" for step in range(1, 6)
    ]
    assert [line for line in lines if line.startswith("follower:")] == [
        *(f"follower: at {step} received tick {step} (TIMESTAMP)" for step in range(1, 6)),
        "follower: granted 5",
    ]


def test_the_chat_example_explains_itself() -> None:
    finished = subprocess.run(
        [sys.executable, str(EXAMPLES / "chat.py"), "--help"], capture_output=True, text=True, timeout=60
    )
    assert finished.returncode == 0 and "--callback-model" in finished.stdout


def test_the_chat_example_reports_an_unreachable_rti() -> None:
    finished = subprocess.run(
        [sys.executable, str(EXAMPLES / "chat.py"), "--rti", "no-such-scheme://nowhere", "--name", "x"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert finished.returncode == 1
    assert finished.stderr.startswith("chat: ConnectionFailed: ")


def test_the_python_blocks_of_the_readme_run() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    blocks = re.findall(r"```python\n(.*?)```", readme, flags=re.S)
    assert len(blocks) >= 3
    for block in blocks:
        namespace: dict[str, object] = {"__name__": "readme"}
        exec(compile(block, "README.md", "exec"), namespace)


def test_the_docstring_examples_run() -> None:
    for module in (microrti, microrti.encoding):
        results = doctest.testmod(module)
        assert results.attempted > 0 and results.failed == 0, module.__name__
