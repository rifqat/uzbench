"""Thinking (reasoning) sozlamalari: panel, run_all.sh va sayt eksporti uchun umumiy qoidalar.

Qiymatlar (models.txt da `reasoning=<qiymat>`):
    off                     thinking o'chiriladi (OpenRouter: reasoning.enabled=false)
    on                      yoqiladi, daraja provayderga qoladi (darajasi yo'q modellar, masalan Gemma)
    minimal|low|medium|high|xhigh|max   --reasoning-effort
    ""                      hech narsa yuborilmaydi (provayder standarti)

Rejimlar (butun baholash uchun; har modelga OpenRouter ma'lumotlari bo'yicha moslanadi):
    min   "Eng past": o'chsa o'chiq, o'chmasa eng past daraja
    high  "Yuqori":   high; darajasi yo'q modelda yoqiq; high bo'lmasa eng yaqini (avval pastrog'i)
"""

from __future__ import annotations

EFFORTS = ["minimal", "low", "medium", "high", "xhigh", "max"]
VALUES = ["off", "on", *EFFORTS]
MODES = {"min": "Eng past", "high": "Yuqori"}
LABELS = {"off": "yo'q", "on": "yoqiq", "minimal": "minimal", "low": "past", "medium": "o'rta", "high": "yuqori",
          "xhigh": "juda yuqori", "max": "maksimal", "": "standart"}


def normalize(raw: dict | None) -> dict | None:
    """OpenRouter /models dagi `reasoning` maydoni -> {mandatory, efforts}. Ma'lumot bo'lmasa None."""
    if not isinstance(raw, dict):
        return None
    eff = [e for e in EFFORTS if e in (raw.get("supported_efforts") or [])]
    can_off = not raw.get("mandatory") and ("none" in (raw.get("supported_efforts") or []) or not eff)
    return {"mandatory": bool(raw.get("mandatory")), "can_off": can_off, "efforts": eff}


def options(meta: dict | None) -> list[str]:
    """Model uchun tanlash mumkin bo'lgan qiymatlar (tartib bilan)."""
    if meta is None:  # ma'lumot yo'q (masalan mockllm yoki katalogda yo'q)
        return ["off", "on", "low", "medium", "high"]
    out = ["off"] if meta["can_off"] else []
    out += meta["efforts"] or ["on"]
    return out


def resolve(meta: dict | None, mode: str) -> str:
    """Rejim -> shu model uchun aniq qiymat."""
    if mode not in MODES:
        raise ValueError(f"Noma'lum rejim: {mode}")
    if meta is None:
        return "off" if mode == "min" else ""
    opts = options(meta)
    if mode == "min":
        return "off" if "off" in opts else opts[0]
    eff = meta["efforts"]
    if not eff:
        return "on"
    if "high" in eff:
        return "high"
    lower = [e for e in eff if EFFORTS.index(e) < EFFORTS.index("high")]
    return lower[-1] if lower else eff[0]


def from_log(eval_spec) -> str:
    """inspect log (log.eval) dan haqiqatda ishlatilgan qiymat."""
    margs = eval_spec.model_args or {}
    if margs.get("reasoning_enabled") is False:
        return "off"
    cfg = eval_spec.model_generate_config
    eff = getattr(cfg, "reasoning_effort", None) if cfg else None
    if eff and eff != "none":
        return eff
    if eff == "none":
        return "off"
    return "on" if margs.get("reasoning_enabled") is True else ""
