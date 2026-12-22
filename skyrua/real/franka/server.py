"""The service over HTTP, with the standard library, so the robot's machine needs no web framework.

    python -m skyrua.real.franka.server --sim
    python -m skyrua.real.franka.server --rig rig.json [--allow-motion] [--host 127.0.0.1] [--port 7861]

With a token (the environment variable FRANKA_TOKEN) every request needs ``Authorization: Bearer <token>``; a service
bound beyond loopback must have one.  Without one, or with an empty one, it answers to this machine's own names only, so that
a page of another site, open in a browser here, cannot reach it by a name that was made to lead here.  Ending the program
stops the arm.
"""

from __future__ import annotations

import argparse
import hmac
import ipaddress
import json
import os
import re
import signal
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

# Before numpy is imported: for these small matrices it would keep every core busy; and the huge pages that it asks the system
# for can hold up a picture for seconds on a machine whose memory is in small pieces
for name, value in (("OPENBLAS_NUM_THREADS", "2"), ("OMP_NUM_THREADS", "2"), ("MKL_NUM_THREADS", "2"), ("NUMPY_MADVISE_HUGEPAGE", "0")):
    os.environ.setdefault(name, value)

from .service import Conflict, Forbidden, FrankaService  # noqa: E402 - see above

LOOPBACK = ("127.0.0.1", "localhost", "::1")
CAMERA_IMAGE = re.compile(r"/api/cameras/([A-Za-z0-9_-]+)/image\.jpg")
#: How long the arm may take to stop before the program ends all the same (s)
ENDING_S = 10.0


def make_handler(token: str | None):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server: Server

        def log_message(self, *args) -> None:
            pass

        def _send(self, status: int, body: bytes, kind: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, value) -> None:
            self._send(status, json.dumps(value).encode(), "application/json")

        def _body(self) -> dict:
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 <= length <= 1 << 20:
                raise ValueError("too long")
            body = json.loads(self.rfile.read(length)) if length else {}
            if not isinstance(body, dict):
                raise ValueError("not an object")
            return body

        def _refusal(self) -> tuple[int, dict] | None:
            if token is not None:
                given = self.headers.get("Authorization", "")
                if not hmac.compare_digest(given.encode(), f"Bearer {token}".encode()):
                    return 401, {"detail": "a bearer token is required"}
            else:
                try:
                    name = urlsplit("//" + self.headers.get("Host", "")).hostname
                except ValueError:
                    name = None
                if name not in LOOPBACK:
                    return 403, {"detail": "without a token the service answers to http://127.0.0.1 and http://localhost only"}
            origin = self.headers.get("Origin")
            if origin and urlsplit(origin).netloc != self.headers.get("Host"):
                return 403, {"detail": "a page of another site may not ask this"}
            return None

        def _answer(self, route) -> None:
            try:
                body = self._body()
            except ValueError:
                self.close_connection = True
                self._json(400, {"detail": "the body is a JSON object of 1 MB at most"})
                return
            refusal = self._refusal()
            if refusal:
                self._json(*refusal)
                return
            url = urlsplit(self.path)
            try:
                route(url.path, parse_qs(url.query), body)
            except Conflict as exc:
                self._json(409, {"detail": str(exc)})
            except Forbidden as exc:
                self._json(403, {"detail": str(exc)})
            except (KeyError, ValueError, TypeError) as exc:
                self._json(400, {"detail": f"{type(exc).__name__}: {exc}"})
            except Exception as exc:  # noqa: BLE001 - the caller must learn why, and the service must stay up
                self._json(500, {"detail": f"{type(exc).__name__}: {exc}"})

        def _get(self, path, query, body) -> None:
            service, image = self.server.service, CAMERA_IMAGE.fullmatch(path)
            if path == "/api/state":
                self._json(200, service.state((query.get("follow") or [None])[0]))
            elif path == "/api/harness/model":
                self._json(200, service.model())
            elif image or path == "/api/live.jpg":
                camera = image.group(1) if image else service.rig.plan_camera
                self._send(200, service.jpeg(camera), "image/jpeg")
            else:
                self._json(404, {"detail": f"no {path}"})

        def _post(self, path, query, body) -> None:
            service = self.server.service
            if path == "/api/harness/observe":
                self._json(200, service.observe(body["camera"]))
            elif path == "/api/preview":
                self._json(200, service.preview(body, full=query.get("trajectory") == ["full"]))
            elif path == "/api/execute":
                self._json(200, service.execute(body))
            elif path == "/api/cancel":
                self._json(200, service.cancel())
            elif path == "/api/recover":
                self._json(200, service.recover())
            else:
                self._json(404, {"detail": f"no {path}"})

        def _put(self, path, query, body) -> None:
            if path == "/api/draft":
                self._json(200, self.server.service.put_draft(body))
            else:
                self._json(404, {"detail": f"no {path}"})

        def do_GET(self) -> None:  # noqa: N802 - the name http.server calls
            self._answer(self._get)

        def do_POST(self) -> None:  # noqa: N802
            self._answer(self._post)

        def do_PUT(self) -> None:  # noqa: N802
            self._answer(self._put)

    return Handler


