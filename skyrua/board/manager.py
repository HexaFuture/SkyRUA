"""The board's web server: the lobby, a page for every episode, and the way from the page to the episode.

    bash scripts/board.sh --port 28960 --gpus 0,1

Many episodes can run at once, on this machine (:mod:`.runs`) and, with ``--peers``, on others that run a manager of
their own: the lobby shows them all, and what belongs to a peer's episode is passed on to it.  Listens on 127.0.0.1
unless told otherwise.  Other addresses need ``--key-file``: every visitor then gives that key, once in the address
(``http://host:port/?key=...``; a cookie keeps it) or as the header ``X-Board-Key``.

    GET  /                              the lobby: every episode, and starting new ones
    GET  /s/<run>/                      the page of one episode
    GET  /two/?left=<run>&right=<run>   two episodes side by side on one page (either may be left out, and chosen there)
    GET  /api/tasks                     the tasks (step limits, how many layouts each seed has) and RoboDojo's
                                        capability dimensions they belong to
    GET  /api/task?name=stack_blocks    one of them, with its official description and how it is scored
    GET  /api/runs                      the machines (and their room), the real robots and the episodes
    POST /api/start                     {"task": "stack_blocks", "seed": 0, "layout": 0, "count": 1, "machine": "auto"},
                                        or a session with a real robot: {"robot": "piper-x", "instruction": "..."}
    GET  /api/prompt                    the prompt for writing code (?quick=1&lang=zh: on one screen; ?kind=urai or franka:
                                        for a real robot, where the board has RoboDojo too or both kinds)
    GET  /api/help                      how to use the page and these requests, for a person or an agent (?lang=zh)

    GET  /s/<run>/api/prompt, .../api/help  the same two, for that run's robot
    GET  /s/<run>/api/state?rev=N&wait=S    the run and its episode (episode.py); answers when something is newer than N
    GET  /s/<run>/api/frame/<cam>.jpg       the latest picture (?small=1, ?fast=1: fewer bytes; ?any=1, with a real robot:
                                            however old it is)
    GET  /s/<run>/api/cells                 the code run so far and its output; its pictures: .../picture/<n>.jpg
    POST /s/<run>/api/code                  {"code": "..."}: run Python in the episode, answered when it is done
                                            ("wait": false: at once)
    POST /s/<run>/api/halt                  stop the code that is running, and a real robot's motion ({"hold": true}: no code
                                            moves it again before .../go_on)
    POST /s/<run>/api/go_on                 resume a held robot; {"takeover": true} explicitly restores URAI CAN control
                                            in place after drag-teaching, once the operator has released the arms
    POST /s/<run>/api/finish                end the episode; RoboDojo judges the scene as it is (with a real robot nobody
                                            does: {"done": true or false, "note": "..."})
    POST /s/<run>/api/stop                  close the run without a verdict and free its GPU
"""

from __future__ import annotations

import argparse
import gzip
import hmac
import http.client
import json
import mimetypes
import os
import re
import secrets
import signal
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, quote, urlencode, urlparse

from ..kernel.host import check as check_sandbox
from ..real.robots import robots_of
from . import prompt
from .runs import (CHECKOUT, HANGS_S, POLICY, InUse, Machine, NoRoom, NotStarted, RobotRun, Run, description_of, groups_of,
                   tasks_of)

STATIC = Path(__file__).resolve().parent / "static"
LOOPBACK = ("127.0.0.1", "localhost", "::1")
#: A page takes scripts and pictures from this server only, and shows in no other site's frame.
HTML = "text/html; charset=utf-8"
HTML_HEADERS = {"Content-Security-Policy": "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
                "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'self'",
                "X-Content-Type-Options": "nosniff", "Referrer-Policy": "same-origin"}
#: The longest a cell may take (the kernel stops it at 30 minutes), and how often an answer that waits for one
#: shows a sign of life: relays on the way cut connections on which nothing moves for half a minute.
CODE_LIMIT_S, HEARTBEAT_S = 1830.0, 10.0
#: How long a robot's session may take to answer a Stop: a little longer than it needs to find that the robot cannot be
#: reached, and well below the 9 s for which the page waits (s).
HALT_S = 5.5
#: How long the goal of a session with a robot may be (characters).
GOAL_MAX = 2000
MACHINE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]*")
RUN_NAME = re.compile(MACHINE_NAME.pattern + r"_[A-Za-z0-9_-]+")
ROBOTS = CHECKOUT / "config/robots.json"
GONE = (OSError, http.client.HTTPException)


