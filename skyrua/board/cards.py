"""Who is on this machine's GPUs: looked at before every episode, so that it fits beside what runs there.

RoboDojo evaluations count whoever started them, and the memory they will still take is set aside: a simulator that
comes up shows little of it at first.  Other programs come and go, some every minute, so what counts is the most that
others took in the last minutes, not what they take at this moment.
"""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

#: GPU memory (MiB) of a RoboDojo simulator once it is up; what must be left to start one; what stays free besides.
EVAL_MIB, NEEDS_MIB, SPARE_MIB = 8_500, 10_000, 800
#: How far back the most that others took is remembered (seconds).
PEAK_S = 600.0


def _smi(query: str) -> list[list[str]]:
    text = subprocess.run(["nvidia-smi", query, "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=25).stdout
    return [[part.strip() for part in line.split(",")] for line in text.splitlines() if line.strip()]


def _number(text: str) -> int:
    return int(text) if text.isdigit() else 0


def _argv(pid: int | str) -> list[str]:
    return Path(f"/proc/{pid}/cmdline").read_bytes().decode("utf-8", "replace").split("\0")


def _group(pid: int | str) -> int:
    return int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[2])


def _in_container(pid: int | str) -> bool:
    """Whether the process has a process numbering of its own."""
    for line in Path(f"/proc/{pid}/status").read_text().splitlines():
        if line.startswith("NSpid:"):
            return len(line.split()) > 2
    return False


def gpus() -> list[dict]:
    """The GPUs, their memory (MiB) and the programs on them: ``{"gpu", "free", "total", "programs": {pid: MiB}}``."""
    out, by_uuid = [], {}
    for index, uuid, free, total in _smi("--query-gpu=index,uuid,memory.free,memory.total"):
        by_uuid[uuid] = {"gpu": int(index), "free": _number(free), "total": _number(total), "programs": {}}
        out.append(by_uuid[uuid])
    for uuid, pid, used in _smi("--query-compute-apps=gpu_uuid,pid,used_memory"):
        if uuid in by_uuid and pid.isdigit():
            by_uuid[uuid]["programs"][int(pid)] = _number(used)
    return out


def started_evals() -> dict[tuple[int, int], int]:
    """The RoboDojo evaluations on this machine, whoever started them: (process group, the GPU it was given) -> how
    many.  Those in containers are left out, since their GPU numbers are their own: they count once they show on a GPU."""
    out: dict[tuple[int, int], int] = {}
    for entry in os.scandir("/proc"):
        if not entry.name.isdigit():
            continue
        try:
            argv = _argv(entry.name)
            if len(argv) < 3 or not argv[1].endswith("robodojo.sh") or argv[2] != "eval" or _in_container(entry.name):
                continue
            key = _group(entry.name), int(argv[argv.index("--env-gpu") + 1])
            out[key] = out.get(key, 0) + 1
        except (OSError, IndexError, ValueError):
            pass
    return out


def who(pid: int) -> tuple[int, bool]:
    """A program on a GPU: its process group, and whether it is a RoboDojo simulator."""
    try:
        return _group(pid), any(a.endswith("eval_client/main.py") for a in _argv(pid))
    except (OSError, IndexError, ValueError):
        return -1, False


class Cards:
    """The GPUs an episode may be started on, and how many more each takes."""

    def __init__(self, allowed: list[int], per_gpu: int):
        self.allowed, self.per_gpu = allowed, per_gpu
        self._seen: tuple[float, list[dict], dict[tuple[int, int], int], dict[int, tuple[int, bool]]] = (0.0, [], {}, {})
        self._mine: set[int] = set()  # the evaluations that were mine at the last look
        self._past: dict[int, list[tuple[float, int]]] = {}  # per GPU: when, and what others took

    def look(self, mine: dict[int, int], max_age: float = 10.0) -> list[dict]:
        """Every GPU with its memory, the RoboDojo evaluations on it (``mine``, as process group -> GPU, and others')
        and how many more it takes.  What was seen up to ``max_age`` seconds ago will do, unless an evaluation of mine
        has ended since: it would pass for somebody else's there."""
        if time.time() - self._seen[0] > max_age or self._mine - set(mine):
            try:
                seen = gpus()
                self._seen = (time.time(), seen, started_evals(), {pid: who(pid) for g in seen for pid in g["programs"]})
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                print(f"[board] the GPUs could not be looked at: {type(exc).__name__}: {exc}", flush=True)
                self._seen = (time.time(), [], {}, {})  # nothing is started on what was not seen
        self._mine = set(mine)
        now, seen, evals, programs_of = self._seen
        out = []
        for g in seen:
            if self.allowed and g["gpu"] not in self.allowed:
                continue
            others = {group: n for (group, gpu), n in evals.items() if gpu == g["gpu"] and group not in mine}
            shown: dict[int, int] = {}  # what each evaluation takes here by now
            programs = 0
            for pid, used in g["programs"].items():
                group, simulator = programs_of[pid]
                if group in mine or group in others:
                    shown[group] = shown.get(group, 0) + used
                elif simulator:  # in a container, or started in another way
                    others[-pid], shown[-pid] = 1, used
                else:
                    programs += 1
            ours = [group for group, gpu in mine.items() if gpu == g["gpu"]]
            taken = g["total"] - g["free"] - sum(shown.get(group, 0) for group in ours)
            taken += sum(max(0, n * EVAL_MIB - shown.get(group, 0)) for group, n in others.items())
            past = [(t, v) for t, v in self._past.get(g["gpu"], []) if now - t < PEAK_S and t != now] + [(now, taken)]
            self._past[g["gpu"]] = past
            peak = max(v for _, v in past)
            left = g["total"] - sum(max(EVAL_MIB, shown.get(group, 0)) for group in ours) - peak - SPARE_MIB
            count = sum(others.values())
            out.append({"gpu": g["gpu"], "free": g["free"], "total": g["total"], "mine": len(ours), "evals": count,
                        "programs": programs, "others_mib": taken, "others_peak_mib": peak, "left": left,
                        "slots": int(max(0, min(self.per_gpu - len(ours) - count, left // NEEDS_MIB)))})
        return out
