"""The kinds of robot that the board can work with, and what a service's ``/api/state`` says about its robot.

The two kinds of service answer the same requests, but each in its own words: URAI tells with ``motion_allowed`` what the
FR3's service calls ``read_only``, it calls its simulator's mode "real" too (only the name tells), and it has an enable
switch and a control mode for each arm where the FR3 has a list of errors.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Kind:
    name: str
    title: tuple[str, str]  # what it is, in Chinese and in English
    proxy: str  # the ``robot`` of the cells, as module:class
    calls: tuple[str, ...]
    cameras: dict[str, str]  # the cells' names of the cameras, the main one first, and the service's
    plan_camera: str  # the one whose pictures the motions are planned against (a cells' name)
    pictures: dict[str, str]  # where the service gives each camera's picture as a JPEG
    stream: str  # where it gives the main camera's as a motion picture ("": it has none)
    #: the cameras whose JPEG is a full RGB-D capture, taken in turns with what the robot's own control does: not asked for
    #: while it moves
    slow_pictures: tuple[str, ...]
    gentle_m_s: float  # goto(gentle=True) goes no faster than this
    token_env: str  # the environment variable with the service's token, unless the robots' file names another

    def hint(self, angles: tuple[float, float, float], height_m: float, side_deg: float) -> str:
        """What may be amiss with a pose that has no plan ("" when nothing comes to mind): the hand's angles, how high over the
        table it is asked for, and how far to the left of the arm's base, seen from there (degrees)."""
        pitch, yaw, roll = angles
        if self.name == "urai" and pitch > 75 and height_m > 0.15:
            return ("this arm points straight down only up to about 0.15 m above the table: higher up tilt the hand, e.g. pitch=60, "
                    "yaw=-90, roll=180")
        if pitch < 75 and abs(yaw) < 20:
            return "with a tilted hand yaw=0 points to the robot's left; forward is yaw=-90" + \
                (" with roll=180" if self.name == "urai" else "")
        if self.name == "urai" and pitch < 75 and abs(yaw + 90) < 45 and abs(roll) < 90:
            return "forward (yaw=-90) this arm needs roll=180"
        if self.name == "urai" and pitch > 75 and (abs(yaw) < 45 and side_deg > 25 or abs(yaw) > 135 and side_deg < -25):
            side, other = ("left", 180) if side_deg > 0 else ("right", 0)
            return (f"so far to the arm's {side} the wrist runs out of turn with yaw={yaw:.0f}: try yaw={other}, which closes the "
                    "fingers along the same line, or yaw=90")
        return ""


CALLS = ("goto", "gripper", "home", "wait", "to_world", "to_pixel", "task", "state", "image", "look", "camera")

KINDS = {kind.name: kind for kind in (
    Kind("urai", ("双臂 PiPER-X（URAI）", "two-arm PiPER-X (URAI)"), "skyrua.real.proxy:TwoArms", (*CALLS, "both"),
         {"head": "head", "left_wrist": "hand_left", "right_wrist": "hand_right"}, "head",
         {"left_wrist": "/api/wrist/left/image.jpg", "right_wrist": "/api/wrist/right/image.jpg"}, "/api/live.mjpg",
         ("left_wrist", "right_wrist"), 0.05, "URAI_TOKEN"),
    Kind("franka", ("单臂 Franka Research 3", "single-arm Franka Research 3"), "skyrua.real.proxy:OneArm", CALLS,
         {"external": "external", "wrist": "wrist"}, "external",
         {"external": "/api/cameras/external/image.jpg", "wrist": "/api/cameras/wrist/image.jpg"}, "", (), 0.03, "FRANKA_TOKEN"),
)}


# -- /api/state ------------------------------------------------------------------------------------------
def going_on(status: dict) -> bool:
    """Something is being planned or runs, whoever asked for it."""
    return status["execution"].get("state") in ("running", "cancelling", "planning") or \
        bool((status.get("task_queue") or {}).get("active"))


def simulated(status: dict) -> bool:
    backend = status["backend"]
    return backend.get("mode") != "real" or str(backend.get("name", "")).lower().startswith("simulat")


def read_only(status: dict) -> bool:
    backend = status["backend"]
    return bool(backend.get("read_only", not backend.get("motion_allowed", True)))


def refuses_motion(status: dict) -> str:
    """Why the service will not move its robot at all ("" when it will)."""
    return "the robot's service was started to read and plan only: it moves nothing" if read_only(status) else ""


def teaching_arms(status: dict) -> list[str]:
    return [arm for arm, s in status["arms"].items() if "TEACH" in str(s.get("ctrl_mode", ""))]


def can_take_over(status: dict) -> bool:
    return (bool(teaching_arms(status)) and not (going_on(status) or simulated(status) or read_only(status))
            and status.get("auto_prepare", {}).get("restore_can") is True
            and not (status["backend"].get("health") or {}).get("has_errors")
            and all(s["enabled"] and ("CAN" in s["ctrl_mode"] or "TEACH" in s["ctrl_mode"])
                    for s in status["arms"].values()))


def trouble_of(status: dict) -> tuple[str, str] | None:
    """What keeps the robot from moving until somebody has seen to it, at the robot: in Chinese and in English."""
    health = status["backend"].get("health") or {}
    if health.get("has_errors"):
        return (f"机器人自己停下了（碰撞或故障：{health.get('errors')}）。要由现场的人先恢复，重试没有用；恢复后再按「继续」。",
                f"The robot has stopped itself ({health.get('errors')}). A person must recover it at the robot first, trying again does "
                "not help; then press Go on.")
    for arm, state in status["arms"].items():
        chinese, which = {"left": ("左臂", "the left arm"), "right": ("右臂", "the right arm")}.get(arm, ("手臂", "the arm"))
        mode = str(state.get("ctrl_mode", "CAN"))
        if not state.get("enabled", True):
            said = f"（{state['mode']}）" if state.get("mode") else ""
            return (f"{chinese}没有使能{said}。请现场的人检查并恢复，再按「继续」。",
                    f"{which.capitalize()} is switched off (not enabled{': ' + state['mode'] if said else ''}). A person must see to it at the "
                    "robot; then press Go on.")
        if "CAN" not in mode and "TEACH" not in mode:
            return (f"{chinese}不在电脑控制之下（{mode}）。请现场的人检查并恢复，再按「继续」。",
                    f"{which.capitalize()} is not under the computer's control ({mode}). A person must see to it at the robot; then press "
                    "Go on.")
    teaching = teaching_arms(status)
    if teaching:
        zh = "双臂" if len(teaching) == 2 else {"left": "左臂", "right": "右臂"}.get(teaching[0], "手臂")
        en = "Both arms" if len(teaching) == 2 else f"The {teaching[0]} arm"
        mode = status["arms"][teaching[0]]["ctrl_mode"]
        if can_take_over(status):
            return (f"{zh}处于示教模式（{mode}）。请松手并离开活动范围，再点「原位接管」。",
                    f"{en} in teach mode ({mode}). Release the arms and stand clear before taking control.")
        return (f"{zh}处于示教模式（{mode}）。请先在现场恢复 CAN 控制，再按「继续」。",
                f"{en} in teach mode ({mode}) for guidance by hand. Return control at the robot, then press Go on.")
    return None