DUPLEX_URL = os.environ.get("QWEN4_DUPLEX_URL", "http://127.0.0.1:8082").rstrip("/")
DUPLEX_KEY_FILE = Path(os.environ.get("QWEN4_KEY_FILE", "~/.config/systemd/user/qwen4-uncensored.key")).expanduser()


def _duplex_allowed_path(subpath: str) -> bool:
    if not subpath or ".." in subpath or subpath.startswith("/"):
        return False
    return subpath == "health" or subpath.startswith(("v1/duplex/", "v1/skyrua/"))


def _proxy_duplex(method: str, subpath: str, query: str = "", body: bytes | None = None,
                  timeout: float = 125.0) -> tuple[int, bytes, str]:
    where = urlparse(DUPLEX_URL)
    host, port = where.hostname or "127.0.0.1", where.port or 8082
    target = "/" + subpath + (f"?{query}" if query else "")
    headers: dict[str, str] = {}
    key = os.environ.get("STRATA_API_KEY", "").strip()
    if not key and DUPLEX_KEY_FILE.exists():
        try:
            key = DUPLEX_KEY_FILE.read_text(encoding="utf-8").strip()
        except OSError:
            key = ""
    if key:
        headers["Authorization"] = f"Bearer {key}"
    if body is not None:
        headers["Content-Type"] = "application/json"
    link = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        link.request(method, target, body=body, headers=headers)
        ans = link.getresponse()
        return ans.status, ans.read(), ans.getheader("Content-Type") or "application/json; charset=utf-8"
    finally:
        link.close()


def refusal(zh: str, en: str, code: int = 200, **more) -> tuple[dict, int]:
    """No, for people to read in both languages, and its HTTP status."""
    return {"ok": False, "error": en, "zh": zh, "en": en, **more}, code


class Peer:
    """Another machine's manager."""

    def __init__(self, name: str, url: str, key: str):
        self.name, self.key = name, key
        where = urlparse(url)
        if not MACHINE_NAME.fullmatch(name) or where.scheme != "http" or not where.hostname:
            raise ValueError(f"--peers: {name}={url} is not of the form NAME=http://HOST:PORT (letters, digits, - and . in "
                             "the name)")
        self.host, self.port = where.hostname, where.port or 80
        self.seen: dict = {}
        self.seen_at = 0.0
        self.error = ""
        threading.Thread(target=self._watch, name=f"peer {name}", daemon=True).start()

    def ask(self, method: str, path: str, body: bytes | None = None, timeout: float = 30.0) -> tuple[int, bytes, str]:
        link = http.client.HTTPConnection(self.host, self.port, timeout=timeout)
        try:
            headers = {"X-Board-Key": self.key}
            if body is not None:
                headers["Content-Type"] = "application/json"
            link.request(method, path, body=body, headers=headers)
            answer = link.getresponse()
            return answer.status, answer.read(), answer.getheader("Content-Type") or "application/json"
        finally:
            link.close()

    def _watch(self) -> None:
        while True:
            try:
                code, data, _ = self.ask("GET", "/api/runs?local=1", timeout=10.0)
                if code != 200:
                    raise ConnectionError(f"HTTP {code}")
                seen = json.loads(data)
                if seen["machines"][0]["name"] != self.name:  # its episodes' names begin with the name it has itself
                    raise ValueError(f"it calls itself {seen['machines'][0]['name']}: name it so in --peers")
                self.seen, self.seen_at, self.error = seen, time.time(), ""
            except (*GONE, ValueError, LookupError, TypeError) as exc:
                self.error = f"{type(exc).__name__}: {exc}"
            time.sleep(2.5)

    def listing(self) -> dict:
        """Its machine, robots and runs as last heard; after half a minute without a word its robots only, as out of reach."""
        if self.seen and time.time() - self.seen_at < 30.0:
            return self.seen
        why = self.error or "not heard yet"
        machine = (self.seen.get("machines") or [{}])[0]
        lost = {"reachable": False, "error": f"{self.name} does not answer ({why})", "run": None, "url": None}
        return {"machines": [{"name": self.name, "slots": 0, "max": 0, "active": 0, "gpus": [], "error": why,
                              "robodojo": machine.get("robodojo", True)}],
                "robots": [{**{k: robot.get(k) for k in ("name", "machine", "kind", "title", "kind_title", "speed_m_s")}, **lost}
                           for robot in self.seen.get("robots", [])],
                "runs": []}


