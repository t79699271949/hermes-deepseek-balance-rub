#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
balance_rub.py — баланс DeepSeek в рублях по официальному курсу ЦБ РФ.

Источники:
  * баланс  — GET https://api.deepseek.com/user/balance (ключ из .env профиля Hermes)
  * курс    — https://www.cbr-xml-daily.ru/daily_json.js (зеркало XML ЦБ РФ), кэш 6 ч
  * расход  — state.db профиля Hermes (sessions.estimated_cost_usd / actual_cost_usd)

Ключ никуда не отправляется, кроме api.deepseek.com. В stdout ключ не печатается.

Использование:
  python balance_rub.py              # человекочитаемый отчёт
  python balance_rub.py --json       # машинный вывод
  python balance_rub.py --no-spend   # без обращения к state.db
  python balance_rub.py --low 500    # порог тревоги в ₽ (код выхода 1, если ниже)
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import time
import urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path

MSK = timezone(timedelta(hours=3))
CACHE_TTL = 6 * 3600          # ЦБ публикует курс раз в день — 6 часов более чем достаточно
BALANCE_URL = "https://api.deepseek.com/user/balance"
CBR_URL = "https://www.cbr-xml-daily.ru/daily_json.js"


# ────────────────────────── пути ──────────────────────────
def hermes_home() -> Path:
    env = os.environ.get("HERMES_HOME")
    if env:
        return Path(env)
    # профиль берём из переменной, иначе — активный по умолчанию
    prof = os.environ.get("HERMES_PROFILE")
    base = Path.home() / "AppData" / "Local" / "hermes" if os.name == "nt" else Path.home() / ".hermes"
    if prof:
        cand = base / "profiles" / prof
        if cand.exists():
            return cand
    return base


def read_api_key(home: Path) -> str | None:
    for p in (home / ".env", home.parent / ".env"):
        if not p.exists():
            continue
        for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if line.startswith("DEEPSEEK_API_KEY="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return os.environ.get("DEEPSEEK_API_KEY")


# ────────────────────────── сеть ──────────────────────────
def _get(url: str, key: str | None = None, timeout: int = 25) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "hermes-balance-rub/1.0"})
    if key:
        req.add_header("Authorization", f"Bearer {key}")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def get_balance(key: str) -> dict:
    raw = json.loads(_get(BALANCE_URL, key))
    wallets = []
    for b in raw.get("balance_infos", []):
        wallets.append({
            "currency": b["currency"],
            "total": float(b["total_balance"]),
            "granted": float(b["granted_balance"]),
            "topped_up": float(b["topped_up_balance"]),
        })
    return {"available": bool(raw.get("is_available")), "wallets": wallets}


def get_cbr(cache_dir: Path) -> dict:
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache = cache_dir / "cbr.json"
    if cache.exists() and time.time() - cache.stat().st_mtime < CACHE_TTL:
        try:
            return json.loads(cache.read_text(encoding="utf-8"))
        except Exception:
            pass
    data = json.loads(_get(CBR_URL))
    out = {
        "date": data["Date"][:10],
        "fetched_at": int(time.time()),
        "rates": {
            "USD": float(data["Valute"]["USD"]["Value"]),
            "CNY": float(data["Valute"]["CNY"]["Value"]),
        },
        "previous": {
            "USD": float(data["Valute"]["USD"]["Previous"]),
            "CNY": float(data["Valute"]["CNY"]["Previous"]),
        },
    }
    cache.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return out


# ────────────────────────── расход из Hermes ──────────────────────────
def get_spend(db: Path) -> dict | None:
    if not db.exists():
        return None
    try:
        c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        q = """
        select date(started_at, 'unixepoch', 'localtime') as d,
               coalesce(sum(coalesce(actual_cost_usd, estimated_cost_usd, 0)), 0),
               sum(coalesce(input_tokens,0)), sum(coalesce(output_tokens,0)),
               sum(coalesce(cache_read_tokens,0)), sum(coalesce(reasoning_tokens,0)),
               count(*)
        from sessions
        where started_at >= ?
        group by d order by d
        """
        rows = list(c.execute(q, (time.time() - 30 * 86400,)))
        c.close()
    except Exception:
        return None
    by_day = {r[0]: r[1] for r in rows}
    today = datetime.now().strftime("%Y-%m-%d")
    week_ago = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d")

    def tokens(rows_subset):
        return {
            "input": sum(r[2] or 0 for r in rows_subset),
            "output": sum(r[3] or 0 for r in rows_subset),
            "cache_read": sum(r[4] or 0 for r in rows_subset),
            "reasoning": sum(r[5] or 0 for r in rows_subset),
            "sessions": sum(r[6] or 0 for r in rows_subset),
        }

    return {
        "by_day": by_day,
        "today_usd": round(by_day.get(today, 0.0), 6),
        "week_usd": round(sum(v for d, v in by_day.items() if d >= week_ago), 4),
        "total_usd": round(sum(by_day.values()), 4),
        "tokens": {
            "today": tokens([r for r in rows if r[0] == today]),
            "week": tokens([r for r in rows if r[0] >= week_ago]),
            "month": tokens(rows),
        },
    }


