"""O'zbekcha LLM benchmark topshiriqlari (inspect_ai).

Ishga tushirish misollari:
    inspect eval uzbench/tasks.py@uz_mcq --model openrouter/qwen/qwen4-35b-a3b
    inspect eval uzbench/tasks.py@uz_open --model openrouter/openai/gpt-6.1-sol \
        --model-role grader=openrouter/anthropic/claude-opus-5.5

Har bir topshiriq `-T dataset=...` bilan boshqa JSONL faylni qabul qiladi.
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

from inspect_ai import Task, task
from inspect_ai.dataset import FieldSpec, json_dataset
from inspect_ai.scorer import (
    Score,
    Target,
    accuracy,
    choice,
    grouped,
    mean,
    model_graded_qa,
    scorer,
    stderr,
)
from inspect_ai.solver import TaskState, generate, multiple_choice, system_message

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"

SYSTEM_UZ = (
    "Siz foydali yordamchisiz. Foydalanuvchiga faqat o'zbek tilida "
    "(lotin yozuvida) aniq va to'g'ri javob bering."
)

MCQ_TEMPLATE_UZ = r"""
Quyidagi test savoliga javob bering. Javobingiz faqat 'ANSWER: $LETTER' ko'rinishida bo'lsin (qo'shtirnoqsiz), bu yerda LETTER {letters} harflaridan biri.

{question}

{choices}
""".strip()

MCQ_TEMPLATE_UZ_COT = r"""
Quyidagi test savoliga javob bering. Avval qadamma-qadam o'ylang, javobingizning oxirgi qatori esa 'ANSWER: $LETTER' ko'rinishida bo'lsin (qo'shtirnoqsiz), bu yerda LETTER {letters} harflaridan biri.

{question}

{choices}
""".strip()

JUDGE_INSTRUCTIONS_UZ = """
You are grading an answer to a task that was given in Uzbek. The criterion describes what a good answer must contain.

Grade on:
1. Correctness and completeness with respect to the criterion.
2. Language: the answer must be in Uzbek (Latin script unless the task asks otherwise), grammatical and natural. An answer mostly in another language (Russian, English, Turkish, Kazakh, ...) is INCORRECT even if its content is right.
3. Following every explicit instruction in the task (length, format, style).

