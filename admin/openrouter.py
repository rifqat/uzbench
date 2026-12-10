"""OpenRouter API: model katalogi (ochiq), kalit holati va balans (kalit bilan)."""

from __future__ import annotations

import json
import time

import httpx

from uzbench import reasoning as R

from . import store

BASE = "https://openrouter.ai/api/v1"
_catalog: dict = {"t": 0.0, "models": []}

# OpenRouter "ochiq vaznli" belgisini bermaydi: hugging_face_id bo'lsa yoki provayder ma'lum bo'lsa ochiq deymiz
OPEN_PROVIDERS = {"qwen", "deepseek", "z-ai", "moonshotai", "mistralai", "meta-llama", "nvidia", "microsoft",
                  "allenai", "nousresearch", "cohere", "minimax", "baidu", "tencent", "thudm", "01-ai"}


def is_open(mid: str, hf_id: str | None = None) -> bool:
    prov, _, name = mid.partition("/")
    return bool(hf_id) or prov in OPEN_PROVIDERS or "gpt-oss" in name or "gemma" in name


def catalog(force: bool = False) -> list[dict]:
    """[{id, name, open, ctx, pin, pout, reasoning}] — narxlar $/1M token. 1 soat keshlanadi."""
    cache = store.DATA / "catalog.json"
    if not force and time.time() - _catalog["t"] < 3600 and _catalog["models"]:
        return _catalog["models"]
    try:
        r = httpx.get(f"{BASE}/models", timeout=20)
        r.raise_for_status()
        out = []
        for m in r.json()["data"]:
            pr = m.get("pricing") or {}
            try:
                pin, pout = float(pr.get("prompt", "nan")) * 1e6, float(pr.get("completion", "nan")) * 1e6
            except ValueError:
                continue
            if pin < 0 or pout < 0 or pin != pin or pout != pout:  # "-1" = o'zgaruvchan narx (router)
                continue
            out.append({"id": m["id"], "name": m.get("name") or m["id"], "open": is_open(m["id"], m.get("hugging_face_id")),
                        "ctx": m.get("context_length"), "pin": round(pin, 4), "pout": round(pout, 4),
                        "reasoning": R.normalize(m.get("reasoning"))})
        _catalog.update(t=time.time(), models=out)
        store.write_private(cache, json.dumps(out).encode())
    except (httpx.HTTPError, KeyError, ValueError):
        if not _catalog["models"] and cache.exists():  # internetsiz: oxirgi nusxa
            _catalog.update(t=time.time() - 3000, models=json.loads(cache.read_text()))
    return _catalog["models"]


def reasoning_meta(model: str) -> dict | None:
    """Model thinking imkoniyatlari ({mandatory, can_off, efforts}); OpenRouter'da bo'lmasa None."""
    mid = model.removeprefix("openrouter/")
    if model.startswith("mockllm/"):
        return None
    return next((m.get("reasoning") for m in catalog() if m["id"] == mid), None)


def prices() -> dict[str, tuple[float, float]]:
    return {m["id"]: (m["pin"], m["pout"]) for m in catalog()}


def key_info(key: str | None = None) -> dict:
    """Kalitni tekshiradi. {"ok": bool, "usage": $, "limit": $|None, "remaining": $|None, "error": str}"""
    key = key or store.get_api_key()
    if not key:
        return {"ok": False, "error": "Kalit kiritilmagan"}
    try:
        r = httpx.get(f"{BASE}/key", headers={"Authorization": f"Bearer {key}"}, timeout=15)
    except httpx.HTTPError as e:
        return {"ok": False, "error": f"OpenRouter'ga ulanib bo'lmadi: {type(e).__name__}"}
    if r.status_code in (401, 403):
        return {"ok": False, "error": "Kalit noto'g'ri yoki bekor qilingan"}
    if r.status_code != 200:
        return {"ok": False, "error": f"OpenRouter javobi: HTTP {r.status_code}"}
    d = r.json().get("data", {})
    out = {"ok": True, "usage": d.get("usage"), "limit": d.get("limit"), "remaining": d.get("limit_remaining"),
           "label": d.get("label"), "credits": None}
    try:  # umumiy balans (hamma kalitlar uchun); ba'zi kalitlarga ruxsat berilmagan bo'lishi mumkin
        c = httpx.get(f"{BASE}/credits", headers={"Authorization": f"Bearer {key}"}, timeout=15)
        if c.status_code == 200:
            cd = c.json().get("data", {})
            out["credits"] = float(cd.get("total_credits", 0)) - float(cd.get("total_usage", 0))
    except (httpx.HTTPError, ValueError):
        pass
    return out


def usage(key: str | None = None) -> float | None:
    """Kalitning jami sarfi ($) — byudjetni kuzatish uchun."""
    info = key_info(key)
    return info.get("usage") if info.get("ok") else None
