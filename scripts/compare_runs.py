"""Bir xil savollarda bir nechta baholashni solishtiradi (masalan, prompt tili tajribasi).

    .venv/bin/python scripts/compare_runs.py uz=logs/panel-A uz2=logs/panel-B en=logs/exp-prompt-en

Har (model, topshiriq:dataset) uchun faqat BARCHA papkalarda bor savollar olinadi, shuning uchun
--limit bilan qilingan sinovni to'liq baholash bilan ham solishtirish mumkin. Birinchi papka asos:
qolganlari unga nisbatan farq (ball punktlarida) bilan ko'rsatiladi. Ikki o'zbekcha baholash orasidagi
farq tasodifiy shovqin darajasini ko'rsatadi.

Qo'shimcha: test javobida "ANSWER: X" topilmagan holatlar (format xatosi) va erkin/qisqa javoblarda
inglizcha javoblar ulushi (oddiy evristika: inglizcha yordamchi so'zlar soni).
"""
from __future__ import annotations

import argparse
import math
import re
import sys
from collections import defaultdict
from pathlib import Path

from inspect_ai.log import list_eval_logs, read_eval_log

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from export_site import CATS, DEFAULT_STEM, LANGS  # noqa: E402

EN_WORDS = re.compile(r"\b(the|and|is|are|of|to|in|that|this|with|for|you|your|it)\b", re.I)


def val(v) -> float:
    if isinstance(v, (int, float)):
        return float(v)
    return {"C": 1.0, "P": 0.5, "I": 0.0}.get(str(v), math.nan)


def load(d: str) -> dict:
    """(model, label) -> {sample_id: {"s": ball, "fmt": format xatosi, "en": inglizcha javob}}"""
    out: dict = {}
    created: dict = {}
    for info in list_eval_logs(d, recursive=False):
        log = read_eval_log(info)
        if log.status != "success":
            continue
        task = log.eval.task.split("/")[-1]
        stem = Path((log.eval.task_args or {}).get("dataset", "") or DEFAULT_STEM.get(task, "")).stem
        key = (log.eval.model.removeprefix("openrouter/"), f"{task}:{stem}")
        if created.get(key, "") > log.eval.created:
            continue
        created[key] = log.eval.created
        rows = {}
        for s in log.samples or []:
            sc = next(iter((s.scores or {}).values()), None)
            text = (s.output.completion if s.output else "") or ""
            rows[str(s.id)] = {
                "s": val(sc.value) if sc else math.nan,
                "fmt": task == "uz_mcq" and not re.search(r"ANSWER\s*:\s*[A-Z]", text),
                "en": task in ("uz_open", "uz_qa") and len(EN_WORDS.findall(text)) >= 3,
            }
        out[key] = rows
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", nargs="+", help="nom=log_papka (birinchisi asos)")
    a = ap.parse_args()
    names, data = [], []
    for r in a.runs:
        n, _, d = r.partition("=")
        names.append(n)
        data.append(load(d))
    groups = [(c["n"], c["src"]) for c in CATS] + [
        (f"TUMLU: {LANGS[c]}", [f"uz_mcq:tumlu_{c}"]) for c in LANGS if c != "uz"]
    models = sorted({m for d in data for m, _ in d})

    def score(model: str, labels: list[str]):
        """Har papka uchun umumiy savollardagi o'rtacha (%), savollar soni, format xatolari, inglizcha javoblar."""
        res = [[0.0, 0, 0, 0] for _ in data]
        for lab in labels:
            sets = [d.get((model, lab)) for d in data]
            if not all(sets):
                continue
            ids = set.intersection(*(set(s) for s in sets))
            for i, s in enumerate(sets):
                for sid in ids:
                    r = s[sid]
                    if not math.isnan(r["s"]):
                        res[i][0] += r["s"]
                        res[i][1] += 1
                    res[i][2] += r["fmt"]
                    res[i][3] += r["en"]
        return [(100 * t / n if n else None, n, f, e) for t, n, f, e in res]

    w = max(9, *(len(n) + 4 for n in names))
    head = f"{'':28}" + "".join(f"{n:>{w}}" for n in names) + "".join(f"{'Δ ' + n:>{w}}" for n in names[1:]) + "     n"
    for m in models:
        print(f"\n== {m}")
        print(head)
        for g, labels in groups:
            r = score(m, labels)
            if not r[0][1]:
                continue
            base = r[0][0]
            cells = "".join(f"{x[0]:{w}.1f}" if x[0] is not None else f"{'—':>{w}}" for x in r)
            deltas = "".join(f"{x[0] - base:+{w}.1f}" if x[0] is not None and base is not None else f"{'—':>{w}}" for x in r[1:])
            notes = [f"{names[i]}: format xato {x[2]}" for i, x in enumerate(r) if x[2]]
            notes += [f"{names[i]}: inglizcha javob {x[3]}" for i, x in enumerate(r) if x[3]]
            print(f"{g[:28]:28}{cells}{deltas}  {r[0][1]:4}" + (f"   ({'; '.join(notes)})" if notes else ""))


if __name__ == "__main__":
    main()
