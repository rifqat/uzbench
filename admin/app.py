"""uzbench admin paneli: FastAPI ilovasi. Faqat 127.0.0.1 da ishlaydi (SSH tunnel yoki Tailscale orqali oching)."""

from __future__ import annotations

import datetime as dt
import re
import secrets
from contextlib import asynccontextmanager
import time
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from uzbench import reasoning as R

from . import models_file, openrouter, publish, runs, store

HERE = Path(__file__).parent
SESSION_HOURS = 8
MAX_FAILS, LOCK_MIN = 5, 15

@asynccontextmanager
async def lifespan(_app):
    runs.resume_watchers()  # server qayta ishga tushsa, ishlab turgan baholashni kuzatishda davom etadi
    yield


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")


# ---------- ommaviy manzil: aichat.rifqat.uz/uzbench/admin/ (nginx orqali, IP cheklovi bilan) ----------
# nginx prefiksni olib tashlab, 127.0.0.1:8086 ga X-Forwarded-Prefix bilan uzatadi. Faqat aynan shu qiymat qabul
# qilinadi. Bunday so'rovda havola va yo'naltirishlarga prefiks qo'shiladi, sessiya cookie'si esa Secure bo'lib,
# faqat shu yo'lga beriladi (domen ildizidagi boshqa ilovaga yuborilmaydi). SSH tunnel orqali kirish avvalgidek.
PUBLIC_PREFIX = "/uzbench/admin"


def prefix(request: Request) -> str:
    return request.scope.get("uzb_prefix", "")


def go(request: Request, path: str) -> RedirectResponse:
    return RedirectResponse(prefix(request) + path, status_code=303)


class PublicPrefix:
    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.inner(scope, receive, send)
        client = (scope.get("client") or ("",))[0]
        hdr = dict(scope.get("headers") or [])
        public = client in ("127.0.0.1", "::1") and hdr.get(b"x-forwarded-prefix") == PUBLIC_PREFIX.encode()
        scope["uzb_prefix"] = PUBLIC_PREFIX if public else ""
        if not public:
            return await self.inner(scope, receive, send)

        async def send_public(msg):
            if msg["type"] == "http.response.start":
                headers = []
                for k, v in msg.get("headers", []):
                    if k.lower() == b"set-cookie":
                        v = re.sub(rb"(?i);\s*path=/(?=;|$)", b"; path=" + PUBLIC_PREFIX.encode() + b"/", v)
                        if not re.search(rb"(?i);\s*secure(;|$)", v):
                            v += b"; secure"
                    headers.append((k, v))
                msg = {**msg, "headers": headers}
            await send(msg)

        await self.inner(scope, receive, send_public)


templates = Jinja2Templates(directory=HERE / "templates", context_processors=[lambda r: {"P": prefix(r)}])


@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers["Content-Security-Policy"] = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                                               "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; "
                                               "base-uri 'none'; form-action 'self'")
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Cache-Control"] = "no-store"
    return resp


app.add_middleware(SessionMiddleware, secret_key=store.session_secret(), session_cookie="uzbench_admin",
                   max_age=SESSION_HOURS * 3600, same_site="strict", https_only=False)
app.add_middleware(PublicPrefix)  # eng tashqi qatlam: prefiksni hammadan oldin aniqlaydi


# ---------- yordamchilar ----------

class NeedLogin(Exception):
    pass


@app.exception_handler(NeedLogin)
async def _need_login(request: Request, exc: NeedLogin):
    if request.url.path.startswith("/api/"):
        return JSONResponse({"error": "Sessiya tugadi: qayta kiring"}, status_code=401)
    return go(request, "/login")


def user(request: Request) -> str:
    s = request.session
    if not s.get("user") or time.time() - s.get("at", 0) > SESSION_HOURS * 3600:
        s.clear()
        raise NeedLogin()
    return s["user"]


def csrf_token(request: Request) -> str:
    if "csrf" not in request.session:
        request.session["csrf"] = secrets.token_urlsafe(32)
    return request.session["csrf"]


def check_csrf(request: Request, token: str | None) -> None:
    token = token or request.headers.get("x-csrf-token")
    if not token or not secrets.compare_digest(token, request.session.get("csrf", "")):
        raise HTTPException(403, "CSRF tekshiruvi o'tmadi: sahifani yangilang")


def flash(request: Request, msg: str, kind: str = "ok") -> None:
    request.session.setdefault("flash", []).append([kind, msg])


_key_cache: dict = {"t": 0.0, "v": None}


def key_info(force: bool = False) -> dict:
    if force or time.time() - _key_cache["t"] > 60:
        _key_cache.update(t=time.time(), v=openrouter.key_info())
    return _key_cache["v"]