class Manager:
    def __init__(self, machine: Machine, peers: list[Peer], tasks: dict[str, dict], key: str, order: list[str] = (),
                 hosts: list[str] = LOOPBACK, idle_minutes: float = 60.0):
        self.machine, self.tasks, self.key, self.idle_minutes = machine, tasks, key, idle_minutes
        self.hosts = {*LOOPBACK, *(h.lower() for h in hosts)}  # the names it goes by, where no key is needed
        self.peers = {p.name: p for p in peers}
        names = [machine.name, *self.peers]
        self.order = [n for n in order if n in names] + [n for n in names if n not in order]

    def listing(self, local: bool) -> dict:
        out = {"machines": [self.machine.info()], "robots": self.machine.robots_info(), "runs": self.machine.listing()}
        if not local:
            for peer in self.peers.values():
                theirs = peer.listing()
                out["machines"] += theirs["machines"]
                out["robots"] += theirs.get("robots", [])
                out["runs"] += theirs["runs"]
            out["runs"].sort(key=lambda r: r["created"], reverse=True)
            out["machines"].sort(key=lambda m: self.order.index(m["name"]) if m["name"] in self.order else 99)
        return out

    def robots(self) -> list[tuple[str, str, str]]:
        """The real robots: each one's name, its kind and its machine."""
        return [(r.name, r.kind.name, self.machine.name) for r in self.machine.robots.values()] + \
            [(r["name"], r["kind"], peer.name) for peer in self.peers.values() for r in peer.listing().get("robots", [])]

    def start_robot(self, body: dict) -> tuple[dict, int]:
        """Begin a session with a real robot; the answer and its HTTP status."""
        name, goal, where = str(body["robot"]), body.get("instruction"), str(body.get("machine") or "auto")
        if not isinstance(goal, str) or not goal.strip() or len(goal) > GOAL_MAX:
            return refusal(f"写下机器人要做什么（instruction，最多 {GOAL_MAX} 个字）",
                           f"instruction: what the robot is to do, in words (up to {GOAL_MAX} characters)")
        try:
            goal.encode()
        except UnicodeEncodeError:
            return refusal("目标（instruction）里有半个字符，写不下来", "instruction: there is half a character in it (a lone surrogate)", 400)
        there = [machine for robot, _, machine in self.robots() if robot == name and where in ("auto", machine)]
        if not there:
            return refusal(f"没有机器人 {name!r}" + (f"（{where}）" if where != "auto" else ""),
                           f"no robot {name!r}" + (f" on {where}" if where != "auto" else ""))
        if len(there) > 1:
            return refusal(f"有几台机器都有机器人 {name!r}：用 \"machine\" 说明是哪一台（{'、'.join(there)}）",
                           f"several machines have a robot {name!r}: say which \"machine\" ({', '.join(there)})")
        if there[0] != self.machine.name:
            return self._start_there(self.peers[there[0]], body)
        try:
            run = self.machine.start_robot(name, goal.strip()).info()
        except InUse as exc:
            if exc.run.seeing:
                return refusal(f"{name} 的上一个动作还在停：请等一下再开始", f"the last motion of {name} is still being stopped: wait a moment")
            url = f"/s/{exc.run.name}/"
            return refusal(f"{name} 正在使用中；它的会话：{url}", f"{name} is in use; its session: {url}", url=url)
        except NotStarted as exc:
            return refusal(f"会话没能开始：{exc}", f"the session could not be started: {exc}", 400)
        return {"ok": True, "runs": [run], "run": run, "url": run["url"]}, 200

    def _start_there(self, peer: Peer, body: dict) -> tuple[dict, int]:
        """The same for a robot of another machine."""
        why = peer.error
        if not why:
            try:
                code, data, _ = peer.ask("POST", "/api/start", json.dumps({**body, "machine": peer.name}).encode(), timeout=40.0)
                return json.loads(data), code
            except (*GONE, ValueError) as exc:
                why = f"{type(exc).__name__}: {exc}"
        return refusal(f"{peer.name} 没有应答（{why}）", f"{peer.name} does not answer ({why})")

    def start(self, body: dict) -> dict:
        task = str(body.get("task", ""))
        if not self.tasks:
            names = ", ".join(dict.fromkeys(name for name, _, _ in self.robots()))
            return {"ok": False, "error": "this board has no RoboDojo of its own and starts none of its tasks" + (
                f"; for a real robot say which \"robot\" ({names}), and in \"instruction\" what it is to do" if names else "")}
        if task not in self.tasks:
            return {"ok": False, "error": f"unknown task {task!r}"}
        try:
            seed, layout, count = int(body.get("seed", 0)), int(body.get("layout", 0)), int(body.get("count", 1))
        except (TypeError, ValueError):
            return {"ok": False, "error": "seed, layout and count are whole numbers"}
        there = self.tasks[task]["layouts"]
        have = there.get(str(seed), 0)
        if not 0 <= layout < have:
            return {"ok": False, "error": f"{task} has no layout {layout} for seed {seed}; "
                    + ", ".join(f"seed {s}: 0..{n - 1}" for s, n in there.items())}
        if not 1 <= count <= 16:
            return {"ok": False, "error": "count is 1..16"}
        where = str(body.get("machine") or "auto")
        names = list(self.order) if where == "auto" else [where]
        if any(n not in self.order for n in names):
            return {"ok": False, "error": f"no machine {where!r}; there are: {', '.join(self.order)}"}
        names = [n for n in names if n == self.machine.name or self.peers[n].listing()["machines"][0].get("robodojo", True)]
        if not names:
            return {"ok": False, "error": f"{where} has no RoboDojo"}
        runs, why = [], ""
        for k in range(layout, min(layout + count, have)):
            while names:
                run, why = self._start_on(names[0], task, seed, k)
                if run is not None:
                    runs.append(run)
                    break
                names = names[1:]  # full: the next machine, from here on
            if not names:
                break
        if not runs:
            return {"ok": False, "error": why or "no room on any machine now"}
        out = {"ok": True, "runs": runs, "run": runs[0], "url": runs[0]["url"]}
        if len(runs) < count:
            out["note"] = f"{len(runs)} of {count} started: " + (why or f"seed {seed} has layouts 0..{have - 1}")
        return out

    def _start_on(self, name: str, task: str, seed: int, layout: int) -> tuple[dict | None, str]:
        if name == self.machine.name:
            try:
                return self.machine.start(task, seed, layout, self.tasks[task]["steps"]).info(), ""
            except NoRoom as exc:
                return None, str(exc)
        peer = self.peers[name]
        if peer.error or not peer.seen:
            return None, f"{name} does not answer"
        body = json.dumps({"task": task, "seed": seed, "layout": layout, "machine": name}).encode()
        try:
            _, data, _ = peer.ask("POST", "/api/start", body, timeout=40.0)
            answer = json.loads(data)
        except (*GONE, ValueError) as exc:
            return None, f"{name} does not answer: {type(exc).__name__}"
        return (answer["run"], "") if answer.get("ok") else (None, str(answer.get("error")))

    def owner(self, name: str) -> Run | Peer | None:
        """Who holds the run of that name."""
        if not RUN_NAME.fullmatch(name):
            return None
        return self.machine.runs.get(name) or self.peers.get(name.split("_")[0])


