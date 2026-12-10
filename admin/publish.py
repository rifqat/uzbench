"""E'lon qilish: baholash loglaridan site/data.json (scripts/export_site.py) va GitHub Pages'ga push.

Push faqat shu repoga yozish huquqi bor alohida deploy kalit bilan qilinadi (shaxsiy kalit emas).
Saytga faqat ballar va namunaviy javoblar chiqadi: API kalit, run.out va server fayllari chiqmaydi.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import uuid
from pathlib import Path

from uzbench import reasoning as R

from . import runs, store

PY = sys.executable
EXPORT = store.ROOT / "scripts" / "export_site.py"
PAGES = store.DATA / "pages"
KEY = store.DATA / "deploy_key"
REPO_RE = re.compile(r"^(git@github\.com:|https://github\.com/)[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?(\.git)?$")
BRANCH_RE = re.compile(r"^[A-Za-z0-9._/-]{1,60}$")
SITE_FILES = ("index.html", "data.json", "versions")
jobs: dict[str, dict] = {}


def _job(fn, *args) -> str:
    jid = uuid.uuid4().hex[:12]
    jobs[jid] = {"status": "running", "msg": "", "result": None}

    def run():
        try:
            jobs[jid].update(status="done", result=fn(*args))
        except Exception as e:  # xabar foydalanuvchiga ko'rsatiladi
            jobs[jid].update(status="error", msg=str(e)[:2000])
    threading.Thread(target=run, daemon=True).start()
    return jid


def site_data() -> dict | None:
    p = store.SITE / "data.json"
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
    except ValueError:
        return None


def _export(rid: str, out: Path, version: str | None, note: str, prices: bool) -> dict:
    cmd = [PY, str(EXPORT), str(runs.run_dir(rid)), "--out", str(out), "--note", note]
    mode = (runs.load(rid) or {}).get("reasoning_mode")
    if mode in R.MODES:
        cmd += ["--think-mode", mode]
    if version:
        cmd += ["--version", version]
    if not prices:
        cmd.append("--no-prices")
    r = subprocess.run(cmd, cwd=store.ROOT, capture_output=True, text=True, timeout=1800)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout).strip().splitlines()[-1] if (r.stderr or r.stdout).strip() else "eksport xatosi")
    return json.loads(out.read_text(encoding="utf-8"))


def board(data: dict) -> list[dict]:
    """Reyting: o'rtacha ball (barcha ko'nikmalar bo'lsa), o'rin, oldingi versiyaga nisbatan o'zgarish."""
    rows = []
    for m in data.get("models", []):
        s = m.get("s") or []
        avg = sum(s) / len(s) if s and all(x is not None for x in s) else None
        rows.append({"id": m["id"], "n": m["n"], "t": m["t"], "avg": avg, "prev": m.get("prev", "absent")})
    ranked = sorted([r for r in rows if r["avg"] is not None], key=lambda r: -r["avg"])
    for i, r in enumerate(ranked):
        r["rank"] = i + 1
    for r in rows:
        r.setdefault("rank", None)
    return ranked + [r for r in rows if r["avg"] is None]


def _preview(rid: str) -> dict:
    d = store.DATA / "preview" / rid
    if d.exists():
        shutil.rmtree(d)
    d.mkdir(parents=True)
    cur = site_data()
    if cur and not cur.get("demo"):  # e'londagidek: namuna bilan solishtirilmaydi
        shutil.copy(store.SITE / "data.json", d / "data.json")
    data = _export(rid, d / "data.json", None, "", prices=False)
    return {"board": board(data), "checks": checks(rid, data, cur), "version": data["version"]["name"],
            "site_version": (cur or {}).get("version", {}).get("name") if cur and not cur.get("demo") else None}


def preview(rid: str) -> str:
    runs.run_dir(rid)
    return _job(_preview, rid)