# ────────────────────────── расчёт ──────────────────────────
def forecast(by_day: dict, total_rub: float, usd_rate: float) -> dict:
    """Прогноз по фактическому расходу: окна 3 / 7 / 14 дней.

    avg_day_rub          — средний по календарным дням окна (нули учитываются)
    avg_active_day_rub   — средний по дням, когда работа шла
    days_left            — сколько дней хватит остатка при календарном темпе
    """
    today = datetime.now().date()
    out = {}
    for win in (3, 7, 14):
        vals = [by_day.get((today - timedelta(days=i)).strftime("%Y-%m-%d"), 0.0) for i in range(win)]
        spent_usd = sum(vals)
        active = sum(1 for v in vals if v > 1e-9)
        avg_usd = spent_usd / win
        avg_active_usd = (spent_usd / active) if active else 0.0
        avg_rub = avg_usd * usd_rate
        out[str(win)] = {
            "spent_rub": round(spent_usd * usd_rate, 2),
            "avg_day_rub": round(avg_rub, 2),
            "avg_active_day_rub": round(avg_active_usd * usd_rate, 2),
            "active_days": active,
            "days_left": round(total_rub / avg_rub, 1) if avg_rub > 0 else None,
        }
    return out


def build(key: str, home: Path, use_spend: bool = True) -> dict:
    bal = get_balance(key)
    cbr = get_cbr(home / "cache" / "balance-rub")
    rub = {"USD": cbr["rates"]["USD"], "CNY": cbr["rates"]["CNY"]}

    wallets = []
    total_rub = 0.0
    order = {"USD": 0, "CNY": 1}
    for w in sorted(bal["wallets"], key=lambda x: order.get(x["currency"], 9)):
        rate = rub.get(w["currency"])
        w_rub = w["total"] * rate if rate else None
        if w_rub:
            total_rub += w_rub
        wallets.append({**w, "rate": rate, "rub": round(w_rub, 2) if w_rub is not None else None})

    spend = get_spend(home / "state.db") if use_spend else None
    # расход Hermes считает в USD → в ₽ по курсу ЦБ
    daily_rub = None
    days_left = None
    fc = None
    if spend:
        hist = [v * rub["USD"] for v in spend["by_day"].values() if v > 0]
        if hist:
            daily_rub = round(sum(hist) / len(hist), 2)
            days_left = round(total_rub / daily_rub, 1) if daily_rub > 0 else None
        fc = forecast(spend["by_day"], total_rub, rub["USD"])

    return {
        "ok": True,
        "generated_at": datetime.now(MSK).strftime("%Y-%m-%d %H:%M МСК"),
        "balance": {"available": bal["available"], "wallets": wallets, "total_rub": round(total_rub, 2)},
        "cbr": cbr,
        "spend": spend,
        "spend_rub": {
            "today": round(spend["today_usd"] * rub["USD"], 2) if spend else None,
            "week": round(spend["week_usd"] * rub["USD"], 2) if spend else None,
            "total": round(spend["total_usd"] * rub["USD"], 2) if spend else None,
            "avg_day": daily_rub,
            "days_left": days_left,
        },
        "forecast": fc,
    }


def human(n: int | None) -> str:
    """1 234 567 → 1,23 млн; 479 611 → 480 тыс."""
    if not n:
        return "0"
    if n >= 1_000_000:
        return f"{n / 1_000_000:.2f} млн".replace(".", ",")
    if n >= 1_000:
        return f"{n / 1_000:.0f} тыс."
    return str(n)


def fmt(n: float | None) -> str:
    if n is None:
        return "—"
    if abs(n) < 0.005:
        n = 0.0
    return f"{n:,.2f}".replace(",", " ").replace(".", ",")