class Handler(BaseHTTPRequestHandler):
    manager: Manager
    protocol_version = "HTTP/1.1"
    timeout = 120  # an idle connection is let go

    def log_message(self, *args) -> None:
        pass

    # -- answering -------------------------------------------------------------------------------------
    def _send(self, code: int, body: bytes, kind: str = "application/json; charset=utf-8", headers: dict | None = None) -> None:
        text = kind.startswith("text/") or "json" in kind or "javascript" in kind
        packed = text and len(body) > 1200 and "gzip" in self.headers.get("Accept-Encoding", "")
        if packed:
            body = gzip.compress(body, 4)
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if packed:
            self.send_header("Content-Encoding", "gzip")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            self.close_connection = True

    def _json(self, data: Any, code: int = 200) -> None:
        self._send(code, json.dumps(data, ensure_ascii=False).encode("utf-8", "backslashreplace"))  # (JSON reads that)

    def _refuse(self, code: int, error: str) -> None:
        self._json({"ok": False, "error": error}, code)

    def _page(self, name: str, code: int = 200) -> None:
        self._send(code, (STATIC / name).read_bytes(), HTML, HTML_HEADERS)

    def _picture(self, data: bytes | None) -> None:
        self._send(404, b"", "image/jpeg") if data is None else self._send(200, data, "image/jpeg")

    def _slowly(self, ask: Callable[[], tuple[int, bytes, str]]) -> None:
        """Answer with what ``ask`` brings, however long it takes: when that is more than a few seconds the answer
        begins with blanks, one every now and then, which JSON allows."""
        done, box = threading.Event(), {}

        def work() -> None:
            try:
                box["answer"] = ask()
            except GONE as exc:
                box["answer"] = (502, json.dumps({"ok": False, "error": f"the episode does not answer: {exc}"}).encode(), "")
            finally:
                done.set()

        threading.Thread(target=work, daemon=True).start()
        if done.wait(HEARTBEAT_S):
            code, data, _ = box["answer"]
            return self._send(code, data)
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()

        def chunk(data: bytes) -> None:
            self.wfile.write(f"{len(data):x}\r\n".encode() + data + b"\r\n")
            self.wfile.flush()

        try:
            while not done.is_set():
                chunk(b" ")
                done.wait(HEARTBEAT_S)
            chunk(box["answer"][1])
            self.wfile.write(b"0\r\n\r\n")
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            self.close_connection = True

    # -- the key ---------------------------------------------------------------------------------------
    def _allowed(self, url) -> bool:
        key = self.manager.key
        if not key:  # this machine only: a page elsewhere whose name was made to lead here gives its own name
            try:
                host = urlparse("//" + self.headers.get("Host", "")).hostname
            except ValueError:
                host = None
            if host in self.manager.hosts:
                return True
            self._refuse(403, "without a key the board answers to http://127.0.0.1 and http://localhost only (see --key-file)")
            return False
        given = (parse_qs(url.query).get("key") or [""])[0]
        if self._is_key(given) and self.command == "GET":  # kept in a cookie, and taken out of the address
            rest = urlencode([(k, v) for k, vs in parse_qs(url.query).items() if k != "key" for v in vs])
            self._send(302, b"", "text/plain", {
                "Location": "/" + quote(url.path.lstrip("/"), safe="/") + (f"?{rest}" if rest else ""),
                "Set-Cookie": f"board_key={key}; HttpOnly; SameSite=Lax; Path=/; Max-Age=2592000"})
            return False
        # read by hand: cookies of other programs on this host come along, whatever they look like
        cookies = [c.strip().partition("=") for c in self.headers.get("Cookie", "").split(";")]
        if any(self._is_key(k) for k in (given, self.headers.get("X-Board-Key", ""), *(v for n, _, v in cookies if n == "board_key"))):
            return True
        if "text/html" in self.headers.get("Accept", ""):
            self._page("key.html", 403)
        else:
            self._refuse(403, "a key is needed: the header X-Board-Key, or ?key=... in the address")
        return False

    def _is_key(self, given: str) -> bool:
        return bool(given) and hmac.compare_digest(given.encode(), self.manager.key.encode())

    def _prompt(self, kind: str, quick: bool, lang: str) -> None:
        text = prompt.quick(lang, kind) if quick else prompt.full(kind)
        self._send(200, text.encode(), "text/plain; charset=utf-8")

    def _help(self, lang: str, run: bool = False, kind: str = "") -> None:
        """In a run, what belongs to its robot; in the lobby, what there is here."""
        manager = self.manager
        here = dict(robodojo=not kind, robots=bool(kind)) if run else \
            dict(robodojo=bool(manager.tasks) or not manager.robots(), robots=bool(manager.robots()))
        text = prompt.manual(lang, manager.idle_minutes, **here)
        self._send(200, text.encode(), "text/plain; charset=utf-8")

    # -- requests ----------------------------------------------------------------------------------------
    def do_GET(self) -> None:
        url = urlparse(self.path)
        if not self._allowed(url):
            return
        m, q = self.manager, parse_qs(url.query)
        first = lambda name, default="": (q.get(name) or [default])[0]  # noqa: E731
        if url.path == "/":
            return self._page("lobby.html")
        if url.path in ("/two", "/two/"):
            return self._page("board.html")
        if url.path.startswith("/static/"):
            path = (STATIC / url.path[len("/static/"):]).resolve()
            if path.parent != STATIC or not path.is_file():
                return self._refuse(404, "not found")
            kind = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            return self._send(200, path.read_bytes(), kind + ("; charset=utf-8" if kind.startswith("text/") or "javascript" in kind else ""))
        if url.path == "/api/tasks":
            return self._json({"tasks": m.tasks, "groups": groups_of(m.tasks)})
        if url.path == "/api/task":
            task = first("name")
            if task not in m.tasks:
                return self._refuse(404, f"unknown task {task!r}")
            return self._json({"name": task, **m.tasks[task], "description": description_of(m.machine.robodojo, task)})
        if url.path == "/api/runs":
            return self._json(m.listing(first("local") == "1"))
        if url.path == "/api/prompt":
            kind = first("kind")
            if not kind and not m.tasks:  # real robots only
                kinds = {of: name for name, of, _ in m.robots()}
                if len(kinds) > 1:
                    which = " or ".join(f"?kind={of} ({name})" for of, name in kinds.items())
                    return self._refuse(400, f"the robots of this board are of several kinds: add {which}")
                kind = "".join(kinds)
            if kind and kind not in prompt.KINDS:
                return self._refuse(404, f"unknown kind {kind!r}; there are {', '.join(prompt.KINDS)}")
            return self._prompt(kind, first("quick") == "1", first("lang", "en"))
        if url.path == "/api/help":
            return self._help(first("lang", "en"))
        if url.path.startswith("/api/duplex/"):
            sub = url.path[len("/api/duplex/"):]
            if not _duplex_allowed_path(sub):
                return self._refuse(404, "not found")
            try:
                return self._send(*_proxy_duplex("GET", sub, url.query, timeout=15.0))
            except GONE as exc:
                return self._refuse(502, f"qwen4-duplex does not answer: {exc}")
        if not url.path.startswith("/s/"):
            return self._refuse(404, "not found")
        name, _, rest = url.path[len("/s/"):].partition("/")
        owner = m.owner(name)
        if owner is None:
            return self._refuse(404, f"no episode {name!r}")
        if rest == "":
            if not url.path.endswith("/"):
                return self._send(302, b"", "text/plain", {"Location": f"/s/{name}/"})
            return self._page("board.html")
        if isinstance(owner, Peer):
            try:
                return self._send(*owner.ask("GET", self.path, timeout=45.0))
            except GONE as exc:
                return self._refuse(502, f"{owner.name} does not answer: {exc}")
        kind = owner.note.get("kind") or ""
        if rest == "api/prompt":
            return self._prompt(kind, first("quick") == "1", first("lang", "en"))
        if rest == "api/help":
            return self._help(first("lang", "en"), True, kind)
        if rest == "api/state":
            try:
                rev, wait = int(first("rev", "-1")), max(0.0, min(20.0, float(first("wait", "0"))))
            except ValueError:
                return self._refuse(400, "rev and wait are numbers")
            board = owner.state(rev, wait if owner.phase() == "running" else 0.0)
            info = owner.info()
            if info["phase"] == "over" and (board or {}).get("phase") != "over":  # it ended just between the two
                board = owner.state(-1, 0.0)
            return self._json({"run": info, "board": board})
        if rest.startswith("api/frame/") and rest.endswith(".jpg"):
            cam = rest[len("api/frame/"):-len(".jpg")]
            if cam not in owner.cams:
                return self._refuse(404, f"no camera {cam!r}; there are {', '.join(owner.cams)}")
            try:
                return self._send(*owner.frame(cam, urlencode({k: first(k) for k in ("small", "fast", "any")})))
            except GONE as exc:
                return self._refuse(502, f"the session does not answer: {exc}")
        if rest == "api/cells":
            return self._json(owner.cells())
        if rest.startswith("api/picture/") and rest.endswith(".jpg"):
            n = rest[len("api/picture/"):-len(".jpg")]
            return self._picture(owner.picture(int(n)) if n.isdigit() and len(n) < 7 else None)
        self._refuse(404, "not found")

    def do_POST(self) -> None:
        url = urlparse(self.path)
        size = self.headers.get("Content-Length", "0")
        if "Transfer-Encoding" in self.headers or not re.fullmatch("[0-9]{1,9}", size) or int(size) > 1 << 20:
            self.close_connection = True  # the body stays unread
            return self._refuse(413, "the body is 1 MB at most, and the header Content-Length gives its size")
        raw = self.rfile.read(int(size))
        if not self._allowed(url):
            return
        origin = self.headers.get("Origin")
        if origin and urlparse(origin).netloc != self.headers.get("Host"):
            return self._refuse(403, "another site may not press these buttons")
        try:
            body = json.loads(raw or b"{}")
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            return self._refuse(400, "the body is a JSON object")
        m = self.manager
        if url.path == "/api/start":
            return self._json(*m.start_robot(body)) if body.get("robot") else self._json(m.start(body))
        if url.path.startswith("/api/duplex/"):
            sub = url.path[len("/api/duplex/"):]
            if not _duplex_allowed_path(sub):
                return self._refuse(404, "not found")
            try:
                return self._send(*_proxy_duplex("POST", sub, url.query, raw or b"{}", timeout=125.0))
            except GONE as exc:
                return self._refuse(502, f"qwen4-duplex does not answer: {exc}")
        name, _, rest = url.path[len("/s/"):].partition("/") if url.path.startswith("/s/") else ("", "", "")
        owner = m.owner(name)
        if owner is None or rest not in ("api/code", "api/halt", "api/go_on", "api/finish", "api/stop"):
            return self._refuse(404, "not found" if owner is not None or not name else f"no episode {name!r}")
        # A CAN takeover waits for both arms to settle, then for each separately.
        long_request = rest == "api/code" or (rest == "api/go_on" and body.get("takeover") is True)
        if isinstance(owner, Peer):
            path = url.path
            if long_request:
                return self._slowly(lambda: owner.ask("POST", path, raw or b"{}", timeout=CODE_LIMIT_S + 30.0))
            try:
                return self._send(*owner.ask("POST", path, raw or b"{}", timeout=45.0))
            except GONE as exc:
                return self._refuse(502, f"{owner.name} does not answer: {exc}")
        if rest == "api/stop":
            owner.stop()
            return self._json({"ok": True, "run": owner.info()})
        phase = owner.phase()
        if rest == "api/halt" and isinstance(owner, RobotRun) and phase != "starting":
            return self._halt(owner, phase, raw or b"{}")
        if phase != "running":
            return self._refuse(409, f"the episode is not running: {phase}")
        if long_request:
            return self._slowly(lambda: owner.ask("POST", rest[len("api"):], raw or b"{}", timeout=CODE_LIMIT_S))
        try:
            self._send(*owner.ask("POST", rest[len("api"):], raw or b"{}", timeout=30.0))
        except GONE as exc:
            self._refuse(502, f"the episode does not answer: {exc}")

    def _halt(self, run: RobotRun, phase: str, body: bytes) -> None:
        """Stop a robot: its session does it, or the manager when that is being closed, has ended or does not answer."""
        if phase == "running":
            late = threading.Timer(HANGS_S, run.halt)  # the session may hang: its motion goes on meanwhile
            late.start()
            try:
                answer = run.ask("POST", "/halt", body, timeout=HALT_S)
            except GONE:
                pass
            else:
                return self._send(*answer)
            finally:
                late.cancel()
        self._json(run.halt())


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128


