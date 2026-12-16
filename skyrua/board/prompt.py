"""What the board tells whoever writes the code (the texts are in ``prompts/``).

``full(kind)`` describes the rules, the world, the ``robot`` calls and how to work with them, for an agent; ``quick(lang,
kind)`` has the calls on one screen; ``manual(lang)`` is how to use the board.  ``kind`` is "" for RoboDojo's robot, or one of the
real robots' kinds, whose texts are in a folder of that name.
"""

from __future__ import annotations

from pathlib import Path

from ..real.kinds import KINDS

PROMPTS = Path(__file__).resolve().parents[2] / "prompts"
PARTS = ("01_rules", "02_world", "03_api", "04_seeing", "05_acting", "06_checking")


def full(kind: str = "") -> str:
    return "\n".join(_read(name, kind) for name in PARTS)


def quick(lang: str = "en", kind: str = "") -> str:
    return _read("quick." + _lang(lang), kind)


def manual(lang: str = "en", idle_minutes: float = 60.0, *, robodojo: bool = True, robots: bool = False) -> str:
    """How to use the board: with RoboDojo's robot, with a real one, or both."""
    parts = [name for name, there in (("manual", robodojo), ("manual_robots", robots)) if there]
    return "\n".join(_read(f"{part}.{_lang(lang)}") for part in parts).replace("{idle}", f"{idle_minutes:g}")


def _lang(lang: str) -> str:
    return "zh" if lang == "zh" else "en"


def _read(name: str, kind: str = "") -> str:
    if kind:
        KINDS[kind]  # no other folder is read
    return (PROMPTS / kind / f"{name}.md").read_text(encoding="utf-8").strip() + "\n"