def print_text(r: dict, low: float | None) -> int:
    print(f"\n  БАЛАНС DEEPSEEK · {r['generated_at']}")
    print("  " + "─" * 46)
    for w in r["balance"]["wallets"]:
        sign = "₽" if w["rub"] is not None else ""
        print(f"  {w['currency']}: {w['total']:>10.2f}   →  {fmt(w['rub'])} {sign}")
    print("  " + "─" * 46)
    print(f"  ИТОГО: {fmt(r['balance']['total_rub'])} ₽")
    c = r["cbr"]
    print(f"  Курс ЦБ РФ на {c['date']}: USD {c['rates']['USD']:.4f} · CNY {c['rates']['CNY']:.4f}")
    s = r["spend_rub"]
    if s["today"] is not None:
        print("  " + "─" * 46)
        print(f"  Расход: сегодня {fmt(s['today'])} ₽ · 7 дней {fmt(s['week'])} ₽ · в среднем {fmt(s['avg_day'])} ₽/день")
        if s["days_left"] is not None:
            print(f"  При текущем темпе хватит примерно на {s['days_left']:g} дн.")
    fc = r.get("forecast")
    if fc:
        print("  " + "─" * 46)
        print("  Прогноз по фактическому расходу (оценка Hermes, не списания кабинета):")
        for win in ("3", "7", "14"):
            f = fc[win]
            per_day = fmt(f["avg_day_rub"])
            left = "—" if f["days_left"] is None else f"{f['days_left']:g} дн."
            active = f" ({f['active_days']} из {win} дн. с работой, {fmt(f['avg_active_day_rub'])} ₽ в такой день)"
            print(f"    {win:>2} дн.: {per_day:>9} ₽/день  →  хватит ~{left}{active}")
    tk = (r.get("spend") or {}).get("tokens")
    if tk:
        print("  " + "─" * 46)
        print("  Токены (по журналу Hermes):")
        for label, key in (("сегодня", "today"), ("7 дней", "week"), ("30 дней", "month")):
            t = tk[key]
            total = t["input"] + t["output"]
            cost = None
            if key == "today":
                cost = r["spend_rub"]["today"]
            elif key == "week":
                cost = r["spend_rub"]["week"]
            else:
                cost = r["spend_rub"]["total"]
            per_m = ""
            if total and cost:
                per_m = f" · {fmt(cost / (total / 1_000_000))} ₽ за 1 млн"
            print(
                f"    {label:<8} вход {human(t['input']):>9} · выход {human(t['output']):>9}"
                f" · кеш {human(t['cache_read']):>10} · {t['sessions']} сес.{per_m}"
            )
        print("    (кеш-чтение тарифицируется дешевле; расхода из кабинета DeepSeek здесь нет)")
    if not r["balance"]["available"]:
        print("\n  ⚠ is_available=false — вызовы API сейчас не пройдут (баланс исчерпан).")
    if low is not None and r["balance"]["total_rub"] < low:
        print(f"\n  ⚠ Баланс ниже порога {fmt(low)} ₽.")
        print()
        return 1
    print()
    return 0


def render_widget(r: dict, out: Path) -> None:
    """Карточка для чата Hermes (::preview). Данные вшиваются при генерации."""
    data = json.dumps({
        "bal": r["balance"]["total_rub"],
        "wallets": r["balance"]["wallets"],
        "cbr": r["cbr"],
        "spend": r["spend_rub"],
        "fc": r.get("forecast"),
        "ts": r["generated_at"],
        "avail": r["balance"]["available"],
    }, ensure_ascii=False)
    html = WIDGET_TMPL.replace("/*DATA*/", data)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")


