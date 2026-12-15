"""What the board tells whoever writes the code (the texts are in ``prompts/``).

``full()`` describes the page, the rules, the world, the ``robot`` calls and how to work with them, for an agent;
``quick(lang)`` has the calls on one screen; ``manual(lang)`` is how to use the board.
"""

from __future__ import annotations

from pathlib import Path

PROMPTS = Path(__file__).resolve().parents[2] / "prompts"
PARTS = ("01_rules", "02_world", "03_api", "04_seeing", "05_acting", "06_checking")


def full() -> str:
    return "\n".join(_read(name) for name in PARTS)


def quick(lang: str = "en") -> str:
    return _read("quick." + _lang(lang))


def manual(lang: str = "en", idle_minutes: float = 60.0) -> str:
    return _read("manual." + _lang(lang)).replace("{idle}", f"{idle_minutes:g}")


def _lang(lang: str) -> str:
    return "zh" if lang == "zh" else "en"


def _read(name: str) -> str:
    return (PROMPTS / f"{name}.md").read_text(encoding="utf-8").strip() + "\n"
