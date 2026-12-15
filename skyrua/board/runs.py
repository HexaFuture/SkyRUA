"""The episodes on this machine: RoboDojo runs on GPUs with room, followed from start to verdict.

Every episode is RoboDojo's own ``scripts/robodojo.sh eval`` of one layout with the policy SkyRUA, in a
folder and a process group of its own.  Its policy server holds the episode (:mod:`.worker`) and writes where it
listens into ``worker.json``; ``run.json`` says what was started, and as which process.  The episodes do not depend
on the manager: one that starts takes over those still alive, by their ``run.json``.

The phases of a run: queued (its turn to boot has not come, or no GPU has room), starting, running, over (with
RoboDojo's verdict), stopping, stopped (ended before a verdict) and failed (it did not come up, or broke off).
Right before each one boots, the processes and the memory of the GPUs are looked at (:mod:`.cards`); what was seen
then stays in its folder as ``gpu_check.json``.
"""

from __future__ import annotations

import ast
import http.client
import json
import os
import re
import signal
import subprocess
import threading
import time
from pathlib import Path

from . import score_of
from .cards import NEEDS_MIB, Cards

POLICY = "SkyRUA"
#: RAM one episode needs (GB).
NEEDS_RAM_GB = 10
#: Simulators booting at the same time: more than this and each takes much longer.
BOOTING = 3
#: An episode is given up after this long without coming up; its processes are ended this long after its verdict,
#: when they have not gone by themselves (seconds).
BOOT_LIMIT_S, LINGER_S = 900.0, 60.0
#: How long a queued run waits for room.
QUEUE_LIMIT_S = 900.0
ENDED = ("over", "stopped", "failed")


class NoRoom(Exception):
    """This machine can take no further episode now."""


def boot_id() -> str:
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    except OSError:
        return ""


def start_ticks(pid: int) -> int | None:
    """When process ``pid`` was started (clock ticks since boot): with the pid, it names one process for good."""
    try:
        return int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19])
    except (OSError, ValueError, IndexError):
        return None


def members(pgid: int) -> list[int]:
    """The processes of a process group."""
    out = []
    for entry in os.scandir("/proc"):
        if entry.name.isdigit():
            try:
                if int(Path(entry.path, "stat").read_text().rsplit(")", 1)[1].split()[2]) == pgid:
                    out.append(int(entry.name))
            except (OSError, ValueError, IndexError):
                pass
    return out


def group_alive(pgid: int) -> bool:
    try:
        os.killpg(pgid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def write_json(path: Path, data: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False))
    os.replace(tmp, path)


