#!/usr/bin/env python3
"""inspect_ai loglaridan reyting sayti uchun site/data.json yasaydi.

    .venv/bin/python scripts/export_site.py logs/run-2026-12-06_1200
    .venv/bin/python scripts/export_site.py logs/run-... --samples 25 --out site/data.json

Sayt API'ga murojaat qilmaydi: u faqat shu faylni o'qiydi. Modellar bir marta
(run_all.sh paytida) chaqiriladi, keyin natija statik fayl sifatida ko'rsatiladi.

Narxlar OpenRouter'ning ochiq modellar ro'yxatidan olinadi (kalit kerak emas);
--no-prices bilan o'tkazib yuboriladi.

Versiyalar: har eksport yangi versiya (v1, v2, ...). Saytdagi oldingi data.json
site/versions/<nomi>.json ga arxivlanadi, modellarning o'rin va ball o'zgarishi
shunga nisbatan hisoblanadi. Nom va izohni berish mumkin:

    ... export_site.py logs/run-... --version v2 --note "Turkiy tillar qo'shildi"

Qisqartirilgan (--limit bilan) baholash saytga chiqmaydi: --allow-partial kerak.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import re
import urllib.request
from collections import defaultdict
from pathlib import Path

import sys

from inspect_ai.log import list_eval_logs, read_eval_log

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from uzbench import reasoning as R  # noqa: E402

# Saytdagi ko'nikmalar va ularga kiradigan topshiriq:dataset juftliklari
CATS = [
    {"k": "bilim", "n": "Bilim", "sh": "Bilim", "d": "TUMLU fanlari va umumiy test", "src": ["uz_mcq:tumlu_uz", "uz_mcq:mcq"]},
    {"k": "imlo", "n": "Til va imlo", "sh": "Imlo", "d": "UzLiB", "src": ["uz_mcq:uzlib"]},
    {"k": "tush", "n": "Tushunish", "sh": "Tush.", "d": "Belebele", "src": ["uz_mcq:belebele_uz"]},
    {"k": "tarj", "n": "Tarjima", "sh": "Tarj.", "d": "FLORES-200, chrF++", "src": ["uz_translate:flores_en_uz", "uz_translate:flores_uz_en", "uz_translate:translate"]},
    {"k": "yoz", "n": "Yozish", "sh": "Yoz.", "d": "Erkin javob, hakam baholaydi", "src": ["uz_open:open"]},
    {"k": "qisqa", "n": "Qisqa javob", "sh": "Qisqa", "d": "Faktlar va hisob", "src": ["uz_qa:qa"]},
]
LANGS = {"uz": "O'zbek", "kaa": "Qoraqalpoq", "kk": "Qozoq", "ky": "Qirg'iz", "tr": "Turk",
         "az": "Ozarbayjon", "tt": "Tatar", "crh": "Qrim-tatar", "ug": "Uyg'ur"}
OPEN_PROVIDERS = {"qwen", "deepseek", "z-ai", "moonshotai", "mistralai", "meta-llama", "nvidia",
                  "microsoft", "allenai", "nousresearch", "cohere", "minimax", "baidu", "tencent"}
PROVIDER_NAMES = {"anthropic": "Anthropic", "openai": "OpenAI", "google": "Google", "x-ai": "xAI",
                  "z-ai": "Z.ai", "moonshotai": "Moonshot AI", "deepseek": "DeepSeek",
                  "qwen": "Alibaba Qwen", "mistralai": "Mistral AI", "meta-llama": "Meta"}
DATASETS = [
    ("UzLiB", "O'zbek tili imlosi va leksikasi (tahrirchi/uzlib)", ["data/ext/uzlib.jsonl"], "MIT"),
    ("TUMLU (o'zbekcha)", "7 maktab fani: fizika, kimyo, tarix, biologiya va boshqalar", ["data/ext/tumlu_uz.jsonl"], "CC-BY-4.0"),
    ("Belebele uzn_Latn", "Matnni o'qib tushunish", ["data/ext/belebele_uz.jsonl"], "CC-BY-SA-4.0"),
    ("FLORES-200", "Tarjima: ingliz ↔ o'zbek", ["data/ext/flores_en_uz.jsonl", "data/ext/flores_uz_en.jsonl"], "CC-BY-SA-4.0"),
    ("uzbench (o'zimizniki)", "Qisqa javob, erkin yozish, tarjima", ["data/mcq.jsonl", "data/qa.jsonl", "data/open.jsonl", "data/translate.jsonl"], "loyiha litsenziyasi"),
]
TASK_NAMES = {
    "uz_mcq:tumlu_uz": "Bilim: TUMLU", "uz_mcq:mcq": "Bilim: umumiy test", "uz_mcq:uzlib": "Imlo: UzLiB",
    "uz_mcq:belebele_uz": "Tushunish: Belebele", "uz_translate:flores_en_uz": "Tarjima: ingliz → o'zbek",
    "uz_translate:flores_uz_en": "Tarjima: o'zbek → ingliz", "uz_translate:translate": "Tarjima: aralash",
    "uz_open:open": "Erkin yozish", "uz_qa:qa": "Qisqa javob",
}
DEFAULT_STEM = {"uz_mcq": "mcq", "uz_qa": "qa", "uz_open": "open", "uz_translate": "translate"}


def score_float(v) -> float:
    if isinstance(v, bool):
        return float(v)
    if isinstance(v, (int, float)):
        return float(v)
    return {"C": 1.0, "P": 0.5, "I": 0.0}.get(str(v).upper(), math.nan)


def model_meta(model: str) -> dict:
    mid = model.removeprefix("openrouter/")
    prov = mid.split("/")[0]
    name = mid.split("/", 1)[-1]
    pretty = " ".join(w.capitalize() if w.islower() and not any(c.isdigit() for c in w) else w
                      for w in name.replace("-", " ").split())
    return {"id": mid, "n": pretty, "p": PROVIDER_NAMES.get(prov, prov),
            "t": "o" if prov in OPEN_PROVIDERS or "gpt-oss" in name or "gemma" in name else "y"}


def fetch_prices() -> dict:
    try:
        with urllib.request.urlopen("https://openrouter.ai/api/v1/models", timeout=20) as r:
            data = json.load(r)["data"]
        return {m["id"]: (float(m["pricing"]["prompt"]) * 1e6, float(m["pricing"]["completion"]) * 1e6) for m in data}
    except Exception as e:  # narxsiz ham ishlaydi
        print(f"Narxlar olinmadi: {e}")
        return {}


VERSION_RE = re.compile(r"^[A-Za-z0-9._-]{1,40}$")


def overall(models: list[dict]) -> dict:
    """model id -> (o'rtacha ball, o'rin). Saytdagidek: barcha ko'nikmalar bo'lsagina o'rtacha."""
    avg = {m["id"]: sum(m["s"]) / len(m["s"]) for m in models if m["s"] and all(x is not None for x in m["s"])}
    ranked = sorted(avg, key=lambda k: -avg[k])
    return {k: (round(avg[k], 1), i + 1) for i, k in enumerate(ranked)}


