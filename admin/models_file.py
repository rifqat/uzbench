"""models.txt bilan ishlash. Fayl run_all.sh bilan umumiy: panel uni buzmasdan tahrirlaydi.

    openrouter/qwen/qwen4-35b-a3b            faol
    openrouter/z-ai/glm-5.4 reasoning=low    thinking sozlamasi bilan (bo'lmasa: rejim bo'yicha avto)
    # off: openrouter/x-ai/grok-4.7          o'chirilgan (run_all.sh '#' dan keyingisini o'qimaydi)
"""

from __future__ import annotations

import re
import threading

from uzbench import reasoning as R

from . import store

PATH = store.ROOT / "models.txt"
OFF = "# off: "
MODEL_RE = re.compile(r"^[A-Za-z0-9._-]+(/[A-Za-z0-9._:~-]+)+$")
ENV_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=\S*$")
_lock = threading.Lock()


def _lines() -> list[str]:
    return PATH.read_text(encoding="utf-8").splitlines() if PATH.exists() else []


def parse() -> list[dict]:
    """[{model, env, active, line}] — fayldagi tartibda."""
    out = []
    for i, raw in enumerate(_lines()):
        line, active = raw.strip(), True
        if line.startswith(OFF):
            line, active = line[len(OFF):].strip(), False
        elif line.startswith("#") or not line:
            continue
        line = line.split("#", 1)[0].strip()
        parts = line.split()
        if not parts or not MODEL_RE.match(parts[0]):
            continue
        rs = [x.split("=", 1)[1] for x in parts[1:] if x.startswith("reasoning=")]
        out.append({"model": parts[0], "env": " ".join(x for x in parts[1:] if not x.startswith("reasoning=")),
                    "reasoning": rs[-1] if rs and rs[-1] in R.VALUES else "auto", "active": active, "line": i})
    return out


def _write(lines: list[str]) -> None:
    tmp = PATH.with_suffix(".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    tmp.replace(PATH)


def _find(lines: list[str], model: str) -> int | None:
    for m in parse():
        if m["model"] == model:
            return m["line"]
    return None


def add(model: str) -> None:
    if not MODEL_RE.match(model):
        raise ValueError("Model ID noto'g'ri")
    with _lock:
        lines = _lines()
        if _find(lines, model) is not None:
            raise ValueError("Bu model ro'yxatda bor")
        header = "# --- Panel orqali qo'shilgan ---"
        if header not in lines:
            lines += ["", header]
        lines.append(model)
        _write(lines)


def set_active(model: str, active: bool) -> None:
    with _lock:
        lines = _lines()
        i = _find(lines, model)
        if i is None:
            raise ValueError("Model topilmadi")
        body = lines[i].strip()
        body = body[len(OFF):].strip() if body.startswith(OFF) else body
        lines[i] = body if active else OFF + body
        _write(lines)


def remove(model: str) -> None:
    with _lock:
        lines = _lines()
        i = _find(lines, model)
        if i is None:
            raise ValueError("Model topilmadi")
        del lines[i]
        _write(lines)


def set_reasoning(model: str, value: str) -> None:
    """Modelning doimiy thinking sozlamasi: auto (rejim bo'yicha) yoki aniq qiymat."""
    if value != "auto" and value not in R.VALUES:
        raise ValueError("Noto'g'ri thinking qiymati")
    with _lock:
        lines = _lines()
        i = _find(lines, model)
        if i is None:
            raise ValueError("Model topilmadi")
        raw = lines[i].strip()
        off = raw.startswith(OFF)
        body, _, comment = (raw[len(OFF):] if off else raw).partition("#")
        parts = [x for x in body.split() if not x.startswith("reasoning=")]
        if value != "auto":
            parts.append(f"reasoning={value}")
        new = " ".join(parts) + (f"  #{comment}" if comment else "")
        lines[i] = (OFF + new) if off else new
        _write(lines)


def line_for(model: str, reasoning: str | None = None) -> str:
    """run_all.sh uchun qator: model, (bo'lsa) muhit o'zgaruvchilari va thinking qiymati."""
    for m in parse():
        if m["model"] == model:
            env = " ".join(e for e in m["env"].split() if ENV_RE.match(e))
            r = f"reasoning={reasoning}" if reasoning else ""  # "" = provayder standarti, hech narsa yuborilmaydi
            return " ".join(x for x in (model, env, r) if x)
    raise ValueError(f"Model topilmadi: {model}")
