#!/usr/bin/env python
"""Import FLORES devtest uzn_Latn <-> eng_Latn -> our translation JSONL (uz_translate).

Sources, tried in order (--source auto):
  1. HF `openlanguagedata/flores_plus` (FLORES+, CC-BY-SA-4.0) - GATED: needs accepted
     terms + `huggingface-cli login` / HF_TOKEN. Files devtest/{uzn_Latn,eng_Latn}.jsonl,
     rows aligned by `id`, sentence in `text`.
  2. Official FLORES-200 release tarball from Meta (CC-BY-SA-4.0, ungated):
     https://dl.fbaipublicfiles.com/nllb/flores200_dataset.tar.gz
     (the same archive Muennighoff/flores200 and facebook/flores wrap); files
     flores200_dataset/devtest/{uzn_Latn,eng_Latn}.devtest, aligned by line number.
Writes two files (one per direction); prompts follow data/translate.jsonl.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import tarfile
import urllib.request
from pathlib import Path

from _common import base_parser, die_gated, resolve_out, write_jsonl

PLUS_REPO = "openlanguagedata/flores_plus"
TAR_URL = "https://dl.fbaipublicfiles.com/nllb/flores200_dataset.tar.gz"
CACHE = Path(os.environ.get("UZBENCH_CACHE", Path.home() / ".cache" / "uzbench"))

PROMPTS = {
    # same wording as data/translate.jsonl
    "en-uz": "Quyidagi gapni o'zbek tiliga tarjima qiling:\n\n{src}",
    "uz-en": "Translate the following sentence into English:\n\n{src}",
}
PROMPTS_UZ_ONLY = dict(PROMPTS, **{"uz-en": "Quyidagi gapni ingliz tiliga tarjima qiling:\n\n{src}"})


def load_plus(split: str, revision: str | None):
    from huggingface_hub import hf_hub_download

    out = {}
    for lang in ("uzn_Latn", "eng_Latn"):
        path = hf_hub_download(PLUS_REPO, f"{split}/{lang}.jsonl", repo_type="dataset", revision=revision)
        with open(path, encoding="utf-8") as f:
            out[lang] = {r["id"]: r["text"] for r in map(json.loads, f)}
    ids = sorted(set(out["uzn_Latn"]) & set(out["eng_Latn"]), key=lambda x: int(x) if str(x).isdigit() else x)
    return [(str(i), out["eng_Latn"][i], out["uzn_Latn"][i]) for i in ids], PLUS_REPO


def load_tar(split: str):
    CACHE.mkdir(parents=True, exist_ok=True)
    tar_path = CACHE / "flores200_dataset.tar.gz"
    if not tar_path.exists():
        print(f"downloading {TAR_URL} -> {tar_path}", file=sys.stderr)
        tmp = tar_path.with_suffix(".part")
        urllib.request.urlretrieve(TAR_URL, tmp)
        tmp.replace(tar_path)
    print(f"sha256 {hashlib.sha256(tar_path.read_bytes()).hexdigest()[:16]}... {tar_path.name}", file=sys.stderr)
    texts = {}
    with tarfile.open(tar_path, "r:gz") as tf:  # read members in memory only; nothing extracted
        members = {m.name.removeprefix("./"): m for m in tf.getmembers() if m.isfile()}
        for lang in ("uzn_Latn", "eng_Latn"):
            member = members[f"flores200_dataset/{split}/{lang}.{split}"]
            texts[lang] = tf.extractfile(member).read().decode("utf-8").rstrip("\n").split("\n")
    en, uz = texts["eng_Latn"], texts["uzn_Latn"]
    if len(en) != len(uz):
        raise SystemExit(f"FLORES-200 line count mismatch: eng={len(en)} uzn={len(uz)}")
    return [(str(i + 1), e, u) for i, (e, u) in enumerate(zip(en, uz))], "facebook/flores200 (dl.fbaipublicfiles.com)"


def rows(pairs, direction: str, source: str, split: str, prompts: dict):
    for sid, en, uz in pairs:
        src, tgt = (en, uz) if direction == "en-uz" else (uz, en)
        yield {
            "id": f"flores-{split}-{direction}-{int(sid):04d}" if sid.isdigit() else f"flores-{split}-{direction}-{sid}",
            "category": direction,
            "source": f"{source}:{split}",
            "input": prompts[direction].format(src=src.strip()),
            "target": [tgt.strip()],
        }


def main():
    p = base_parser(__doc__.splitlines()[0], "data/ext/flores_{pair}.jsonl")
    p.add_argument("--direction", default="both", choices=["both", "en-uz", "uz-en"])
    p.add_argument("--split", default="devtest", choices=["devtest", "dev"])
    p.add_argument("--source", default="flores200", choices=["auto", "plus", "flores200"],
                   help="auto: FLORES+ if accessible, else FLORES-200 tarball")
    p.add_argument("--uz-instructions", action="store_true",
                   help="use an Uzbek instruction for uz-en too (default mirrors data/translate.jsonl)")
    p.add_argument("--revision", default=None, help="FLORES+ HF revision")
    a = p.parse_args()

    pairs = source = None
    if a.source in ("auto", "plus"):
        try:
            pairs, source = load_plus(a.split, a.revision)
        except Exception as e:  # noqa: BLE001
            gated = "Gated" in type(e).__name__ or "401" in str(e) or "403" in str(e)
            if a.source == "plus":
                if gated:
                    die_gated(PLUS_REPO, e)
                raise
            print(f"NOTE: {PLUS_REPO} not accessible ({type(e).__name__}"
                  f"{'; gated - accept terms on HF + login to use FLORES+' if gated else ''}); "
                  f"falling back to FLORES-200 tarball", file=sys.stderr)
    if pairs is None:
        pairs, source = load_tar(a.split)

    prompts = PROMPTS_UZ_ONLY if a.uz_instructions else PROMPTS
    directions = ["en-uz", "uz-en"] if a.direction == "both" else [a.direction]
    for d in directions:
        out = a.out.replace("{pair}", d.replace("-", "_"))
        if "{pair}" not in a.out and len(directions) > 1:
            raise SystemExit("--out must contain '{pair}' when --direction both")
        write_jsonl(rows(pairs, d, source, a.split, prompts), resolve_out(out), a.limit)


if __name__ == "__main__":
    main()