class Run:
    """One RoboDojo evaluation of one layout."""

    def __init__(self, folder: Path, note: dict):
        self.dir, self.name, self.note = folder, folder.name, note
        self.process: subprocess.Popen | None = None  # when this manager started it
        self.worker: dict | None = None
        self.brief: dict = {}  # the episode in short, as last heard
        self.heard = time.time()
        self.last: dict | None = None  # its last state, shown after the process has gone
        self.last_cells: dict = {"rev": 0, "cells": []}
        self.over_at: float | None = None
        self.gone = False  # its process group has ended (and must not be signalled any more)
        self.stopping = False

    # -- the process -------------------------------------------------------------------------------
    @property
    def state_of_note(self) -> str:
        return str(self.note.get("state", "failed"))

    def save(self, **changes) -> None:
        self.note.update(changes)
        write_json(self.dir / "run.json", self.note)

    def launch(self, robodojo: Path, settings: dict[str, str]) -> None:
        env = {k: v for k, v in os.environ.items()  # no screen, no proxies, and no secrets: the board needs none
               if k not in ("DISPLAY", "XAUTHORITY") and not re.search("proxy|key|token|secret|password", k, re.I)}
        env.update(ROBODOJO_LAYOUT_IDS=str(self.note["layout"]), SKYRUA_BOARD_DIR=str(self.dir),
                   SKYRUA_RESULT_DIR=str(self.dir), SKYRUA_STEP_LIMIT=str(self.note["step_limit"]), **settings)
        gpu = str(self.note["gpu"])
        command = ["bash", "scripts/robodojo.sh", "eval", "--policy-dir", f"XPolicyLab/policy/{POLICY}",
                   "--task", self.note["task"], "--ckpt", "no-checkpoint", "--policy-env", env["POLICY_ENV"],
                   "--eval-env", env["EVAL_ENV"], "--env-cfg", "arx_x5", "--action-type", "joint",
                   "--seed", str(self.note["seed"]), "--policy-gpu", gpu, "--env-gpu", gpu, "--eval-num", "1"]
        with open(self.dir / "robodojo.log", "wb") as out:
            self.process = subprocess.Popen(command, cwd=robodojo, env=env, stdout=out, stderr=subprocess.STDOUT,
                                            stdin=subprocess.DEVNULL, start_new_session=True)
        pid = self.process.pid
        self.save(state="started", pid=pid, ticks=start_ticks(pid), boot=boot_id(), started=time.time(), command=command)

    def adopt(self) -> None:
        """Taken over from another manager: is its process group still the one that was started?"""
        pid = self.note.get("pid")
        if not pid or self.note.get("boot") != boot_id():
            self.gone = True
        elif start_ticks(pid) is not None:
            self.gone = start_ticks(pid) != self.note.get("ticks")
        else:  # the first process has ended: others of its group still belong to the episode, if they say so
            mark = f"SKYRUA_BOARD_DIR={self.dir}".encode()
            self.gone = True
            for other in members(pid):
                try:
                    if mark in Path(f"/proc/{other}/environ").read_bytes().split(b"\0"):
                        self.gone = False
                        break
                except OSError:
                    pass

    def alive(self) -> bool:
        if self.gone or not self.note.get("pid"):
            return False
        if self.process is not None:
            self.process.poll()
        if not group_alive(self.note["pid"]):
            self.gone = True
        return not self.gone

    def end(self, why: str) -> None:
        """End the run's own process group; returns when it has gone."""
        if not self.alive():
            return
        pgid = int(self.note["pid"])
        for sig, patience in ((signal.SIGTERM, 12.0), (signal.SIGKILL, 8.0)):
            if not self.alive():
                break
            print(f"[board] {sig.name} to process group {pgid} of {self.name} ({why}): {members(pgid)}", flush=True)
            try:
                os.killpg(pgid, sig)
            except ProcessLookupError:
                break
            until = time.time() + patience
            while time.time() < until and self.alive():
                time.sleep(0.2)

    def stop(self) -> None:
        """Ended by hand, in the background: the page need not wait for it."""
        if self.state_of_note == "queued":
            return self.save(state="stopped", ended=time.time())
        if self.state_of_note in ENDED or self.stopping:
            return
        self.stopping = True
        self.save(ending=True)  # the next manager finishes it, should this one be ended in between
        threading.Thread(target=self._stop, name=f"stop {self.name}", daemon=True).start()

    def _stop(self) -> None:
        judged = self.judged()
        self.end("stopped by hand")
        self.save(state="over" if judged else "stopped", ended=time.time())
        self.stopping = False

    # -- the episode's server ----------------------------------------------------------------------
    def connect(self) -> dict | None:
        if self.worker is None:
            try:
                self.worker = json.loads((self.dir / "worker.json").read_text())
                self.heard = time.time()
            except (OSError, ValueError):
                return None
        return self.worker

    def ask(self, method: str, path: str, body: bytes | None = None, timeout: float = 30.0) -> tuple[int, bytes, str]:
        worker = self.connect()
        if worker is None or self.gone:
            raise ConnectionError("the episode is not up yet" if worker is None else "the episode has ended")
        link = http.client.HTTPConnection("127.0.0.1", worker["port"], timeout=timeout)
        try:
            headers = {"X-Board-Token": worker["token"]}
            if body is not None:
                headers["Content-Type"] = "application/json"
            link.request(method, path, body=body, headers=headers)
            answer = link.getresponse()
            data = answer.read()
            self.heard = time.time()
            return answer.status, data, answer.getheader("Content-Type") or "application/json"
        finally:
            link.close()

    def _get(self, path: str, timeout: float):
        """What the episode's server answers, or None when it does not."""
        try:
            code, body, _ = self.ask("GET", path, timeout=timeout)
            return body if code == 200 else None
        except (OSError, ValueError, http.client.HTTPException):
            return None

    def listen(self) -> None:
        """Hear from the episode how it stands (the lobby's pictures and numbers)."""
        data = self._get("/brief", 6.0)
        if data is not None:
            self.brief = json.loads(data)

    def state(self, rev: int, wait: float) -> dict | None:
        data = self._get(f"/state?rev={rev}&wait={wait:.1f}", wait + 15) if self.alive() else None
        if data is not None:
            self.last = json.loads(data)
        elif not self.alive() or self.last is None:
            self.last = self._final() or self.last
        return self.last

    def frame(self, cam: str, query: str = "") -> bytes | None:
        data = self._get(f"/frame/{cam}.jpg?{query}", 10.0) if self.alive() else None
        if data is not None:
            return data
        record = self.record()
        for name in (f"final_{cam}.jpg", f"start_{cam}.jpg") if record is not None else ():
            if (record / "frames" / name).exists():
                return (record / "frames" / name).read_bytes()
        return None

    def cells(self) -> dict:
        """The code run so far; after the episode, as it was recorded."""
        data = self._get("/cells", 10.0) if self.alive() else None
        if data is not None:
            self.last_cells = json.loads(data)
        elif not self.last_cells["cells"]:
            self.last_cells = self._recorded_cells()
        return self.last_cells

    def _recorded_cells(self) -> dict:
        record, cells = self.record(), []
        try:
            for line in (record / "cells.jsonl").read_text().splitlines() if record is not None else ():
                c = json.loads(line)
                cells.append({"n": c["cell"], "code": c["code"], "output": c["output"][:16_000], "error": c["error"],
                              "pictures": c.get("pictures", []), "running": False, "steps": c["step_after"] - c["step_before"],
                              "seconds": round(c["seconds"], 1)})
        except (OSError, ValueError, KeyError):
            pass
        return {"rev": len(cells), "cells": cells[-30:]}

    def picture(self, n: int) -> bytes | None:
        record = self.record()
        for path in (record / "pictures").glob(f"{n:03d}_*.jpg") if record is not None else ():
            return path.read_bytes()
        return None

    # -- what it left on disk ------------------------------------------------------------------------
    def record(self) -> Path | None:
        worker = self.connect()
        return Path(worker["record"]) if worker else None

    def _read(self, name: str) -> dict | None:
        record = self.record()
        try:
            return json.loads((record / name).read_text()) if record is not None else None
        except (OSError, ValueError):
            return None

    def _final(self) -> dict | None:
        return self._read("final_state.json")

    def judged(self) -> bool:
        """RoboDojo has given its verdict (or the episode ended without one)."""
        return (self.last or {}).get("phase") == "over" or self.brief.get("phase") == "over" or self._read("result.json") is not None

    def phase(self) -> str:
        state = self.state_of_note
        if state in ("queued", *ENDED):
            return state
        if self.stopping:
            return "stopping"
        if self.connect() is not None and self.judged():
            return "over"
        if self.alive():
            return "starting" if self.worker is None else "running"
        return "failed"

    def tail(self, lines: int = 4) -> str:
        try:
            with open(self.dir / "robodojo.log", "rb") as f:
                f.seek(0, os.SEEK_END)
                f.seek(max(0, f.tell() - 6000))
                text = f.read().decode("utf-8", "ignore")
        except OSError:
            return ""
        text = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", text)
        return "\n".join([line.strip()[:200] for line in text.splitlines() if line.strip()][-lines:])

    def info(self) -> dict:
        phase, note = self.phase(), self.note
        out = {"name": self.name, "url": f"/s/{self.name}/", "phase": phase,
               **{k: note.get(k) for k in ("machine", "task", "seed", "layout", "gpu", "step_limit", "created")}}
        out["seconds"] = round((note.get("ended") or time.time()) - (note.get("started") or note["created"]))
        if phase == "over":
            result = self._result()
            out.update(success=result.get("success"), score=result.get("score", score_of(result)), steps=result.get("steps"),
                       episode_seconds=result.get("seconds"))
        elif phase == "running":
            out.update({k: self.brief.get(k) for k in ("steps", "cells", "busy", "seq", "idle_s", "idle_limit_s")})
        if phase in ("starting", "failed"):
            out["log"] = self.tail()
            if note.get("why"):
                out["why"] = note["why"]
        return out

    _kept: dict | None = None

    def _result(self) -> dict:
        if self._kept is None:
            found = self._read("result.json")
            if found is None:
                return {}
            self._kept = found
        return self._kept


