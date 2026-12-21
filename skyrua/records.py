"""What an episode leaves on disk.

``<result_dir>/<task>_s<seed>_l<layout>-<time>/`` (for a session with a real robot: ``<robot>-<time>/``):

* ``result.json``       the verdict, the score, the steps and the time (written at the end); of a robot, what was reported
* ``task.md``           the instruction and RoboDojo's task text
* ``cells.jsonl``       one line per cell: code, output, error, time, robot calls, steps, pictures
* ``cells/NNN.py``      the code of each cell, for reading
* ``events.jsonl``      motions, errors, the starts of the cells' process ...
* ``states.jsonl``      the arms after every action (joints, link6 pose, gripper); a robot's are in ``events.jsonl``
* ``pictures/``         the pictures that ``robot.look`` took (JPEG)
* ``frames/``           the cameras at the start, before each cell and at the end (JPEG)
* ``final_state.json``  what the page showed last
* ``workspace/``        the cells' working directory
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np

from .vision.overlay import jpeg

#: What a cell prints need not be text that UTF-8 can hold (half a surrogate pair): that is written as an escape.
TEXT = {"encoding": "utf-8", "errors": "backslashreplace"}


def _clean(text: Any) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "-", str(text)).strip("-") or "x"


def _plain(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, np.ndarray):
        return _plain(value.tolist())
    if isinstance(value, np.generic):
        return _plain(value.item())
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return repr(value)


def label_of(info: dict[str, Any]) -> str:
    """The name of an episode of RoboDojo: its task, seed and layout."""
    seed, layout = ("x" if info.get(key) is None else _clean(info[key]) for key in ("eval_seed", "layout"))
    return f"{_clean(info.get('task_name') or 'task')}_s{seed}_l{layout}"


class Records:
    def __init__(self, root: Path, label: str):
        name = f"{label}-{time.strftime('%Y%m%dT%H%M%S')}"
        root.mkdir(parents=True, exist_ok=True)
        path = root / name
        n = 1
        while True:
            try:
                path.mkdir()
                break
            except FileExistsError:
                n += 1
                path = root / f"{name}-{n}"
        self.dir = path
        for sub in ("cells", "pictures", "frames", "workspace"):
            (path / sub).mkdir()
        self.workspace = path / "workspace"
        self._lock = threading.Lock()
        self._files: dict[str, Any] = {}
        self.t0 = time.time()

    def _append(self, name: str, record: dict[str, Any]) -> None:
        line = json.dumps(_plain(record), ensure_ascii=False)
        with self._lock:
            f = self._files.get(name)
            if f is None:
                f = self._files[name] = open(self.dir / name, "a", **TEXT)
            f.write(line + "\n")
            f.flush()

    def event(self, record: dict[str, Any]) -> None:
        self._append("events.jsonl", {"t": round(time.time() - self.t0, 3), **record})

    def state(self, record: dict[str, Any]) -> None:
        self._append("states.jsonl", record)

    def cell(self, number: int, code: str, record: dict[str, Any]) -> None:
        (self.dir / "cells" / f"{number:03d}.py").write_text(code, **TEXT)
        self._append("cells.jsonl", {"cell": number, "t": round(time.time() - self.t0, 3), "code": code, **record})

    def picture(self, number: int, kind: str, data: bytes) -> None:
        (self.dir / "pictures" / f"{number:03d}_{_clean(kind)}.jpg").write_bytes(data)

    def frames(self, label: str, images: dict[str, np.ndarray]) -> None:
        for cam, image in images.items():
            (self.dir / "frames" / f"{_clean(label)}_{cam}.jpg").write_bytes(jpeg(image, 85))

    def write_json(self, name: str, data: Any) -> None:
        tmp = self.dir / (name + ".tmp")
        tmp.write_text(json.dumps(_plain(data), ensure_ascii=False, indent=1), **TEXT)
        os.replace(tmp, self.dir / name)

    def write_text(self, name: str, text: str) -> None:
        (self.dir / name).write_text(text, **TEXT)

    def close(self) -> None:
        with self._lock:
            for f in self._files.values():
                f.close()
            self._files.clear()