def render(request: Request, name: str, active: str, **ctx) -> HTMLResponse:
    run = runs.active()
    ctx.update(request=request, active=active, csrf=csrf_token(request), user=request.session.get("user"),
               flashes=request.session.pop("flash", []), running=run,
               running_pct=runs.progress(run["id"])["pct"] if run else None,
               key=key_info() if store.get_api_key() else None,
               session_left=max(0, int((request.session.get("at", time.time()) + SESSION_HOURS * 3600 - time.time()) / 3600)),
               st=store.load_state())
    return templates.TemplateResponse(request, name, ctx)


def short(mid: str) -> str:
    return mid.removeprefix("openrouter/")


def money(v) -> str:
    return "—" if v is None else f"${v:,.2f}"


def tok(n) -> str:
    """Token soni qisqa: 2.4M, 160K, 950."""
    n = n or 0
    return f"{n / 1e6:.1f}M" if n >= 1e6 else f"{n / 1e3:.0f}K" if n >= 1e4 else f"{n / 1e3:.1f}K" if n >= 1e3 else str(n)


def fdate(iso: str | None) -> str:
    if not iso:
        return "—"
    try:
        d = dt.datetime.fromisoformat(iso)
    except ValueError:
        return iso
    oy = ["yan", "fev", "mar", "apr", "may", "iyun", "iyul", "avg", "sen", "okt", "noy", "dek"][d.month - 1]
    return f"{d.day}-{oy} {d:%H:%M}"


def think_info(model: str, saved: str = "auto") -> dict:
    """Kartochka uchun: tanlash mumkin bo'lgan qiymatlar va har rejimda avto nima bo'lishi."""
    meta = openrouter.reasoning_meta(model)
    opts = R.options(meta)
    return {"opts": opts, "saved": saved if saved == "auto" or saved in opts else "auto",
            "min": R.resolve(meta, "min"), "high": R.resolve(meta, "high"), "known": meta is not None,
            "mandatory": bool(meta and meta["mandatory"])}


templates.env.filters.update(short=short, money=money, fdate=fdate, q=quote, tok=tok)
templates.env.globals.update(TL=R.LABELS, MODES=R.MODES)
STATUS = {"running": ("ishlayapti", "run"), "finished": ("tugadi", "ok"), "stopped": ("to'xtatildi", "warn"),
          "failed": ("xato", "bad"), "interrupted": ("uzilib qoldi", "bad")}
templates.env.globals.update(STATUS=STATUS, SUITES=runs.SUITES)


# ---------- kirish ----------

_fails: list[float] = []


def locked_for() -> int:
    recent = [t for t in _fails if time.time() - t < LOCK_MIN * 60]
    _fails[:] = recent
    return int(LOCK_MIN * 60 - (time.time() - recent[-MAX_FAILS])) if len(recent) >= MAX_FAILS else 0


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    return templates.TemplateResponse(request, "login.html", {"csrf": csrf_token(request), "error": None,
                                                              "no_password": not store.load_state().get("password")})


@app.post("/login")
def login(request: Request, username: str = Form(""), password: str = Form(""), csrf: str = Form("")):
    check_csrf(request, csrf)
    err = None
    wait = locked_for()
    if not store.load_state().get("password"):
        err = "Parol o'rnatilmagan. Serverda: .venv/bin/python -m admin set-password"
    elif wait:
        err = f"Ko'p marta noto'g'ri kiritildi. {wait // 60 + 1} daqiqadan keyin urinib ko'ring."
    elif username != "admin" or not store.check_password(password):
        _fails.append(time.time())
        err = "Login yoki parol noto'g'ri."
    if err:
        return templates.TemplateResponse(request, "login.html", {"csrf": csrf_token(request), "error": err,
                                                                  "no_password": False}, status_code=401)
    _fails.clear()
    request.session.clear()
    request.session.update(user="admin", at=time.time(), csrf=secrets.token_urlsafe(32))
    return go(request, "/")


@app.post("/logout")
def logout(request: Request, csrf: str = Form("")):
    check_csrf(request, csrf)
    request.session.clear()
    return go(request, "/login")


# ---------- bosh sahifa ----------

@app.get("/", response_class=HTMLResponse)
def overview(request: Request):
    user(request)
    all_runs = runs.all_runs()
    site = publish.site_data()
    ms = models_file.parse()
    run = runs.active()
    return render(request, "overview.html", "overview", runs=all_runs[:8], site=site,
                  n_active=sum(m["active"] for m in ms), n_open=sum(m["active"] and openrouter.is_open(short(m["model"])) for m in ms),
                  month=runs.month_spent(), progress=runs.progress(run["id"]) if run else None,
                  spend=[r for r in all_runs if r.get("source") == "panel"][:6])