def add_versioning(data: dict, out: Path, name: str | None = None, note: str = "") -> dict:
    """data'ga version, history va har modelga prev qo'shadi; saytdagi oldingi versiyani arxivlaydi."""
    vdir = out.parent / "versions"
    prev = None
    if out.exists():
        try:
            prev = json.loads(out.read_text(encoding="utf-8"))
        except ValueError:
            print(f"{out} o'qilmadi: oldingi versiyasiz davom etiladi")
        if prev is not None and (not prev.get("version") or bool(prev.get("demo")) != bool(data.get("demo"))):
            print("Saytdagi data.json versiyasiz yoki demo/haqiqiy turi boshqa: unga solishtirilmaydi")
            prev = None
    pv = (prev or {}).get("version") or {}
    if not name:
        n = re.fullmatch(r"v(\d+)", pv.get("name", ""))
        name = f"v{int(n.group(1)) + 1}" if n else ("v1" if not pv else pv["name"] + "-2")
    if not VERSION_RE.match(name):
        raise SystemExit(f"Versiya nomi faqat harf, raqam, . _ - bo'lsin: {name!r}")

    history = []
    if prev:
        if pv["name"] == name:  # shu versiyani qayta eksport: tarix o'zgarmaydi
            history = prev.get("history", [])
        else:
            vdir.mkdir(parents=True, exist_ok=True)
            (vdir / f"{pv['name']}.json").write_text(out.read_text(encoding="utf-8"), encoding="utf-8")
            ov = overall(prev["models"])
            leader = next((m["n"] for m in prev["models"] if ov.get(m["id"], (0, 0))[1] == 1), None)
            history = [{"name": pv["name"], "date": pv.get("date"), "note": pv.get("note", ""),
                        "models": len(prev["models"]), "leader": leader,
                        "file": f"versions/{pv['name']}.json"}] + prev.get("history", [])
    data["version"] = {"name": name, "date": data["generated"], "note": note}
    data["history"] = history

    base = None
    if history and (vdir / f"{history[0]['name']}.json").exists():
        base = json.loads((vdir / f"{history[0]['name']}.json").read_text(encoding="utf-8"))
    if base:
        ov = overall(base["models"])
        for m in data["models"]:
            avg, rank = ov.get(m["id"], (None, None))
            known = any(b["id"] == m["id"] for b in base["models"])
            m["prev"] = {"avg": avg, "rank": rank} if known else None  # None: yangi model
    return data