First reason briefly (in English) step by step. Then finish with exactly one line:
GRADE: C  - fully correct, fluent Uzbek, all instructions followed
GRADE: P  - partially correct, or correct but with notable language/instruction problems
GRADE: I  - incorrect, off-topic, or not in Uzbek
""".strip()


def _dataset(path: str, *, choices: bool = False, shuffle: bool = False):
    p = Path(path)
    if not p.is_absolute():
        p = (ROOT / p) if (ROOT / p).exists() else (DATA / p)
    spec = FieldSpec(
        input="input",
        target="target",
        id="id",
        choices="choices" if choices else None,
        metadata=["category", "source"],
    )
    return json_dataset(str(p), spec, shuffle=shuffle, seed=42)


# ---------------------------------------------------------------------------
# Matn normallashtirish (o'zbekcha apostroflar: o‘ g‘ ’ ʻ ʼ ` -> ')
# ---------------------------------------------------------------------------
_APOS = dict.fromkeys(map(ord, "‘’ʻʼ`´′"), "'")


def unify_apostrophes(text: str) -> str:
    return unicodedata.normalize("NFC", text or "").translate(_APOS)


def normalize_uz(text: str) -> str:
    text = unify_apostrophes(text).lower()
    text = re.sub(r"^\s*(javob|answer)\s*:\s*", "", text)  # "Javob: ..." prefiksi
    text = re.sub(r"(?<=\d)[\s.,\u00a0\u202f](?=\d{3}\b)", "", text)  # 60 000 / 60.000 -> 60000
    text = re.sub(r"(\d)([^\W\d_])", r"\1 \2", text)  # 12ta -> 12 ta, 21-mart -> 21 mart
    text = re.sub(r"[^\w\s']", " ", text)  # tinish belgilarini olib tashlash
    return re.sub(r"\s+", " ", text).strip()


@scorer(metrics=[accuracy(), stderr()])
def uz_answer_match(mode: str = "includes"):
    """Qisqa javobni normallashtirilgan holda solishtiradi.

    mode="exact": butun javob maqsadga teng bo'lishi kerak.
    mode="includes": maqsad javob ichida alohida so'z(lar) sifatida uchrashi kerak.
      Cheklov: "Katta emas, kichik" kabi inkorli javob "katta"ga ham mos keladi —
      shuning uchun prompt qisqa javob so'raydi; qat'iy baholash uchun -T mode=exact.
    Kirill yozuvidagi javoblar mos kelmaydi (benchmark lotin yozuvini talab qiladi).
    Target bir nechta to'g'ri variantni ro'yxat sifatida qabul qiladi.
    """

    async def score(state: TaskState, target: Target) -> Score:
        answer = state.output.completion or ""
        norm_answer = normalize_uz(answer)
        for t in target.target:
            nt = normalize_uz(t)
            if not nt:
                continue
            if mode == "exact":
                ok = norm_answer == nt
            else:
                ok = re.search(rf"(?<![\w']){re.escape(nt)}(?![\w'])", norm_answer) is not None
            if ok:
                return Score(value="C", answer=answer, explanation=f"match: {t}")
        return Score(value="I", answer=answer)

    return score


@scorer(metrics=[mean(), stderr()])
def chrf_score():
    """Tarjima uchun chrF++ (0-1 oralig'ida)."""
    from sacrebleu.metrics import CHRF

    chrf = CHRF(word_order=2)

    async def score(state: TaskState, target: Target) -> Score:
        # apostrof variantlari (o‘ oʻ o') farq qilmasin
        hyp = unify_apostrophes(state.output.completion or "").strip()
        refs = [unify_apostrophes(t) for t in target.target]
        value = chrf.sentence_score(hyp, refs).score / 100.0
        return Score(value=value, answer=hyp)

    return score


# ---------------------------------------------------------------------------
# Topshiriqlar
# ---------------------------------------------------------------------------
@task
def uz_mcq(dataset: str = "mcq.jsonl", cot: bool = False, shuffle_choices: bool = False):
    """Test (ko'p tanlovli) savollar. Generatsiya rejimi: lokal va API modellar uchun bir xil."""
    ds = _dataset(dataset, choices=True)
    if shuffle_choices:
        ds.shuffle_choices(seed=42)
    return Task(
        dataset=ds,
        solver=[
            system_message(SYSTEM_UZ),
            multiple_choice(template=MCQ_TEMPLATE_UZ_COT if cot else MCQ_TEMPLATE_UZ, cot=cot),
        ],
        scorer=choice(),
        metrics=[grouped(accuracy(), "category"), stderr()],
        config=_gen_config(max_tokens=16384 if cot else 8192),
    )


@task
def uz_qa(dataset: str = "qa.jsonl", mode: str = "includes"):
    """Qisqa javobli savollar (faktlar, hisob, grammatika)."""
    return Task(
        dataset=_dataset(dataset),
        solver=[
            system_message(SYSTEM_UZ + " Javobni iloji boricha qisqa yozing: faqat so'z, son yoki ibora."),
            generate(),
        ],
        scorer=uz_answer_match(mode=mode),
        metrics=[grouped(accuracy(), "category"), stderr()],
        config=_gen_config(max_tokens=8192),
    )


@task
def uz_open(dataset: str = "open.jsonl", judge_model: str | None = None):
    """Ochiq javobli topshiriqlar: LLM-hakam baholaydi (C=1, P=0.5, I=0).

    Hakam modeli: `--model-role grader=openrouter/anthropic/claude-opus-5.5` yoki `-T judge_model=...`.
    Hech biri berilmasa, baholanayotgan modelning o'zi hakam bo'ladi (tavsiya etilmaydi).
    """
    return Task(
        dataset=_dataset(dataset),
        solver=[system_message(SYSTEM_UZ), generate()],
        scorer=model_graded_qa(
            instructions=JUDGE_INSTRUCTIONS_UZ,  # C/P/I shkalasi shu yerda belgilangan
            model=judge_model,
        ),
        metrics=[grouped(accuracy(), "category"), stderr()],
        config=_gen_config(max_tokens=16384),
    )


@task
def uz_translate(dataset: str = "translate.jsonl"):
    """Tarjima (uz<->en, uz<->ru): chrF++ bilan baholanadi."""
    return Task(
        dataset=_dataset(dataset),
        solver=[
            system_message(
                "Siz professional tarjimonsiz. Faqat tarjimaning o'zini yozing, izoh qo'shmang."
            ),
            generate(),
        ],
        scorer=chrf_score(),
        metrics=[grouped(mean(), "category"), stderr()],
        config=_gen_config(max_tokens=8192),
    )


def _gen_config(max_tokens: int):
    from inspect_ai.model import GenerateConfig

    # temperature=0 — natijalar takrorlanuvchan bo'lishi uchun (qo'llab-quvvatlamaydigan
    # reasoning modellarda OpenRouter uni e'tiborsiz qoldiradi).
    # max_tokens zaxira bilan: reasoning modellar (fikrlash tokenlari ham shunga kiradi)
    # javob yozishga ulgurmay qolmasligi uchun. Oddiy modellar baribir erta to'xtaydi.
    # CLI orqali o'zgartirish mumkin: --max-tokens 8192 --reasoning-effort low
    return GenerateConfig(temperature=0.0, max_tokens=max_tokens)