def checks(rid: str, data: dict, cur: dict | None) -> list[dict]:
    rec = runs.load(rid) or {}
    out = []

    def add(ok, title, detail=""):
        out.append({"ok": ok, "t": title, "d": detail})

    if rec.get("source") == "panel":
        p = runs.progress(rid)
        add(p["done"] == p["expected"], f"{p['done']} / {p['expected']} topshiriq bajarilgan.",
            "" if p["done"] == p["expected"] else "Bajarilmaganlar saytda bo'sh ko'rinadi: davom ettirib tugating.")
        if rec.get("limit"):
            add(False, "Bu sinov baholashi (har topshiriqdan " + str(rec["limit"]) + " ta savol).",
                "Saytga faqat to'liq baholash chiqadi.")
    if data.get("partial"):
        add(False, "Loglarda qisqartirilgan baholash bor.", "Eksport buni rad etadi.")

    # ---- thinking: hamma model bir qoida bo'yicha baholanganmi
    if isinstance(rec.get("reasoning"), dict):
        man = rec.get("reasoning_manual") or []
        mode = R.MODES.get(rec.get("reasoning_mode"), rec.get("reasoning_mode"))
        add(not man, f"Thinking: «{mode}» rejimi" + (f", {len(man)} ta model qo'lda sozlangan." if man else "."),
            (", ".join(m.removeprefix("openrouter/") for m in man) + ": rejimdan farq qiladi, solishtirish to'liq adolatli emas.")
            if man else "Hamma model bir xil qoida bo'yicha baholangan.")
    else:
        add(False, "Thinking sozlanmagan (provayder standarti).",
            "Modellar har xil darajada o'ylagan (masalan GLM va Kimi max, GPT medium): solishtirish adolatsiz.")
    mixed = [m["n"] for m in data.get("models", []) if m.get("think") == "mixed"]
    if mixed:
        add(False, "Ba'zi modellar topshiriqlarda har xil thinking bilan baholangan.", ", ".join(mixed))
    leaks = []
    for (m, task, _ds), h in runs._log_status(rid).items():
        t = (h.get("think") or {}).get(m, 0)
        if h.get("reasoning") == "off" and t:
            leaks.append(f"{m.removeprefix('openrouter/')} ({task}: {t:,} token)".replace(",", " "))
    if leaks:
        add(False, "Thinking o'chiq deb belgilangan, lekin model baribir o'ylagan.",
            "; ".join(leaks[:6]) + ". Provayder o'chirishni qo'llamagan bo'lishi mumkin: saytda bu ko'rsatiladi.")
    if data.get("mcq_cot") == "mixed":
        add(False, "Test savollari aralash shablon bilan baholangan.",
            "Ba'zi loglarda model o'ylab javob bergan (cot), ba'zilarida faqat harf yozgan: ballar solishtirib bo'lmaydi.")
    if cur and not cur.get("demo") and data.get("mcq_cot") in (True, False) \
            and bool(cur.get("mcq_cot")) != data["mcq_cot"]:
        add(True, "Test savollari shabloni saytdagi versiyadan farq qiladi.",
            "Yangisida test savollarida model " + ("avval o'ylab, keyin javob beradi" if data["mcq_cot"] else "faqat harf yozadi")
            + ": «Bilim» va turkiy tillar ballari shu sababli o'zgaradi. E'lon izohida yozib qo'ying.")
    if cur and not cur.get("demo") and cur.get("think_mode") and data.get("think_mode") \
            and cur["think_mode"] != data["think_mode"]:
        add(False, "Thinking rejimi saytdagi versiyadan farq qiladi.",
            f"Saytda «{R.MODES[cur['think_mode']]}», yangisida «{R.MODES[data['think_mode']]}»: o'rinlar o'zgarishi rejim tufayli bo'ladi.")
    if cur and not cur.get("demo"):
        if cur.get("judge") and data.get("judge") and cur["judge"] != data["judge"]:
            add(False, "Hakam model o'zgargan.", f"Saytda {cur['judge']}, yangisida {data['judge']}: erkin yozish ballari solishtirib bo'lmaydi.")
        else:
            add(True, "Hakam bir xil.", data.get("judge") or "")
        gone = {m["id"] for m in cur.get("models", [])} - {m["id"] for m in data.get("models", [])}
        if gone:
            add(False, f"{len(gone)} ta model yangi versiyada yo'q.", ", ".join(sorted(gone)) + " reytingdan chiqadi.")
        for r in board(data):
            p = r["prev"]
            if isinstance(p, dict) and p.get("avg") is not None and r["avg"] is not None and r["avg"] - p["avg"] <= -4:
                add(False, f"{r['n']} balli {p['avg'] - r['avg']:.1f} pastga tushdi.", "Provayder xatolari sababli bo'lishi mumkin: javoblarni ko'rib chiqing.")
    elif cur and cur.get("demo"):
        add(True, "Bu birinchi haqiqiy e'lon.", "Saytdagi namuna ma'lumotlar zaxiraga olinadi va o'chiriladi.")
    missing = [m["n"] for m in data.get("models", []) if any(x is None for x in (m.get("s") or [None]))]
    if missing:
        add(False, "Ba'zi ko'nikmalar bajarilmagan.", ", ".join(missing) + ": umumiy ball hisoblanmaydi.")
    return out


def blocking(rid: str) -> str | None:
    rec = runs.load(rid) or {}
    if rec.get("status") == "running":
        return "Baholash hali tugamagan"
    if rec.get("limit"):
        return "Sinov baholashini saytga chiqarib bo'lmaydi"
    if rec.get("mock"):
        return "mockllm bilan qilingan texnik sinovni saytga chiqarib bo'lmaydi"
    return None


