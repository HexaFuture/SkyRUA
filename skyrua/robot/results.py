"""Result types the ``robot.*`` calls return.

They are plain data: they travel from the host to the sandboxed worker, and four of them (Spot,
ArmStatus, Move, PlannedGrip) also back, as the arguments of a call.  They print as one compact line
or a few: what is printed is what gets read, so the important facts come first and warnings lead.
"""

from __future__ import annotations

from dataclasses import dataclass, field


def _xyz(v) -> str:
    return "(" + ", ".join(f"{float(a):.3f}" for a in v) + ")"


def _deg(v) -> str:
    v = float(v)
    return f"{v:.0f}" if v != v or v in (float("inf"), float("-inf")) else str(round(v))  # no "-0"


def _steps_note(used: int | None) -> str:
    return "" if used is None else f"  [{used} steps used]"


class NotFound(Exception):
    """Raised when the position of a point that was not found is used."""


# -- motion ----------------------------------------------------------------------------------------
@dataclass
class Move:
    arm: str
    reached: bool
    moved: bool
    target: tuple[float, float, float]
    target_angles: tuple[float, float, float]
    at: tuple[float, float, float]
    angles: tuple[float, float, float]
    err_mm: float = 0.0
    err_deg: float = 0.0
    steps: int = 0
    path: str = ""
    blocked: bool = False
    dropped: bool = False  # what the gripper held slipped out on the way
    lag_mm: float = 0.0  # how far the grasp point ended behind its command (BLOCKED above 5 mm)
    skipped: int = 0  # actions of the plan not sent: it stopped early (stalled, or what it held slipped out)
    halt: str = ""  # 'Blocked' or 'Dropped': the error the call raises so that the rest of the cell does not run
    dry_run: bool = False
    notes: list[str] = field(default_factory=list)
    alternatives: list[str] = field(default_factory=list)
    held_m: float | None = None  # the gap between the pads at the end when the hand holds something (m)
    #: dry runs: the id a reachable one is kept under, for a dry run after it (goto(..., dry_run=this Move));
    #: and whether this one started where an earlier one left the arm
    chain: int | None = None
    after: bool = False
    steps_used: int | None = None  # in the episode so far

    @property
    def ok(self) -> bool:
        return self.reached and not self.blocked and not self.dropped

    def __repr__(self) -> str:
        p, y, r = self.angles
        pose = f"{_xyz(self.at)} pitch {_deg(p)} yaw {_deg(y)} roll {_deg(r)}"
        tp, ty, tr = self.target_angles
        goal = f"{_xyz(self.target)} pitch {_deg(tp)} yaw {_deg(ty)} roll {_deg(tr)}"
        end = _steps_note(self.steps_used)
        if self.held_m is not None:
            end = f"  holding ~{100 * self.held_m:.1f} cm" + end
        if self.dry_run:
            head = f"Move {self.arm} (dry run{', continued' if self.after else ''}): " + (
                f"reachable, {self.steps} steps by {self.path}" if self.reached else "NOT reachable"
            )
            lines = [head + f"  target {goal}"]
        elif not self.moved:
            lines = [f"Move {self.arm}: NOT executed — target {goal}"]
        elif self.reached and not self.blocked:
            lines = [f"Move {self.arm}: at {pose}  ±{self.err_mm:.0f} mm {self.err_deg:.0f}°  "
                     f"{self.steps} steps ({self.path}){end}"]
        else:
            what = "BLOCKED" if self.blocked else "short of target"
            lines = [f"Move {self.arm}: {what} — at {pose}, {self.err_mm:.0f} mm / {self.err_deg:.0f}° "
                     f"from {goal}  {self.steps} steps{end}"]
        lines += [f"  note: {n}" for n in self.notes]
        if self.alternatives:
            lines.append("  reachable instead: " + "; ".join(self.alternatives))
        return "\n".join(lines)

    __str__ = __repr__


