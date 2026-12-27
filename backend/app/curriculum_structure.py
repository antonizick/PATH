"""Shape check for a curriculum ``structure`` (modules -> lessons -> objectives).

Small models sometimes return JSON that parses but is not a curriculum: a lesson
emitted as a module, modules with no lessons, one objective-less lesson per module.
``check_structure`` lists what is wrong in plain words so the caller can retry with
the error, fall back to the last good draft, or warn the learner. It never edits.

Shared by the Designer finalize path, synthesis from sources and JSON import.
"""

from __future__ import annotations

from typing import Any


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def check_structure(structure: Any, *, require_objectives: bool = True) -> list[str]:
    """Problems that make ``structure`` unusable as a curriculum; ``[]`` when well formed."""
    if not isinstance(structure, dict):
        return ["the outline is not a JSON object"]
    modules = structure.get("modules")
    if not isinstance(modules, list) or not modules:
        return ["there are no modules"]

    problems: list[str] = []
    flat = True  # every module is a single lesson that repeats the module's own title
    for m_idx, mod in enumerate(modules, 1):
        if not isinstance(mod, dict):
            problems.append(f"module {m_idx} is not an object")
            flat = False
            continue
        m_title = _text(mod.get("title"))
        label = f"module {m_idx}" + (f" ({m_title})" if m_title else "")
        if not m_title:
            problems.append(f"{label} has no title")
        lessons = mod.get("lessons")
        if not isinstance(lessons, list) or not lessons:
            problems.append(f"{label} has no lessons")
            flat = False
            continue
        if (
            len(lessons) != 1
            or _text(lessons[0].get("title") if isinstance(lessons[0], dict) else "").lower()
            != m_title.lower()
        ):
            flat = False
        for l_idx, lesson in enumerate(lessons, 1):
            if not isinstance(lesson, dict):
                problems.append(f"{label}, lesson {l_idx} is not an object")
                continue
            if not _text(lesson.get("title")):
                problems.append(f"{label}, lesson {l_idx} has no title")
            objectives = lesson.get("objectives")
            if require_objectives and (
                not isinstance(objectives, list)
                or not any(_text(o) for o in objectives)
                or not all(isinstance(o, str) for o in objectives)
            ):
                problems.append(f"{label}, lesson {l_idx} has no objectives")
    if len(modules) > 1 and flat:
        problems.append("every module is one lesson with the same title (the outline is flat)")
    return problems


def last_good_structure(messages: list[dict[str, Any]]) -> Any:
    """The newest ``structure_snapshot`` in a stored design session that passes the check."""
    for msg in reversed(messages):
        snap = msg.get("structure_snapshot")
        if snap is not None and not check_structure(snap):
            return snap
    return None


if __name__ == "__main__":
    good = {
        "modules": [
            {"title": "A", "lessons": [{"title": "A1", "objectives": ["Explain x"]}]},
            {"title": "B", "lessons": [{"title": "B1", "objectives": ["Apply y"]}]},
        ]
    }
    assert check_structure(good) == []
    assert "no lessons" in check_structure({"modules": [{"title": "A", "objectives": ["x"]}]})[0]
    flat = {"modules": [{"title": t, "lessons": [{"title": t, "objectives": ["o"]}]} for t in "AB"]}
    assert "flat" in check_structure(flat)[0]
    assert check_structure({"modules": []}) == ["there are no modules"]
    print("curriculum_structure: ok")
