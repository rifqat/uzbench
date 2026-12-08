"""Buyruqlar:

    .venv/bin/python -m admin set-password           # admin parolini o'rnatish/almashtirish
    .venv/bin/python -m admin serve [--port 8086]    # panelni ishga tushirish (faqat 127.0.0.1)

Kompyuteringizdan ochish:  ssh -L 8086:127.0.0.1:8086 -L 7575:127.0.0.1:7575 <server>
keyin brauzerda http://127.0.0.1:8086  (7575 — Inspect View, batafsil loglar uchun).
"""

from __future__ import annotations

import argparse
import getpass
import ipaddress
import sys

from . import store


def set_password() -> None:
    while True:
        pw = getpass.getpass("Yangi admin paroli (kamida 12 belgi): ")
        if len(pw) < 12:
            print("Juda qisqa.")
            continue
        if getpass.getpass("Yana bir marta: ") != pw:
            print("Mos kelmadi.")
            continue
        break
    store.save_state(password=store.hash_password(pw))
    print(f"Parol saqlandi ({store.DATA / 'state.json'}). Login: admin")


def serve(host: str, port: int, allow_public: bool) -> None:
    try:
        loopback = ipaddress.ip_address(host).is_loopback
    except ValueError:
        loopback = host == "localhost"
    if not loopback and not allow_public:
        sys.exit("Panel faqat 127.0.0.1 da ishlaydi: unda API kalit bor. Internetga ochish kerak bo'lsa, oldiga HTTPS "
                 "proksi qo'ying va --allow-public bering.")
    if not store.load_state().get("password"):
        sys.exit("Avval parol o'rnating: .venv/bin/python -m admin set-password")
    import uvicorn
    uvicorn.run("admin.app:app", host=host, port=port, proxy_headers=False, server_header=False, log_level="info")


def main() -> None:
    ap = argparse.ArgumentParser(prog="python -m admin")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("set-password")
    s = sub.add_parser("serve")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8086)
    s.add_argument("--allow-public", action="store_true")
    a = ap.parse_args()
    if a.cmd == "set-password":
        set_password()
    else:
        serve(a.host, a.port, a.allow_public)


if __name__ == "__main__":
    main()
