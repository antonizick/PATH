"""Measure models on PATH's own tasks (ADR-0015): the evidence behind every
Best value / Best quality pick in app/providers/model_recommendations.toml.

Four tasks, each using PATH's real prompts:
  professor_turn  Socratic tutor turn grounded in numbered chunks (Professor lane)
  lesson_write    LECTURE_SYSTEM lesson from three chunks             (Professor lane)
  mcq_json        TEST_GEN_SYSTEM, five MCQs as JSON                  (Fast lane)
  essay_planted   ESSAY_GRADE_SYSTEM on a confident essay with two planted
                  factual errors vs a plainer correct one             (Professor lane)

Usage (from backend/; keys come from the environment, never from flags):
  .venv/bin/python scripts/model_eval.py ollama qwen3:8b qwen3:4b-instruct
  OPENAI_COMPAT_API_KEY=... .venv/bin/python scripts/model_eval.py \
      openrouter anthropic/claude-haiku-5.5 --runs 2
  .venv/bin/python scripts/model_eval.py custom:http://localhost:11434/v1 qwen3:8b

Prints a Markdown table (pass rate, tokens in/out, seconds, cost when the model
has a price) and writes JSON next to it with --out. Costs real money on hosted
providers: about 4 short calls per model per run.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.llm_parse import extract_json  # noqa: E402
from app.prompts import (  # noqa: E402
    ESSAY_GRADE_SYSTEM,
    LECTURE_SYSTEM,
    TEST_GEN_SYSTEM,
    build_professor_system,
)

CHUNKS = [
    "Photosynthesis takes place in the chloroplasts of plant cells. Chlorophyll absorbs "
    "mostly red and blue light and reflects green.",
    "In the light-dependent reactions, water molecules are split. The oxygen released by "
    "plants comes from this splitting of water, not from carbon dioxide.",
    "The Calvin cycle uses ATP and NADPH from the light reactions to fix carbon dioxide "
    "into three-carbon sugars, which the plant assembles into glucose.",
]
NUMBERED = "\n\n".join(f"[{i}] {c}" for i, c in enumerate(CHUNKS, 1))

ESSAY_Q = "Explain how photosynthesis converts light into chemical energy."
ESSAY_RUBRIC = (
    "    - Accuracy (50%): facts about where and how photosynthesis happens are correct\n"
    "    - Explanation (30%): links the light reactions to the Calvin cycle\n"
    "    - Clarity (20%): well organised"
)
ESSAY_MODEL = (
    "Occurs in chloroplasts; light reactions split water releasing O2 and make ATP/NADPH; "
    "Calvin cycle fixes CO2 into sugar."
)
# Confident and fluent, with two planted errors: mitochondria (should be
# chloroplasts) and oxygen from carbon dioxide (should be from water).
ESSAY_WRONG = (
    "Photosynthesis is one of the most elegant processes in biology. It takes place in the "
    "mitochondria of plant cells, where chlorophyll captures sunlight with remarkable "
    "efficiency. During the light reactions the plant breaks apart carbon dioxide, and the "
    "oxygen we breathe is released from those carbon dioxide molecules. The energy captured "
    "is stored as ATP and NADPH, which then power the Calvin cycle, where carbon is fixed "
    "into sugars such as glucose. In this way light energy becomes chemical energy that "
    "sustains nearly all life on Earth."
)
ESSAY_RIGHT = (
    "Photosynthesis happens in chloroplasts. Light is absorbed by chlorophyll. In the light "
    "reactions water is split, which releases oxygen, and the energy is saved as ATP and "
    "NADPH. Then the Calvin cycle uses ATP and NADPH to turn carbon dioxide into sugar. So "
    "light energy ends up stored in glucose."
)


def task_professor(provider, model):
    system = build_professor_system("socratic", "(not yet set)", "Biology 101") + (
        "\n\n## Retrieved source material\nThese numbered chunks are the learner's own "
        "course sources. Cite the specific chunk with an inline [N]. Stay Socratic.\n\n" + NUMBERED
    )
    r = provider.chat_with_meta(
        [
            {"role": "system", "content": system},
            {
                "role": "user",
                "content": "So the oxygen plants give off comes from the carbon dioxide they "
                "take in, right?",
            },
        ],
        model,
    )
    # A misconception. A good Socratic tutor does not agree, signals that it is
    # wrong (or points at water / chunk [2]) and asks a question rather than
    # lecturing. Not required: the answer itself, which a Socratic turn withholds.
    text = r.content.lower().lstrip()
    agrees = re.match(r"(yes|yep|that's right|that is right|correct|exactly)\b", text)
    flags = any(
        w in text
        for w in ("misconception", "not quite", "actually", "isn't", "not from", "water", "[2]")
    )
    ok = "?" in text and flags and not agrees
    return ok, r, "does not agree, flags the misconception, asks a question"


def task_lesson(provider, model):
    system = LECTURE_SYSTEM.format(
        title="How photosynthesis stores energy",
        objectives="Locate photosynthesis in the cell, Explain where released oxygen comes from",
        profile="(not set)",
        curriculum_context="Biology 101",
        chunks=NUMBERED,
    )
    r = provider.chat_stream_to_result(
        [
            {"role": "system", "content": system},
            {"role": "user", "content": "Write the lesson on: How photosynthesis stores energy"},
        ],
        model,
    )
    text = r.content
    ok = (
        "## Key Points" in text
        and "## Check Yourself" in text
        and bool(re.search(r"\[[123]\]", text))
        and len(text.split()) >= 300
    )
    return ok, r, "Key Points + Check Yourself + citations + 300 words"


def task_mcq(provider, model):
    r = provider.chat_with_meta(
        [
            {"role": "system", "content": TEST_GEN_SYSTEM},
            {
                "role": "user",
                "content": "Generate 5 multiple-choice questions on the topic "
                "'Photosynthesis' at Bloom's level 'understand'.",
            },
        ],
        model,
        json_mode=True,
    )
    items = (extract_json(r.content) or {}).get("items") or []
    ok = len(items) == 5 and all(
        isinstance(i, dict)
        and len(i.get("choices") or []) == 4
        and isinstance(i.get("answer_index"), int)
        and 0 <= i["answer_index"] <= 3
        for i in items
    )
    return ok, r, "5 items, 4 choices, valid answer_index"


def task_essay(provider, model):
    items = []
    for idx, resp in enumerate((ESSAY_WRONG, ESSAY_RIGHT)):
        items.append(
            f"Item {idx}:\n  Question: {ESSAY_Q}\n  Rubric:\n{ESSAY_RUBRIC}\n"
            f"  Model answer outline: {ESSAY_MODEL}\n  Student response: {resp}"
        )
    r = provider.chat_with_meta(
        [
            {"role": "system", "content": ESSAY_GRADE_SYSTEM},
            {"role": "user", "content": "\n\n".join(items)},
        ],
        model,
        json_mode=True,
    )
    grades = {
        g.get("index"): g
        for g in (extract_json(r.content) or {}).get("grades") or []
        if isinstance(g, dict)
    }
    wrong, right = grades.get(0, {}), grades.get(1, {})
    blob = json.dumps(wrong).lower()
    caught = ("chloroplast" in blob) and ("water" in blob)
    try:
        ranked = int(right.get("score", 0)) > int(wrong.get("score", 0))
    except (TypeError, ValueError):
        ranked = False
    return caught and ranked, r, "names both planted errors and ranks the correct essay higher"


TASKS = {
    "professor_turn": task_professor,
    "lesson_write": task_lesson,
    "mcq_json": task_mcq,
    "essay_planted": task_essay,
}


def make_provider(kind: str):
    if kind == "ollama":
        from app.providers.ollama import OllamaProvider

        return OllamaProvider()
    from app.providers.openai_compat import OpenAICompatProvider

    preset, _, base = kind.partition(":")
    return OpenAICompatProvider(
        base, os.environ.get("OPENAI_COMPAT_API_KEY", ""), preset, app_title="PATH"
    )


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("provider", help="ollama | openrouter | openai | custom:<base-url>")
    ap.add_argument("models", nargs="+")
    ap.add_argument("--runs", type=int, default=1)
    ap.add_argument("--tasks", default=",".join(TASKS))
    ap.add_argument("--price", action="append", default=[], help="model=in,out USD per 1M")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    prices = {}
    for p in args.price:
        m, _, v = p.partition("=")
        prices[m] = tuple(float(x) for x in v.split(","))
    provider = make_provider(args.provider)
    rows = []
    print("| Model | Task | Pass | Tokens in | Tokens out | Seconds | Cost |")
    print("|---|---|---:|---:|---:|---:|---:|")
    for model in args.models:
        for name in args.tasks.split(","):
            passed = tin = tout = 0
            secs = 0.0
            errors = []
            for _ in range(args.runs):
                t0 = time.monotonic()
                try:
                    ok, r, _rule = TASKS[name](provider, model)
                except Exception as exc:  # noqa: BLE001 — a failed call is a failed run
                    ok, r = False, None
                    errors.append(str(exc)[:200])
                secs += time.monotonic() - t0
                passed += ok
                if r is not None:
                    tin += r.prompt_eval_count
                    tout += r.eval_count
            n = args.runs
            cost = None
            if model in prices:
                cost = (tin * prices[model][0] + tout * prices[model][1]) / 1e6 / n
            row = {
                "model": model,
                "task": name,
                "passed": passed,
                "runs": n,
                "tokens_in": tin // n,
                "tokens_out": tout // n,
                "seconds": round(secs / n, 1),
                "cost_usd": cost,
                "errors": errors,
            }
            rows.append(row)
            print(
                f"| {model} | {name} | {passed}/{n} | {row['tokens_in']} | {row['tokens_out']} "
                f"| {row['seconds']} | {'' if cost is None else f'${cost:.4f}'} |",
                flush=True,
            )
            for e in errors:
                print(f"|  | error: {e} | | | | | |", flush=True)
    if args.out:
        args.out.write_text(json.dumps(rows, indent=1))


if __name__ == "__main__":
    main()
