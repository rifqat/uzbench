#!/usr/bin/env python
"""Import Belebele uzn_Latn (reading comprehension) -> our MCQ JSONL.

Source: HF dataset `facebook/belebele`, config `uzn_Latn`, split `test` (900 rows;
CC-BY-SA-4.0). Fields: link, question_number, flores_passage, question,
mc_answer1..mc_answer4, correct_answer_num ("1".."4"), dialect, ds.
input = passage + question; choices = mc_answer1..4; target = letter of correct_answer_num.
"""

from __future__ import annotations

from _common import base_parser, load_hf, mcq_row, resolve_out, write_jsonl

REPO = "facebook/belebele"
CONFIG = "uzn_Latn"


def rows(ds):
    for i, r in enumerate(ds):
        choices = [r["mc_answer1"], r["mc_answer2"], r["mc_answer3"], r["mc_answer4"]]
        question = f"Matn:\n{r['flores_passage'].strip()}\n\nSavol: {r['question'].strip()}"
        yield mcq_row(
            id_=f"belebele-uz-{i:04d}",
            category="belebele",
            source=f"{REPO}/{CONFIG}",
            question=question,
            choices=choices,
            answer_idx=int(r["correct_answer_num"]) - 1,
        )


def main():
    p = base_parser(__doc__.splitlines()[0], "data/ext/belebele_uz.jsonl")
    p.add_argument("--revision", default=None)
    a = p.parse_args()
    from datasets import load_dataset

    ds = load_hf(lambda: load_dataset(REPO, CONFIG, split="test", revision=a.revision), REPO)
    write_jsonl(rows(ds), resolve_out(a.out), a.limit)


if __name__ == "__main__":
    main()