# ---------- yangi baholash ----------

@app.get("/runs/new", response_class=HTMLResponse)
def new_run(request: Request):
    user(request)
    pr = openrouter.prices()
    ms = [m | {"short": short(m["model"]), "open": openrouter.is_open(short(m["model"])),
               "price": pr.get(short(m["model"])), "t": think_info(m["model"], m["reasoning"])}
          for m in models_file.parse() if m["active"]]
    suites = []
    for k, (n, d) in runs.SUITES.items():
        try:
            sp = runs.specs(k)
        except ValueError:
            sp = []
        suites.append({"k": k, "n": n, "d": d, "q": sum(s["n"] for s in sp), "tasks": len(sp)})
    judges = sorted({"openrouter/" + m["id"] for m in openrouter.catalog()} | {store.load_state()["judge"]})
    return render(request, "new_run.html", "newrun", models=ms, suites=suites, judges=judges)


@app.post("/api/estimate")
async def api_estimate(request: Request):
    user(request)
    check_csrf(request, None)
    b = await request.json()
    try:
        limit = int(b["limit"]) if b.get("limit") else None
        models = list(b.get("models", []))
        overrides = {k: str(v) for k, v in (b.get("reasoning") or {}).items()}
        plan, manual = runs.reasoning_plan(models, str(b.get("mode") or "min"), overrides)
        e = runs.estimate(models, runs.suite_key(list(b.get("suites", []))), limit, b.get("judge") or None, plan)
    except (ValueError, KeyError) as ex:
        return JSONResponse({"error": str(ex)}, status_code=400)
    e["month_left"] = float(store.load_state()["monthly_limit"]) - runs.month_spent()
    e["rows"] = [{"model": short(r["model"]), "cost": r["cost"],
                  "think": R.LABELS.get(plan.get(r["model"], ""), "") if r["model"] in plan else None} for r in e["rows"]]
    e["manual"] = [short(m) for m in manual]
    return e


@app.post("/runs")
async def create_run(request: Request):
    user(request)
    form = await request.form()
    check_csrf(request, form.get("csrf"))
    try:
        limit = form.get("limit") or ""
        models = form.getlist("models")
        overrides = {m: str(form.get(f"r:{m}") or "auto") for m in models}
        rid = runs.start(models=models, suite_parts=form.getlist("suites"),
                         limit=int(limit) if limit else None, judge=(form.get("judge") or "").strip(),
                         budget=float(form.get("budget") or 0), mode=str(form.get("mode") or "min"),
                         overrides=overrides, name=form.get("name") or "")
    except ValueError as e:
        flash(request, str(e), "bad")
        return go(request, "/runs/new")
    return go(request, f"/runs/{rid}")


# ---------- jarayon ----------

@app.get("/runs/{rid}", response_class=HTMLResponse)
def run_page(request: Request, rid: str):
    user(request)
    try:
        rec = runs.load(rid)
    except ValueError:
        rec = None
    if not rec:
        raise HTTPException(404, "Baholash topilmadi")
    return render(request, "run.html", "run", rec=rec, progress=runs.progress(rid), usage=runs.usage(rid))


@app.get("/runs/current/go")
def current_run(request: Request):
    user(request)
    run = runs.active() or next((r for r in runs.all_runs() if r.get("source") == "panel"), None)
    return go(request, f"/runs/{run['id']}" if run else "/runs/new")


@app.get("/api/runs/{rid}/progress")
def api_progress(request: Request, rid: str):
    user(request)
    try:
        if not runs.load(rid):
            raise ValueError
    except ValueError:
        return JSONResponse({"error": "topilmadi"}, status_code=404)
    p = runs.progress(rid)
    for r in p["rows"]:
        r["model"] = short(r["model"])
    return p


@app.post("/runs/{rid}/stop")
def stop_run(request: Request, rid: str, csrf: str = Form("")):
    user(request)
    check_csrf(request, csrf)
    try:
        runs.stop(rid)
        flash(request, "To'xtatish buyrug'i yuborildi. Tugallanmagan topshiriqni keyin davom ettirish mumkin.")
    except ValueError as e:
        flash(request, str(e), "bad")
    return go(request, f"/runs/{rid}")


@app.post("/runs/{rid}/resume")
def resume_run(request: Request, rid: str, csrf: str = Form(""), extra: str = Form("")):
    user(request)
    check_csrf(request, csrf)
    try:
        runs.resume(rid, float(extra) if extra else None)
        flash(request, "Baholash tugagan joyidan davom ettirildi.")
    except ValueError as e:
        flash(request, str(e), "bad")
    return go(request, f"/runs/{rid}")


