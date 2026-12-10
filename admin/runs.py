"""Baholashlar: narx taxmini, ishga tushirish (scripts/run_all.sh), kuzatish, byudjet, to'xtatish, davom ettirish.

Har panel baholashi logs/panel-<sana_vaqt>/ papkasida:
    run.json      sozlamalar va holat (kalitsiz)
    models.txt    shu baholashdagi modellar
    run.out       run_all.sh chiqishi
    skip.txt      davom ettirishda o'tkaziladigan (model|topshiriq|dataset) juftliklar
    *.eval        inspect_ai loglari
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import signal
import subprocess
import threading
import time
from pathlib import Path

from inspect_ai.log import list_eval_logs, read_eval_log

from uzbench import reasoning as R

from . import models_file, openrouter, store

RUN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")  # nuqta bilan boshlanmaydi: ".." yo'q
SUITES = {
    "core": ("O'zimizning savollar", "Test, qisqa javob, erkin yozish (hakam), tarjima"),
    "ext": ("Tashqi o'zbekcha", "UzLiB, TUMLU, Belebele, FLORES-200"),
    "turkic": ("Boshqa turkiy tillar", "TUMLU: qozoq, qirg'iz, turk va yana 4 til"),
}
# Bir namuna uchun taxminiy tokenlar (kirish, chiqish), avvalgi baholashlar bo'lmasa.
# Fikrlovchi (reasoning) modellar ko'proq yozadi: haqiqiy sarf bilan keyin aniqlashtiriladi.
DEFAULT_TOKENS = {"uz_mcq": (350, 300), "uz_qa": (250, 300), "uz_open": (400, 900), "uz_translate": (300, 400)}
JUDGE_TOKENS = (1500, 400)
# Haqiqiy statistika bo'lmasa: thinking chiqish tokenlarini necha marta ko'paytiradi (qo'pol taxmin)
THINK_FACTOR = {"off": 1, "": 3, "on": 4, "minimal": 1.5, "low": 2.5, "medium": 4, "high": 6, "xhigh": 9, "max": 12}
POLL = 20  # soniya
_lock = threading.Lock()
_watchers: dict[str, threading.Thread] = {}
_header_cache: dict[str, tuple[float, dict]] = {}


def now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


# ---------- topshiriqlar va hajm ----------

_specs_cache: dict[str, tuple[float, list]] = {}


def specs(suite: str) -> list[dict]:
    """run_all.sh qaysi topshiriqlarni bajarishini o'zidan so'raymiz (bitta manba). 60 s keshlanadi."""
    hit = _specs_cache.get(suite)
    if hit and time.time() - hit[0] < 60:
        return hit[1]
    out = _specs(suite)
    _specs_cache[suite] = (time.time(), out)
    return out


def _specs(suite: str) -> list[dict]:
    r = subprocess.run(["bash", "scripts/run_all.sh"], cwd=store.ROOT, capture_output=True, text=True,
                       env={**os.environ, "UZ_SUITE": suite, "DRY_RUN": "1"}, timeout=30)
    if r.returncode != 0:
        raise ValueError(r.stderr.strip() or "run_all.sh xatosi")
    out = []
    for line in r.stdout.splitlines():
        task, ds, targs = (line.split("|") + ["", ""])[:3]
        out.append({"task": task, "ds": ds, "targs": targs, "n": dataset_size(ds)})
    return out


_size_cache: dict[str, tuple[float, int]] = {}


def dataset_size(ds: str) -> int:
    p = store.ROOT / ds
    if not p.exists():
        return 0
    mt = p.stat().st_mtime
    if ds not in _size_cache or _size_cache[ds][0] != mt:
        with open(p, encoding="utf-8") as f:
            _size_cache[ds] = (mt, sum(1 for line in f if line.strip()))
    return _size_cache[ds][1]


def suite_key(parts: list[str]) -> str:
    parts = [p for p in ("core", "ext", "turkic") if p in parts]
    if not parts:
        raise ValueError("Kamida bitta savollar to'plamini tanlang")
    return ",".join(parts)


# ---------- narx taxmini ----------

def token_stats() -> dict:
    p = store.DATA / "token_stats.json"
    return json.loads(p.read_text()) if p.exists() else {}


def reasoning_plan(models: list[str], mode: str, overrides: dict | None = None) -> tuple[dict, list]:
    """Har model uchun aniq thinking qiymati. overrides: {model: "auto"|qiymat} (kartochkadan);
    berilmagan modelga models.txt dagi doimiy sozlama, u ham bo'lmasa rejim bo'yicha avto.
    Qaytaradi: (reja, rejimdan chetga chiqqan modellar)."""
    if mode not in R.MODES:
        raise ValueError("Noto'g'ri thinking rejimi")
    overrides = overrides or {}
    saved = {m["model"]: m["reasoning"] for m in models_file.parse()}
    plan, manual = {}, []
    for m in models:
        meta = openrouter.reasoning_meta(m)
        auto = R.resolve(meta, mode)
        v = overrides.get(m) or saved.get(m, "auto")
        if v == "auto":
            plan[m] = auto
            continue
        if v not in R.options(meta):
            raise ValueError(f"{m.removeprefix('openrouter/')}: thinking '{v}' bu modelda yo'q")
        plan[m] = v
        if v != auto:
            manual.append(m)
    return plan, manual


def estimate(models: list[str], suite: str, limit: int | None, judge: str | None, plan: dict | None = None) -> dict:
    sp = specs(suite)
    plan = plan or {}
    pr = openrouter.prices()
    stats = token_stats()
    rows, total, answers, unknown = [], 0.0, 0, []
    for m in models:
        pin, pout = pr.get(m.removeprefix("openrouter/"), (None, None))
        if pin is None and not m.startswith("mockllm/"):
            unknown.append(m)
        cost = 0.0
        for s in sp:
            n = min(limit, s["n"]) if limit else s["n"]
            answers += n
            r = plan.get(m, "")
            hit = stats.get(f"{m}|{s['task']}|{s['ds']}|{r}") or stats.get(f"{m}|{s['task']}|{r}")
            if hit:
                tin, tout = hit
            else:
                tin, tout = DEFAULT_TOKENS.get(s["task"], (300, 300))
                tout *= THINK_FACTOR.get(r, 3)
            cost += n * (tin * (pin or 0) + tout * (pout or 0)) / 1e6
        rows.append({"model": m, "cost": cost})
        total += cost
    if judge and models:
        jn = sum(min(limit, s["n"]) if limit else s["n"] for s in sp if s["task"] == "uz_open") * len(models)
        jin, jout = pr.get(judge.removeprefix("openrouter/"), (0, 0))
        jt = stats.get(f"judge|{judge}") or JUDGE_TOKENS
        jc = jn * (jt[0] * jin + jt[1] * jout) / 1e6
        if jn:
            rows.append({"model": f"Hakam: {judge.removeprefix('openrouter/')}", "cost": jc})
            total += jc
    conn = max(1, int(store.load_state()["max_conn"]))
    minutes = max(1, round(answers / (conn * 0.45) / 60))  # ~0.45 javob/s har ulanishga (taxmin)
    return {"total": total, "rows": rows, "answers": answers, "minutes": minutes, "tasks": len(sp),
            "unknown": unknown,
            "calibrated": any(f"{m}|{s['task']}|{plan.get(m, '')}" in stats for m in models for s in sp)}


# ---------- baholash yozuvlari ----------

def run_dir(rid: str) -> Path:
    if not RUN_RE.match(rid):
        raise ValueError("Noto'g'ri baholash nomi")
    return store.LOGS / rid


def load(rid: str) -> dict | None:
    p = run_dir(rid) / "run.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def save(rid: str, rec: dict) -> None:
    p = run_dir(rid) / "run.json"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)


def update(rid: str, **changes) -> dict:
    with _lock:
        rec = load(rid) or {}
        rec.update(changes)
        save(rid, rec)
        return rec


def _alive(pid: int | None) -> bool:
    if not pid:
        return False
    try:
        cmd = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return False
    return b"run_all.sh" in cmd


def all_runs() -> list[dict]:
    """Panel baholashlari va buyruq qatoridan qilinganlar (logs/ ichidagi papkalar), yangisi birinchi."""
    out = []
    if not store.LOGS.exists():
        return out
    for d in store.LOGS.iterdir():
        if not d.is_dir() or not RUN_RE.match(d.name):
            continue
        rec = load(d.name)
        if rec is None:
            evals = list(d.glob("*.eval"))
            if not evals:
                continue
            rec = {"id": d.name, "name": d.name, "source": "cli", "status": "finished",
                   "started_at": dt.datetime.fromtimestamp(min(e.stat().st_mtime for e in evals)).astimezone().isoformat(timespec="seconds"),
                   "models": [], "cost": None}
        elif rec.get("status") == "running" and not _alive(rec.get("pid")):
            rec["status"] = "interrupted"  # server o'chganda jarayon ham to'xtagan
        out.append(rec)
    out.sort(key=lambda r: r.get("started_at", ""), reverse=True)
    return out


def active() -> dict | None:
    for r in all_runs():
        if r.get("status") == "running":
            return r
    return None


def month_spent() -> float:
    ym = dt.date.today().strftime("%Y-%m")
    return sum(r.get("cost") or 0 for r in all_runs() if r.get("source") == "panel" and r.get("started_at", "").startswith(ym))


# ---------- ishga tushirish ----------

def start(models: list[str], suite_parts: list[str], limit: int | None, judge: str, budget: float,
          mode: str = "min", overrides: dict | None = None, name: str = "") -> str:
    if active():
        raise ValueError("Boshqa baholash ishlayapti: avval u tugashini kuting yoki to'xtating")
    if not models:
        raise ValueError("Kamida bitta model tanlang")
    if limit is not None and limit < 1:
        raise ValueError("Hajm musbat son bo'lsin")
    if not models_file.MODEL_RE.match(judge or ""):
        raise ValueError("Hakam model ID noto'g'ri (masalan: openrouter/anthropic/claude-opus-5.5)")
    if not 0 < budget <= 10000:
        raise ValueError("Byudjet 0 dan katta bo'lsin")
    suite = suite_key(suite_parts)
    plan, manual = reasoning_plan(models, mode, overrides)
    lines = [models_file.line_for(m, plan[m]) for m in models]
    st = store.load_state()
    mock_only = all(m.startswith("mockllm/") for m in models)
    key = store.get_api_key()
    if not mock_only and not key:
        raise ValueError("Avval Sozlamalarda OpenRouter kalitini kiriting")
    est = estimate(models, suite, limit, judge, plan)
    if est["total"] > budget:
        raise ValueError(f"Taxminiy narx (${est['total']:.2f}) byudjetdan (${budget:.2f}) oshadi")
    if month_spent() + est["total"] > float(st["monthly_limit"]):
        raise ValueError(f"Oylik limit (${st['monthly_limit']:.0f}) oshib ketadi: bu oy ${month_spent():.2f} sarflangan")

    rid = "panel-" + dt.datetime.now().strftime("%Y-%m-%d_%H%M%S")
    d = run_dir(rid)
    d.mkdir(parents=True)
    (d / "models.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    rec = {"id": rid, "source": "panel", "name": name.strip()[:80] or ("Sinov" if limit else "To'liq baholash"),
           "models": models, "suite": suite, "limit": limit, "judge": judge, "budget": budget,
           "reasoning_mode": mode, "reasoning": plan, "reasoning_manual": manual,
           "estimate": round(est["total"], 2), "expected": est["tasks"] * len(models), "mock": mock_only,
           "status": "running", "started_at": now(), "finished_at": None, "cost": 0.0, "segments": [], "events": []}
    save(rid, rec)
    _spawn(rid, key)
    return rid


def _spawn(rid: str, key: str | None, skip: Path | None = None) -> None:
    rec = load(rid)
    d = run_dir(rid)
    st = store.load_state()
    env = {k: v for k, v in os.environ.items() if k not in ("OPENROUTER_API_KEY", "LIMIT", "UZ_SKIP_FILE")}
    env.update(UZ_SUITE=rec["suite"], MAX_CONN=str(st["max_conn"]), UZ_JUDGE=rec["judge"] or "",
               UZ_REASONING=rec["reasoning"] if isinstance(rec.get("reasoning"), str) else "", INSPECT_DISPLAY="plain", PYTHONUNBUFFERED="1")
    if key:
        env["OPENROUTER_API_KEY"] = key
    if rec["limit"]:
        env["LIMIT"] = str(rec["limit"])
    if skip:
        env["UZ_SKIP_FILE"] = str(skip)
    start_usage = openrouter.usage(key) if key and not rec["mock"] else None
    out = open(d / "run.out", "ab")
    out.write(f"\n### {now()} boshlandi\n".encode())
    out.flush()
    p = subprocess.Popen(["bash", "scripts/run_all.sh", str(d / "models.txt"), str(d)], cwd=store.ROOT, env=env,
                         stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
    out.close()
    segs = rec.get("segments", []) + [{"started_at": now(), "start_usage": start_usage, "cost": 0.0}]
    update(rid, pid=p.pid, status="running", segments=segs, finished_at=None)
    event(rid, "Baholash boshlandi" if len(segs) == 1 else "Baholash davom ettirildi")
    watch(rid, p)


def event(rid: str, msg: str) -> None:
    with _lock:
        rec = load(rid) or {}
        rec["events"] = ([{"t": now(), "m": msg}] + rec.get("events", []))[:50]
        save(rid, rec)


def _segment_cost(rid: str) -> float | None:
    """Joriy bo'lak narxi: kalit sarfining boshlanishdan beri o'sishi."""
    rec = load(rid)
    seg = rec["segments"][-1]
    if seg.get("start_usage") is None:
        return None
    u = openrouter.usage()
    if u is None:
        return None
    return max(0.0, u - seg["start_usage"])


def _set_cost(rid: str, seg_cost: float) -> dict:
    with _lock:
        rec = load(rid)
        rec["segments"][-1]["cost"] = round(seg_cost, 4)
        rec["cost"] = round(sum(s.get("cost", 0) for s in rec["segments"]), 4)
        save(rid, rec)
        return rec


def watch(rid: str, proc: subprocess.Popen | None = None) -> None:
    """Fon oqimi: narxni yangilaydi, byudjetdan oshsa to'xtatadi, tugaganda holatni yozadi."""
    if rid in _watchers and _watchers[rid].is_alive():
        return

    def loop():
        warned = False
        while True:
            rec = load(rid)
            pid = rec.get("pid")
            running = proc.poll() is None if proc else _alive(pid)
            c = _segment_cost(rid)
            if c is not None:
                rec = _set_cost(rid, c)
                if running and rec["cost"] >= rec["budget"] and not rec.get("stop_reason"):
                    update(rid, stop_reason="budget")
                    event(rid, f"Byudjet (${rec['budget']:.2f}) tugadi: baholash to'xtatildi")
                    _kill(pid)
                elif running and not warned and rec["cost"] >= 0.8 * rec["budget"]:
                    warned = True
                    event(rid, f"Byudjetning 80% sarflandi (${rec['cost']:.2f})")
            if not running:
                break
            time.sleep(POLL)
        code = proc.returncode if proc else None
        rec = load(rid)
        reason = rec.get("stop_reason")
        status = "stopped" if reason else ("finished" if code in (0, None) else "failed")
        prog = progress(rid)
        if status == "failed" and prog["done"] == prog["expected"]:
            status = "finished"  # run_all.sh xato kodi: ba'zi namunalar xato bo'lgan, lekin hamma loglar bor
        update(rid, status=status, finished_at=now(), pid=None)
        event(rid, {"finished": "Baholash tugadi", "stopped": "Baholash to'xtatildi",
                    "failed": f"Baholash xato bilan tugadi (kod {code})"}[status])
        if rec.get("segments") and rec["segments"][-1].get("start_usage") is not None:
            time.sleep(30)  # OpenRouter sarfi biroz kechikib yangilanadi
            c = _segment_cost(rid)
            if c is not None:
                _set_cost(rid, c)
        _save_token_stats(rid)

    t = threading.Thread(target=loop, name=f"watch-{rid}", daemon=True)
    _watchers[rid] = t
    t.start()


