#!/usr/bin/env python
"""Import TUMLU-mini (one Turkic language subset) -> our MCQ JSONL.

Source: HF dataset `jafarisbarov/TUMLU-mini` (CC-BY-4.0; code/data mirror:
github.com/ceferisbarov/TUMLU). One data_dir per language (uzbek/, karakalpak/, ...),
splits: test (Uzbek: 700 = 7 subjects x 100) and validation (few-shot dev, 5/subject).
Fields: question, choices [4], answer ("A".."D"), subject, CoT.
"""

from __future__ import annotations

from _common import LETTERS, base_parser, load_hf, mcq_row, resolve_out, write_jsonl

REPO = "jafarisbarov/TUMLU-mini"
LANG_CODES = {
    "uzbek": "uz", "karakalpak": "kaa", "kazakh": "kk", "kyrgyz": "ky", "turkish": "tr",
    "azerbaijani": "az", "tatar": "tt", "crimean-tatar": "crh", "uyghur": "ug",
}


def rows(ds, lang: str, splits: list[str]):
    code = LANG_CODES.get(lang, lang)
    for split in splits:
        for i, r in enumerate(ds[split]):
            ans = r["answer"].strip().upper()
            yield mcq_row(
                id_=f"tumlu-{code}-{split}-{i:04d}",
                category=r["subject"],
                source=f"{REPO}/{lang}",
                question=r["question"],
                choices=list(r["choices"]),
                answer_idx=LETTERS.index(ans),
            )


def main():
    p = base_parser(__doc__.splitlines()[0], "data/ext/tumlu_uz.jsonl")
    p.add_argument("--lang", default="uzbek", choices=sorted(LANG_CODES), help="TUMLU language dir")
    p.add_argument("--split", default="test", choices=["test", "validation", "all"])
    p.add_argument("--revision", default=None)
    a = p.parse_args()
    from datasets import load_dataset

    ds = load_hf(lambda: load_dataset(REPO, data_dir=a.lang, revision=a.revision), REPO)
    splits = ["test", "validation"] if a.split == "all" else [a.split]
    write_jsonl(rows(ds, a.lang, splits), resolve_out(a.out), a.limit)


if __name__ == "__main__":
    main()