@dataclass
class Grip:
    arm: str
    opening: float
    width_m: float
    holding: bool | None
    steps: int = 0
    goal: float = 1.0
    notes: list[str] = field(default_factory=list)
    # 'Blocked': an open that left the fingers on what they held, or a close not done; the call raises it
    halt: str = ""
    refused: bool = False  # a close not done (the fingertips rest on something): the fingers did not move
    steps_used: int | None = None

    def __repr__(self) -> str:
        if self.refused:
            state = f"NOT closed (still open {self.opening:.2f})"
        elif self.goal <= 0.05:
            if self.holding:
                state = f"closed on something ~{100 * self.width_m:.1f} cm wide (holding)"
            elif self.holding is None:
                state = f"the fingers did not close (still ~{100 * self.width_m:.1f} cm apart)"
            else:
                state = "closed fully (empty - unless it is something thin like cloth or paper: check a picture)"
        else:
            state = f"open {self.opening:.2f} (gap ~{100 * self.width_m:.1f} cm)"
        lines = [f"Grip {self.arm}: {state}  {self.steps} steps{_steps_note(self.steps_used)}"]
        lines += [f"  note: {n}" for n in self.notes]
        return "\n".join(lines)

    __str__ = __repr__


@dataclass
class Both:
    """robot.both(): both arms moved in one plan (the real two-arm robot)."""

    left: Move | Grip | None
    right: Move | Grip | None
    steps: int = 0  # of the longer motion: the arms moved at once
    steps_used: int | None = None

    @property
    def ok(self) -> bool:
        return all(part.ok for part in (self.left, self.right) if isinstance(part, Move))

    def __repr__(self) -> str:
        lines = [repr(part) for part in (self.left, self.right) if part is not None]
        return "\n".join([*lines, f"Both: {self.steps} steps together{_steps_note(self.steps_used)}"])

    __str__ = __repr__


@dataclass
class PlannedGrip:
    """robot.gripper(..., dry_run=...): a gripper change planned, not done."""
    arm: str
    opening: float
    steps: int = 0  # what it is counted at (a gripper change takes about 5-7 steps)
    reached: bool = True
    dry_run: bool = True
    chain: int | None = None  # the id it is kept under, for a dry run after it
    after: bool = False  # planned where an earlier dry run left the arm

    def __repr__(self) -> str:
        head = f"Grip {self.arm} (dry run{', continued' if self.after else ''}): "
        if self.opening <= 0.05:
            return (head + f"close, about {self.steps} steps - supposed to catch what is between the fingers: "
                    "dry runs after it carry it")
        return head + f"open {self.opening:.2f}, about {self.steps} steps"

    __str__ = __repr__


@dataclass
class Homing:
    arms: dict[str, tuple[float, float]]  # arm -> (distance mm, turn deg) from its start pose
    steps: int = 0
    notes: list[str] = field(default_factory=list)
    dropped: bool = False  # what a gripper held slipped out on the way
    steps_used: int | None = None

    @property
    def ok(self) -> bool:
        return all(d <= 10.0 and t <= 3.0 for d, t in self.arms.values()) and not self.dropped

    def __repr__(self) -> str:
        parts = []
        for arm, (d, t) in self.arms.items():
            parts.append(f"{arm} home" if d <= 10.0 and t <= 3.0 else f"{arm} {d:.0f} mm / {t:.0f}° from home")
        lines = ["Home: " + ", ".join(parts) + f"  {self.steps} steps{_steps_note(self.steps_used)}"]
        lines += [f"  note: {n}" for n in self.notes]
        return "\n".join(lines)

    __str__ = __repr__


@dataclass
class Waited:
    steps: int
    step_s: float = 0.04  # simulated seconds of a step
    steps_used: int | None = None

    def __repr__(self) -> str:
        return f"Waited {self.steps} steps ({self.step_s * self.steps:.2f} s){_steps_note(self.steps_used)}"

    __str__ = __repr__


# -- points and pictures -----------------------------------------------------------------------------
@dataclass
class Spot:
    """A world point recovered from a picture point."""

    xyz: tuple[float, float, float] | None
    cam: str
    px: tuple[float, float]
    source: str
    gap_mm: float | None = None
    angle_deg: float | None = None
    warning: str | None = None
    others: list[str] = field(default_factory=list)
    mm_per_px: float | None = None  # how far one pixel of picking error moves the point

    def __iter__(self):
        if self.xyz is None:
            raise NotFound(f"no world point for {self.cam} {self.px}: {self.warning}")
        return iter(self.xyz)

    def __getitem__(self, i):
        if self.xyz is None:
            raise NotFound(f"no world point for {self.cam} {self.px}: {self.warning}")
        return self.xyz[i]

    def __len__(self):
        return 3

    def __repr__(self) -> str:
        if self.xyz is None:
            return f"Spot {self.cam} ({self.px[0]:.0f}, {self.px[1]:.0f}): NONE — {self.warning}"
        warn = f"  ⚠ {self.warning}" if self.warning else ""
        extra = ""
        if self.gap_mm is not None:
            extra = f"  rays {self.gap_mm:.1f} mm apart, {self.angle_deg:.0f}° between them"
        if self.mm_per_px is not None:
            extra += f"  (~{self.mm_per_px:.1f} mm per pixel)"
        lines = [f"Spot {_xyz(self.xyz)} from {self.cam} ({self.px[0]:.0f}, {self.px[1]:.0f}) on {self.source}{extra}{warn}"]
        lines += [f"  also: {o}" for o in self.others]
        return "\n".join(lines)

    __str__ = __repr__