# ---------- natijalar va e'lon ----------

@app.get("/results", response_class=HTMLResponse)
def results(request: Request, run: str = ""):
    user(request)
    all_runs = [r for r in runs.all_runs() if r.get("status") != "running"]
    sel = next((r for r in all_runs if r["id"] == run), all_runs[0] if all_runs else None)
    site = publish.site_data()
    return render(request, "results.html", "results", runs=all_runs, sel=sel, site=site,
                  site_board=publish.board(site) if site else [], blocking=publish.blocking(sel["id"]) if sel else None)


@app.post("/api/results/{rid}/preview")
def api_preview(request: Request, rid: str):
    user(request)
    check_csrf(request, None)
    try:
        return {"job": publish.preview(rid)}
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)


@app.post("/api/results/{rid}/publish")
async def api_publish(request: Request, rid: str):
    user(request)
    check_csrf(request, None)
    b = await request.json()
    if not b.get("confirm"):
        return JSONResponse({"error": "Tasdiqlash belgisini qo'ying"}, status_code=400)
    try:
        return {"job": publish.publish(rid, b.get("version", ""), b.get("note", ""))}
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)


@app.get("/api/jobs/{jid}")
def api_job(request: Request, jid: str):
    user(request)
    j = publish.jobs.get(jid)
    if not j:
        return JSONResponse({"error": "topilmadi"}, status_code=404)
    return j


# ---------- modellar ----------

@app.get("/models", response_class=HTMLResponse)
def models_page(request: Request):
    user(request)
    pr = openrouter.prices()
    site = publish.site_data()
    scores = {}
    if site and not site.get("demo"):
        scores = {r["id"]: r["avg"] for r in publish.board(site)}
    ms = [m | {"short": short(m["model"]), "open": openrouter.is_open(short(m["model"])),
               "price": pr.get(short(m["model"])), "score": scores.get(short(m["model"])),
               "t": think_info(m["model"], m["reasoning"])} for m in models_file.parse()]
    return render(request, "models.html", "models", models=ms)


@app.get("/api/catalog")
def api_catalog(request: Request, q: str = ""):
    user(request)
    have = {short(m["model"]) for m in models_file.parse()}
    q = q.lower().strip()
    hits = [m | {"added": m["id"] in have} for m in openrouter.catalog()
            if not q or q in m["id"].lower() or q in m["name"].lower()]
    return {"total": len(openrouter.catalog()), "models": hits[:40]}


@app.post("/models/add")
def model_add(request: Request, model: str = Form(...), csrf: str = Form("")):
    user(request)
    check_csrf(request, csrf)
    try:
        mid = model.strip()
        models_file.add(mid if "/" in mid and mid.split("/")[0] in ("openrouter", "mockllm") else "openrouter/" + mid)
        flash(request, f"{short(mid)} qo'shildi. Avval kichik sinov baholashidan o'tkazing.")
    except ValueError as e:
        flash(request, str(e), "bad")
    return go(request, "/models")


@app.post("/models/toggle")
def model_toggle(request: Request, model: str = Form(...), active: str = Form(...), csrf: str = Form("")):
    user(request)
    check_csrf(request, csrf)
    try:
        models_file.set_active(model, active == "1")
    except ValueError as e:
        flash(request, str(e), "bad")
    return go(request, "/models")


@app.post("/models/reasoning")
def model_reasoning(request: Request, model: str = Form(...), value: str = Form(...), csrf: str = Form("")):
    user(request)
    check_csrf(request, csrf)
    try:
        if value != "auto" and value not in R.options(openrouter.reasoning_meta(model)):
            raise ValueError("Bu model uchun bunday thinking qiymati yo'q")
        models_file.set_reasoning(model, value)
        label = "avto (rejim bo'yicha)" if value == "auto" else R.LABELS[value]
        flash(request, f"{short(model)}: thinking — {label}")
    except ValueError as e:
        flash(request, str(e), "bad")
    return go(request, "/models")


@app.post("/models/remove")
def model_remove(request: Request, model: str = Form(...), csrf: str = Form("")):
    user(request)
    check_csrf(request, csrf)
    try:
        models_file.remove(model)
        flash(request, f"{short(model)} ro'yxatdan olib tashlandi. Eski natijalari loglarda saqlanadi.")
    except ValueError as e:
        flash(request, str(e), "bad")
    return go(request, "/models")


# ---------- sozlamalar ----------