def resume_watchers() -> None:
    """Server qayta ishga tushganda ishlab turgan baholashlarni kuzatishni davom ettiradi."""
    for r in all_runs():
        rec = load(r["id"]) if r.get("source") == "panel" else None
        if rec and rec.get("status") == "running":
            if _alive(rec.get("pid")):
                watch(r["id"])
            else:
                update(r["id"], status="interrupted", pid=None)


def _kill(pid: int | None) -> None:
    if not pid or not _alive(pid):
        return
    try:
        os.killpg(pid, signal.SIGTERM)
    except ProcessLookupError:
        return

    def finish():
        time.sleep(15)
        if _alive(pid):
            try:
                os.killpg(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
    threading.Thread(target=finish, daemon=True).start()


def stop(rid: str) -> None:
    rec = load(rid)
    if not rec or rec.get("status") != "running":
        raise ValueError("Bu baholash ishlamayapti")
    update(rid, stop_reason="admin")
    event(rid, "Admin to'xtatdi")
    _kill(rec.get("pid"))


def resume(rid: str, extra_budget: float | None = None) -> None:
    rec = load(rid)
    if not rec or rec.get("source") != "panel":
        raise ValueError("Baholash topilmadi")
    if rec.get("status") == "running":
        raise ValueError("Baholash allaqachon ishlayapti")
    if active():
        raise ValueError("Boshqa baholash ishlayapti")
    key = store.get_api_key()
    if not rec["mock"] and not key:
        raise ValueError("OpenRouter kaliti kiritilmagan")
    budget = rec["budget"] + (extra_budget or 0) if rec.get("stop_reason") == "budget" else rec["budget"]
    if rec.get("cost", 0) >= budget:
        raise ValueError("Byudjet tugagan: davom ettirish uchun byudjetni oshiring")
    done = [k for k, v in _log_status(rid).items() if v["status"] == "success"]
    skip = run_dir(rid) / "skip.txt"
    skip.write_text("".join(f"{m}|{t}|{ds}\n" for m, t, ds in done), encoding="utf-8")
    update(rid, budget=budget, stop_reason=None)
    _spawn(rid, key, skip)


# ---------- jarayon ----------

def _header(path: str) -> dict:
    """Log sarlavhasi (namunalarsiz), fayl o'zgarmaguncha keshlanadi."""
    p = Path(path.removeprefix("file://"))
    try:
        mt = p.stat().st_mtime
    except OSError:
        return {}
    hit = _header_cache.get(path)
    if hit and hit[0] == mt:
        return hit[1]
    try:
        log = read_eval_log(path, header_only=True)
    except Exception:  # yozilayotgan fayl
        return {}
    usage = {k: [v.input_tokens or 0, v.output_tokens or 0] for k, v in (log.stats.model_usage or {}).items()}
    think = {k: v.reasoning_tokens or 0 for k, v in (log.stats.model_usage or {}).items()}
    h = {"model": log.eval.model, "task": log.eval.task.split("/")[-1], "ds": (log.eval.task_args or {}).get("dataset", ""),
         "status": log.status, "samples": log.results.total_samples if log.results else 0,
         "created": log.eval.created, "usage": usage, "think": think, "reasoning": R.from_log(log.eval),
         "error": (str(log.error.message)[:300] if log.error else "")}
    _header_cache[path] = (mt, h)
    return h


def _log_status(rid: str) -> dict:
    """(model, topshiriq, dataset) -> eng oxirgi log sarlavhasi."""
    out: dict = {}
    d = run_dir(rid)
    if not d.exists():
        return out
    for info in list_eval_logs(str(d), recursive=False):
        h = _header(info.name)
        if not h:
            continue
        k = (h["model"], h["task"], h["ds"])
        if k not in out or (h["created"] or "") >= (out[k]["created"] or ""):
            # bajarilgan natija keyingi bekor qilingan urinishdan muhimroq
            if k in out and out[k]["status"] == "success" and h["status"] != "success":
                continue
            out[k] = h
    return out


def _tail(path: Path, n: int = 4000) -> str:
    if not path.exists():
        return ""
    with open(path, "rb") as f:
        f.seek(max(0, path.stat().st_size - n))
        return f.read().decode("utf-8", "replace")


def progress(rid: str) -> dict:
    rec = load(rid) or {}
    try:
        sp = specs(rec["suite"]) if rec.get("suite") else []
    except ValueError:
        sp = []
    logs = _log_status(rid)
    tail = _tail(run_dir(rid) / "run.out")
    cur_model = cur_ds = None
    for line in tail.splitlines():
        if line.startswith("=== ") and line.endswith(" ==="):
            cur_model = line[4:-4]
        elif line.startswith("--- "):
            m = re.match(r"--- (\S+) \(([^,)]+)", line)
            cur_ds = m.group(2) if m and "o'tkazib" not in line else None
    running = rec.get("status") == "running"
    rows, done, failed = [], 0, 0
    for m in rec.get("models", []):
        cells, mdone = [], 0
        for s in sp:
            h = logs.get((m, s["task"], s["ds"]))
            st = h["status"] if h else ("started" if running and m == cur_model and s["ds"] == cur_ds else "queued")
            if st == "success":
                mdone += 1
            elif st in ("error", "cancelled"):
                failed += 1
            cells.append({"st": st, "label": f"{s['task']} · {Path(s['ds']).stem}"})
        done += mdone
        state = "done" if mdone == len(sp) and sp else ("run" if running and m == cur_model else
                ("err" if any(c["st"] in ("error", "cancelled") for c in cells) else "wait"))
        plan = rec.get("reasoning") if isinstance(rec.get("reasoning"), dict) else {}
        rows.append({"model": m, "cells": cells, "done": mdone, "total": len(sp), "state": state,
                     "think": R.LABELS.get(plan[m], plan[m]) if m in plan else None,
                     "manual": m in (rec.get("reasoning_manual") or [])})
    expected = len(sp) * len(rec.get("models", []))
    return {"id": rid, "status": rec.get("status"), "done": done, "expected": expected, "failed": failed,
            "pct": round(100 * done / expected) if expected else 0, "rows": rows, "cost": rec.get("cost"),
            "budget": rec.get("budget"), "events": rec.get("events", [])[:15],
            "log": "\n".join(tail.splitlines()[-25:]), "stop_reason": rec.get("stop_reason")}


def _save_token_stats(rid: str) -> None:
    """Haqiqiy tokenlardan bitta javobga o'rtachani saqlaydi: keyingi narx taxmini aniqroq.

    Kalitlar: model|topshiriq|dataset|thinking, model|topshiriq|thinking (topshiriq datasetlari bo'yicha
    tortilgan o'rtacha) va judge|hakam (baholangan bitta javobga)."""
    stats = token_stats()
    per_task: dict = {}
    judge: dict = {}
    for (m, task, ds), h in _log_status(rid).items():
        if h["status"] != "success" or not h["samples"] or m not in h["usage"]:
            continue
        n, r = h["samples"], h.get("reasoning", "")
        tin, tout = h["usage"][m]
        stats[f"{m}|{task}|{ds}|{r}"] = [round(tin / n), round(tout / n)]
        a = per_task.setdefault(f"{m}|{task}|{r}", [0, 0, 0])
        a[0] += tin; a[1] += tout; a[2] += n
        for jm, (jin, jout) in h["usage"].items():
            if jm != m:
                b = judge.setdefault(f"judge|{jm}", [0, 0, 0])
                b[0] += jin; b[1] += jout; b[2] += n
    for k, (tin, tout, n) in (per_task | judge).items():
        stats[k] = [round(tin / n), round(tout / n)]
    store.write_private(store.DATA / "token_stats.json", json.dumps(stats, indent=1).encode())


def usage(rid: str) -> dict:
    """Har bir model bo'yicha haqiqiy token sarfi va narxi (loglardan, joriy OpenRouter narxlari bilan).

    Barcha urinishlar hisoblanadi (qayta ishga tushirilgan va to'xtatilganlari ham): pul ularga ham ketgan.
    Hakam sarfi u baholagan model qatoriga yoziladi."""
    rec = load(rid) or {}
    d = run_dir(rid)
    pr = openrouter.prices()
    price = lambda m: pr.get(m.removeprefix("openrouter/"))
    cost = lambda m, t: (t[0] * p[0] + t[1] * p[1]) / 1e6 if (p := price(m)) else None
    rows = {m: {"model": m, "answers": 0, "in": 0, "out": 0, "think": 0, "j_in": 0, "j_out": 0, "judge": None}
            for m in rec.get("models", [])}
    if d.exists():
        for info in list_eval_logs(str(d), recursive=False):
            h = _header(info.name)
            if not h or h["model"] not in rows:
                continue
            r = rows[h["model"]]
            r["answers"] += h["samples"] or 0
            for um, (tin, tout) in h["usage"].items():
                if um == h["model"]:
                    r["in"] += tin; r["out"] += tout; r["think"] += h["think"].get(um, 0)
                else:
                    r["j_in"] += tin; r["j_out"] += tout; r["judge"] = um
    out, total, unpriced = [], 0.0, []
    for r in rows.values():
        mc = cost(r["model"], (r["in"], r["out"]))
        jc = cost(r["judge"], (r["j_in"], r["j_out"])) if r["judge"] else 0.0
        if mc is None and r["in"] + r["out"] and not r["model"].startswith("mockllm/"):
            unpriced.append(r["model"])
        if jc is None:
            unpriced.append(r["judge"])
        r |= {"cost": mc or 0.0, "judge_cost": jc or 0.0, "total": (mc or 0.0) + (jc or 0.0),
              "per_1k": ((mc or 0.0) + (jc or 0.0)) * 1000 / r["answers"] if r["answers"] else None}
        total += r["total"]
        out.append(r)
    return {"rows": out, "total": total, "actual": rec.get("cost"), "unpriced": sorted(set(unpriced)),
            "tokens": sum(r["in"] + r["out"] + r["j_in"] + r["j_out"] for r in out)}