class Server(ThreadingHTTPServer):
    daemon_threads = True
    service: FrankaService

    def handle_error(self, request, client_address) -> None:
        pass  # a client that hung up


def serve(service: FrankaService | None, host: str = "127.0.0.1", port: int = 7861, token: str | None = None):
    """A server not yet running; ``serve_forever`` runs it, once it has its ``service``.  Port 0 takes a free one
    (``server_port``)."""
    if not ipaddress.ip_address(host).is_loopback and not token:
        raise ValueError("a service bound beyond loopback needs a token (FRANKA_TOKEN)")
    server = Server((host, port), make_handler(token or None))
    server.service = service
    return server


def build_service(*, rig_path: str | None, sim: bool, allow_motion: bool) -> FrankaService:
    if sim:
        from .simulated import SimulatedCamera, SimulatedDriver, simulated_rig

        rig = simulated_rig()
        driver = SimulatedDriver(rig.arm())
        cameras = {name: SimulatedCamera(mount, driver) for name, mount in rig.cameras.items()}
        return FrankaService(rig, driver, cameras, allow_motion=True)
    from .cameras import RealSenseCamera
    from .driver import FrankyDriver
    from .rig import load_rig

    rig = load_rig(rig_path)
    driver = FrankyDriver(rig.robot_ip, realtime=rig.realtime, dynamics_factor=rig.dynamics_factor,
                          gripper_speed_m_s=rig.gripper_speed_m_s, grasp_force_n=rig.grasp_force_n,
                          gripper_max_width_m=rig.gripper_max_width_m, arm=rig.arm())
    cameras = {name: RealSenseCamera(mount) for name, mount in rig.cameras.items()}
    return FrankaService(rig, driver, cameras, allow_motion=allow_motion)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m skyrua.real.franka.server", description=__doc__.split("\n")[0])
    source = ap.add_mutually_exclusive_group(required=True)
    source.add_argument("--rig", help="The cell's JSON file (see skyrua.real.franka.rig)")
    source.add_argument("--sim", action="store_true", help="The kinematic simulator instead of a robot")
    ap.add_argument("--allow-motion", action="store_true",
                    help="Let the real robot move; without it the service only reads and plans")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=7861)
    args = ap.parse_args(argv)
    try:  # the address first: a service that is started twice ends here, before it comes near the robot
        server = serve(None, args.host, args.port, os.environ.get("FRANKA_TOKEN"))
    except (OSError, OverflowError, ValueError) as exc:
        raise SystemExit(f"cannot serve on {args.host}:{args.port}: {exc}") from None
    try:
        service = build_service(rig_path=args.rig, sim=args.sim, allow_motion=args.allow_motion)
    except (ImportError, OSError, RuntimeError, ValueError) as exc:
        raise SystemExit(f"cannot start: {exc}") from None
    server.service = service
    ending = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, lambda *_: ending.set())
    threading.Thread(target=server.serve_forever, name="http", daemon=True).start()
    print(f"{service.driver.name}{'' if service.allow_motion else ', read-only'}: serving on {args.host}:{server.server_port}",
          flush=True)
    while not ending.wait(3600):
        pass
    if service.close(ENDING_S):
        return 0
    print(f"the arm has not stopped within {ENDING_S:g} s and may still be moving: use the stop at the robot", file=sys.stderr, flush=True)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