def serve(host: str, port: int, handler) -> None:
    """Listen on one address for good; one that is not there yet (a VPN's) is tried again."""
    said = False
    while True:
        try:
            server = Server((host, port), handler)
        except OSError as exc:
            if not said:
                print(f"[board] {host}:{port}: {exc}; trying again", flush=True)
                said = True
            time.sleep(10)
            continue
        print(f"[board] listening on http://{host}:{port}/", flush=True)
        server.serve_forever()


def key_of(path: str) -> str:
    """The key in a file that only its owner reads; made when there is none."""
    if not path:
        return ""
    file = Path(path).expanduser()
    if not file.exists():
        file.parent.mkdir(parents=True, exist_ok=True)
        with os.fdopen(os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
            f.write(secrets.token_urlsafe(15) + "\n")
        print(f"[board] made a key: {file}", flush=True)
    if file.stat().st_mode & 0o077:
        raise SystemExit(f"{file} can be read by others: chmod 600 it")
    key = file.read_text().strip()
    if len(key) < 16 or not re.fullmatch(r"[A-Za-z0-9_-]+", key):
        raise SystemExit(f"{file}: the key has at least 16 letters, digits, - or _")
    return key


def settings_of_robodojo() -> Path | None:
    """The RoboDojo checkout that config/env.sh names; None when it names none."""
    if not os.environ.get("ROBODOJO_ROOT"):
        return None
    missing = [name for name in ("POLICY_ENV", "EVAL_ENV") if not os.environ.get(name)]
    if missing:
        raise SystemExit(f"{', '.join(missing)}: not set (config/env.sh; scripts/board.sh reads it)")
    return Path(os.environ["ROBODOJO_ROOT"])


def check_robodojo(robodojo: Path, tasks: dict[str, dict]) -> None:
    """Is RoboDojo there as the episodes need it?  Ends the program with what to do when it is not."""
    if not (robodojo / "scripts/robodojo.sh").is_file():
        raise SystemExit(f"ROBODOJO_ROOT={robodojo}: there is no scripts/robodojo.sh")
    if "ROBODOJO_LAYOUT_IDS" not in (robodojo / "env/seed_manager/seed_manager.py").read_text(encoding="utf-8"):
        raise SystemExit("this RoboDojo cannot be told which layout to run; apply the patch that teaches it:\n"
                         f"  git -C '{robodojo}' apply '{CHECKOUT / 'scripts/robodojo-layout-ids.patch'}'")
    if not any(task["layouts"] for task in tasks.values()):
        raise SystemExit(f"{robodojo}/Assets/Eval_Layout/RoboDojo/arx_x5 holds no layouts: download RoboDojo's assets (its README)")
    if not (robodojo / "XPolicyLab/policy" / POLICY / "deploy.py").is_file():
        raise SystemExit(f"XPolicyLab/policy/{POLICY} is not linked into RoboDojo: start the board with scripts/board.sh")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--host", default="127.0.0.1", help="addresses to listen on, e.g. 127.0.0.1,192.0.2.5")
    p.add_argument("--port", type=int, default=28960)
    p.add_argument("--name", default=re.sub(r"[^A-Za-z0-9.-]", "-", socket.gethostname()), help="this machine's name")
    p.add_argument("--gpus", default="", help="the GPUs a simulator may use, e.g. 0,1 (default: any with room)")
    p.add_argument("--per-gpu", type=int, default=1, help="episodes on one GPU at most")
    p.add_argument("--max-runs", type=int, default=8, help="episodes on this machine at most")
    p.add_argument("--spare-ram", type=float, default=8.0, help="memory (GB of RAM) that stays free beside the episodes")
    p.add_argument("--peers", default="", help="managers on other machines: name=http://host:port,...")
    p.add_argument("--order", default="", help="the machines in the order in which new episodes fill them (default: this one first)")
    p.add_argument("--key-file", default="", help="the key visitors need (made when the file is not there)")
    p.add_argument("--robots", default="", help="the file that names this machine's real robots (default: config/robots.json, "
                   "when it is there)")
    p.add_argument("--results", default=str(CHECKOUT / "results"), help="where the episodes leave their records")
    p.add_argument("--idle-minutes", type=float, default=60.0, help="an episode in which no code runs for this long ends")
    args = p.parse_args()
    hosts = [h.strip() for h in args.host.split(",") if h.strip()]
    key = key_of(args.key_file)
    if not key and any(h not in LOOPBACK for h in hosts):
        raise SystemExit("an address that others can reach needs --key-file: this page runs code and simulators")
    if not MACHINE_NAME.fullmatch(args.name):
        raise SystemExit("--name: letters, digits, - and .")
    robodojo = settings_of_robodojo()
    tasks = tasks_of(robodojo) if robodojo else {}
    if robodojo:
        check_robodojo(robodojo, tasks)
    try:
        robots = robots_of(args.robots or (str(ROBOTS) if ROBOTS.exists() else ""))
        if not robodojo and not robots and not args.peers:
            raise ValueError("nothing to work with: set ROBODOJO_ROOT (config/env.sh), or name a real robot in config/robots.json")
        print(f"[board] the sandbox for the code: {check_sandbox()}", flush=True)
        peers = [Peer(name.strip(), url.strip(), key)
                 for name, _, url in (x.partition("=") for x in args.peers.split(",") if x.strip())]
        gpus = [int(g) for g in args.gpus.split(",") if g.strip()]
    except (RuntimeError, ValueError) as exc:
        raise SystemExit(str(exc)) from None
    settings = {"SKYRUA_IDLE_LIMIT_S": str(60.0 * args.idle_minutes)}
    machine = Machine(args.name, Path(args.results).resolve(), robodojo, gpus, args.per_gpu, args.max_runs, args.spare_ram,
                      settings, robots)
    manager = Manager(machine, peers, tasks, key, [n.strip() for n in args.order.split(",") if n.strip()], hosts,
                      args.idle_minutes)
    handler = type("BoundHandler", (Handler,), {"manager": manager})
    print(f"[board] {args.name}: {len(manager.tasks)} tasks, "
          + (f"robots {', '.join(f'{r.name} ({r.kind.name}, {r.url})' for r in robots.values())}, " if robots else "")
          + f"results in {machine.root}"
          + (f"; visitors need the key in {args.key_file}" if key else ""), flush=True)
    for host in hosts:
        threading.Thread(target=serve, args=(host, args.port, handler), name=f"http {host}", daemon=True).start()
    ending = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: ending.set())
    while not ending.wait(3600):
        pass
    print("[board] the manager ends; running episodes go on and are found again by the next one"
          + ("; the robots' sessions end with it" if robots else ""), flush=True)


if __name__ == "__main__":
    main()
