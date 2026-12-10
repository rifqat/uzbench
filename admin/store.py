"""Panel holati: admin_data/ papkasida (git'ga qo'shilmaydi, faqat egasi o'qiy oladi).

    admin_data/state.json     sozlamalar, parol xeshi (kalit emas)
    admin_data/secret.key     sessiya imzosi va kalit shifri uchun tasodifiy baytlar
    admin_data/apikey.enc     OpenRouter kaliti, Fernet bilan shifrlangan
    admin_data/deploy_key     GitHub Pages'ga push uchun SSH kalit (ixtiyoriy)
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("UZ_ADMIN_DATA", ROOT / "admin_data"))
LOGS = ROOT / "logs"
SITE = ROOT / "site"

DEFAULTS = {
    "password": None,           # {"salt":..., "hash":...} (scrypt)
    "judge": "openrouter/anthropic/claude-opus-5.5",
    "max_conn": 16,
    "monthly_limit": 100.0,
    "run_budget": 25.0,
    "site_url": "",             # ommaviy sayt manzili (site/ papkani nginx beradi)
    "pages_repo": "",           # git@github.com:<user>/<repo>.git
    "pages_branch": "gh-pages",
    "inspect_view_url": "http://127.0.0.1:7575",
}

_lock = threading.Lock()


def _ensure_dir() -> None:
    DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(DATA, 0o700)


def write_private(path: Path, data: bytes) -> None:
    """Faylni faqat egasi o'qiy oladigan qilib, atomar yozadi."""
    _ensure_dir()
    tmp = path.with_suffix(path.suffix + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def load_state() -> dict:
    p = DATA / "state.json"
    st = dict(DEFAULTS)
    if p.exists():
        st.update(json.loads(p.read_text(encoding="utf-8")))
    return st


def save_state(**changes) -> dict:
    with _lock:
        st = load_state()
        st.update(changes)
        write_private(DATA / "state.json", json.dumps(st, ensure_ascii=False, indent=2).encode())
        return st


def secret_bytes() -> bytes:
    p = DATA / "secret.key"
    with _lock:
        if not p.exists():
            write_private(p, secrets.token_bytes(64))
        return p.read_bytes()


def session_secret() -> str:
    return hashlib.sha256(b"session:" + secret_bytes()).hexdigest()


def _fernet() -> Fernet:
    key = hashlib.sha256(b"apikey:" + secret_bytes()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


# ---- Parol (scrypt, standart kutubxona) ----

def hash_password(pw: str) -> dict:
    salt = secrets.token_bytes(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=2**15, r=8, p=1, maxmem=64 * 1024 * 1024)
    return {"salt": salt.hex(), "hash": h.hex()}


def check_password(pw: str) -> bool:
    rec = load_state().get("password")
    if not rec:
        return False
    h = hashlib.scrypt(pw.encode(), salt=bytes.fromhex(rec["salt"]), n=2**15, r=8, p=1, maxmem=64 * 1024 * 1024)
    return hmac.compare_digest(h.hex(), rec["hash"])


# ---- OpenRouter kaliti: faqat serverda, shifrlangan ----

def set_api_key(key: str) -> None:
    write_private(DATA / "apikey.enc", _fernet().encrypt(key.encode()))


def get_api_key() -> str | None:
    p = DATA / "apikey.enc"
    if not p.exists():
        return None
    try:
        return _fernet().decrypt(p.read_bytes()).decode()
    except InvalidToken:
        return None


def masked_key() -> str | None:
    k = get_api_key()
    if not k:
        return None
    head = k[:9] if k.startswith("sk-or-v1-") else k[:3]
    return f"{head}{'•' * 20}{k[-4:]}"


def delete_api_key() -> None:
    (DATA / "apikey.enc").unlink(missing_ok=True)