class Machine:
    """The GPUs of this machine, and the runs on them."""

    def __init__(self, name: str, root: Path, robodojo: Path, gpus: list[int], per_gpu: int, max_runs: int,
                 spare_ram_gb: float, settings: dict[str, str]):
        self.name, self.root, self.robodojo = name, root, robodojo
        self.cards, self.max_runs, self.spare_ram_gb = Cards(gpus, per_gpu), max_runs, spare_ram_gb
        self.settings = settings  # environment of the episodes
        self.lock = threading.RLock()
        self.runs: dict[str, Run] = {}
        root.mkdir(parents=True, exist_ok=True)
        self._find()
        threading.Thread(target=self._watch, name="runs", daemon=True).start()

    def _find(self) -> None:
        """The runs on disk: the live ones go on under this manager, the others are history."""
        for path in sorted(self.root.glob("*/run.json"), key=lambda p: p.stat().st_mtime)[-300:]:
            try:
                note = json.loads(path.read_text())
            except (OSError, ValueError):
                continue
            note.setdefault("created", path.stat().st_mtime)
            note.setdefault("machine", self.name)
            note.setdefault("state", "started")
            run = Run(path.parent, note)
            if run.state_of_note == "started":
                run.adopt()
                if run.alive():
                    print(f"[board] goes on with {run.name}, process group {note['pid']}", flush=True)
                    if note.get("ending"):
                        run.stop()
                else:
                    self._settle(run)
            elif run.state_of_note == "queued" and time.time() - note["created"] > QUEUE_LIMIT_S:
                run.save(state="stopped", ended=time.time())
            self.runs[run.name] = run

    # -- room ----------------------------------------------------------------------------------------
    def active(self) -> list[Run]:
        return [r for r in list(self.runs.values()) if r.state_of_note not in ENDED]

    def room(self, max_age: float = 10.0) -> list[dict]:
        """Per GPU: its memory, who is on it and how many more episodes it takes."""
        with self.lock:
            return self.cards.look({int(r.note["pid"]): int(r.note["gpu"]) for r in self.active() if r.note.get("pid")}, max_age)

    def slots(self, room: list[dict]) -> tuple[int, str]:
        """How many more episodes this machine takes now, and why none when it takes none."""
        active = self.active()
        waiting = sum(r.state_of_note == "queued" for r in active)  # they will take some of that room
        booting = sum(r.phase() == "starting" for r in active)
        load, cpus, ram = os.getloadavg()[0], os.cpu_count() or 1, ram_free_gb()
        slots, why = min((
            (self.max_runs - len(active), f"{len(active)} episodes run or wait already (--max-runs)"),
            (0 if load > cpus else cpus, f"its processors are busy (load {load:.0f} on {cpus})"),
            (int((ram - self.spare_ram_gb) // NEEDS_RAM_GB) - waiting - booting,
             f"{ram:.0f} GB of RAM are free: an episode takes {NEEDS_RAM_GB}, and {self.spare_ram_gb:g} stay free (--spare-ram)"),
            (sum(g["slots"] for g in room) - waiting,
             f"no GPU has room: an episode needs {NEEDS_MIB / 1000:.0f} GB of its memory, and {self.cards.per_gpu} at most "
             "share one (--per-gpu)")), key=lambda limit: limit[0])
        return (slots, "") if slots > 0 else (0, why)

    def info(self) -> dict:
        room = self.room()
        slots, why = self.slots(room)
        return {"name": self.name, "slots": slots, "why": why, "max": self.max_runs, "active": len(self.active()),
                "per_gpu": self.cards.per_gpu, "needs": NEEDS_MIB, "load": round(os.getloadavg()[0]), "cpus": os.cpu_count(),
                "gpus": [{k: g[k] for k in ("gpu", "free", "total", "mine", "evals", "programs", "slots")} for g in room]}

    # -- starting ------------------------------------------------------------------------------------
    def start(self, task: str, seed: int, layout: int, step_limit: int) -> Run:
        with self.lock:
            slots, why = self.slots(self.room(2.0))
            if slots < 1:
                raise NoRoom(f"{self.name} takes no further episode now: {why}")
            created = time.time()
            base = f"{self.name}_{time.strftime('%m%d-%H%M%S', time.localtime(created))}_{task}_s{seed}_l{layout}"
            for k in range(1, 100):
                folder = self.root / (base if k == 1 else f"{base}_{k}")
                try:
                    folder.mkdir(parents=True)
                    break
                except FileExistsError:
                    continue
            run = Run(folder, {"machine": self.name, "task": task, "seed": seed, "layout": layout, "gpu": None,
                               "step_limit": step_limit, "created": created, "state": "queued"})
            run.save()
            self.runs[run.name] = run
            self._launch()
            return run

    def _launch(self) -> None:
        """Boot the queued runs whose turn it is, each on the GPU that has most room at that moment."""
        with self.lock:
            active = self.active()
            booting = sum(r.phase() == "starting" for r in active)
            for run in sorted((r for r in active if r.state_of_note == "queued"), key=lambda r: r.note["created"]):
                room = self.room(2.0) if booting < BOOTING else []
                best = max((g for g in room if g["slots"] > 0), key=lambda g: (-g["mine"] - g["evals"], g["left"]), default=None)
                if best is None:
                    return  # it waits
                run.note["gpu"] = best["gpu"]
                write_json(run.dir / "gpu_check.json", {"at": time.time(), "gpu": best["gpu"], "gpus": room})
                try:
                    run.launch(self.robodojo, self.settings)
                except (OSError, KeyError) as exc:
                    run.save(state="failed", ended=time.time(), why=f"{type(exc).__name__}: {exc}")
                    continue
                booting += 1
                print(f"[board] started {run.name} on GPU {best['gpu']}, process group {run.note['pid']}; there before it: "
                      f"{best['mine']} of mine, {best['evals']} other evaluations, {best['programs']} other programs, "
                      f"{best['free']} of {best['total']} MiB free", flush=True)

    # -- following -----------------------------------------------------------------------------------
    def _settle(self, run: Run) -> None:
        """Its processes have gone: how did it end?"""
        if run.state_of_note == "started" and not run.stopping:
            judged = run.judged()
            run.save(state="over" if judged else "failed", ended=time.time(), **({} if judged else {"why": run.note.get("why") or "broke off"}))
            print(f"[board] {run.name}: {run.state_of_note}", flush=True)

    def _tend(self, run: Run) -> None:
        now = time.time()
        if run.state_of_note == "queued":
            if now - run.note["created"] > QUEUE_LIMIT_S:
                run.save(state="failed", ended=now, why=f"no GPU had room for it within {QUEUE_LIMIT_S / 60:.0f} minutes")
            return
        if run.stopping:
            return
        if not run.alive():
            return self._settle(run)
        phase = run.phase()
        if phase == "running":
            run.listen()
            worker = run.worker or {}
            if now - run.heard > 120.0 and start_ticks(int(worker.get("pid") or 0)) is None:
                run.note["why"] = "the policy server has ended"
                run.end("its policy server has gone")
        elif phase == "over":
            run.over_at = run.over_at or now
            if now - run.over_at > LINGER_S:  # Isaac Sim can take minutes to leave: the GPU is wanted
                run.end("the episode is over")
        elif phase == "starting" and now - run.note["started"] > BOOT_LIMIT_S:
            run.note["why"] = f"did not come up in {BOOT_LIMIT_S / 60:.0f} minutes"
            run.end("did not come up")

    def _watch(self) -> None:
        while True:
            time.sleep(2.0)
            try:
                for run in self.active():
                    self._tend(run)
                self.room(15.0)  # also when nobody looks at the page: what others took in the last minutes counts
                self._launch()
            except Exception as exc:  # noqa: BLE001 - the watch goes on
                print(f"[board] watch: {type(exc).__name__}: {exc}", flush=True)

    def listing(self, history: int = 40) -> list[dict]:
        """The live runs, and the last ones that ended."""
        runs = sorted(list(self.runs.values()), key=lambda r: r.note["created"], reverse=True)
        live = [r for r in runs if r.state_of_note not in ENDED]
        return [r.info() for r in live + [r for r in runs if r.state_of_note in ENDED][:history]]


def ram_free_gb() -> float:
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) / (1 << 20)
    except (OSError, ValueError):
        pass
    return float(1 << 20)


