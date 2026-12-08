"""Shared helpers for the external-dataset importers (scripts/import/*.py).

Output schema (one JSON object per line), as consumed by uzbench/tasks.py:
    {"id", "category", "source", "input", "target", "choices"?}
MCQ rows: target is a single letter "A".."Z" indexing into `choices`.
"""

from __future__ import annotations

import argparse
import re
import json
import string
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LETTERS = string.ascii_uppercase


def base_parser(description: str, default_out: str) -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=description)
    p.add_argument("--out", default=default_out, help=f"output JSONL (default: {default_out})")
    p.add_argument("--limit", type=int, default=None, help="write at most N rows (first N, deterministic)")
    return p


def resolve_out(path: str) -> Path:
    p = Path(path)
    if not p.is_absolute():
        p = ROOT / p
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def letter(index: int) -> str:
    return LETTERS[index]


def mcq_row(id_: str, category: str, source: str, question: str, choices: list[str], answer_idx: int) -> dict | None:
    """Returns None (row skipped, with a warning) for ambiguous rows with duplicate choices."""
    choices = [str(c).strip() for c in choices]
    # some upstream rows embed their own labels ("A) 3", "B) 2", ...); the MCQ solver
    # adds letters itself, so strip them - only when every choice carries ITS OWN letter.
    if all(c[:3] in (f"{letter(i)}) ", f"{letter(i)}. ") for i, c in enumerate(choices)):
        choices = [c[3:].strip() for c in choices]
    else:
        # a single choice labelled with its own letter ("A)1-c, ...") leaks its position - strip it
        choices = [
            (re.sub(rf"^{letter(i)}[).]\s*", "", c, count=1) or c) if re.match(rf"^{letter(i)}[).]", c) else c
            for i, c in enumerate(choices)
        ]
    if len(set(choices)) < len(choices):  # exact: uzlib tests capitalisation
        print(f"WARNING: {id_}: duplicate choices {choices!r} - row skipped (ambiguous)", file=sys.stderr)
        return None
    # broken upstream rows are skipped with a warning (not fatal), so one bad row
    # does not stop a whole import
    problem = None
    if not question.strip():
        problem = "empty question"
    elif any(not c for c in choices):
        problem = f"empty choice in {choices!r}"
    elif not 0 <= answer_idx < len(choices):
        problem = f"answer index {answer_idx} out of range for {len(choices)} choices"
    if problem:
        print(f"WARNING: {id_}: {problem} - row skipped", file=sys.stderr)
        return None
    return {
        "id": id_,
        "category": category,
        "source": source,
        "input": question.strip(),
        "choices": choices,
        "target": letter(answer_idx),
    }


def write_jsonl(rows, out: Path, limit: int | None = None) -> int:
    n = 0
    seen: set[str] = set()
    tmp = out.with_suffix(out.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        for row in rows:
            if row is None:
                continue
            if limit is not None and n >= limit:
                break
            if row["id"] in seen:
                raise ValueError(f"duplicate id {row['id']}")
            seen.add(row["id"])
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            n += 1
    tmp.replace(out)
    print(f"wrote {n} rows -> {out}")
    return n


def load_hf(load_fn, repo: str):
    """Call `load_fn()` (a datasets/huggingface_hub call), turning auth/gating errors
    into a clear message and exit code 2."""
    try:
        return load_fn()
    except Exception as e:  # noqa: BLE001 - classify below
        name = type(e).__name__
        msg = str(e)
        if "Gated" in name or "gated" in msg.lower() or "401" in msg or "403" in msg:
            die_gated(repo, e)
        raise


def die_gated(repo: str, err: Exception | None = None):
    print(
        f"ERROR: Hugging Face dataset '{repo}' is gated or requires authentication.\n"
        f"  1) Open https://huggingface.co/datasets/{repo} and accept the terms;\n"
        f"  2) run `huggingface-cli login` (or set HF_TOKEN) with an account that has access.\n"
        + (f"  (underlying error: {type(err).__name__})" if err else ""),
        file=sys.stderr,
    )
    sys.exit(2)