@app.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request):
    user(request)
    return render(request, "settings.html", "settings", masked=store.masked_key(), deploy_pub=publish.deploy_pubkey(),
                  info=key_info() if store.get_api_key() else None)


@app.post("/settings/key")
def settings_key(request: Request, key: str = Form(""), csrf: str = Form("")):
    user(request)
    check_csrf(request, csrf)
    key = key.strip()
    info = openrouter.key_info(key) if key else {"ok": False, "error": "Kalit bo'sh"}
    if not info["ok"]:
        flash(request, f"Kalit saqlanmadi: {info['error']}", "bad")
    else:
        store.set_api_key(key)
        key_info(force=True)
        flash(request, "Kalit tekshirildi va shifrlangan holda saqlandi.")
    return go(request, "/settings")


@app.post("/settings/key/test")
def settings_key_test(request: Request, csrf: str = Form("")):
    user(request)
    check_csrf(request, csrf)
    info = key_info(force=True)
    flash(request, "Kalit ishlayapti." if info and info.get("ok") else f"Kalit ishlamayapti: {(info or {}).get('error')}",
          "ok" if info and info.get("ok") else "bad")
    return go(request, "/settings")


@app.post("/settings/key/delete")
def settings_key_delete(request: Request, csrf: str = Form("")):
    user(request)
    check_csrf(request, csrf)
    store.delete_api_key()
    _key_cache.update(t=0.0, v=None)
    flash(request, "Kalit serverdan o'chirildi.")
    return go(request, "/settings")


@app.post("/settings/general")
def settings_general(request: Request, monthly_limit: float = Form(...), run_budget: float = Form(...),
                     max_conn: int = Form(...), judge: str = Form(...), inspect_view_url: str = Form(""),
                     csrf: str = Form("")):
    user(request)
    check_csrf(request, csrf)
    if monthly_limit <= 0 or run_budget <= 0 or not 1 <= max_conn <= 128 or not models_file.MODEL_RE.match(judge.strip()):
        flash(request, "Qiymatlar noto'g'ri: limitlar musbat, so'rovlar 1–128, hakam model ID ko'rinishida bo'lsin.", "bad")
    elif inspect_view_url and not inspect_view_url.startswith(("http://127.0.0.1", "http://localhost", "https://")):
        flash(request, "Inspect View manzili http://127.0.0.1:... yoki https://... bo'lsin.", "bad")
    else:
        store.save_state(monthly_limit=monthly_limit, run_budget=run_budget, max_conn=max_conn, judge=judge.strip(),
                         inspect_view_url=inspect_view_url.strip())
        flash(request, "Sozlamalar saqlandi.")
    return go(request, "/settings")


@app.post("/settings/pages")
def settings_pages(request: Request, pages_repo: str = Form(""), pages_branch: str = Form("gh-pages"),
                   site_url: str = Form(""), csrf: str = Form("")):
    user(request)
    check_csrf(request, csrf)
    repo, branch, url = pages_repo.strip(), pages_branch.strip() or "gh-pages", site_url.strip()
    if url and not re.match(r"^https?://[^\s\"'<>]{1,200}$", url):
        flash(request, "Sayt manzili https://... ko'rinishida bo'lsin.", "bad")
    elif repo and not publish.REPO_RE.match(repo) or not publish.BRANCH_RE.match(branch):
        flash(request, "Repo manzili git@github.com:<foydalanuvchi>/<repo>.git ko'rinishida bo'lsin.", "bad")
    else:
        store.save_state(site_url=url, pages_repo=repo, pages_branch=branch)
        flash(request, "Ommaviy sayt sozlamalari saqlandi.")
    return go(request, "/settings")


@app.post("/settings/deploy-key")
def settings_deploy_key(request: Request, csrf: str = Form("")):
    user(request)
    check_csrf(request, csrf)
    try:
        publish.make_deploy_key()
        flash(request, "Deploy kalit yaratildi. Ochiq qismini GitHub repo sozlamalariga qo'shing.")
    except Exception as e:
        flash(request, f"Kalit yaratilmadi: {e}", "bad")
    return go(request, "/settings")


@app.post("/settings/password")
def settings_password(request: Request, old: str = Form(...), new: str = Form(...), new2: str = Form(...), csrf: str = Form("")):
    user(request)
    check_csrf(request, csrf)
    if not store.check_password(old):
        flash(request, "Joriy parol noto'g'ri.", "bad")
    elif len(new) < 12 or new != new2:
        flash(request, "Yangi parol kamida 12 belgi bo'lsin va ikkala maydonda bir xil bo'lsin.", "bad")
    else:
        store.save_state(password=store.hash_password(new))
        flash(request, "Parol almashtirildi.")
    return go(request, "/settings")