#: RoboDojo's capability dimensions and their tasks, as its scripts/internal/task_inventory.py groups them.
DIMENSIONS = {
    "Generalization": ("stack_bowls", "push_T", "pack_objects_into_box", "fold_clothes", "hang_mugs", "sweep_blocks",
                       "pour_liquid_into_cup", "make_toast", "arrange_largest_number", "sort_nesting_dolls_by_size",
                       "store_laptop_and_headphones", "stack_blocks"),
    "Memory": ("cover_blocks", "match_and_pick_from_conveyor", "swap_blocks", "swap_T", "press_by_number",
               "imitate_sorting_sequence"),
    "Precision": ("fasten_screws", "plug_in_charger", "insert_tubes", "pour_balls_into_vase", "play_Xylophone",
                  "deposit_coin", "insert_key", "build_tower"),
    "Long-Horizon": ("fill_pen_holder", "classify_objects", "put_bottles_into_dustbin", "play_tic_tac_toe",
                     "fill_egg_holder", "organize_table", "make_kong", "play_stacking_toy"),
    "Open": ("align_blocks", "general_pickup", "solve_equation", "stack_blocks_by_language",
             "classify_objects_by_language", "pick_from_conveyor_by_image", "store_tools_in_toolbox", "pour_by_language"),
}