@dataclass
class Picture:
    """What ``look`` attached to the cell's result."""

    cams: list[str]
    what: str
    notes: list[str] = field(default_factory=list)

    def __repr__(self) -> str:
        lines = [f"[picture attached: {self.what}]"]
        lines += [f"  note: {n}" for n in self.notes]
        return "\n".join(lines)

    __str__ = __repr__


@dataclass
class CameraInfo:
    name: str
    width: int
    height: int
    focal_px: float
    center_px: tuple[float, float]
    position: tuple[float, float, float]
    rotation: list[list[float]]  # camera-to-world; the camera looks along its -z, image up is +y
    #: the vertical focal length and the intrinsic matrix
    fy_px: float | None = None
    k: list[list[float]] | None = None

    def __repr__(self) -> str:
        return (f"Camera {self.name}: {self.width}x{self.height}, focal {self.focal_px:.1f} px, "
                f"at {_xyz(self.position)}, looking {_xyz([-v[2] for v in self.rotation])}")

    __str__ = __repr__


# -- the robot and the task --------------------------------------------------------------------------
@dataclass
class ArmStatus:
    arm: str
    at: tuple[float, float, float]
    angles: tuple[float, float, float]
    gripper: float
    goal: float
    holding: bool | None
    joints: tuple[float, ...]
    home_dist_m: float
    home_turn_deg: float
    width_m: float | None = None  # the gap between the pads when closed on something (m)
    point: str = "grasp point"  # what ``at`` is called: on the real robots "TCP"

    @property
    def xyz(self):
        return self.at

    def __repr__(self) -> str:
        p, y, r = self.angles
        if self.goal <= 0.05:
            grip = ("closed, holding" + (f" ~{100 * self.width_m:.1f} cm" if self.width_m is not None else "")
                    if self.holding else "closed fully (empty, or something thin)"
                    if self.holding is not None else "closed, but the fingers stayed about fully open (blocked?)")
        else:
            grip = f"open {self.gripper:.2f}"
        home = "home" if self.home_dist_m < 0.01 and self.home_turn_deg < 3 else \
            f"{100 * self.home_dist_m:.0f} cm / {self.home_turn_deg:.0f}° from home"
        return (f"{self.arm}: {self.point} {_xyz(self.at)} pitch {_deg(p)} yaw {_deg(y)} roll {_deg(r)}  "
                f"gripper {grip}  ({home})")

    __str__ = __repr__


@dataclass
class Status:
    step: int | None  # the steps used so far
    arms: dict[str, ArmStatus]

    def __getitem__(self, arm: str) -> ArmStatus:
        return self.arms[arm]

    @property
    def left(self) -> ArmStatus:
        return self.arms["left"]

    @property
    def right(self) -> ArmStatus:
        return self.arms["right"]

    def __repr__(self) -> str:
        used = [] if self.step is None else [f"{self.step} steps used"]
        return "\n".join(used + [repr(a) for a in self.arms.values()])

    __str__ = __repr__


@dataclass
class TaskInfo:
    instruction: str
    step: int | None  # the steps used so far
    start: dict[str, tuple[tuple[float, float, float], tuple[float, float, float]]]
    facts: list[str] = field(default_factory=list)  # about a real robot, one per line
    point: str = "grasp point"

    def __repr__(self) -> str:
        lines = [f"Task: {self.instruction}", *self.facts]
        if self.step is not None:
            lines.append(f"Steps used: {self.step}")
        for arm, (xyz, ang) in self.start.items():
            lines.append(f"Start pose {arm}: {self.point} {_xyz(xyz)} pitch {_deg(ang[0])} yaw {_deg(ang[1])} "
                         f"roll {_deg(ang[2])}")
        return "\n".join(lines)

    __str__ = __repr__
