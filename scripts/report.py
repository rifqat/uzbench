#!/usr/bin/env python3
"""inspect_ai loglaridan model x topshiriq jadvalini tuzadi.

    .venv/bin/python scripts/report.py logs/run-2026-12-05
    .venv/bin/python scripts/report.py logs/run-2026-12-05 --by-category

Natija: ekranga Markdown jadval, shuningdek <log_dir>/report.csv va report.md.
Bir model+topshiriq uchun bir nechta log bo'lsa, eng oxirgi muvaffaqiyatlisi olinadi.
"""

from __future__ import annotations

import argparse
import math
from pathlib import Path

import pandas as pd
from inspect_ai.log import list_eval_logs, read_eval_log


DEFAULT_STEM = {"uz_mcq": "mcq", "uz_qa": "qa", "uz_open": "open", "uz_translate": "translate"}


def collect(log_dir: str, by_category: bool) -> tuple[pd.DataFrame, list[str]]:
    rows, warnings = [], []
    for info in list_eval_logs(log_dir):
        log = read_eval_log(info)
        task = log.eval.task.split("/")[-1]
        args = log.eval.task_args or {}
        dataset = Path(args.get("dataset", "") or "").stem
        task_label = task if dataset in ("", DEFAULT_STEM.get(task)) else f"{task}:{dataset}"
        if args.get("cot") in (True, "true", "True"):
            task_label += "+cot"
        if log.status != "success" or not log.results:
            warnings.append(f"{log.eval.model} / {task_label}: holat={log.status} — jadvalda yo'q")
            continue
        truncated = sum(
            1 for smp in (log.samples or []) if smp.output and smp.output.stop_reason == "max_tokens"
        )
        if truncated:
            warnings.append(f"{log.eval.model} / {task_label}: {truncated} ta javob max_tokens'da kesilgan")
        for sc in log.results.scores:
            unscored = getattr(sc, "unscored_samples", 0) or 0
            if unscored:
                warnings.append(f"{log.eval.model} / {task_label}: {unscored} ta namuna baholanmadi (hakam javobi tushunarsiz)")
            metrics = {k: v.value for k, v in sc.metrics.items()}
            stderr = metrics.pop("stderr", math.nan)
            for key, val in metrics.items():
                if key != "all" and not by_category:
                    continue
                rows.append(
                    dict(
                        model=log.eval.model,
                        task=task_label if key == "all" else f"{task_label}/{key}",
                        score=val,
                        stderr=stderr if key == "all" else math.nan,
                        samples=log.results.completed_samples,
                        created=log.eval.created,
                    )
                )
    df = pd.DataFrame(rows)
    if df.empty:
        return df, warnings
    df = df.sort_values("created").drop_duplicates(["model", "task"], keep="last")
    return df, warnings


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("log_dir", nargs="?", default="logs")
    ap.add_argument("--by-category", action="store_true", help="kategoriyalar bo'yicha ham")
    args = ap.parse_args()

    df, warnings = collect(args.log_dir, args.by_category)
    if df.empty:
        print(f"{args.log_dir} ichida muvaffaqiyatli log topilmadi.")
        return

    table = df.pivot(index="model", columns="task", values="score")
    main_cols = [c for c in table.columns if "/" not in c]
    if main_cols:
        # bajarilmagan/NaN topshiriq bo'lsa O'RTACHA ham NaN — modellar teng sharoitda solishtiriladi
        table.insert(0, "O'RTACHA", table[main_cols].mean(axis=1, skipna=False))
        table.insert(1, "topshiriqlar", table[main_cols].notna().sum(axis=1))
        table = table.sort_values("O'RTACHA", ascending=False)
    score_cols = [c for c in table.columns if c != "topshiriqlar"]
    table[score_cols] = (table[score_cols] * 100).round(1)

    out = Path(args.log_dir)
    df.to_csv(out / "report_long.csv", index=False)
    table.to_csv(out / "report.csv")
    md = table.to_markdown()
    (out / "report.md").write_text(md + "\n", encoding="utf-8")
    print(md)
    if warnings:
        print("\nOGOHLANTIRISHLAR:")
        for w in warnings:
            print(f"  - {w}")
    print(f"\nSaqlandi: {out/'report.csv'}, {out/'report.md'}, {out/'report_long.csv'}")


if __name__ == "__main__":
    main()
