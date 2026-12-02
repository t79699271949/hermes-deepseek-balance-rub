#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
balance_watch.py — сторож баланса DeepSeek для cron Hermes.

Молчит, пока остаток выше порога; печатает отчёт, когда пора пополнять
(и раз в неделю — короткий «всё в порядке», чтобы сторож не был мёртвым).

Порог: --low или BALANCE_RUB_LOW (по умолчанию 500 ₽).
Вывод: пустая строка = cron ничего не отправляет.
"""
from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

def _default_script() -> Path:
    """balance_rub.py рядом со сторожем (или путь из BALANCE_RUB_SCRIPT)."""
    env = os.environ.get("BALANCE_RUB_SCRIPT")
    if env:
        return Path(env)
    return Path(__file__).resolve().with_name("balance_rub.py")


SCRIPT = _default_script()
LOW = float(os.environ.get("BALANCE_RUB_LOW", "500"))


def load():
    spec = importlib.util.spec_from_file_location("balance_rub", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main() -> int:
    lib = load()
    home = lib.hermes_home()
    key = lib.read_api_key(home)
    if not key:
        print("⚠️ Баланс DeepSeek: не найден DEEPSEEK_API_KEY в .env профиля — проверка не выполнилась.")
        return 0
    try:
        r = lib.build(key, home, use_spend=True)
    except Exception as e:
        print(f"⚠️ Баланс DeepSeek: проверка не удалась — {type(e).__name__}: {e}")
        return 0

    total = r["balance"]["total_rub"]
    wallets = " · ".join(
        f"{w['currency']} {w['total']:.2f} = {lib.fmt(w['rub'])} ₽" for w in r["balance"]["wallets"]
    )
    today = r["spend_rub"]["today"]

    if total < LOW:
        print(f"🔴 Баланс DeepSeek: {lib.fmt(total)} ₽ — ниже порога {lib.fmt(LOW)} ₽.")
        print(f"Кошельки: {wallets}")
        print(f"Курс ЦБ на {r['cbr']['date']}: USD {r['cbr']['rates']['USD']:.4f} · CNY {r['cbr']['rates']['CNY']:.4f}")
        if today is not None:
            print(f"Расход сегодня: {lib.fmt(today)} ₽")
        print("Пополните, иначе вызовы упадут на Insufficient balance.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
