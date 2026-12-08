#!/usr/bin/env python
"""Import UzLiB (Uzbek Linguistic Benchmark) -> our MCQ JSONL.

Source: HF dataset `tahrirchi/uzlib` (MIT; GitHub: github.com/tahrirchi/uzlib).
The HF version is already in Latin script (the GitHub data/original.csv is the
mixed-script raw export). Splits = question types:
correct_word, meaning, meaning_in_context, fill_in.
Fields: id, question, option_a..option_d, answer ("A".."D"), type.
"""

from __future__ import annotations

from _common import LETTERS, base_parser, load_hf, mcq_row, resolve_out, write_jsonl

REPO = "tahrirchi/uzlib"
SPLITS = ["correct_word", "meaning", "meaning_in_context", "fill_in"]


def rows(ds):
    for split in SPLITS:
        for r in ds[split]:
            choices = [r["option_a"], r["option_b"], r["option_c"], r["option_d"]]
            ans = r["answer"].strip().upper()
            yield mcq_row(
                id_=f"uzlib-{r['id']}",
                category=r.get("type") or split,
                source=REPO,
                question=r["question"],
                choices=choices,
                answer_idx=LETTERS.index(ans),
            )


def main():
    p = base_parser(__doc__.splitlines()[0], "data/ext/uzlib.jsonl")
    p.add_argument("--revision", default=None, help="HF dataset revision (commit sha) for pinning")
    a = p.parse_args()
    from datasets import load_dataset

    ds = load_hf(lambda: load_dataset(REPO, revision=a.revision), REPO)
    write_jsonl(rows(ds), resolve_out(a.out), a.limit)


if __name__ == "__main__":
    main()