WIDGET_TMPL = """<!doctype html><html lang="ru"><head><meta charset="utf-8">
<style>
  .wrap{display:flex;flex-direction:column;gap:14px;max-width:640px;font-family:inherit;color:var(--foreground,#1b1b1b)}
  .top{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap}
  .big{font-size:34px;font-weight:650;letter-spacing:-.02em}
  .cur{font-size:14px;color:var(--muted-foreground,#6b6b6b)}
  .lbl{font-size:11px;letter-spacing:.08em;text-transform:uppercase;color:var(--muted-foreground,#6b6b6b)}
  .row{display:flex;justify-content:space-between;align-items:center;padding:7px 0;border-bottom:1px solid var(--border,#d8d8d8);font-size:13px}
  .row:last-child{border-bottom:0}
  .mono{font-variant-numeric:tabular-nums}
  .grid{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}
  .cell{border:1px solid var(--border,#d8d8d8);border-radius:10px;padding:10px 12px;background:var(--card,#f7f7f7)}
  .cell .v{font-size:17px;font-weight:600;margin-top:4px}
  .bar{height:6px;border-radius:99px;background:var(--border,#d8d8d8);overflow:hidden}
  .bar>i{display:block;height:100%;background:var(--accent,#2b6cb0);border-radius:99px}
  .foot{font-size:11px;color:var(--muted-foreground,#6b6b6b);display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap}
  button{font:inherit;font-size:12px;padding:6px 12px;border-radius:8px;border:1px solid var(--border,#d8d8d8);background:transparent;color:var(--foreground,#1b1b1b);cursor:pointer}
  button:hover{border-color:var(--accent,#2b6cb0);color:var(--accent,#2b6cb0)}
  .warn{color:#e0562a}
</style></head><body><div class="wrap" id="w"></div>
<script>
window.onerror=function(m,u,l,c,e){var d=document.getElementById("w");if(d)d.textContent="ERR "+m+" @"+l+":"+c;return false};
const D=/*DATA*/;
const f=n=>n==null?"—":(Math.abs(n)<0.005?0:n).toLocaleString("ru-RU",{minimumFractionDigits:2,maximumFractionDigits:2})+" ₽";
const el=(t,c,h)=>{const e=document.createElement(t);if(c)e.className=c;if(h!=null)e.innerHTML=h;return e};
const box=document.getElementById("w");
const hdr=el("div","top");
hdr.append(el("span","big",f(D.bal)), el("span","cur","баланс DeepSeek"));
box.append(hdr);
if(!D.avail){const b=el("div","warn","Баланс исчерпан — вызовы API не пройдут");b.style.fontSize="13px";box.append(b);}
const rw=el("div");
D.wallets.forEach(x=>{
  const r=el("div","row");
  r.append(el("span",null,x.currency), el("span","mono",`${(Math.abs(x.total)<0.005?0:x.total).toLocaleString("ru-RU",{minimumFractionDigits:2,maximumFractionDigits:2})} ${x.currency}  →  ${f(x.rub)}`));
  rw.append(r);
});
const gl=el("div");gl.append(el("div","lbl","Курс ЦБ РФ на "+D.cbr.date));rw.append(gl);
const r2=el("div","row");
r2.append(el("span",null,"USD"), el("span","mono",D.cbr.rates.USD.toFixed(4)+" ₽"));
rw.append(r2);
const r3=el("div","row");
r3.append(el("span",null,"CNY"), el("span","mono",D.cbr.rates.CNY.toFixed(4)+" ₽"));
rw.append(r3);
box.append(rw);
const g=el("div","grid");
g.style.gridTemplateColumns="repeat(2,1fr)";
[["Сегодня",D.spend.today],["За 7 дней",D.spend.week]].forEach(([k,v])=>{
  const c=el("div","cell");c.append(el("div","lbl",k), el("div","v",f(v)));g.append(c);
});
box.append(g);
if(D.fc){
  const t=el("div");
  t.append(el("div","lbl","Прогноз по вашей статистике"));
  const cap={"3":"последние 3 дня","7":"неделя","14":"две недели, консервативно"};
  ["3","7","14"].forEach(k=>{
    const f=D.fc[k], r=el("div","row");
    r.append(el("span",null,cap[k]+" — "+f.avg_day_rub.toLocaleString("ru-RU",{minimumFractionDigits:2,maximumFractionDigits:2})+" ₽/день"));
    r.append(el("span","mono",f.days_left==null?"—":"хватит ~"+Math.round(f.days_left)+" дн."));
    t.append(r);
  });
  box.append(t);
  const note=el("div","foot");note.style.display="block";
  note.append(el("span",null,"Оценка по расходу Hermes; фактические списания — в кабинете DeepSeek"));box.append(note);
}
const ft=el("div","foot");
ft.append(el("span",null,"обновлено "+D.ts));
const btn=el("button",null,"Обновить");
btn.setAttribute("data-hermes-send","покажи баланс deepseek в рублях");
ft.append(btn);
box.append(ft);
</script></body></html>"""


def main() -> int:
    ap = argparse.ArgumentParser(description="Баланс DeepSeek в рублях по курсу ЦБ РФ")
    ap.add_argument("--json", action="store_true", help="вывод JSON")
    ap.add_argument("--no-spend", action="store_true", help="не читать журнал Hermes")
    ap.add_argument("--low", type=float, default=None, help="порог в ₽ для кода выхода 1")
    ap.add_argument("--home", type=str, default=None, help="путь к профилю Hermes")
    ap.add_argument("--widget", type=str, default=None, help="путь для HTML-карточки (:preview)")
    a = ap.parse_args()

    home = Path(a.home) if a.home else hermes_home()
    key = read_api_key(home)
    if not key:
        print("Не найден DEEPSEEK_API_KEY в .env профиля Hermes", file=sys.stderr)
        return 2
    try:
        res = build(key, home, use_spend=not a.no_spend)
    except Exception as e:
        print(f"Ошибка запроса: {type(e).__name__}: {e}", file=sys.stderr)
        return 3
    if a.widget:
        render_widget(res, Path(a.widget))
        if not a.json:
            print(f"Карточка: {a.widget}")
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    return print_text(res, a.low)


if __name__ == "__main__":
    sys.exit(main())
