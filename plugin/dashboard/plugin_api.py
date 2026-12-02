"""Backend плагина deepseek-balance-rub.

Монтируется в /api/plugins/deepseek-balance-rub/.
Считает баланс DeepSeek в рублях через balance_rub.py (тот же пакет).
Ключ читается на стороне хоста, в браузер не попадает.
"""
from __future__ import annotations

import asyncio
import importlib.util
import os
import threading
import time
from pathlib import Path

from fastapi import APIRouter

try:  # профиль активного gateway
    from hermes_constants import get_hermes_home
except Exception:  # pragma: no cover - на случай смены внутреннего API
    def get_hermes_home():
        return Path(os.environ.get("HERMES_HOME") or (Path.home() / ".hermes"))


router = APIRouter()


def _find_script() -> Path:
    """Порядок: env → корень пакета (plugin/../balance_rub.py) → локальная копия."""
    env = os.environ.get("BALANCE_RUB_SCRIPT")
    if env:
        return Path(env)
    here = Path(__file__).resolve()
    for cand in (
        here.parents[2] / "balance_rub.py",          # репозиторий: <root>/plugin/dashboard/../../
        here.parents[1] / "balance_rub.py",          # скрипт внутри папки плагина
        Path(r"C:\_Hermes_agent_data\tools\balance_rub.py"),  # локальная установка автора
    ):
        if cand.exists():
            return cand
    return here.parents[2] / "balance_rub.py"


SCRIPT = _find_script()
CACHE_TTL = 60.0          # чип опрашивает раз в минуту — столько же живёт кеш
_LOCK = threading.Lock()
_CACHE: dict = {"at": 0.0, "payload": None}
_LIB = None


def _lib():
    """Загружает balance_rub.py как модуль (один раз)."""
    global _LIB
    if _LIB is not None:
        return _LIB
    if not SCRIPT.exists():
        raise RuntimeError(f"не найден скрипт: {SCRIPT}")
    spec = importlib.util.spec_from_file_location("balance_rub", SCRIPT)
    if spec is None or spec.loader is None:
        raise RuntimeError("не удалось загрузить balance_rub.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    _LIB = mod
    return mod


def _collect() -> dict:
    lib = _lib()
    home = get_hermes_home()
    key = lib.read_api_key(home)
    if not key:
        raise RuntimeError("в .env профиля нет DEEPSEEK_API_KEY")
    return lib.build(key, home, use_spend=True)


def _cached(force: bool = False) -> dict:
    now = time.time()
    with _LOCK:
        if not force and _CACHE["payload"] and now - _CACHE["at"] < CACHE_TTL:
            return _CACHE["payload"]
    try:
        payload = _collect()
    except Exception as e:  # сеть, ключ, битый ответ — отдаём чипу статус, не 500
        payload = {"ok": False, "error": f"{type(e).__name__}: {e}", "generated_at": None}
    with _LOCK:
        _CACHE["at"] = time.time()
        _CACHE["payload"] = payload
    return payload


@router.get("/balance")
async def balance(force: bool = False):
    """Баланс в рублях + курс ЦБ + расход + прогноз. force=true — сбросить кеш."""
    return await asyncio.to_thread(_cached, force)


@router.get("/health")
async def health():
    return {"ok": SCRIPT.exists(), "script": str(SCRIPT)}