def groups_of(tasks) -> list[dict]:
    """``tasks`` by RoboDojo's dimensions, in its order; the ``_random`` variant of a task is in its task's, behind
    the others.  A task that none of them names is in a last group, "Other"."""
    out, left = [], list(tasks)
    for name, members in DIMENSIONS.items():
        found = [t for t in (*members, *(f"{m}_random" for m in members)) if t in left]
        left = [t for t in left if t not in found]
        out.append({"name": name, "tasks": found})
    return [g for g in (*out, {"name": "Other", "tasks": left}) if g["tasks"]]


def tasks_of(robodojo: Path) -> dict[str, dict]:
    """RoboDojo's tasks: their step limits, read from the task files, and how many layouts each seed has."""
    counts: dict[str, dict[str, int]] = {}
    for folder in sorted((robodojo / "Assets/Eval_Layout/RoboDojo/arx_x5").glob("[0-9]*")):
        for path in folder.glob("*_*.json"):
            task, _, number = path.stem.rpartition("_")
            if number.isdigit():
                seeds = counts.setdefault(task, {})
                seeds[folder.name] = seeds.get(folder.name, 0) + 1
    out = {}
    for path in sorted((robodojo / "task/RoboDojo/tasks").glob("*.py")):
        found = re.search(r"self\.step_lim\s*=\s*(\d+)", path.read_text(encoding="utf-8", errors="ignore"))
        if found and not path.stem.startswith("_"):
            out[path.stem] = {"steps": int(found.group(1)), "layouts": counts.get(path.stem, {})}
    return out


def description_of(robodojo: Path, task: str) -> str:
    """RoboDojo's official description of a task and how it is scored: the text that the task's file returns from
    ``gen_detailed_instruction``, and the episode gives once it runs ("" when there is none to be read)."""
    try:
        tree = ast.parse((robodojo / f"task/RoboDojo/tasks/{task}.py").read_text(encoding="utf-8"))
        for part in ast.walk(tree):
            if isinstance(part, ast.FunctionDef) and part.name == "gen_detailed_instruction":
                return str(ast.literal_eval(next(x.value for x in part.body if isinstance(x, ast.Return))))
    except (OSError, SyntaxError, ValueError, StopIteration):
        pass
    return ""
