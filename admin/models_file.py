"""models.txt bilan ishlash. Fayl run_all.sh bilan umumiy: panel uni buzmasdan tahrirlaydi.

    openrouter/qwen/qwen4-35b-a3b            faol
    # off: openrouter/x-ai/grok-4.7          o'chirilgan (run_all.sh '#' dan keyingisini o'qimaydi)
"""

from __future__ import annotations

import re
import threading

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
        out.append({"model": parts[0], "env": " ".join(parts[1:]), "active": active, "line": i})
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


def line_for(model: str) -> str:
    """run_all.sh uchun qator: model va (bo'lsa) qo'shimcha muhit o'zgaruvchilari."""
    for m in parse():
        if m["model"] == model:
            env = " ".join(e for e in m["env"].split() if ENV_RE.match(e))
            return f"{model} {env}".strip()
    raise ValueError(f"Model topilmadi: {model}")