def _publish(rid: str, version: str, note: str) -> dict:
    cur = site_data()
    if cur and cur.get("demo"):  # birinchi haqiqiy e'lon: namunani zaxiraga
        bk = store.DATA / "demo_backup" / dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        bk.mkdir(parents=True)
        shutil.move(str(store.SITE / "data.json"), bk / "data.json")
        if (store.SITE / "versions").exists():
            shutil.move(str(store.SITE / "versions"), bk / "versions")
    data = _export(rid, store.SITE / "data.json", version or None, note, prices=True)
    st = store.load_state()
    url = st.get("site_url")
    pushed, push_msg = False, (f"Sayt yangilandi: {url}" if url else "Serverdagi site/ papka yangilandi.")
    if st.get("pages_repo"):
        push_msg = (f"Sayt yangilandi: {url}. " if url else "") + push_site(data["version"]["name"])
        pushed = True
    hist = st.get("published", [])
    hist.insert(0, {"version": data["version"]["name"], "run": rid, "at": runs.now(), "pushed": pushed})
    store.save_state(published=hist[:100])
    return {"version": data["version"]["name"], "pushed": pushed, "msg": push_msg}


def publish(rid: str, version: str, note: str) -> str:
    if version and not re.match(r"^[A-Za-z0-9._-]{1,40}$", version):
        raise ValueError("Versiya nomi faqat harf, raqam, . _ - bo'lsin")
    why = blocking(rid)
    if why:
        raise ValueError(why)
    return _job(_publish, rid, version.strip(), note.strip()[:300])


# ---------- GitHub Pages ----------

def deploy_pubkey() -> str | None:
    p = KEY.with_suffix(".pub")
    return p.read_text().strip() if p.exists() else None


def make_deploy_key() -> str:
    if KEY.exists():
        raise ValueError("Deploy kalit allaqachon bor")
    store.DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "uzbench-admin-deploy", "-f", str(KEY)],
                   check=True, capture_output=True)
    os.chmod(KEY, 0o600)
    return deploy_pubkey()


def _git(*args, cwd=PAGES, check=True) -> subprocess.CompletedProcess:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0",
           "GIT_SSH_COMMAND": f"ssh -i {KEY} -o IdentitiesOnly=yes -o BatchMode=yes "
                              f"-o StrictHostKeyChecking=accept-new -o UserKnownHostsFile={store.DATA / 'known_hosts'}"}
    r = subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True, timeout=300)
    if check and r.returncode != 0:
        raise RuntimeError(f"git {args[0]}: {(r.stderr or r.stdout).strip()[-500:]}")
    return r


def push_site(version: str) -> str:
    st = store.load_state()
    repo, branch = st["pages_repo"], st["pages_branch"] or "gh-pages"
    if not REPO_RE.match(repo) or not BRANCH_RE.match(branch):
        raise ValueError("GitHub repo yoki branch noto'g'ri")
    if repo.startswith("git@") and not KEY.exists():
        raise ValueError("Avval Sozlamalarda deploy kalit yarating va uni GitHub repoga qo'shing")
    if not (PAGES / ".git").exists():
        PAGES.mkdir(parents=True, exist_ok=True)
        _git("init", "-q")
        _git("remote", "add", "origin", repo)
    else:
        _git("remote", "set-url", "origin", repo)
    has_remote = _git("fetch", "-q", "origin", branch, check=False).returncode == 0
    if has_remote:
        _git("checkout", "-q", "-B", branch, f"origin/{branch}")
    else:
        _git("checkout", "-q", "--orphan", branch, check=False)
    for p in PAGES.iterdir():  # saytni to'liq almashtiramiz (CNAME saqlanadi)
        if p.name in (".git", "CNAME"):
            continue
        shutil.rmtree(p) if p.is_dir() else p.unlink()
    for name in SITE_FILES:
        src = store.SITE / name
        if src.is_dir():
            shutil.copytree(src, PAGES / name)
        elif src.exists():
            shutil.copy(src, PAGES / name)
    (PAGES / ".nojekyll").write_text("")
    _git("add", "-A")
    if _git("diff", "--cached", "--quiet", check=False).returncode == 0:
        return "O'zgarish yo'q: sayt allaqachon shu holatda."
    _git("-c", "user.name=uzbench admin", "-c", "user.email=admin@uzbench.local",
         "commit", "-q", "-m", f"uzbench {version}")
    _git("push", "-q", "origin", branch)
    return f"GitHub Pages'ga yuborildi ({branch}). Sayt 1–2 daqiqada yangilanadi."