def input_text(sample) -> str:
    if isinstance(sample.input, str):
        return sample.input
    return "\n\n".join(m.text for m in sample.input if m.role == "user")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("log_dir")
    ap.add_argument("--out", default=str(ROOT / "site" / "data.json"))
    ap.add_argument("--samples", type=int, default=20, help="har bir topshiriqdan saytga nechta savol")
    ap.add_argument("--no-prices", action="store_true")
    ap.add_argument("--version", help="versiya nomi (standart: oldingisidan keyingi raqam, v1, v2, ...)")
    ap.add_argument("--note", default="", help="saytda ko'rinadigan o'zgarishlar izohi")
    ap.add_argument("--allow-partial", action="store_true", help="--limit bilan qilingan baholashni ham chiqarish")
    ap.add_argument("--think-mode", choices=sorted(R.MODES), help="thinking rejimi (panel beradi): min yoki high")
    a = ap.parse_args()

    scores = {}  # (model, label) -> (score, stderr, created)
    answers = defaultdict(dict)  # (label, sample_id) -> {model: {...}}
    questions = {}  # (label, sample_id) -> question info
    judge = None
    partial = []
    thinks = defaultdict(set)  # model -> loglarda ishlatilgan thinking qiymatlari
    cots = set()  # uz_mcq loglaridagi cot qiymatlari (eski loglarda task_args'da yo'q bo'lsa: False)
    usage = {}  # (model, label) -> [javoblar, kirish, chiqish, thinking] (faqat saytga chiqadigan log)
    for info in list_eval_logs(a.log_dir):
        log = read_eval_log(info)
        if log.status != "success" or not log.results:
            print(f"O'tkazib yuborildi ({log.status}): {info.name}")
            continue
        if log.eval.config.limit or log.eval.config.sample_id:
            partial.append(info.name)
        task = log.eval.task.split("/")[-1]
        stem = Path((log.eval.task_args or {}).get("dataset", "") or DEFAULT_STEM.get(task, "")).stem
        label = f"{task}:{stem}"
        model = log.eval.model.removeprefix("openrouter/")
        roles = log.eval.model_roles or {}
        if task == "uz_open" and "grader" in roles:
            judge = roles["grader"].model.removeprefix("openrouter/")
        m = {k: v.value for k, v in log.results.scores[0].metrics.items()}
        prev = scores.get((model, label))
        if prev and prev[2] > log.eval.created:
            continue  # eskiroq log
        scores[(model, label)] = (m.get("all", math.nan), m.get("stderr", math.nan), log.eval.created)
        thinks[model].add(R.from_log(log.eval))
        if task == "uz_mcq":
            cots.add(bool((log.eval.task_args or {}).get("cot", False)))
        u = (log.stats.model_usage or {}).get(log.eval.model)
        usage[(model, label)] = [log.results.total_samples or 0, (u and u.input_tokens) or 0,
                                 (u and u.output_tokens) or 0, (u and u.reasoning_tokens) or 0]
        for s in log.samples or []:
            key = (label, str(s.id))
            sc = next(iter((s.scores or {}).values()), None)
            questions.setdefault(key, {
                "task": label, "id": str(s.id), "category": (s.metadata or {}).get("category", ""),
                "input": input_text(s), "choices": list(s.choices or []),
                "target": s.target if isinstance(s.target, str) else " | ".join(s.target),
            })
            answers[key][model] = {
                "a": (s.output.completion if s.output else "") or "",
                "s": (None if math.isnan(f := score_float(sc.value)) else f) if sc else None,
                "e": (sc.explanation or "")[:1500] if sc and task == "uz_open" else "",
            }

    if partial and not a.allow_partial:
        raise SystemExit(f"{len(partial)} ta log qisqartirilgan baholash (--limit): saytga faqat to'liq "
                         f"baholash chiqadi. Masalan: {partial[0]}. Baribir chiqarish uchun --allow-partial.")
    models = sorted({m for m, _ in scores})
    if not models:
        raise SystemExit(f"{a.log_dir}: muvaffaqiyatli log topilmadi")
    prices = {} if a.no_prices else fetch_prices()

    out_models = []
    for mid in models:
        meta = model_meta(mid)
        cat_scores, cis = [], []
        for c in CATS:
            vals = [scores[(mid, l)] for l in c["src"] if (mid, l) in scores and not math.isnan(scores[(mid, l)][0])]
            cat_scores.append(round(100 * sum(v[0] for v in vals) / len(vals), 1) if vals else None)
            cis += [1.96 * 100 * v[1] for v in vals if not math.isnan(v[1])]
        tk = {}
        for code in LANGS:
            v = scores.get((mid, f"uz_mcq:tumlu_{code}"))
            if v and not math.isnan(v[0]):
                tk[code] = round(100 * v[0], 1)
        pin, pout = prices.get(mid, (None, None))
        n, tin, tout, tthink = (sum(v[i] for (m2, _), v in usage.items() if m2 == mid) for i in range(4))
        out_models.append(meta | {
            # baholash sarfi: javoblar, kirish/chiqish/thinking tokenlari, narx $ (hakamsiz)
            "use": {"n": n, "in": tin, "out": tout, "think": tthink,
                    "cost": round((tin * pin + tout * pout) / 1e6, 4) if pin is not None else None},
            "s": cat_scores,
            "ci": round(sum(cis) / len(cis) / math.sqrt(len(CATS)), 1) if cis else None,
            "tk": tk, "pin": pin, "pout": pout,
            # thinking: bitta qiymat; topshiriqlarda har xil bo'lsa "mixed"
            "think": next(iter(thinks[mid])) if len(thinks[mid]) == 1 else "mixed",
        })

    # Saytga: har topshiriqdan modellar eng ko'p kelishmagan savollar (keyin qolganlari)
    by_task = defaultdict(list)
    for key, q in questions.items():
        ans = answers[key]
        vals = [v["s"] for v in ans.values() if v["s"] is not None]
        spread = (max(vals) - min(vals)) if vals else 0
        by_task[q["task"]].append((spread, q["id"], q | {"answers": ans}))
    samples = []
    for task, items in sorted(by_task.items()):
        items.sort(key=lambda x: (-x[0], x[1]))
        samples += [q for _, _, q in items[: a.samples]]

    datasets = []
    for name, what, files, lic in DATASETS:
        n = sum(sum(1 for _ in open(ROOT / f, encoding="utf-8")) for f in files if (ROOT / f).exists())
        datasets.append([name, what, n, lic])

    data = {
        "generated": dt.date.today().isoformat(),
        "demo": all(m.startswith("mockllm/") for m in models),
        "partial": bool(partial),
        "judge": judge,
        "think_mode": a.think_mode,
        # test savollari: True — avval o'ylab, keyin javob; False — faqat harf; "mixed" — aralash
        "mcq_cot": (next(iter(cots)) if len(cots) == 1 else "mixed") if cots else None,
        "cats": [{k: c[k] for k in ("k", "n", "sh", "d")} for c in CATS],
        "langs": [{"k": k, "n": v} for k, v in LANGS.items()],
        "models": out_models,
        "datasets": datasets,
        "tasks": {t: TASK_NAMES.get(t, "TUMLU: " + LANGS.get(t.split("_")[-1], t) if "tumlu_" in t else t)
                  for t in sorted(by_task)},
        "samples": samples,
    }
    add_versioning(data, Path(a.out), a.version, a.note)
    Path(a.out).write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False), encoding="utf-8")
    kb = Path(a.out).stat().st_size / 1024
    print(f"Yozildi: {a.out} — {data['version']['name']}, {len(out_models)} model, {len(samples)} savol, {kb:.0f} KB")
    if data["history"]:
        print(f"Oldingi versiya arxivlandi: {data['history'][0]['file']}")


if __name__ == "__main__":
    main()
