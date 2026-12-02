"""Агентская половина плагина deepseek-balance-rub.

Инструментов и хуков не добавляет: вся работа — в dashboard/plugin_api.py
(роут /api/plugins/deepseek-balance-rub/balance) и desktop/plugin.js (чип).
"""


def register(ctx):  # noqa: ARG001 — регистрация нужна для загрузчика плагинов
    return None
